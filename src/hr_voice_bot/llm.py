from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .normalization import canonical_column, normalize_key, normalize_spaces, title_value


LOGGER = logging.getLogger(__name__)
PLACEHOLDER_NAMES = {"john doe", "jane doe", "unknown", "test user", "example", "sample", "data", "aor", "aur", "successfully"}
UPDATE_FIELD_WORDS = {
    "address",
    "salary",
    "commission",
    "fee",
    "phone",
    "mobile",
    "email",
    "cnic",
    "status",
    "shift",
    "city",
    "supervisor",
}
GROQ_HEADERS = {
    "User-Agent": "hr-whatsapp-bot/1.0",
}


@dataclass(slots=True)
class LLMRecord:
    name: str
    field_name: str = ""
    supervisor: str = ""
    registration_date: str = ""
    extra: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class LLMAction:
    action: str
    records: list[LLMRecord] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    name: str = ""
    updates: dict[str, str] = field(default_factory=dict)
    query: str = ""
    confidence: float = 0.0


class BaseHRInterpreter:
    def interpret(self, text: str, today: date | None = None, existing_columns: list[str] | None = None) -> LLMAction | None:
        today = today or date.today()
        prompt = self._prompt(text, today, existing_columns or [])
        try:
            response = self._generate(prompt)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            LOGGER.warning("LLM unavailable, falling back to rules: %s", exc)
            return None
        try:
            payload = self._json_from_text(response)
            return self._action_from_payload(payload, today)
        except (ValueError, TypeError, KeyError) as exc:
            LOGGER.warning("LLM returned invalid action, falling back to rules. Response=%r Error=%s", response[:500], exc)
            return None

    def _generate(self, prompt: str) -> str:
        raise NotImplementedError

    def _prompt(self, text: str, today: date, existing_columns: list[str]) -> str:
        return f"""
You are an HR data automation parser for a WhatsApp bot.
Input may be Urdu, Roman Urdu, or English. Convert all output names/fields/columns to English/Roman English.
Classify the message and return ONLY valid JSON.

Today: {today.isoformat()}
Existing Google Sheet columns: {existing_columns}

Allowed actions:
1. add_records: when HR gives one or more people/employee/student records to save.
2. update_record: when HR gives missing/changed info for one existing person.
3. add_columns: when HR asks to add columns to Google Sheet. Add only clean column names, e.g. "Salary".
4. query: when HR asks for information/report/count/salary/status from sheet.
5. unknown: when not enough info.

JSON schema:
{{
  "action": "add_records|update_record|add_columns|query|unknown",
  "records": [
    {{
      "name": "English person name",
      "field": "English field/department/course/role name",
      "supervisor": "",
      "registration_date": "{today.isoformat()}",
      "extra": {{"Salary": "50000", "Phone": "0300...", "Status": "Active"}}
    }}
  ],
  "columns": ["Salary"],
  "name": "English person name for update",
  "updates": {{"Salary": "50000", "Supervisor": "Usman"}},
  "query": "original query in Roman Urdu/English",
  "confidence": 0.0
}}

Rules:
- First decide intent. Do not mix intents.
- INPUT/DATA means add_records: words like add this data, save this, register, new person, student/employee joined, put this record. It must include a real person name and field/role/department/course or useful HR data.
- COLUMN means add_columns: words like column, coloumn, add salary column, make new field/header. Return only the clean heading names, never the full sentence.
- OUTPUT/QUERY means query: words like batao, kitne, list, report, show, output, Google Sheet se, data nikaalo, kis ka, salary kitni. Query must never write to the sheet.
- UPDATE means update_record: words like salary itni hai, supervisor ye hai, phone/status/commission change/update/put karo for one existing person. Update must never create a new fake person.
- Do not invent a person if no person is present.
- Any field/department/course/role is allowed; do not restrict to known fields.
- Any name is allowed; do not restrict to known names.
- For add_columns, return only the column names, not the whole sentence.
- If one person and one field are present, use add_records.
- If message says a person's salary/commission/phone/status/supervisor is a value, use update_record, not add_records.
- Example: "Bilal ki salary 5000 hai" => action update_record, name Bilal, updates {{"Salary": "5000"}}.
- If asking "kitne", "kya", "kon", "salary kitni", "report", use query.
- If HR says "Google Sheet se output do" or "mujhe data chahie", use query.
- If HR says "Google Sheet mein add/save/put karo" with a person/field/value, use add_records or update_record.
- Never treat bot success messages as records.
- Never treat timestamps, chat names, or WhatsApp metadata as records.
- Examples:
  "Ali web development register hua" => add_records with name Ali and field Web Development.
  "Bilal ki salary 5000 hai" => update_record with name Bilal and updates {{"Salary": "5000"}}.
  "Google Sheet mein salary ka column add karo" => add_columns with columns ["Salary"].
  "Google Sheet se Data Science ke students kitne hain batao" => query.
  "Mujhe Ali ka supervisor batao" => query.
- Keep response JSON only.

Message:
{text}
""".strip()

    def _json_from_text(self, response: str) -> dict[str, Any]:
        response = response.strip()
        if response.startswith("{"):
            return json.loads(response)
        match = re.search(r"\{.*\}", response, re.S)
        if not match:
            raise ValueError("No JSON object found")
        return json.loads(match.group(0))

    def _action_from_payload(self, payload: dict[str, Any], today: date) -> LLMAction:
        action = str(payload.get("action", "unknown")).strip().lower()
        records = []
        for item in payload.get("records") or []:
            if not isinstance(item, dict):
                continue
            name = title_value(str(item.get("name", "")).strip())
            field_name = title_value(str(item.get("field") or item.get("field_name") or "").strip())
            if (
                not name
                or name.casefold() in PLACEHOLDER_NAMES
                or self._has_disallowed_chars(name)
                or self._has_disallowed_chars(field_name)
                or self._looks_like_metadata(name)
                or self._looks_like_metadata(field_name)
                or self._looks_like_update_field(field_name)
            ):
                continue
            extra = {
                canonical_column(str(key)): normalize_spaces(str(value))
                for key, value in dict(item.get("extra") or {}).items()
                if str(key).strip() and str(value).strip()
            }
            records.append(
                LLMRecord(
                    name=name,
                    field_name=field_name,
                    supervisor=title_value(str(item.get("supervisor", "")).strip()),
                    registration_date=str(item.get("registration_date") or today.isoformat()),
                    extra=extra,
                )
            )
        columns = [canonical_column(str(column)) for column in payload.get("columns") or [] if str(column).strip()]
        updates = {
            canonical_column(str(key)): normalize_spaces(str(value))
            for key, value in dict(payload.get("updates") or {}).items()
            if str(key).strip() and str(value).strip()
        }
        return LLMAction(
            action=action,
            records=records,
            columns=columns,
            name=title_value(str(payload.get("name", "")).strip()),
            updates=updates,
            query=str(payload.get("query") or "").strip(),
            confidence=float(payload.get("confidence") or 0.0),
        )

    def _looks_like_metadata(self, value: str) -> bool:
        key = value.casefold().strip()
        return bool(re.search(r"\b\d{1,2}\s*:\s*\d{2}\b", key) or re.search(r"\b\d{1,2}\s+\d{1,2}\s*(am|pm)\b", key))

    def _looks_like_update_field(self, value: str) -> bool:
        tokens = set(re.findall(r"\w+", normalize_key(value)))
        return bool(tokens & UPDATE_FIELD_WORDS)

    def _has_disallowed_chars(self, value: str) -> bool:
        return bool(re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", value))


class GroqHRInterpreter(BaseHRInterpreter):
    def __init__(
        self,
        api_key: str,
        model: str = "llama-3.1-8b-instant",
        base_url: str = "https://api.groq.com/openai/v1",
        timeout: int = 60,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def healthcheck(self) -> tuple[bool, str]:
        if not self.api_key:
            return False, "GROQ_API_KEY is missing in .env"
        try:
            request = urllib.request.Request(
                f"{self.base_url}/models",
                headers={**GROQ_HEADERS, "Authorization": f"Bearer {self.api_key}"},
                method="GET",
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))
            models = [item.get("id", "") for item in data.get("data", [])]
            if self.model not in models:
                return True, f"Groq API OK. Model '{self.model}' not listed in /models, but API key works."
            return True, f"Groq API OK: {self.model}"
        except Exception as exc:
            return False, f"Groq API failed: {exc}"

    def _generate(self, prompt: str) -> str:
        if not self.api_key:
            raise OSError("GROQ_API_KEY is missing")
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "Return only valid JSON for HR automation. No markdown."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                **GROQ_HEADERS,
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        return str(data["choices"][0]["message"]["content"])
