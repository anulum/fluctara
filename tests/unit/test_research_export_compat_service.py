# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Export Compatibility Service Tests
"""Direct engine coverage for the research export compatibility service.

Exercises the export formats (CSV, EXCEL fallback, JSON, BIDS), date and
participant filtering, all three de-identification levels, the consent
manager, the data dictionary and the parsing helpers — the paths the
route-level suites do not reach.
"""

from __future__ import annotations

import csv
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fluctara.clinicalvalidation.research_export_compat import (
    ConsentManager,
    ConsentStatus,
    DataDictionary,
    DataType,
    DeidentificationLevel,
    Deidentifier,
    ExportConfig,
    ExportFormat,
    ResearchExportCompatibilityService,
    _iso,
    _parse_datetime,
    _stringify_cell,
)


@pytest.fixture
def service(tmp_path: Path) -> ResearchExportCompatibilityService:
    return ResearchExportCompatibilityService(base_dir=tmp_path / "export_root")


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------


def test_parse_datetime_handles_every_input_kind() -> None:
    assert _parse_datetime(None) is None
    naive = _parse_datetime(datetime(2026, 4, 8, 10))
    assert naive is not None and naive.tzinfo is UTC
    aware = datetime(2026, 4, 8, 10, tzinfo=UTC)
    assert _parse_datetime(aware) is aware
    assert _parse_datetime(1775642400.0) == datetime.fromtimestamp(1775642400.0, UTC)
    assert _parse_datetime(1775642400) == datetime.fromtimestamp(1775642400.0, UTC)
    parsed = _parse_datetime("2026-04-08T10:00:00Z")
    assert parsed is not None and parsed.tzinfo is not None
    naive_str = _parse_datetime("2026-04-08T10:00:00")
    assert naive_str is not None and naive_str.tzinfo is UTC
    assert _parse_datetime("not-a-date") is None
    assert _parse_datetime(["unsupported"]) is None


def test_stringify_cell_covers_scalar_json_and_none() -> None:
    assert _stringify_cell(None) == ""
    assert _stringify_cell({"b": 2, "a": 1}) == json.dumps({"b": 2, "a": 1}, sort_keys=True)
    assert _stringify_cell([1, 2]) == "[1, 2]"
    assert _stringify_cell(7) == "7"


def test_iso_returns_none_for_none() -> None:
    assert _iso(None) is None
    assert _iso(datetime(2026, 4, 8, tzinfo=UTC)) == "2026-04-08T00:00:00+00:00"


# ---------------------------------------------------------------------------
# Data dictionary
# ---------------------------------------------------------------------------


def test_data_dictionary_all_and_specific() -> None:
    full = DataDictionary.generate([DataType.ALL])
    assert set(full["variables"]) == {
        "sessions",
        "questionnaires",
        "eeg",
        "biometrics",
        "effectiveness",
        "audio_params",
    }
    specific = DataDictionary.generate([DataType.SESSIONS])
    assert set(specific["variables"]) == {"sessions"}


def test_data_dictionary_to_csv_rows() -> None:
    text = DataDictionary.to_csv([DataType.SESSIONS])
    lines = text.strip().splitlines()
    assert lines[0] == "Data Type,Variable Name,Type,Description"
    assert any(line.startswith("sessions,session_id,string,") for line in lines)


def test_data_dictionary_skips_type_without_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    # Defensive guard: a requested type absent from the dictionary is dropped,
    # not stored as a null entry.
    import fluctara.clinicalvalidation.research_export_compat as module

    monkeypatch.setattr(module, "_DATA_DICTIONARY", {})
    result = DataDictionary.generate([DataType.SESSIONS])
    assert result["variables"] == {}


# ---------------------------------------------------------------------------
# De-identifier
# ---------------------------------------------------------------------------


def test_pseudonymize_id_is_cached_and_stable() -> None:
    deid = Deidentifier(key=b"unit-key")
    first = deid.pseudonymize_id("participant-1")
    second = deid.pseudonymize_id("participant-1")
    assert first == second
    assert first.startswith("SUB_")


def test_deidentify_record_none_level_returns_copy() -> None:
    deid = Deidentifier(key=b"unit-key")
    record = {"participant_id": "p1", "email": "a@b.c"}
    result = deid.deidentify_record(record, DeidentificationLevel.NONE)
    assert result == record
    assert result is not record


