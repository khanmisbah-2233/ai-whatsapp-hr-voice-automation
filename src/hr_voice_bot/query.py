from __future__ import annotations

import re
from collections import Counter
from datetime import date
from typing import Any

from .models import QueryResult
from .normalization import MONTHS, normalize_key


FIELD_ALIASES = {
    "Data Science": ["data science", "\u0688\u06cc\u0679\u0627 \u0633\u0627\u0626\u0646\u0633", "\u062f\u06cc\u062a\u0627 \u0633\u0627\u0626\u0646\u0633"],
    "Computer Science": ["computer science", "\u06a9\u0645\u067e\u06cc\u0648\u0679\u0631 \u0633\u0627\u0626\u0646\u0633", "\u06a9\u0645\u067e\u06cc\u0648\u0679\u0631 \u0633\u0627\u0646\u0633"],
    "Web Development": ["web development", "web dev", "\u0648\u06cc\u0628 \u0688\u0648\u06cc\u0644\u067e\u0645\u0646\u0679"],
    "Graphic Design": ["graphic design", "graphic designing", "\u06af\u0631\u0627\u0641\u06a9 \u0688\u06cc\u0632\u0627\u0626\u0646"],
}


class HRQueryEngine:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def answer(self, question: str, today: date | None = None) -> QueryResult:
        today = today or date.today()
        key = normalize_key(question)
        if not key:
            return QueryResult(False, "Please clear query bhejein.")

        if self._asks_salary(key):
            return self._answer_money(question, key)

        generic = self._answer_generic_column(question, key)
        if generic.handled:
            return generic

        if "supervisor" in key or "under" in key:
            supervisor = self._answer_supervisor(question, key)
            if supervisor.handled:
                return supervisor

        if any(term in key for term in ["field", "course", "registered hai", "kis", "kon"]):
            individual = self._answer_individual(question, key)
            if individual.handled:
                return individual

        if any(term in key for term in ["kitne", "count", "total", "registrations", "students", "\u06a9\u062a\u0646\u06d2", "\u0633\u0679\u0648\u0688\u0646\u0679\u0633", "\u0637\u0644\u0628\u06c1"]):
            return self._answer_counts(question, key, today)

        return QueryResult(False, "Sorry, mujhe query ka clear intent samajh nahi aya.")

    def _answer_counts(self, question: str, key: str, today: date) -> QueryResult:
        rows = self.rows
        tokens = set(key.split())
        for month_name, month_number in MONTHS.items():
            if month_name in tokens:
                rows = [row for row in rows if self._date_month(row.get("Registration Date", "")) == month_number]
                return QueryResult(True, f"{month_name.title()} mein total {self._student_phrase(len(rows))} registered {self._hai(len(rows))}.", len(rows), rows)
        if "aaj" in key or "today" in key:
            rows = [row for row in rows if str(row.get("Registration Date", "")).startswith(today.isoformat())]
            return QueryResult(True, f"Aaj total {self._registration_phrase(len(rows))} {self._hai(len(rows))}.", len(rows), rows)
        field_rows = self._filter_by_column_value(rows, "Field", key)
        if field_rows is not None:
            field_name = field_rows[0].get("Field", "") if field_rows else self._field_from_key(key)
            return QueryResult(True, f"{field_name} ke total {self._student_phrase(len(field_rows))} {self._hai(len(field_rows))}.", len(field_rows), field_rows)
        return QueryResult(True, f"Total {self._student_phrase(len(rows))} registered {self._hai(len(rows))}.", len(rows), rows)

    def _answer_supervisor(self, question: str, key: str) -> QueryResult:
        rows = self._filter_by_column_value(self.rows, "Supervisor", key)
        if rows is None:
            return QueryResult(False, "")
        supervisor = rows[0].get("Supervisor", "") if rows else self._name_from_question(question)
        return QueryResult(True, f"Supervisor {supervisor} ke under {self._student_phrase(len(rows))} registered {self._hai(len(rows))}.", len(rows), rows)

    def _answer_money(self, question: str, key: str) -> QueryResult:
        name = self._name_from_question(question)
        row = self._find_person(name)
        if not row:
            return QueryResult(True, f"{name or 'Is person'} ka record nahi mila.", 0)
        column = "Commission" if "commission" in key else "Salary"
        amount = row.get(column) or row.get("Salary") or row.get("Commission") or "not available"
        return QueryResult(True, f"{row.get('Name', name)} ki {column.lower()} {amount} hai.", rows=[row])

    def _answer_generic_column(self, question: str, key: str) -> QueryResult:
        name = self._name_from_question(question)
        row = self._find_person(name)
        if not row:
            return QueryResult(False, "")
        for column in row:
            if column in {"Name", "Field", "Supervisor", "Registration Date"}:
                continue
            if normalize_key(column) in key:
                return QueryResult(True, f"{row.get('Name', name)} ka {column} {row.get(column) or 'not available'} hai.", rows=[row])
        return QueryResult(False, "")

    def _answer_individual(self, question: str, key: str) -> QueryResult:
        name = self._name_from_question(question)
        row = self._find_person(name)
        if not row:
            return QueryResult(False, "")
        if "supervisor" in key:
            return QueryResult(True, f"{row.get('Name')} ka supervisor {row.get('Supervisor', 'not assigned')} hai.", rows=[row])
        return QueryResult(True, f"{row.get('Name')} {row.get('Field')} field mein registered hai aur supervisor {row.get('Supervisor', 'not assigned')} hai.", rows=[row])

    def _filter_by_column_value(self, rows: list[dict[str, Any]], column: str, key: str) -> list[dict[str, Any]] | None:
        values = [str(row.get(column, "")).strip() for row in rows if row.get(column)]
        for value in sorted(set(values), key=len, reverse=True):
            aliases = FIELD_ALIASES.get(value, [value])
            if any(normalize_key(alias) in key for alias in aliases):
                return [row for row in rows if normalize_key(str(row.get(column, ""))) == normalize_key(value)]
        return None

    def _find_person(self, name: str) -> dict[str, Any] | None:
        name_key = normalize_key(name)
        if not name_key:
            return None
        for row in self.rows:
            row_key = normalize_key(str(row.get("Name", "")))
            if row_key == name_key or row_key in name_key or name_key in row_key:
                return row
        return None

    def _name_from_question(self, question: str) -> str:
        words = re.findall(r"[A-Za-z][A-Za-z.'-]*", question)
        stop = {"ki", "ka", "ke", "kis", "field", "registered", "hai", "he", "salary", "commission", "total", "under", "supervisor", "kon", "kya", "status", "phone", "fee"}
        candidates = [word for word in words if normalize_key(word) not in stop]
        return candidates[0].title() if candidates else ""

    def _field_from_key(self, key: str) -> str:
        for field, aliases in FIELD_ALIASES.items():
            if any(normalize_key(alias) in key for alias in aliases):
                return field
        return key.title()

    def _asks_salary(self, key: str) -> bool:
        return "salary" in key or "commission" in key

    def _date_month(self, value: Any) -> int | None:
        match = re.match(r"20\d{2}-(\d{2})-\d{2}", str(value))
        return int(match.group(1)) if match else None

    def summary(self) -> dict[str, Any]:
        return {
            "total_students": len(self.rows),
            "by_field": dict(Counter(row.get("Field", "") for row in self.rows if row.get("Field"))),
            "by_supervisor": dict(Counter(row.get("Supervisor", "") for row in self.rows if row.get("Supervisor"))),
        }

    def _student_phrase(self, count: int) -> str:
        return f"{count} student" if count == 1 else f"{count} students"

    def _registration_phrase(self, count: int) -> str:
        return f"{count} registration" if count == 1 else f"{count} registrations"

    def _hai(self, count: int) -> str:
        return "hai" if count == 1 else "hain"
