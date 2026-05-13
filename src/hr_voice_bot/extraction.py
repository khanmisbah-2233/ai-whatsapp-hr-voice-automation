from __future__ import annotations

import re
from datetime import date
from difflib import SequenceMatcher
from typing import Iterable

from .models import ExtractionResult, StudentRecord
from .normalization import canonical_column, normalize_key, normalize_spaces, parse_natural_date, title_value
from .supervisor import SupervisorAssigner
from .transliteration import contains_urdu, transliterate_urdu


FIELD_HINTS = [
    "web development", "graphic design", "data science", "computer science", "cyber security",
    "digital marketing", "app development", "ui ux", "seo", "accounts", "hr", "sales",
    "\u0688\u06cc\u0679\u0627 \u0633\u0627\u0626\u0646\u0633", "\u062f\u06cc\u062a\u0627 \u0633\u0627\u0626\u0646\u0633",
    "\u06a9\u0645\u067e\u06cc\u0648\u0679\u0631 \u0633\u0627\u0626\u0646\u0633", "\u06a9\u0645\u067e\u06cc\u0648\u0679\u0631 \u0633\u0627\u0646\u0633",
    "\u0648\u06cc\u0628 \u0688\u0648\u06cc\u0644\u067e\u0645\u0646\u0679", "\u06af\u0631\u0627\u0641\u06a9 \u0688\u06cc\u0632\u0627\u0626\u0646",
]

NAME_CHARS = r"A-Za-z\u0600-\u06FF"

EXTRA_PATTERNS = [
    (re.compile(r"\bjoining date\s+(?:is|hai|he)?\s*([0-9]{1,2}\s+[A-Za-z]+|[0-9/-]+)", re.I), "Joining Date"),
    (re.compile(r"\bsalary\s+(?:is|hai|he)?\s*([0-9,]+)", re.I), "Salary"),
    (re.compile(r"\bcommission\s+(?:is|hai|he)?\s*([0-9,]+)", re.I), "Commission"),
    (re.compile(r"\b(phone|mobile)\s+(?:is|hai|he)?\s*([+0-9 -]{7,})", re.I), "Phone"),
    (re.compile(r"\bfee\s+(?:is|hai|he)?\s*([0-9,]+)", re.I), "Fee"),
    (re.compile(r"\bstatus\s+(?:is|hai|he)?\s*([A-Za-z ]{2,30})", re.I), "Status"),
    (re.compile(r"\bshift\s+(?:is|hai|he)?\s*([A-Za-z ]{2,30})", re.I), "Shift"),
    (re.compile(r"\bcity\s+(?:is|hai|he)?\s*([A-Za-z ]{2,30})", re.I), "City"),
    (re.compile(r"\bemail\s+(?:is|hai|he)?\s*([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+)", re.I), "Email"),
    (re.compile(r"\bcnic\s+(?:is|hai|he)?\s*([0-9 -]{11,})", re.I), "CNIC"),
]


