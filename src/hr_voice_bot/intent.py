from __future__ import annotations

from enum import StrEnum

from .columns import looks_like_column_command
from .normalization import normalize_key
from .updates import parse_record_update


class MessageIntent(StrEnum):
    DATA_ENTRY = "data_entry"
    QUERY = "query"
    ADD_COLUMN = "add_column"
    UPDATE_RECORD = "update_record"
    UNKNOWN = "unknown"


QUERY_WORDS = {
    "kitne", "count", "total", "kya", "kon", "kis", "kab", "salary", "commission",
    "under", "report", "show", "tell", "list", "output", "answer", "batao", "nikalo",
    "nikaalo", "chahie", "chahiye", "lena", "lein", "lo", "get", "read", "fetch",
    "\u06a9\u062a\u0646\u06d2", "\u06a9\u06cc\u0627", "\u06a9\u0648\u0646", "\u06a9\u0633", "\u06a9\u0628",
}

DATA_WORDS = {
    "register", "registered", "registration", "join", "joined", "admission", "add", "save",
    "store", "new", "department", "field", "course", "program",
    "\u0631\u062c\u0633\u0679\u0631", "\u0631\u062c\u0633\u0679\u0631\u0688", "\u062f\u0627\u062e\u0644\u06c1",
    "\u0646\u06cc\u0627", "\u0688\u06cc\u067e\u0627\u0631\u0679\u0645\u0646\u0679", "\u0641\u06cc\u0644\u0688", "\u06a9\u0648\u0631\u0633",
}


def classify_intent(text: str) -> MessageIntent:
    key = normalize_key(text)
    tokens = set(key.split())
    if looks_like_column_command(text) or "add column" in key or "new column" in key:
        return MessageIntent.ADD_COLUMN
    if parse_record_update(text):
        return MessageIntent.UPDATE_RECORD
    if ("google sheet se" in key or "sheet se" in key) and (
        tokens & {"output", "data", "report", "batao", "nikalo", "nikaalo", "chahie", "chahiye", "lena", "lein", "lo", "get", "read", "fetch"}
    ):
        return MessageIntent.QUERY
    if tokens & QUERY_WORDS:
        return MessageIntent.QUERY
    if tokens & DATA_WORDS:
        return MessageIntent.DATA_ENTRY
    return MessageIntent.UNKNOWN
