from __future__ import annotations

from pathlib import Path

from .config import load_json
from .normalization import normalize_key, title_value


FIELD_SUFFIX_WORDS = {
    "department",
    "dept",
    "field",
    "course",
    "program",
    "team",
    "role",
    "\u0688\u06cc\u067e\u0627\u0631\u0679\u0645\u0646\u0679",
    "\u0641\u06cc\u0644\u0688",
    "\u06a9\u0648\u0631\u0633",
    "\u067e\u0631\u0648\u06af\u0631\u0627\u0645",
    "\u0679\u06cc\u0645",
    "\u0631\u0648\u0644",
}


class SupervisorAssigner:
    def __init__(self, mapping: dict[str, str], aliases: dict[str, str] | None = None) -> None:
        self.mapping = {normalize_key(key): value for key, value in mapping.items()}
        self.aliases = {normalize_key(key): normalize_key(value) for key, value in (aliases or {}).items()}

    @classmethod
    def from_files(cls, supervisor_map_path: Path, aliases_path: Path) -> "SupervisorAssigner":
        return cls(load_json(supervisor_map_path, {}), load_json(aliases_path, {}))

    def canonical_field(self, field_name: str) -> str:
        key = self._canonical_field_key(field_name)
        for raw_field in self.mapping:
            if raw_field == key:
                return title_value(raw_field)
        return title_value(key)

    def assign(self, field_name: str) -> str:
        key = self._canonical_field_key(field_name)
        return self.mapping.get(key, "")

    def _canonical_field_key(self, field_name: str) -> str:
        raw_key = normalize_key(field_name)
        key = self.aliases.get(raw_key, raw_key)
        words = [word for word in key.split() if word not in FIELD_SUFFIX_WORDS]
        cleaned = " ".join(words).strip()
        return self.aliases.get(cleaned, cleaned) if cleaned else key