def test_deidentify_record_full_removes_identifiers_and_generalizes() -> None:
    deid = Deidentifier(key=b"unit-key")
    record = {
        "participant_id": "p1",
        "email": "a@b.c",
        "timestamp": "2026-04-08T10:00:00+00:00",
        "note": "keep",
    }
    result = deid.deidentify_record(record, DeidentificationLevel.FULL)
    assert result["participant_id"].startswith("SUB_")
    assert "email" not in result
    assert result["timestamp"].endswith("T00:00:00+00:00")
    assert result["note"] == "keep"


def test_deidentify_pseudonymized_skips_empty_and_generalize_passthrough() -> None:
    deid = Deidentifier(key=b"unit-key")
    record = {"participant_id": "", "timestamp": "not-a-date"}
    result = deid.deidentify_record(record, DeidentificationLevel.PSEUDONYMIZED)
    assert result["participant_id"] == ""
    assert result["timestamp"] == "not-a-date"
    # Unparseable datetime under FULL is returned unchanged.
    full = deid.deidentify_record({"timestamp": "not-a-date"}, DeidentificationLevel.FULL)
    assert full["timestamp"] == "not-a-date"


# ---------------------------------------------------------------------------
# Consent manager
# ---------------------------------------------------------------------------


def test_consent_manager_full_lifecycle() -> None:
    manager = ConsentManager()
    manager.record_consent("p1", "s1", "1.0", ["export", "analysis"])
    valid, record = manager.check_consent("p1", "s1", "export")
    assert valid is True and record is not None

    missing_type, record2 = manager.check_consent("p1", "s1", "unlisted")
    assert missing_type is False and record2 is not None

    absent, none_record = manager.check_consent("ghost", "s1")
    assert absent is False and none_record is None

    withdrawn = manager.withdraw_consent("p1", "s1", reason="requested")
    assert withdrawn is not None and withdrawn.status is ConsentStatus.WITHDRAWN
    assert withdrawn.metadata["withdrawal_reason"] == "requested"

    after, withdrawn_record = manager.check_consent("p1", "s1")
    assert after is False and withdrawn_record is not None

    assert manager.withdraw_consent("ghost", "s1") is None
    manager.withdraw_consent("p1", "s1")  # withdraw again, no reason branch


def test_get_consented_participants_filters_and_sorts() -> None:
    manager = ConsentManager()
    manager.record_consent("p-b", "s1", "1.0", ["export"])
    manager.record_consent("p-a", "s1", "1.0", ["export"])
    manager.record_consent("p-c", "s2", "1.0", ["export"])
    manager.record_consent("p-d", "s1", "1.0", ["analysis"])
    manager.withdraw_consent("p-b", "s1")

    exporters = manager.get_consented_participants("s1", "export")
    assert exporters == ["p-a"]
    all_s1 = manager.get_consented_participants("s1")
    assert all_s1 == ["p-a", "p-d"]


# ---------------------------------------------------------------------------
# CSV / EXCEL export
# ---------------------------------------------------------------------------


def _sessions_payload() -> dict[str, list[dict[str, Any]]]:
    return {
        "sessions": [
            {
                "session_id": "sess-1",
                "participant_id": "p1",
                "start_time": "2026-04-08T10:00:00+00:00",
                "duration_seconds": 600,
                "notes": {"nested": "value"},
            }
        ],
        "biometrics": [],
    }


def test_export_csv_writes_files_and_metadata(
    service: ResearchExportCompatibilityService,
) -> None:
    config = ExportConfig(
        format=ExportFormat.CSV,
        data_types=[DataType.SESSIONS, DataType.BIOMETRICS],
        deidentification_level=DeidentificationLevel.NONE,
        compress=False,
        include_data_dictionary=False,
    )
    result = service.export_data(config, _sessions_payload(), user_id="u1")
    assert result["format"] == "csv"
    assert result["compressed"] is False
    csv_file = next(Path(p) for p in result["files"] if p.endswith("sessions.csv"))
    rows = list(csv.DictReader(csv_file.open(encoding="utf-8")))
    assert rows[0]["session_id"] == "sess-1"
    # Empty biometrics list is skipped, only sessions + metadata written.
    assert not any(p.endswith("biometrics.csv") for p in result["files"])
    assert any(p.endswith("export_metadata.json") for p in result["files"])


