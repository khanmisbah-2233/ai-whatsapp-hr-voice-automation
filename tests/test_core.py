from __future__ import annotations

from datetime import date
from pathlib import Path

from hr_voice_bot.columns import extract_column_names
from hr_voice_bot.extraction import UrduTextExtractor
from hr_voice_bot.intent import MessageIntent, classify_intent
from hr_voice_bot.llm import BaseHRInterpreter
from hr_voice_bot.models import StudentRecord
from hr_voice_bot.pipeline import HRVoiceAutomationPipeline
from hr_voice_bot.query import HRQueryEngine
from hr_voice_bot.storage import LocalCsvSheetStore
from hr_voice_bot.supervisor import SupervisorAssigner
from hr_voice_bot.updates import parse_record_update
from hr_voice_bot.bot import (
    _invalid_update_reason,
    _is_bot_status_reply,
    _is_member_added_event,
    _is_welcome_request,
    _looks_like_update_request,
    _matching_field_from_text,
)
from hr_voice_bot.models import QueryResult


def extractor() -> UrduTextExtractor:
    assigner = SupervisorAssigner(
        {
            "Web Development": "Usman",
            "Data Science": "Hamza",
            "Computer Science": "Hamza",
            "Graphic Design": "Sara",
        },
        {
            "web dev": "Web Development",
            "computer science": "Computer Science",
            "\u06a9\u0645\u067e\u06cc\u0648\u0679\u0631 \u0633\u0627\u0626\u0646\u0633": "Computer Science",
        },
    )
    return UrduTextExtractor(assigner, name_aliases={"\u0627\u062d\u0645\u062f": "Ahmed"})


def auto_supervisor_extractor() -> UrduTextExtractor:
    assigner = SupervisorAssigner(
        {"Web Development": "Usman", "Data Science": "Hamza"},
        {"web dev": "Web Development"},
    )
    return UrduTextExtractor(assigner, auto_assign_supervisor=True)


def test_extract_multiple_records() -> None:
    result = extractor().extract("Aaj Bilal web development, Sara data science register hue.", date(2026, 4, 12))
    assert [record.name for record in result.records] == ["Bilal", "Sara"]
    assert result.records[0].supervisor == ""
    assert result.records[1].field_name == "Data Science"


def test_auto_supervisor_is_optional() -> None:
    result = auto_supervisor_extractor().extract("Aaj Bilal web development register hua.", date(2026, 4, 12))
    assert result.records[0].supervisor == "Usman"


def test_extract_unknown_field_and_name() -> None:
    result = extractor().extract("Aaj Zain cloud computing register hua.", date(2026, 5, 13))
    assert result.records[0].name == "Zain"
    assert result.records[0].field_name == "Cloud Computing"


def test_extract_any_name_and_any_field() -> None:
    result = extractor().extract("Aaj Abdullah operations management register hua.", date(2026, 5, 13))
    assert result.records[0].name == "Abdullah"
    assert result.records[0].field_name == "Operations Management"


def test_field_department_suffix_is_removed() -> None:
    result = extractor().extract("Abbas data science department mein add kar lein.", date(2026, 5, 13))
    assert result.records[0].name == "Abbas"
    assert result.records[0].field_name == "Data Science"


def test_voice_metadata_is_not_saved_as_record() -> None:
    result = extractor().extract("khannn 0:05 6:15 pm", date(2026, 5, 13))
    assert result.records == []


def test_column_command_uses_only_column_name() -> None:
    assert extract_column_names("google sheet mein salary ka column add karo") == ["Salary"]
    assert classify_intent("google sheet mein salary ka column add karo") == MessageIntent.ADD_COLUMN


def test_query_singular_plural() -> None:
    rows = [
        {"Name": "Ali", "Field": "Computer Science", "Supervisor": "Hamza", "Registration Date": "2026-05-13"},
        {"Name": "Sara", "Field": "Data Science", "Supervisor": "Hamza", "Registration Date": "2026-05-13"},
        {"Name": "Bilal", "Field": "Data Science", "Supervisor": "Hamza", "Registration Date": "2026-05-13"},
    ]
    engine = HRQueryEngine(rows)
    assert engine.answer("Computer Science ke kitne students hain?").message == "Computer Science ke total 1 student hai."
    assert engine.answer("Data Science ke kitne students hain?").message == "Data Science ke total 2 students hain."


