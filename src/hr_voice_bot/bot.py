from __future__ import annotations

import logging
import os
import atexit
import re
from datetime import date
from pathlib import Path

from .cli import build_pipeline
from .columns import extract_column_names
from .config import ROOT_DIR, load_settings
from .intent import MessageIntent, classify_intent
from .logging_config import setup_logging
from .normalization import normalize_key
from .updates import parse_record_update
from .whatsapp import WhatsAppMessage, WhatsAppWebClient, run_polling_loop


LOGGER = logging.getLogger(__name__)


def _is_welcome_request(text: str) -> bool:
    key = " ".join((text or "").casefold().split())
    return "welcome" in key or "wellcome" in key or "hr chat welcome" in key


def _is_member_added_event(text: str) -> bool:
    key = " ".join((text or "").casefold().split())
    add_terms = ("added", "joined", "was added", "you added", "invite")
    ignore_terms = ("left", "removed", "deleted")
    return any(term in key for term in add_terms) and not any(term in key for term in ignore_terms)


def _is_bot_status_reply(text: str) -> bool:
    key = " ".join((text or "").casefold().split())
    status_phrases = (
        "data successfully google sheet mein save ho gaya",
        "data successfully google sheet mein update ho gaya",
        "google sheet mein column add ho gaya",
        "voice note receive ho gai",
        "voice note process ho gayi",
        "processing error",
        "wellcome to hr chat",
        "welcome to hr chat",
    )
    return any(phrase in key for phrase in status_phrases)


def _invalid_update_reason(updates: dict[str, str]) -> str:
    money_columns = {"Salary", "Commission", "Fee"}
    for column, value in updates.items():
        if column in money_columns and not re.search(r"\d", str(value)):
            return f"{column} amount clear nahi mila. Please naam aur amount number mein dobara bolein, jaise: Sara ki {column.lower()} 5000 hai."
    return ""


def _looks_like_update_request(text: str) -> bool:
    tokens = set(normalize_key(text).split())
    return bool(
        tokens
        & {
            "salary",
            "commission",
            "fee",
            "supervisor",
            "address",
            "adress",
            "adres",
            "drs",
            "dres",
            "dress",
            "dars",
            "\u0688\u0631\u0633",
            "\u062f\u0631\u0633",
            "\u0627\u06cc\u0688\u0631\u06cc\u0633",
            "\u067e\u062a\u06c1",
            "phone",
            "mobile",
            "email",
            "cnic",
            "status",
            "shift",
            "city",
        }
    )


def _amount_from_text(text: str) -> str:
    match = re.search(r"\b\d[\d,]*\b", text or "")
    return match.group(0).replace(",", "") if match else ""


def _matching_field_from_text(text: str, options: list[str]) -> str:
    key = normalize_key(text)
    for option in options:
        if normalize_key(option) in key:
            return option
    for option in options:
        option_tokens = set(normalize_key(option).split())
        if option_tokens and option_tokens <= set(key.split()):
            return option
    return ""


def _field_context_from_text(text: str, options: list[str]) -> str:
    return _matching_field_from_text(text, options)