class UrduTextExtractor:
    def __init__(
        self,
        supervisor_assigner: SupervisorAssigner,
        name_aliases: dict[str, str] | None = None,
        auto_assign_supervisor: bool = False,
    ) -> None:
        self.supervisor_assigner = supervisor_assigner
        self.name_aliases = {normalize_key(key): value for key, value in (name_aliases or {}).items()}
        self.auto_assign_supervisor = auto_assign_supervisor

    def extract(self, text: str, received_on: date | None = None) -> ExtractionResult:
        received_on = received_on or date.today()
        clean_text = normalize_spaces(text)
        if not clean_text:
            return ExtractionResult(records=[], confidence=0.0, notes=["Empty text."])
        registration_date = parse_natural_date(clean_text, today=received_on)
        extras, extra_columns = self._extract_extras(clean_text)
        records = self._extract_name_field_pairs(clean_text, registration_date, extras)
        return ExtractionResult(records=records, new_columns=extra_columns, confidence=0.85 if records else 0.25)

    def _extract_extras(self, text: str) -> tuple[dict[str, str], set[str]]:
        extras: dict[str, str] = {}
        columns: set[str] = set()
        for pattern, column in EXTRA_PATTERNS:
            match = pattern.search(text)
            if match:
                canonical = canonical_column(column)
                extras[canonical] = match.group(match.lastindex).strip()
                columns.add(canonical)
        generic_extras = self._extract_generic_extras(text)
        extras.update(generic_extras)
        columns.update(generic_extras)
        return extras, columns

    def _extract_generic_extras(self, text: str) -> dict[str, str]:
        extras: dict[str, str] = {}
        ignored = {"name", "field", "course", "department", "student", "students", "registration", "register", "registered"}
        pattern = re.compile(r"\b(?:aur|and|,)\s*([A-Za-z][A-Za-z ]{1,25})\s+(?:is|hai|he)?\s*([A-Za-z0-9@._/+ -]{2,40})", re.I)
        for match in pattern.finditer(text):
            column = canonical_column(match.group(1))
            value = normalize_spaces(match.group(2)).strip(" .")
            if normalize_key(column) in ignored:
                continue
            if value:
                extras[column] = value
        return extras

    def _extract_name_field_pairs(self, text: str, registration_date: str, shared_extras: dict[str, str]) -> list[StudentRecord]:
        normalized = normalize_spaces(text.replace(" aur ", ", ").replace(" and ", ", "))
        chunks = [chunk.strip(" .") for chunk in re.split(r"[,;\n]+", normalized) if chunk.strip(" .")]
        records = []
        for chunk in chunks:
            pair = self._parse_chunk(chunk)
            if not pair:
                continue
            name, field_name = pair
            canonical_field = self.supervisor_assigner.canonical_field(field_name)
            records.append(
                StudentRecord(
                    name=self._canonical_name(name),
                    field_name=canonical_field,
                    supervisor=self.supervisor_assigner.assign(canonical_field) if self.auto_assign_supervisor else "",
                    registration_date=registration_date,
                    extra=dict(shared_extras),
                )
            )
        return self._dedupe(records)

    def _parse_chunk(self, chunk: str) -> tuple[str, str] | None:
        chunk = re.sub(r"\b(aaj|today|students?|register(?:ed)?|hue|hain|hai|he|ke|ki|ka)\b", " ", chunk, flags=re.I)
        for word in ["\u0622\u062c", "\u0631\u062c\u0633\u0679\u0631", "\u06c1\u0648\u0627", "\u06c1\u0648\u0626\u06cc", "\u06c1\u0648\u0626\u06d2", "\u06c1\u06d2", "\u06c1\u06cc\u06ba"]:
            chunk = chunk.replace(word, " ")
        chunk = normalize_spaces(chunk)
        if not chunk:
            return None
        field_match = self._find_field_match(chunk)
        if field_match:
            name = self._clean_name(chunk[: field_match.start])
            if name:
                return name, field_match.field_name
        match = re.search(rf"\b([{NAME_CHARS}][{NAME_CHARS} .'-]{{1,40}})\s+(?:field|course)\s+([{NAME_CHARS} ]{{2,40}})\b", chunk, re.I)
        if match:
            return self._clean_name(match.group(1)), match.group(2)
        return self._parse_generic_registration(chunk)

    def _parse_generic_registration(self, chunk: str) -> tuple[str, str] | None:
        if self._looks_like_query(chunk) or self._looks_like_metadata(chunk):
            return None
        if re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", chunk):
            return None
        cleaned = normalize_spaces(self._remove_registration_words(chunk))
        marker_pattern = re.compile(r"\b(department|dept|field|course|program|team|role|mein|main)\b|(\u0688\u06cc\u067e\u0627\u0631\u0679\u0645\u0646\u0679|\u0641\u06cc\u0644\u0688|\u06a9\u0648\u0631\u0633|\u067e\u0631\u0648\u06af\u0631\u0627\u0645|\u0679\u06cc\u0645|\u0631\u0648\u0644|\u0645\u06cc\u06ba)", re.I)
        marker = marker_pattern.search(cleaned)
        if marker:
            cleaned = cleaned[: marker.start()].strip()
        words = [word for word in cleaned.split() if self._is_meaningful_word(word)]
        if len(words) < 2:
            return None
        name, field_words = self._split_name_and_field(words)
        field_name = normalize_spaces(" ".join(field_words))
        if self._looks_like_voice_metadata(name) or self._looks_like_voice_metadata(field_name):
            return None
        return (name, field_name) if name and field_name else None

    def _remove_registration_words(self, value: str) -> str:
        value = re.sub(r"\b(aaj|today|new|student|students|registration|registered|register|joined|join|hua|hui|hue|hai|hain|he|ke|ki|ka)\b", " ", value, flags=re.I)
        for word in ["\u0622\u062c", "\u0646\u06cc\u0627", "\u0633\u0679\u0648\u0688\u0646\u0679", "\u0633\u0679\u0648\u0688\u0646\u0679\u0633", "\u0631\u062c\u0633\u0679\u0631", "\u0631\u062c\u0633\u0679\u0631\u0688", "\u06c1\u0648\u0627", "\u06c1\u0648\u0626\u06cc", "\u06c1\u0648\u0626\u06d2", "\u06c1\u06d2", "\u06c1\u06cc\u06ba"]:
            value = value.replace(word, " ")
        return value

    def _looks_like_query(self, value: str) -> bool:
        return any(word in normalize_key(value).split() for word in {"kitne", "count", "total", "salary", "commission", "kya", "kon", "kis", "\u06a9\u062a\u0646\u06d2", "\u06a9\u06cc\u0627", "\u06a9\u0648\u0646", "\u06a9\u0633"})

    def _looks_like_metadata(self, value: str) -> bool:
        return any(word in normalize_key(value).split() for word in {"joining", "date", "salary", "commission", "phone", "fee", "email", "cnic", "shift", "city", "mobile", "contact", "status", "address", "supervisor"})

    def _looks_like_voice_metadata(self, value: str) -> bool:
        key = normalize_key(value)
        return bool(
            re.search(r"\b\d{1,2}\s*:\s*\d{2}\b", value)
            or re.search(r"\b\d{1,2}\s+\d{1,2}\s*(am|pm)\b", key)
            or key in {"am", "pm"}
        )

    def _is_meaningful_word(self, word: str) -> bool:
        return normalize_key(word) not in {"aaj", "today", "mein", "main", "department", "dept", "field", "course", "program", "\u0622\u062c", "\u0645\u06cc\u06ba", "\u0688\u06cc\u067e\u0627\u0631\u0679\u0645\u0646\u0679", "\u0641\u06cc\u0644\u0688", "\u06a9\u0648\u0631\u0633", "\u067e\u0631\u0648\u06af\u0631\u0627\u0645"}

    def _split_name_and_field(self, words: list[str]) -> tuple[str, list[str]]:
        for size in range(min(3, len(words) - 1), 0, -1):
            candidate_name = " ".join(words[:size])
            if normalize_key(candidate_name) in self.name_aliases:
                return candidate_name, words[size:]
        return words[0], words[1:]

    def _find_field_match(self, chunk: str):
        class FieldMatch:
            def __init__(self, field_name: str, start: int) -> None:
                self.field_name = field_name
                self.start = start

        lowered = chunk.casefold()
        candidates = list(self._field_candidates())
        for field_hint in candidates:
            index = lowered.find(field_hint.casefold())
            if index >= 0:
                return FieldMatch(field_hint, index)
        words = chunk.split()
        best: tuple[float, str, int] | None = None
        for start_index in range(len(words)):
            for size in range(1, min(4, len(words) - start_index) + 1):
                phrase = " ".join(words[start_index : start_index + size])
                phrase_key = normalize_key(phrase)
                if not phrase_key:
                    continue
                char_start = chunk.find(phrase)
                for candidate in candidates:
                    score = SequenceMatcher(None, phrase_key, normalize_key(candidate)).ratio()
                    if score >= 0.72 and (best is None or score > best[0]):
                        best = (score, candidate, char_start)
        return FieldMatch(best[1], best[2]) if best else None

    def _field_candidates(self) -> Iterable[str]:
        configured = [field for field in self.supervisor_assigner.mapping.keys()]
        aliases = [field for field in self.supervisor_assigner.aliases.keys()]
        return sorted(set(FIELD_HINTS + configured + aliases), key=len, reverse=True)

    def _clean_name(self, value: str) -> str:
        value = normalize_spaces(value)
        value = re.sub(r"\b(total|new|registration|date|joining|department)\b", "", value, flags=re.I)
        words = [word for word in value.split() if self._is_meaningful_word(word)]
        if not words:
            return ""
        return words[-1] if len(words) > 2 else " ".join(words)

    def _canonical_name(self, value: str) -> str:
        key = normalize_key(value)
        if key in self.name_aliases:
            return self.name_aliases[key]
        if contains_urdu(value):
            return transliterate_urdu(value)
        return title_value(value)

    def _dedupe(self, records: list[StudentRecord]) -> list[StudentRecord]:
        seen: set[tuple[str, str, str]] = set()
        unique = []
        for record in records:
            key = record.identity_key()
            if key not in seen:
                seen.add(key)
                unique.append(record)
        return unique