def test_update_record_parser() -> None:
    update = parse_record_update("Zain ka supervisor Usman hai")
    assert update is not None
    assert update.name == "Zain"
    assert update.updates == {"Supervisor": "Usman"}


def test_update_record_value_before_column() -> None:
    update = parse_record_update("Bilal ki 5000 salary hai")
    assert update is not None
    assert update.name == "Bilal"
    assert update.updates == {"Salary": "5000"}


def test_specific_person_update_with_add_words() -> None:
    salary = parse_record_update("Bilal ki salary add karo 5000")
    assert salary is not None
    assert salary.name == "Bilal"
    assert salary.updates == {"Salary": "5000"}
    supervisor = parse_record_update("Zain ka supervisor add karo Usman")
    assert supervisor is not None
    assert supervisor.name == "Zain"
    assert supervisor.updates == {"Supervisor": "Usman"}


def test_salary_update_with_short_k_and_lac() -> None:
    update = parse_record_update("zain k salary 1 lac hai")
    assert update is not None
    assert update.name == "Zain"
    assert update.updates == {"Salary": "100000"}


def test_address_update_keeps_address_column() -> None:
    update = parse_record_update("Sara ka address peshawar hain")
    assert update is not None
    assert update.name == "Sara"
    assert update.updates == {"Address": "Peshawar"}


def test_urdu_name_address_update() -> None:
    update = parse_record_update("\u0633\u0627\u0631\u0627 ka address peshawar")
    assert update is not None
    assert update.name == "Sara"
    assert update.updates == {"Address": "Peshawar"}


def test_urdu_noisy_address_update() -> None:
    update = parse_record_update("\u0632\u06cc\u0646 \u06a9\u0627 \u0688\u0631\u0633 \u06a9\u0631\u0686\u06cc \u06c1\u06d2")
    assert update is not None
    assert update.name == "Zin"
    assert update.updates == {"Address": "Karachi"}


def test_urdu_adres_address_update() -> None:
    update = parse_record_update("\u0632\u06cc\u0646 \u06a9\u0627 \u0627\u062f\u0631\u0633 \u06a9\u0631\u0686\u06cc \u06c1\u06d2")
    assert update is not None
    assert update.name == "Zin"
    assert update.updates == {"Address": "Karachi"}


def test_address_text_is_not_saved_as_new_record() -> None:
    result = extractor().extract("Sara ka address peshawar", date(2026, 5, 14))
    assert result.records == []


def test_gibberish_cjk_text_is_not_saved_as_record() -> None:
    result = extractor().extract("One\u5c0d\u554a hip", date(2026, 5, 14))
    assert result.records == []


def test_money_update_requires_number() -> None:
    assert _invalid_update_reason({"Salary": "five thousand"})
    assert _invalid_update_reason({"Salary": "5000"}) == ""
    assert _invalid_update_reason({"Salary": "100000"}) == ""


def test_update_request_guard() -> None:
    assert _looks_like_update_request("zain k salary 1 lac hai")


def test_salary_question_is_query_not_update() -> None:
    assert parse_record_update("Bilal ki salary kitni hai") is None
    assert classify_intent("Bilal ki salary kitni hai") == MessageIntent.QUERY


def test_google_sheet_output_intent() -> None:
    assert classify_intent("Google Sheet se Data Science ke students kitne hain batao") == MessageIntent.QUERY
    assert classify_intent("mujhe google sheet se report chahie") == MessageIntent.QUERY
    assert classify_intent("google sheet se data lena hai") == MessageIntent.QUERY


def test_bot_status_reply_is_ignored() -> None:
    assert _is_bot_status_reply("Data successfully Google Sheet mein save ho gaya.")
    assert _is_bot_status_reply("WELLCOME TO HR CHAT")


