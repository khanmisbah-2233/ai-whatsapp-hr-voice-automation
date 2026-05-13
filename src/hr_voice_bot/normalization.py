from __future__ import annotations

import re
from datetime import date, datetime, timedelta


MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7,
    "july": 7, "aug": 8, "august": 8, "sep": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def normalize_spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def normalize_key(value: str) -> str:
    return re.sub(r"[^\w]+", " ", value.casefold(), flags=re.UNICODE).strip()


def title_value(value: str) -> str:
    cleaned = normalize_spaces(value)
    return " ".join(part.capitalize() for part in cleaned.split())


def canonical_column(name: str) -> str:
    aliases = {
        "joining date": "Joining Date",
        "join date": "Joining Date",
        "salary": "Salary",
        "commission": "Commission",
        "fee": "Fee",
        "phone": "Phone",
        "mobile": "Phone",
        "contact": "Phone",
        "status": "Status",
        "shift": "Shift",
        "city": "City",
        "email": "Email",
        "cnic": "CNIC",
        "address": "Address",
    }
    return aliases.get(normalize_key(name), title_value(name))


def parse_natural_date(text: str, today: date | None = None) -> str:
    today = today or date.today()
    cleaned = normalize_key(text)
    tokens = set(cleaned.split())
    if not cleaned:
        return today.isoformat()
    if tokens & {"today", "aaj", "\u0622\u062c"}:
        return today.isoformat()
    if "yesterday" in cleaned or "kal" in cleaned:
        return (today - timedelta(days=1)).isoformat()
    iso_match = re.search(r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b", text)
    if iso_match:
        year, month, day = [int(part) for part in iso_match.groups()]
        return date(year, month, day).isoformat()
    day_month = re.search(r"\b(\d{1,2})\s+([a-zA-Z]+)\b", text)
    if day_month:
        month = MONTHS.get(day_month.group(2).casefold())
        if month:
            return date(today.year, month, int(day_month.group(1))).isoformat()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y"):
        try:
            return datetime.strptime(text.strip(), fmt).date().isoformat()
        except ValueError:
            pass
    return today.isoformat()
