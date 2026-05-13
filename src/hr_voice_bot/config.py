from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parents[2]


@dataclass(frozen=True, slots=True)
class Settings:
    environment: str
    timezone: str
    storage_backend: str
    local_sheet_path: Path
    supervisor_map_path: Path
    field_aliases_path: Path
    name_aliases_path: Path
    auto_assign_supervisor: bool
    google_spreadsheet_id: str
    google_worksheet_name: str
    google_credentials_path: Path
    whatsapp_download_dir: Path
    whatsapp_chrome_profile_dir: Path
    whatsapp_chat_name: str
    whatsapp_welcome_on_start: bool
    whatsapp_welcome_message: str
    whisper_model: str
    llm_enabled: bool
    llm_provider: str
    llm_model: str
    groq_api_key: str
    groq_base_url: str
    poll_seconds: int

    @classmethod
    def from_env(cls) -> "Settings":
        try:
            from dotenv import load_dotenv

            load_dotenv(ROOT_DIR / ".env", override=True)
        except ImportError:
            pass
        return cls(
            environment=os.getenv("APP_ENV", "local"),
            timezone=os.getenv("APP_TIMEZONE", "Asia/Karachi"),
            storage_backend=os.getenv("STORAGE_BACKEND", "local_csv"),
            local_sheet_path=Path(os.getenv("LOCAL_SHEET_PATH", str(ROOT_DIR / "data" / "hr_records.csv"))),
            supervisor_map_path=Path(os.getenv("SUPERVISOR_MAP_PATH", str(ROOT_DIR / "config" / "supervisors.json"))),
            field_aliases_path=Path(os.getenv("FIELD_ALIASES_PATH", str(ROOT_DIR / "config" / "field_aliases.json"))),
            name_aliases_path=Path(os.getenv("NAME_ALIASES_PATH", str(ROOT_DIR / "config" / "name_aliases.json"))),
            auto_assign_supervisor=os.getenv("AUTO_ASSIGN_SUPERVISOR", "false").strip().lower()
            in {"1", "true", "yes", "on"},
            google_spreadsheet_id=os.getenv("GOOGLE_SPREADSHEET_ID", ""),
            google_worksheet_name=os.getenv("GOOGLE_WORKSHEET_NAME", "Sheet1"),
            google_credentials_path=Path(os.getenv("GOOGLE_CREDENTIALS_PATH", str(ROOT_DIR / "credentials.json"))),
            whatsapp_download_dir=Path(os.getenv("WHATSAPP_DOWNLOAD_DIR", str(ROOT_DIR / "data" / "incoming_audio"))),
            whatsapp_chrome_profile_dir=Path(
                os.getenv("WHATSAPP_CHROME_PROFILE_DIR", str(ROOT_DIR / "data" / "chrome-profile-fresh"))
            ),
            whatsapp_chat_name=os.getenv("WHATSAPP_CHAT_NAME", "HR CHAT"),
            whatsapp_welcome_on_start=os.getenv("WHATSAPP_WELCOME_ON_START", "false").strip().lower()
            in {"1", "true", "yes", "on"},
            whatsapp_welcome_message=os.getenv("WHATSAPP_WELCOME_MESSAGE", "Wellcome To HR Chat"),
            whisper_model=os.getenv("WHISPER_MODEL", "small"),
            llm_enabled=os.getenv("LLM_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"},
            llm_provider=os.getenv("LLM_PROVIDER", "groq"),
            llm_model=os.getenv("GROQ_MODEL") or os.getenv("LLM_MODEL", "llama-3.3-70b-versatile"),
            groq_api_key=os.getenv("GROQ_API_KEY", ""),
            groq_base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
            poll_seconds=int(os.getenv("POLL_SECONDS", "2")),
        )


def load_settings() -> Settings:
    return Settings.from_env()


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)
