from __future__ import annotations

import re

from .normalization import canonical_column, normalize_key, normalize_spaces
from .transliteration import contains_urdu, transliterate_urdu


STOP_WORDS = {
    "google", "sheet", "mein", "main", "me", "column", "columns", "coloumn", "coloumns",
    "add", "create", "new", "banana", "banao", "karna", "karo", "hai", "he", "aur", "and",
    "please", "ka", "ki", "ke", "ko", "ye",
    "\u06cc\u06c1", "\u06af\u0648\u06af\u0644", "\u0634\u06cc\u0679", "\u0645\u06cc\u06ba",
    "\u06a9\u0627", "\u06a9\u06cc", "\u06a9\u06d2", "\u06a9\u0648", "\u06a9\u0627\u0644\u0645",
    "\u0627\u06cc\u0688", "\u0627\u0688", "\u0628\u0646\u0627\u0648", "\u0628\u0646\u0627\u0624", "\u06a9\u0631\u0648", "\u06a9\u0631\u0646\u0627",
}

URDU_COLUMN_ALIASES = {
    "\u0633\u06cc\u0644\u0631\u06cc": "Salary",
    "\u062a\u0646\u062e\u0648\u0627\u06c1": "Salary",
    "\u06a9\u0645\u06cc\u0634\u0646": "Commission",
    "\u0641\u06cc\u0633": "Fee",
    "\u0633\u0679\u06cc\u0679\u0633": "Status",
    "\u0627\u0633\u0679\u06cc\u0679\u0633": "Status",
    "\u0634\u0641\u0679": "Shift",
    "\u0634\u06c1\u0631": "City",
    "\u0641\u0648\u0646": "Phone",
    "\u0645\u0648\u0628\u0627\u0626\u0644": "Phone",
    "\u0627\u06cc \u0645\u06cc\u0644": "Email",
    "\u0627\u06cc\u0645\u06cc\u0644": "Email",
    "\u062c\u0648\u0627\u0626\u0646\u0646\u06af \u0688\u06cc\u0679": "Joining Date",
    "\u062a\u0627\u0631\u06cc\u062e": "Date",
    "\u067e\u062a\u06c1": "Address",
    "\u0627\u06cc\u0688\u0631\u06cc\u0633": "Address",
}

ENGLISH_COLUMN_ALIASES = {
    "salary": "Salary",
    "commission": "Commission",
    "fee": "Fee",
    "status": "Status",
    "shift": "Shift",
    "city": "City",
    "phone": "Phone",
    "mobile": "Phone",
    "email": "Email",
    "joining date": "Joining Date",
    "cnic": "CNIC",
    "address": "Address",
}


def extract_column_names(text: str) -> list[str]:
    cleaned = normalize_spaces(text)
    aliased = _extract_aliased_columns(cleaned)
    if aliased:
        return aliased
    cleaned = re.sub(r"\b(add|create|new|banana|banao|karna|karo)\b", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\b(google|sheet|mein|main|me|column|columns|coloumn|coloumns|hai|he|please)\b", " ", cleaned, flags=re.I)
    parts = re.split(r",|;|\band\b|\baur\b", cleaned, flags=re.I)
    columns: list[str] = []
    seen: set[str] = set()
    for part in parts:
        words = [word for word in normalize_spaces(part).split() if normalize_key(word) not in STOP_WORDS]
        if not words:
            continue
        raw_name = " ".join(words)
        name = transliterate_urdu(raw_name) if contains_urdu(raw_name) else canonical_column(raw_name)
        key = normalize_key(name)
        if key and key not in seen:
            seen.add(key)
            columns.append(name)
    return columns


def looks_like_column_command(text: str) -> bool:
    key = normalize_key(text)
    tokens = set(key.split())
    if tokens & {"column", "columns", "coloumn", "coloumns", "\u06a9\u0627\u0644\u0645"}:
        return True
    command_words = {"add", "create", "new", "banao", "banana", "karo", "\u0627\u06cc\u0688", "\u0627\u0688", "\u0628\u0646\u0627\u0624", "\u0628\u0646\u0627\u0648", "\u06a9\u0631\u0648"}
    return bool(_extract_aliased_columns(text)) and bool(tokens & command_words)


def _extract_aliased_columns(text: str) -> list[str]:
    found: list[tuple[int, str]] = []
    for alias, column in URDU_COLUMN_ALIASES.items():
        index = text.find(alias)
        if index >= 0:
            found.append((index, column))
    key = normalize_key(text)
    for alias, column in ENGLISH_COLUMN_ALIASES.items():
        index = key.find(normalize_key(alias))
        if index >= 0:
            found.append((index, column))
    columns: list[str] = []
    seen = set()
    for _, column in sorted(found, key=lambda item: item[0]):
        if column not in seen:
            seen.add(column)
            columns.append(column)
    return columns