def test_query_result_uses_handled_flag() -> None:
    result = QueryResult(True, "OK")
    assert result.handled
    assert result.message == "OK"


def test_local_store_dynamic_columns(tmp_path: Path) -> None:
    store = LocalCsvSheetStore(tmp_path / "records.csv")
    inserted, skipped = store.upsert_records(
        [StudentRecord("Ali", "Web Development", "Usman", "2026-04-12", {"Salary": "50000"})]
    )
    assert (inserted, skipped) == (1, 0)
    assert store.list_rows()[0]["Salary"] == "50000"
    assert store.update_record("Ali", {"Phone": "03001234567"})
    assert store.list_rows()[0]["Phone"] == "03001234567"


def test_update_record_can_target_duplicate_name_by_field(tmp_path: Path) -> None:
    store = LocalCsvSheetStore(tmp_path / "records.csv")
    store.upsert_records(
        [
            StudentRecord("Ali", "Web Development", "", "2026-05-13"),
            StudentRecord("Ali", "Data Science", "", "2026-05-13"),
        ]
    )
    assert store.update_record("Ali", {"Salary": "5000"}, field_name="Data Science")
    rows = store.list_rows()
    assert rows[0].get("Salary", "") == ""
    assert rows[1].get("Salary", "") == "5000"


def test_matching_field_from_text() -> None:
    assert _matching_field_from_text("Data Science wala", ["Web Development", "Data Science"]) == "Data Science"


def test_pipeline_fuzzy_name_match_for_whisper_short_name(tmp_path: Path) -> None:
    store = LocalCsvSheetStore(tmp_path / "records.csv")
    store.upsert_records([StudentRecord("Zain", "Cyber Security", "", "2026-05-13")])
    pipeline = HRVoiceAutomationPipeline(store, extractor())
    assert pipeline.matching_rows("Zn")[0]["Name"] == "Zain"
    assert pipeline.update_record("Zn", {"Supervisor": "Usama"})
    assert store.list_rows()[0]["Supervisor"] == "Usama"


def test_welcome_detection() -> None:
    assert _is_welcome_request("wellcome")
    assert _is_member_added_event("You added khannn")
    assert not _is_member_added_event("khannn left")


def test_llm_payload_normalization() -> None:
    interpreter = BaseHRInterpreter()
    action = interpreter._action_from_payload(
        {
            "action": "add_records",
            "records": [
                {
                    "name": "abdullah",
                    "field": "operations management",
                    "extra": {"salary": "50000"},
                }
            ],
            "confidence": 0.9,
        },
        date(2026, 5, 13),
    )
    assert action.action == "add_records"
    assert action.records[0].name == "Abdullah"
    assert action.records[0].field_name == "Operations Management"
    assert action.records[0].extra == {"Salary": "50000"}


def test_llm_rejects_placeholder_hallucinated_record() -> None:
    interpreter = BaseHRInterpreter()
    action = interpreter._action_from_payload(
        {
            "action": "add_records",
            "records": [{"name": "John Doe", "field": "Software Engineer"}],
        },
        date(2026, 5, 13),
    )
    assert action.records == []


def test_llm_rejects_bot_success_as_record() -> None:
    interpreter = BaseHRInterpreter()
    action = interpreter._action_from_payload(
        {"action": "add_records", "records": [{"name": "Data", "field": "Successfully Google Sheet"}]},
        date(2026, 5, 13),
    )
    assert action.records == []


def test_llm_rejects_update_field_as_record_field() -> None:
    interpreter = BaseHRInterpreter()
    action = interpreter._action_from_payload(
        {"action": "add_records", "records": [{"name": "Sarakh", "field": "address peshawar"}]},
        date(2026, 5, 14),
    )
    assert action.records == []


def test_llm_rejects_cjk_gibberish_record() -> None:
    interpreter = BaseHRInterpreter()
    action = interpreter._action_from_payload(
        {"action": "add_records", "records": [{"name": "One\u5c0d\u554a", "field": "Hip"}]},
        date(2026, 5, 14),
    )
    assert action.records == []