def main() -> None:
    setup_logging()
    if not _ensure_single_bot_instance():
        return
    settings = load_settings()
    pipeline = build_pipeline(settings, with_transcriber=True)

    print("Starting HR WhatsApp bot...")
    print(f"WhatsApp chat: {settings.whatsapp_chat_name}")
    print(f"Storage backend: {settings.storage_backend}")
    print(f"Startup welcome enabled: {settings.whatsapp_welcome_on_start}")
    print(f"Startup welcome message: {settings.whatsapp_welcome_message}")
    print("Opening WhatsApp Web. If QR login appears, scan it from WhatsApp > Linked devices.")
    pending_update: dict[str, object] = {}

    def handle(message: WhatsAppMessage) -> str | None:
        nonlocal pending_update
        try:
            text = message.text
            if message.is_system:
                return None

            if message.audio_path:
                print(f"Received voice note: {message.audio_path}")
                if pipeline.transcriber is None:
                    raise RuntimeError("Transcriber is not configured.")
                text = pipeline.transcriber.transcribe(message.audio_path)
                print(f"Whisper text: {text}")

            if _is_bot_status_reply(text):
                LOGGER.info("Ignoring bot status/self reply: %s", text)
                return None

            if _is_welcome_request(text):
                return settings.whatsapp_welcome_message

            if pending_update:
                pending_response, next_pending = _try_complete_pending_update(pipeline, pending_update, text)
                if pending_response:
                    pending_update = next_pending
                    return pending_response

            intent = classify_intent(text)
            if intent == MessageIntent.ADD_COLUMN:
                columns = pipeline.add_columns(extract_column_names(text))
                if columns:
                    return f"Google Sheet mein column add ho gaya: {', '.join(columns)}."
                return "Column ka naam clear nahi mila. Please column name dobara bolein."

            if intent == MessageIntent.UPDATE_RECORD:
                update = parse_record_update(text)
                if not update:
                    return "Update samajh nahi aya. Please naam aur field/value clear bolein."
                invalid_reason = _invalid_update_reason(update.updates)
                if invalid_reason:
                    pending_update = {"name": update.name, "updates": update.updates, "need": "amount"}
                    return invalid_reason
                routed = _update_with_clarification(pipeline, update.name, update.updates, text)
                if routed["pending"]:
                    pending_update = routed["pending"]
                return str(routed["message"])

            if intent == MessageIntent.QUERY:
                answer = pipeline.answer_query(text, today=date.today())
                if answer.handled:
                    return answer.message

            llm_action = pipeline.interpret_with_llm(text, today=date.today())
            if llm_action:
                print(f"Groq Llama action: {llm_action.action} confidence={llm_action.confidence}")
                rule_update = parse_record_update(text)
                if rule_update and llm_action.action == "add_records":
                    llm_action.action = "update_record"
                    llm_action.name = rule_update.name
                    llm_action.updates = rule_update.updates
                if llm_action.action == "add_columns":
                    columns = pipeline.add_columns(llm_action.columns)
                    if columns:
                        return f"Google Sheet mein column add ho gaya: {', '.join(columns)}."
                    return "Column ka naam clear nahi mila. Please column name dobara bolein."
                if llm_action.action == "update_record":
                    if not llm_action.name or not llm_action.updates:
                        return "Update samajh nahi aya. Please naam aur field/value clear bolein."
                    invalid_reason = _invalid_update_reason(llm_action.updates)
                    if invalid_reason:
                        pending_update = {"name": llm_action.name, "updates": llm_action.updates, "need": "amount"}
                        return invalid_reason
                    routed = _update_with_clarification(pipeline, llm_action.name, llm_action.updates, text)
                    if routed["pending"]:
                        pending_update = routed["pending"]
                    return str(routed["message"])
                if llm_action.action == "query":
                    answer = pipeline.answer_query(llm_action.query or text, today=date.today())
                    return answer.message
                if llm_action.action == "add_records":
                    if _looks_like_update_request(text):
                        return "Update samajh nahi aya. Please naam aur field/value clear bolein. New row add nahi ki gayi."
                    inserted, skipped = pipeline.save_llm_records(llm_action.records, received_on=date.today())
                    print(f"Groq Llama save result: records={len(llm_action.records)} inserted={inserted} duplicates={skipped}")
                    if inserted:
                        return "Data successfully Google Sheet mein save ho gaya."
                    if skipped:
                        return "Ye record pehle se Google Sheet mein mojood hai."

            if intent == MessageIntent.QUERY:
                answer = pipeline.answer_query(text, today=date.today())
                return answer.message

            if _looks_like_update_request(text):
                return "Update samajh nahi aya. Please naam aur field/value clear bolein. New row add nahi ki gayi."

            result, inserted, skipped = pipeline.ingest_text(text, received_on=date.today())
            print(f"Extraction result: records={len(result.records)} inserted={inserted} duplicates={skipped}")
            if inserted:
                return "Data successfully Google Sheet mein save ho gaya."
            if skipped:
                return "Ye record pehle se Google Sheet mein mojood hai."
            LOGGER.info("No clear record. Whisper/text was: %s", text)
            return "Voice note process ho gayi, lekin clear record nahi mila. Please naam aur field Roman Urdu ya clear Urdu mein dobara bolein."
        except Exception as exc:
            LOGGER.exception("Message handling failed")
            return f"Processing error: {exc}"

    welcome_message = settings.whatsapp_welcome_message if settings.whatsapp_welcome_on_start else None
    client = WhatsAppWebClient(settings.whatsapp_download_dir, settings.whatsapp_chrome_profile_dir)
    run_polling_loop(client, settings.whatsapp_chat_name, settings.poll_seconds, handle, welcome_message=welcome_message)


