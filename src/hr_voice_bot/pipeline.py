from __future__ import annotations

from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from .extraction import UrduTextExtractor
from .llm import BaseHRInterpreter, LLMAction, LLMRecord
from .models import ExtractionResult, QueryResult
from .query import HRQueryEngine
from .speech import WhisperTranscriber
from .storage import SheetStore
from .normalization import normalize_key


class HRVoiceAutomationPipeline:
    def __init__(
        self,
        store: SheetStore,
        extractor: UrduTextExtractor,
        transcriber: WhisperTranscriber | None = None,
        llm: BaseHRInterpreter | None = None,
        auto_assign_supervisor: bool = False,
    ) -> None:
        self.store = store
        self.extractor = extractor
        self.transcriber = transcriber
        self.llm = llm
        self.auto_assign_supervisor = auto_assign_supervisor

    def interpret_with_llm(self, text: str, today: date | None = None) -> LLMAction | None:
        if self.llm is None:
            return None
        return self.llm.interpret(text, today=today, existing_columns=self.columns())

    def columns(self) -> list[str]:
        rows = self.store.list_rows()
        if rows:
            columns: list[str] = []
            for row in rows:
                for column in row:
                    if column not in columns:
                        columns.append(column)
            return columns
        return ["Name", "Field", "Supervisor", "Registration Date"]

    def save_llm_records(self, records: list[LLMRecord], received_on: date | None = None) -> tuple[int, int]:
        from .models import StudentRecord

        received_on = received_on or date.today()
        student_records = []
        for record in records:
            if not record.name or not record.field_name:
                continue
            field_name = self.extractor.supervisor_assigner.canonical_field(record.field_name)
            supervisor = record.supervisor or (
                self.extractor.supervisor_assigner.assign(field_name) if self.auto_assign_supervisor else ""
            )
            student_records.append(
                StudentRecord(
                    name=record.name,
                    field_name=field_name,
                    supervisor=supervisor,
                    registration_date=record.registration_date or received_on.isoformat(),
                    extra=record.extra,
                )
            )
        dynamic_columns = {column for record in student_records for column in record.extra}
        self.store.ensure_columns(dynamic_columns)
        return self.store.upsert_records(student_records)

    def ingest_text(self, text: str, received_on: date | None = None) -> tuple[ExtractionResult, int, int]:
        result = self.extractor.extract(text, received_on=received_on)
        self.store.ensure_columns(result.new_columns)
        inserted, skipped = self.store.upsert_records(result.records)
        return result, inserted, skipped

    def ingest_audio(self, audio_path: Path, received_on: date | None = None) -> tuple[str, ExtractionResult, int, int]:
        if self.transcriber is None:
            raise RuntimeError("A transcriber is required for audio ingestion.")
        text = self.transcriber.transcribe(audio_path)
        result, inserted, skipped = self.ingest_text(text, received_on=received_on)
        return text, result, inserted, skipped

    def answer_query(self, question: str, today: date | None = None) -> QueryResult:
        return HRQueryEngine(self.store.list_rows()).answer(question, today=today)

    def add_columns(self, columns: list[str]) -> list[str]:
        clean = []
        seen = set()
        for column in columns:
            name = str(column).strip()
            if name and name not in seen:
                seen.add(name)
                clean.append(name)
        self.store.ensure_columns(set(clean))
        return clean

    def matching_rows(self, name: str) -> list[dict[str, str]]:
        name_key = normalize_key(name)
        rows = self.store.list_rows()
        exact = [row for row in rows if normalize_key(str(row.get("Name", ""))) == name_key]
        if exact:
            return exact
        if len(name_key) < 2:
            return []
        scored: list[tuple[float, dict[str, str]]] = []
        compact_name = name_key.replace(" ", "")
        for row in rows:
            row_name = normalize_key(str(row.get("Name", "")))
            compact_row = row_name.replace(" ", "")
            if not row_name:
                continue
            score = SequenceMatcher(None, compact_name, compact_row).ratio()
            consonant_match = _without_vowels(compact_name) == _without_vowels(compact_row)
            if score >= 0.72 or consonant_match:
                scored.append((score + (0.2 if consonant_match else 0), row))
        scored.sort(key=lambda item: item[0], reverse=True)
        if not scored:
            return []
        best_score = scored[0][0]
        return [row for score, row in scored if score >= best_score - 0.08]

    def field_options_for_name(self, name: str) -> list[str]:
        options: list[str] = []
        for row in self.matching_rows(name):
            field = str(row.get("Field", "")).strip()
            if field and field not in options:
                options.append(field)
        return options

    def update_record(self, name: str, updates: dict[str, str], field_name: str = "") -> bool:
        self.store.ensure_columns(set(updates))
        rows = self.matching_rows(name)
        if not rows:
            return False
        target_name = str(rows[0].get("Name", name)).strip() or name
        return self.store.update_record(target_name, updates, field_name=field_name)


def _without_vowels(value: str) -> str:
    return "".join(char for char in value if char not in "aeiou")
