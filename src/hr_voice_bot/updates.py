from __future__ import annotations

import re
from dataclasses import dataclass

from .normalization import canonical_column, normalize_key, normalize_spaces, title_value
from .transliteration import contains_urdu, transliterate_urdu


NAME_CHARS = r"A-Za-z\u0600-\u06FF"


@dataclass(frozen=True, slots=True)
class RecordUpdate:
    name: str
    updates: dict[str, str]


UPDATE_ALIASES = {
    "salary": "Salary",
    "commission": "Commission",
    "fee": "Fee",
    "status": "Status",
    "shift": "Shift",
    "city": "City",
    "phone": "Phone",
    "mobile": "Phone",
    "email": "Email",
    "cnic": "CNIC",
    "address": "Address",
    "adress": "Address",
    "adres": "Address",
    "drs": "Address",
    "dres": "Address",
    "dress": "Address",
    "dars": "Address",
    "\u0688\u0631\u0633": "Address",
    "\u062f\u0631\u0633": "Address",
    "\u0627\u062f\u0631\u0633": "Address",
    "\u0627\u06cc\u0688\u0631\u06cc\u0633": "Address",
    "\u067e\u062a\u06c1": "Address",
    "supervisor": "Supervisor",
    "field": "Field",
}

VALUE_FIRST_ALIASES = "|".join(sorted((re.escape(key) for key in UPDATE_ALIASES), key=len, reverse=True))
QUESTION_VALUES = {
    "kitni", "kitna", "kya", "kon", "kaun", "kis", "kab", "batao", "show", "report", "list",
    "how much", "what", "who", "when",
}


def parse_record_update(text: str) -> RecordUpdate | None:
    clean = normalize_spaces(text)
    known_columns = "|".join(sorted((re.escape(key) for key in UPDATE_ALIASES), key=len, reverse=True))
    owner = r"k(?:a|i|e)?|ka|ki|ke|کی|کا|کے"
    owner = r"k(?:a|i|e)?|ka|ki|ke|\u06a9\u06cc|\u06a9\u0627|\u06a9\u06d2"
    patterns = [
        re.compile(rf"^([{NAME_CHARS}][{NAME_CHARS} .'-]{{1,40}})\s+(?:{owner})\s+({known_columns})\s+(.+?)\s*(?:hai|hain|he)?$", re.I),
        re.compile(rf"^([{NAME_CHARS}][{NAME_CHARS} .'-]{{1,40}})\s+(?:{owner})\s+(.+?)\s+({known_columns})\s*(?:hai|hain|he)?$", re.I),
        re.compile(rf"^([{NAME_CHARS}][{NAME_CHARS} .'-]{{1,40}})\s+(?:{owner})\s+([{NAME_CHARS} ]{{2,30}})\s+(?:is|hai|hain|he|\u06c1\u06d2|\u06c1\u06cc\u06ba)\s+(.+)$", re.I),
        re.compile(rf"^([{NAME_CHARS}][{NAME_CHARS} .'-]{{1,40}})\s+(?:{owner})\s+([{NAME_CHARS} ]{{2,30}})\s+(.+)$", re.I),
        re.compile(rf"^([{NAME_CHARS}][{NAME_CHARS} .'-]{{1,40}})\s+(?:{owner})\s+([A-Za-z ]{{2,30}})\s+(?:is|hai|hain|he)\s+(.+)$", re.I),
        re.compile(rf"^([{NAME_CHARS}][{NAME_CHARS} .'-]{{1,40}})\s+(?:ka|ki|کے|کی|کا)\s+([A-Za-z ]{{2,30}})\s+(.+)$", re.I),
    ]
    for pattern in patterns:
        match = pattern.match(clean)
        if not match:
            continue
        name = _clean_name(match.group(1))
        second = match.group(2)
        third = match.group(3)
        split_second = _split_column_value(second)
        if split_second and normalize_key(third) in {"hai", "he", "hain", "\u06c1\u06d2", "\u06c1\u06cc\u06ba"}:
            column, value = split_second
        elif split_second and _is_command_only(split_second[1]):
            column = split_second[0]
            value = _clean_value(third)
        elif normalize_key(third) in UPDATE_ALIASES and normalize_key(second) not in UPDATE_ALIASES:
            column = _canonical_update_column(third)
            value = _clean_value(second)
        else:
            column = _canonical_update_column(second)
            value = _clean_value(third)
        if name and column and value and not _is_question_value(value):
            return RecordUpdate(name, {column: value})
    return None


def _canonical_update_column(value: str) -> str:
    key = normalize_key(value)
    return UPDATE_ALIASES.get(key, canonical_column(value))


def _split_column_value(value: str) -> tuple[str, str] | None:
    words = normalize_spaces(value).split()
    if len(words) < 2:
        return None
    first = normalize_key(words[0])
    if first not in UPDATE_ALIASES:
        return None
    column = _canonical_update_column(words[0])
    raw_value = " ".join(words[1:])
    if _is_command_only(raw_value):
        return column, raw_value
    clean_value = _clean_value(raw_value)
    return (column, clean_value) if clean_value else None


def _is_command_only(value: str) -> bool:
    key = normalize_key(value)
    return bool(key) and all(word in {"add", "put", "update", "save", "karo", "kar", "do", "krdo"} for word in key.split())


def _clean_name(value: str) -> str:
    words = [word for word in normalize_spaces(value).split() if normalize_key(word) not in {"aaj", "today"}]
    name = " ".join(words)
    return transliterate_urdu(name) if contains_urdu(name) else title_value(name)


def _clean_value(value: str) -> str:
    value = re.sub(
        r"\b(hai|hain|he|put|add|update|save|karo|kar do|krdo|karna|krna|kar dein|kar dain)\b",
        " ",
        value,
        flags=re.I,
    )
    cleaned = normalize_spaces(value).strip(" .")
    if contains_urdu(cleaned):
        cleaned = transliterate_urdu(cleaned)
    cleaned = re.sub(r"\b(he|hain|hai)\b", " ", cleaned, flags=re.I)
    cleaned = normalize_spaces(cleaned).strip(" .")
    return _normalize_known_values(_normalize_amount_words(cleaned))


def _normalize_amount_words(value: str) -> str:
    key = normalize_key(value)
    match = re.search(r"\b(\d+)\s*(lac|lakh|laakh)\b", key)
    if match:
        return str(int(match.group(1)) * 100000)
    match = re.search(r"\b(\d+)\s*(thousand|hazar|hazaar)\b", key)
    if match:
        return str(int(match.group(1)) * 1000)
    return value


def _normalize_known_values(value: str) -> str:
    aliases = {
        "krchi": "Karachi",
        "krchy": "Karachi",
        "karci": "Karachi",
        "karachi": "Karachi",
        "karchee": "Karachi",
        "karche": "Karachi",
        "peshawar": "Peshawar",
        "islamabad": "Islamabad",
        "lahore": "Lahore",
    }
    return aliases.get(normalize_key(value), value)


def _is_question_value(value: str) -> bool:
    key = normalize_key(value).strip(" ?")
    return key in QUESTION_VALUES or key.endswith(" batao") or key.startswith("kitn")