def _try_complete_pending_update(pipeline, pending_update: dict[str, object], text: str) -> tuple[str, dict[str, object]]:
    name = str(pending_update.get("name", ""))
    updates = dict(pending_update.get("updates", {}) or {})
    need = str(pending_update.get("need", ""))
    field_name = str(pending_update.get("field_name", ""))
    if need == "amount":
        amount = _amount_from_text(text)
        if not amount:
            return "", pending_update
        money_columns = {"Salary", "Commission", "Fee"}
        for column in list(updates):
            if column in money_columns:
                updates[column] = amount
        routed = _update_with_clarification(pipeline, name, updates, text)
        return str(routed["message"]), dict(routed["pending"] or {})
    elif need == "field":
        options = list(pending_update.get("options", []) or [])
        field_name = _matching_field_from_text(text, [str(option) for option in options])
        if not field_name:
            return "", pending_update
        pending_update = {"name": name, "updates": updates, "field_name": field_name}
    return _finish_update(pipeline, pending_update), {}


def _update_with_clarification(pipeline, name: str, updates: dict[str, str], source_text: str) -> dict[str, object]:
    options = pipeline.field_options_for_name(name)
    if not options:
        return {"message": f"{name} ka record Google Sheet mein nahi mila.", "pending": {}}
    field_name = _field_context_from_text(source_text, options)
    if len(options) > 1 and not field_name:
        return {
            "message": f"{name} ke multiple records hain. Please field clear karein: {', '.join(options)}.",
            "pending": {"name": name, "updates": updates, "need": "field", "options": options},
        }
    return {"message": _finish_update(pipeline, {"name": name, "updates": updates, "field_name": field_name}), "pending": {}}


def _finish_update(pipeline, pending_update: dict[str, object]) -> str:
    name = str(pending_update.get("name", ""))
    updates = dict(pending_update.get("updates", {}) or {})
    field_name = str(pending_update.get("field_name", ""))
    updated = pipeline.update_record(name, updates, field_name=field_name)
    if updated:
        return "Data successfully Google Sheet mein update ho gaya."
    return f"{name} ka record Google Sheet mein nahi mila."


def _ensure_single_bot_instance() -> bool:
    current_pid = os.getpid()
    lock_path = ROOT_DIR / "data" / "hr_voice_bot.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if lock_path.exists():
        try:
            old_pid = int(lock_path.read_text(encoding="utf-8").strip() or "0")
        except ValueError:
            old_pid = 0
        if old_pid and old_pid != current_pid and _process_exists(old_pid):
            print("Another HR WhatsApp bot is already running. Close it first, then run again.")
            print(f"Running bot PID: {old_pid}")
            return False
        lock_path.unlink(missing_ok=True)
    lock_path.write_text(str(current_pid), encoding="utf-8")

    def cleanup() -> None:
        try:
            if lock_path.exists() and lock_path.read_text(encoding="utf-8").strip() == str(current_pid):
                lock_path.unlink()
        except OSError:
            pass

    atexit.register(cleanup)
    return True


def _process_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    main()
