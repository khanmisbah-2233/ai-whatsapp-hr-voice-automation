from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

from .columns import extract_column_names
from .config import Settings, load_json, load_settings
from .extraction import UrduTextExtractor
from .logging_config import setup_logging
from .llm import GroqHRInterpreter
from .speech import WhisperTranscriber
from .storage import build_store
from .supervisor import SupervisorAssigner
from .updates import parse_record_update
from .whatsapp import WhatsAppWebClient


def build_pipeline(settings: Settings, with_transcriber: bool = False):
    from .pipeline import HRVoiceAutomationPipeline

    assigner = SupervisorAssigner.from_files(settings.supervisor_map_path, settings.field_aliases_path)
    extractor = UrduTextExtractor(
        assigner,
        name_aliases=load_json(settings.name_aliases_path),
        auto_assign_supervisor=settings.auto_assign_supervisor,
    )
    transcriber = WhisperTranscriber(settings.whisper_model) if with_transcriber else None
    llm = None
    if settings.llm_enabled:
        if settings.llm_provider == "groq":
            llm = GroqHRInterpreter(settings.groq_api_key, settings.llm_model, settings.groq_base_url)
    return HRVoiceAutomationPipeline(
        build_store(settings),
        extractor,
        transcriber,
        llm,
        auto_assign_supervisor=settings.auto_assign_supervisor,
    )


def main(argv: list[str] | None = None) -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    setup_logging()
    settings = load_settings()

    parser = argparse.ArgumentParser(prog="hr_voice_bot")
    sub = parser.add_subparsers(dest="command", required=True)

    ingest_text = sub.add_parser("ingest-text")
    ingest_text.add_argument("text")
    ingest_text.add_argument("--date", dest="received_date")

    ingest_audio = sub.add_parser("ingest-audio")
    ingest_audio.add_argument("audio_path")
    ingest_audio.add_argument("--date", dest="received_date")

    query = sub.add_parser("query")
    query.add_argument("question")

    sub.add_parser("summary")
    sub.add_parser("doctor")
    sub.add_parser("whatsapp-clean")

    add_column = sub.add_parser("add-column")
    add_column.add_argument("text")

    update_record = sub.add_parser("update-record")
    update_record.add_argument("text")

    login = sub.add_parser("whatsapp-login")
    login.add_argument("--keep-open-seconds", type=int, default=300)

    send = sub.add_parser("whatsapp-send")
    send.add_argument("text")
    send.add_argument("--chat", default=None)

    args = parser.parse_args(argv)

    if args.command == "ingest-text":
        pipeline = build_pipeline(settings)
        result, inserted, skipped = pipeline.ingest_text(args.text, _parse_date(args.received_date))
        print(f"Extracted={len(result.records)} Inserted={inserted} Duplicates={skipped} Confidence={result.confidence}")
        return

    if args.command == "ingest-audio":
        pipeline = build_pipeline(settings, with_transcriber=True)
        text, result, inserted, skipped = pipeline.ingest_audio(Path(args.audio_path), _parse_date(args.received_date))
        print(f"Text={text}")
        print(f"Extracted={len(result.records)} Inserted={inserted} Duplicates={skipped} Confidence={result.confidence}")
        return

    if args.command == "query":
        pipeline = build_pipeline(settings)
        print(pipeline.answer_query(args.question).message)
        return

    if args.command == "summary":
        pipeline = build_pipeline(settings)
        from .query import HRQueryEngine

        print(json.dumps(HRQueryEngine(pipeline.store.list_rows()).summary(), ensure_ascii=False, indent=2))
        return

    if args.command == "doctor":
        _doctor(settings)
        return

    if args.command == "add-column":
        pipeline = build_pipeline(settings)
        columns = pipeline.add_columns(extract_column_names(args.text))
        print(f"Columns added: {', '.join(columns)}")
        return

    if args.command == "update-record":
        pipeline = build_pipeline(settings)
        update = parse_record_update(args.text)
        if not update:
            print("No update detected.")
            return
        print(f"Updated={pipeline.update_record(update.name, update.updates)}")
        return

    if args.command == "whatsapp-login":
        client = WhatsAppWebClient(settings.whatsapp_download_dir, settings.whatsapp_chrome_profile_dir)
        client.start()
        print(f"WhatsApp browser open for {args.keep_open_seconds} seconds.")
        import time

        time.sleep(args.keep_open_seconds)
        return

    if args.command == "whatsapp-send":
        client = WhatsAppWebClient(settings.whatsapp_download_dir, settings.whatsapp_chrome_profile_dir)
        client.start()
        client.open_chat(args.chat or settings.whatsapp_chat_name)
        client.send_text(args.text)
        print("Message sent.")
        return

    if args.command == "whatsapp-clean":
        _clean_chrome_profile(settings.whatsapp_chrome_profile_dir)
        print("Chrome automation profile cleaned.")
        return


def _parse_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _doctor(settings: Settings) -> None:
    print(f"Storage backend: {settings.storage_backend}")
    print(f"Google spreadsheet ID: {settings.google_spreadsheet_id}")
    print(f"Google worksheet name: {settings.google_worksheet_name}")
    print(f"Google credentials path: {settings.google_credentials_path}")
    email = ""
    if settings.google_credentials_path.exists():
        try:
            email = json.loads(settings.google_credentials_path.read_text(encoding="utf-8")).get("client_email", "")
        except Exception:
            email = ""
    print(f"Service account email: {email}")
    print(f"Local CSV path: {settings.local_sheet_path}")
    print(f"LLM enabled: {settings.llm_enabled}")
    print(f"LLM provider/model: {settings.llm_provider}/{settings.llm_model}")
    if settings.llm_enabled and settings.llm_provider == "groq":
        ok, message = GroqHRInterpreter(settings.groq_api_key, settings.llm_model, settings.groq_base_url).healthcheck()
        print(f"LLM connection: {'OK' if ok else 'FAILED'} ({message})")
    if settings.storage_backend == "google_sheets":
        try:
            store = build_store(settings)
            print(f"Rows visible to API: {len(store.list_rows()) + 1}")
            print("Google Sheets connection: OK")
        except Exception as exc:
            print(f"Google Sheets connection: FAILED ({exc.__class__.__name__}: {exc})")


def _clean_chrome_profile(profile_dir: Path) -> None:
    try:
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*chrome-profile-fresh*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    except Exception:
        pass
    for name in ["SingletonLock", "SingletonCookie", "SingletonSocket", "DevToolsActivePort"]:
        try:
            (profile_dir / name).unlink(missing_ok=True)
        except Exception:
            pass
    if not profile_dir.exists():
        profile_dir.mkdir(parents=True, exist_ok=True)


if __name__ == "__main__":
    main()