def test_export_csv_without_metadata(service: ResearchExportCompatibilityService) -> None:
    config = ExportConfig(
        format=ExportFormat.CSV,
        data_types=[DataType.SESSIONS],
        deidentification_level=DeidentificationLevel.NONE,
        include_metadata=False,
        compress=False,
        include_data_dictionary=False,
    )
    result = service.export_data(config, _sessions_payload(), user_id="u1")
    assert not any(p.endswith("export_metadata.json") for p in result["files"])


def test_compress_export_skips_missing_files(
    service: ResearchExportCompatibilityService,
) -> None:
    export_path = service.export_dir / "manual"
    export_path.mkdir(parents=True, exist_ok=True)
    real = export_path / "real.txt"
    real.write_text("data", encoding="utf-8")
    missing = export_path / "missing.txt"
    zip_path = service._compress_export(export_path, [str(real), str(missing)])
    with zipfile.ZipFile(zip_path) as archive:
        assert archive.namelist() == ["real.txt"]


def test_export_excel_falls_back_to_csv(
    service: ResearchExportCompatibilityService,
) -> None:
    config = ExportConfig(
        format=ExportFormat.EXCEL,
        data_types=[DataType.SESSIONS],
        deidentification_level=DeidentificationLevel.NONE,
        compress=True,
        include_data_dictionary=True,
    )
    result = service.export_data(config, _sessions_payload(), user_id="u1")
    assert result["format"] == "excel"
    assert result["excel_backend"] == "csv_fallback"
    assert result["compressed"] is True
    assert Path(result["zip_file"]).exists()
    with zipfile.ZipFile(result["zip_file"]) as archive:
        assert any(name.endswith("sessions.csv") for name in archive.namelist())


# ---------------------------------------------------------------------------
# Date and participant filtering
# ---------------------------------------------------------------------------


def test_export_filters_by_date_range(service: ResearchExportCompatibilityService) -> None:
    data = {
        "sessions": [
            {"session_id": "early", "start_time": "2026-01-01T00:00:00+00:00"},
            {"session_id": "mid", "start_time": "2026-04-08T10:00:00+00:00"},
            {"session_id": "late", "start_time": "2026-12-31T00:00:00+00:00"},
            {"session_id": "undated"},
        ]
    }
    config = ExportConfig(
        format=ExportFormat.JSON,
        data_types=[DataType.SESSIONS],
        deidentification_level=DeidentificationLevel.NONE,
        date_range_start=datetime(2026, 3, 1, tzinfo=UTC),
        date_range_end=datetime(2026, 6, 1, tzinfo=UTC),
        compress=False,
        include_data_dictionary=False,
    )
    result = service.export_data(config, data, user_id="u1")
    data_file = next(Path(p) for p in result["files"] if p.endswith("data.json"))
    exported = json.loads(data_file.read_text(encoding="utf-8"))
    ids = {record["session_id"] for record in exported["data"]["sessions"]}
    assert ids == {"mid", "undated"}


def test_export_filters_by_participant(service: ResearchExportCompatibilityService) -> None:
    data = {
        "sessions": [
            {"session_id": "s1", "participant_id": "keep"},
            {"session_id": "s2", "user_id": "keep"},
            {"session_id": "s3", "subject_id": "keep"},
            {"session_id": "s4", "participant_id": "drop"},
        ]
    }
    config = ExportConfig(
        format=ExportFormat.JSON,
        data_types=[DataType.ALL],
        deidentification_level=DeidentificationLevel.NONE,
        participant_ids=["keep"],
        compress=False,
        include_data_dictionary=False,
    )
    result = service.export_data(config, data, user_id="u1")
    data_file = next(Path(p) for p in result["files"] if p.endswith("data.json"))
    exported = json.loads(data_file.read_text(encoding="utf-8"))
    ids = {record["session_id"] for record in exported["data"]["sessions"]}
    assert ids == {"s1", "s2", "s3"}


# ---------------------------------------------------------------------------
# BIDS export
# ---------------------------------------------------------------------------


