from __future__ import annotations

import csv
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from .models import DEFAULT_COLUMNS, StudentRecord


class SheetStore(ABC):
    @abstractmethod
    def list_rows(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def upsert_records(self, records: list[StudentRecord]) -> tuple[int, int]:
        raise NotImplementedError

    @abstractmethod
    def ensure_columns(self, columns: set[str]) -> None:
        raise NotImplementedError

    @abstractmethod
    def update_record(self, name: str, updates: dict[str, Any], field_name: str = "") -> bool:
        raise NotImplementedError


class LocalCsvSheetStore(SheetStore):
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write_rows([], DEFAULT_COLUMNS)

    def _headers(self) -> list[str]:
        if not self.path.exists() or self.path.stat().st_size == 0:
            return list(DEFAULT_COLUMNS)
        with self.path.open("r", newline="", encoding="utf-8") as handle:
            return next(csv.reader(handle), list(DEFAULT_COLUMNS))

    def _write_rows(self, rows: list[dict[str, Any]], headers: list[str]) -> None:
        with self.path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({header: row.get(header, "") for header in headers})

    def list_rows(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with self.path.open("r", newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def ensure_columns(self, columns: set[str]) -> None:
        headers = self._headers()
        missing = [column for column in columns if column not in headers]
        if missing:
            self._write_rows(self.list_rows(), headers + missing)

    def upsert_records(self, records: list[StudentRecord]) -> tuple[int, int]:
        rows = self.list_rows()
        headers = self._headers()
        incoming = [record.to_row() for record in records]
        for row in incoming:
            for column in row:
                if column not in headers:
                    headers.append(column)
        existing_keys = {StudentRecord.from_row(row).identity_key() for row in rows}
        inserted = skipped = 0
        for record, row in zip(records, incoming):
            if record.identity_key() in existing_keys:
                skipped += 1
                continue
            rows.append(row)
            existing_keys.add(record.identity_key())
            inserted += 1
        self._write_rows(rows, headers)
        return inserted, skipped

    def update_record(self, name: str, updates: dict[str, Any], field_name: str = "") -> bool:
        rows = self.list_rows()
        headers = self._headers()
        for column in updates:
            if column not in headers:
                headers.append(column)
        for row in rows:
            name_matches = str(row.get("Name", "")).strip().casefold() == name.strip().casefold()
            field_matches = not field_name or str(row.get("Field", "")).strip().casefold() == field_name.strip().casefold()
            if name_matches and field_matches:
                row.update(updates)
                self._write_rows(rows, headers)
                return True
        return False


class GoogleSheetsStore(SheetStore):
    def __init__(self, spreadsheet_id: str, worksheet_name: str, credentials_path: Path) -> None:
        try:
            import gspread
            from google.oauth2.service_account import Credentials
        except ImportError as exc:
            raise RuntimeError("Install gspread and google-auth to use Google Sheets storage.") from exc
        credentials = Credentials.from_service_account_file(
            str(credentials_path), scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
        client = gspread.authorize(credentials)
        self.worksheet = client.open_by_key(spreadsheet_id).worksheet(worksheet_name)

    def _headers(self) -> list[str]:
        headers = self.worksheet.row_values(1)
        if headers:
            return headers
        self.worksheet.append_row(DEFAULT_COLUMNS)
        return list(DEFAULT_COLUMNS)

    def list_rows(self) -> list[dict[str, Any]]:
        return self.worksheet.get_all_records()

    def ensure_columns(self, columns: set[str]) -> None:
        headers = self._headers()
        missing = [column for column in columns if column not in headers]
        if missing:
            self.worksheet.update("1:1", [headers + missing])

    def upsert_records(self, records: list[StudentRecord]) -> tuple[int, int]:
        headers = self._headers()
        rows = self.list_rows()
        existing_keys = {StudentRecord.from_row(row).identity_key() for row in rows}
        incoming = [record.to_row() for record in records]
        self.ensure_columns({column for row in incoming for column in row if column not in headers})
        headers = self._headers()
        values = []
        skipped = 0
        for record, row in zip(records, incoming):
            if record.identity_key() in existing_keys:
                skipped += 1
                continue
            values.append([row.get(header, "") for header in headers])
            existing_keys.add(record.identity_key())
        if values:
            self.worksheet.append_rows(values, value_input_option="USER_ENTERED")
        return len(values), skipped

    def update_record(self, name: str, updates: dict[str, Any], field_name: str = "") -> bool:
        headers = self._headers()
        self.ensure_columns({column for column in updates if column not in headers})
        headers = self._headers()
        for row_number, row in enumerate(self.list_rows(), start=2):
            name_matches = str(row.get("Name", "")).strip().casefold() == name.strip().casefold()
            field_matches = not field_name or str(row.get("Field", "")).strip().casefold() == field_name.strip().casefold()
            if name_matches and field_matches:
                for column, value in updates.items():
                    self.worksheet.update_cell(row_number, headers.index(column) + 1, value)
                return True
        return False


def build_store(settings: Any) -> SheetStore:
    if settings.storage_backend == "google_sheets":
        return GoogleSheetsStore(settings.google_spreadsheet_id, settings.google_worksheet_name, settings.google_credentials_path)
    return LocalCsvSheetStore(settings.local_sheet_path)
