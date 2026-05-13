from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any


DEFAULT_COLUMNS = ["Name", "Field", "Supervisor", "Registration Date"]


@dataclass(slots=True)
class StudentRecord:
    name: str
    field_name: str
    supervisor: str = ""
    registration_date: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def identity_key(self) -> tuple[str, str, str]:
        return (
            self.name.strip().casefold(),
            self.field_name.strip().casefold(),
            self.registration_date.strip().casefold(),
        )

    def to_row(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "Name": self.name.strip(),
            "Field": self.field_name.strip(),
            "Supervisor": self.supervisor.strip(),
            "Registration Date": self.registration_date.strip(),
        }
        row.update({key: value for key, value in self.extra.items() if key not in row})
        return row

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "StudentRecord":
        known = set(DEFAULT_COLUMNS)
        return cls(
            name=str(row.get("Name", "")).strip(),
            field_name=str(row.get("Field", "")).strip(),
            supervisor=str(row.get("Supervisor", "")).strip(),
            registration_date=str(row.get("Registration Date", "")).strip(),
            extra={key: value for key, value in row.items() if key not in known and value not in ("", None)},
        )


@dataclass(slots=True)
class ExtractionResult:
    records: list[StudentRecord]
    new_columns: set[str] = field(default_factory=set)
    confidence: float = 0.0
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class QueryResult:
    handled: bool
    response: str
    count: int | None = None
    rows: list[dict[str, Any]] = field(default_factory=list)

    @property
    def message(self) -> str:
        return self.response


def today_iso() -> str:
    return date.today().isoformat()
