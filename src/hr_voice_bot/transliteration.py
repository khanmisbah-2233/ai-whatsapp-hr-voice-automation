from __future__ import annotations

import re


URDU_CHAR_MAP = {
    "\u0627": "a", "\u0622": "aa", "\u0628": "b", "\u067e": "p", "\u062a": "t", "\u0679": "t",
    "\u062b": "s", "\u062c": "j", "\u0686": "ch", "\u062d": "h", "\u062e": "kh", "\u062f": "d",
    "\u0688": "d", "\u0630": "z", "\u0631": "r", "\u0691": "r", "\u0632": "z", "\u0698": "zh",
    "\u0633": "s", "\u0634": "sh", "\u0635": "s", "\u0636": "z", "\u0637": "t", "\u0638": "z",
    "\u0639": "a", "\u063a": "gh", "\u0641": "f", "\u0642": "q", "\u06a9": "k", "\u06af": "g",
    "\u0644": "l", "\u0645": "m", "\u0646": "n", "\u06ba": "n", "\u0648": "o", "\u0624": "o",
    "\u06c1": "h", "\u06be": "h", "\u0621": "", "\u06cc": "i", "\u0626": "i", "\u06d2": "e",
}


def contains_urdu(value: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", value or ""))


def transliterate_urdu(value: str) -> str:
    parts = []
    for char in value:
        if char.isspace():
            parts.append(" ")
        elif char in URDU_CHAR_MAP:
            parts.append(URDU_CHAR_MAP[char])
        elif char.isascii():
            parts.append(char)
    text = re.sub(r"\s+", " ", "".join(parts)).strip()
    return " ".join(part.capitalize() for part in text.split())