def test_export_bids_with_nested_channels_and_participant_age(
    service: ResearchExportCompatibilityService,
) -> None:
    data = {
        "eeg": [
            {
                "session_id": "sess-x",
                "participant_id": "p-age",
                "age": 34,
                "timestamp": 1775642400.0,
                "channels": {"AF7": 1.0, "AF8": 2.0},
            },
            {
                "session_id": "sess-x",
                "participant_id": "p-age",
                "age": 34,
                "timestamp": 1775642401.0,
                "channels": {"AF7": 1.5, "AF8": 2.5},
            },
        ]
    }
    config = ExportConfig(
        format=ExportFormat.BIDS,
        data_types=[DataType.EEG],
        deidentification_level=DeidentificationLevel.NONE,
        compress=False,
        include_data_dictionary=False,
    )
    result = service.export_data(config, data, user_id="u1")
    assert result["format"] == "bids"
    assert any(p.endswith("participants.tsv") for p in result["files"])
    eeg_tsv = next(Path(p) for p in result["files"] if p.endswith("_eeg.tsv"))
    header = eeg_tsv.read_text(encoding="utf-8").splitlines()[0].split("\t")
    assert header == ["AF7", "AF8"]
    participants_tsv = next(Path(p) for p in result["files"] if p.endswith("participants.tsv"))
    assert "34" in participants_tsv.read_text(encoding="utf-8")


def test_export_bids_plain_channel_and_duration_fallback(
    service: ResearchExportCompatibilityService,
) -> None:
    data = {
        "eeg": [
            {
                "session_id": "sess-y",
                "user_id": "p-plain",
                "channel": "Fz",
                "voltage": 5.0,
                "duration_seconds": 120,
            }
        ]
    }
    config = ExportConfig(
        format=ExportFormat.BIDS,
        data_types=[DataType.EEG],
        deidentification_level=DeidentificationLevel.NONE,
        compress=False,
        include_data_dictionary=False,
    )
    result = service.export_data(config, data, user_id="u1")
    channels_tsv = next(Path(p) for p in result["files"] if p.endswith("_channels.tsv"))
    assert "Fz" in channels_tsv.read_text(encoding="utf-8")


def test_export_bids_defaults_channel_and_participant(
    service: ResearchExportCompatibilityService,
) -> None:
    data = {"eeg": [{"session_id": "sess-z", "voltage": 1.0}]}
    config = ExportConfig(
        format=ExportFormat.BIDS,
        data_types=[DataType.EEG],
        deidentification_level=DeidentificationLevel.NONE,
        compress=False,
        include_data_dictionary=False,
    )
    result = service.export_data(config, data, user_id="u1")
    # No participant id anywhere and no participants.tsv is emitted.
    assert not any(p.endswith("participants.tsv") for p in result["files"])
    channels_tsv = next(Path(p) for p in result["files"] if p.endswith("_channels.tsv"))
    assert "EEG" in channels_tsv.read_text(encoding="utf-8")


def test_sampling_frequency_and_duration_estimators(
    service: ResearchExportCompatibilityService,
) -> None:
    two = [
        {"timestamp": 1775642400.0},
        {"timestamp": 1775642401.0},
    ]
    assert service._estimate_sampling_frequency(two) == 2.0
    assert service._estimate_duration(two) == 1.0

    same = [{"timestamp": 1775642400.0}, {"timestamp": 1775642400.0}]
    assert service._estimate_sampling_frequency(same) == 256.0

    single = [{"duration_seconds": 42}]
    assert service._estimate_sampling_frequency(single) == 256.0
    assert service._estimate_duration(single) == 42.0
    assert service._estimate_duration([{}]) == 0.0


def test_participant_id_and_path_sanitisation(
    service: ResearchExportCompatibilityService,
) -> None:
    assert service._participant_id({"subject_id": "subj"}, "fallback") == "subj"
    assert service._participant_id({}, "abcdefghXX") == "abcdefgh"
    assert service._sanitize_for_path("a b/c-1_2") == "a_b_c-1_2"


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------


def test_audit_log_records_exports_with_limit(
    service: ResearchExportCompatibilityService,
) -> None:
    config = ExportConfig(
        format=ExportFormat.JSON,
        data_types=[DataType.SESSIONS],
        deidentification_level=DeidentificationLevel.NONE,
        compress=False,
        include_data_dictionary=False,
    )
    service.export_data(config, _sessions_payload(), user_id="u1")
    service.export_data(config, _sessions_payload(), user_id="u1")
    log = service.get_audit_log(limit=1)
    assert len(log) == 1
    assert log[-1]["action"] == "export_data"
    assert log[-1]["user_id"] == "u1"
