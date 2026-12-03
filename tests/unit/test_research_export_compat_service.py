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
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fluctara.clinicalvalidation.research_export_compat import (
    RECORD_TYPES,
    ConsentManager,
    ConsentStatus,
    DataDictionary,
    DataType,
    DeidentificationLevel,
    Deidentifier,
    ExportConfig,
    ExportFormat,
    ResearchExportCompatibilityService,
    ResearchExportRefusal,
    _iso,
    _parse_datetime,
    _stringify_cell,
)
from fluctara.research import pseudonymise_bids_subject_id, read_brainvision_eeg


@pytest.fixture
def service(tmp_path: Path) -> ResearchExportCompatibilityService:
    return ResearchExportCompatibilityService(base_dir=tmp_path / "export_root")


def _member_text(result: dict[str, Any], suffix: str) -> str:
    """Text of the one archive member whose name ends with ``suffix``."""
    with zipfile.ZipFile(io.BytesIO(result["archive"])) as archive:
        (name,) = [member for member in archive.namelist() if member.endswith(suffix)]
        return archive.read(name).decode("utf-8")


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


def test_withdrawn_participants_for_one_study_or_any() -> None:
    """Withdrawals are found per study or across studies; consenting again clears one."""
    manager = ConsentManager()
    manager.record_consent("p-granted", "s1", "1.0", ["export"])
    manager.record_consent("p-out-s1", "s1", "1.0", ["export"])
    manager.record_consent("p-out-s2", "s2", "1.0", ["export"])
    manager.withdraw_consent("p-out-s1", "s1")
    manager.withdraw_consent("p-out-s2", "s2")

    assert manager.withdrawn_participants("s1") == {"p-out-s1"}
    assert manager.withdrawn_participants("s3") == set()
    assert manager.withdrawn_participants() == {"p-out-s1", "p-out-s2"}
    manager.record_consent("p-out-s1", "s1", "1.1", ["export"])
    assert manager.withdrawn_participants() == {"p-out-s2"}


def test_withdrawn_participants_read_blank_studies_and_spaces_conservatively() -> None:
    """A blank study means any study, a study-less withdrawal covers all, spaces are ignored."""
    manager = ConsentManager()
    manager.record_consent(" p-spaced ", " s1 ", "1.0", ["export"])
    manager.record_consent("p-everywhere", "", "1.0", ["export"])
    manager.withdraw_consent(" p-spaced ", " s1 ")
    manager.withdraw_consent("p-everywhere", "")

    assert manager.withdrawn_participants("s1") == {"p-spaced", "p-everywhere"}
    assert manager.withdrawn_participants("s9") == {"p-everywhere"}
    for blank in ("", "   "):
        assert manager.withdrawn_participants(blank) == {"p-spaced", "p-everywhere"}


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
    rows = list(csv.DictReader(io.StringIO(_member_text(result, "sessions.csv"))))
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


def test_archive_skips_missing_files(
    service: ResearchExportCompatibilityService, tmp_path: Path
) -> None:
    export_path = tmp_path / "manual"
    export_path.mkdir()
    real = export_path / "real.txt"
    real.write_text("data", encoding="utf-8")
    missing = export_path / "missing.txt"
    archived = service._archive(export_path, [str(real), str(missing)], compress=True)
    with zipfile.ZipFile(io.BytesIO(archived)) as archive:
        assert archive.namelist() == ["real.txt"]


def test_archive_names_members_by_their_resolved_path(
    service: ResearchExportCompatibilityService, tmp_path: Path
) -> None:
    """An inner ``sub/..`` segment does not reach a member name."""
    export_path = tmp_path / "manual"
    (export_path / "sub").mkdir(parents=True)
    (export_path / "real.txt").write_text("data", encoding="utf-8")
    roundabout = export_path / "sub" / ".." / "real.txt"
    archived = service._archive(export_path, [str(roundabout)], compress=True)
    with zipfile.ZipFile(io.BytesIO(archived)) as archive:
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
    assert result["data_dictionary"] == "data_dictionary.json"
    with zipfile.ZipFile(io.BytesIO(result["archive"])) as archive:
        assert any(name.endswith("sessions.csv") for name in archive.namelist())
        assert "data_dictionary.csv" in archive.namelist()


@pytest.mark.parametrize("export_format", list(ExportFormat))
def test_export_keeps_no_file(
    service: ResearchExportCompatibilityService, tmp_path: Path, export_format: ExportFormat
) -> None:
    """The archive is returned and the directory it was built in is gone."""
    config = ExportConfig(format=export_format, data_types=[DataType.ALL])
    result = service.export_data(config, _sessions_payload(), user_id="u1")
    assert result["archive_name"].endswith(".zip")
    with zipfile.ZipFile(io.BytesIO(result["archive"])) as archive:
        assert sorted(archive.namelist()) == sorted(result["files"])
    assert not any(Path(name).is_absolute() for name in result["files"])
    assert "directory" not in result and "zip_file" not in result
    assert list((tmp_path / "export_root").iterdir()) == []


def test_export_keeps_no_file_when_writing_fails(
    service: ResearchExportCompatibilityService,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure while writing still removes the directory of the call."""

    def broken(cls: type[DataDictionary], data_types: list[DataType]) -> dict[str, Any]:
        """Stand-in dictionary builder that fails."""
        raise RuntimeError("dictionary unavailable")

    monkeypatch.setattr(DataDictionary, "generate", classmethod(broken))
    config = ExportConfig(format=ExportFormat.CSV, include_data_dictionary=True)
    with pytest.raises(RuntimeError, match="dictionary unavailable"):
        service.export_data(config, _sessions_payload(), user_id="u1")
    assert list((tmp_path / "export_root").iterdir()) == []


@pytest.mark.parametrize("export_format", list(ExportFormat))
@pytest.mark.parametrize("key", ["../../escaped", "ABSOLUTE", "all", "data_dictionary", "custom"])
def test_unknown_data_key_is_refused_before_anything_is_written(
    service: ResearchExportCompatibilityService,
    tmp_path: Path,
    export_format: ExportFormat,
    key: str,
) -> None:
    """A key outside the record kinds never reaches a path: refused, nothing written."""
    target = tmp_path / "outside" / "escaped"
    data_key = str(target) if key == "ABSOLUTE" else key
    config = ExportConfig(format=export_format, data_types=[DataType.ALL])
    with pytest.raises(ResearchExportRefusal, match="data keys must be among: audio_params, "):
        service.export_data(config, {data_key: [{"a": 1}]}, user_id="u1")
    assert not (tmp_path / "outside").exists()
    assert not (tmp_path / "escaped.csv").exists()
    assert not (tmp_path / "export_root").exists()


def test_record_types_are_the_data_types_but_all() -> None:
    """Every data type but ``all`` is a record kind a caller may send."""
    assert {item.value for item in DataType} - RECORD_TYPES == {"all"}


def test_csv_writer_refuses_a_path_outside_its_directory(
    service: ResearchExportCompatibilityService, tmp_path: Path
) -> None:
    """Even reached directly, the CSV writer opens no file outside the export directory."""
    export_path = tmp_path / "export"
    export_path.mkdir()
    with pytest.raises(RuntimeError, match="research export file outside its directory"):
        service._export_csv({"../escaped": [{"a": 1}]}, export_path, ExportConfig())
    assert not (tmp_path / "escaped.csv").exists()


def test_archive_refuses_a_member_outside_its_directory(
    service: ResearchExportCompatibilityService, tmp_path: Path
) -> None:
    """The archive takes no file from outside the export directory."""
    export_path = tmp_path / "export"
    export_path.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    with pytest.raises(RuntimeError, match="research export file outside its directory"):
        service._archive(export_path, [str(export_path / ".." / "outside.txt")], compress=True)


@pytest.mark.parametrize(
    ("compress", "method"), [(True, zipfile.ZIP_DEFLATED), (False, zipfile.ZIP_STORED)]
)
def test_compress_chooses_how_members_are_stored(
    service: ResearchExportCompatibilityService, compress: bool, method: int
) -> None:
    """``compress=False`` still returns a zip, with the members stored uncompressed."""
    config = ExportConfig(format=ExportFormat.JSON, compress=compress)
    result = service.export_data(config, _sessions_payload(), user_id="u1")
    assert result["compressed"] is compress
    with zipfile.ZipFile(io.BytesIO(result["archive"])) as archive:
        assert {info.compress_type for info in archive.infolist()} == {method}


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
    exported = json.loads(_member_text(result, "data.json"))
    ids = {record["session_id"] for record in exported["data"]["sessions"]}
    assert ids == {"mid", "undated"}


def _consent_payload() -> dict[str, list[dict[str, Any]]]:
    return {
        "sessions": [
            {"session_id": "kept", "participant_id": "p-granted"},
            {"session_id": "by-participant", "participant_id": "p-out"},
            {"session_id": "by-user", "user_id": "p-out"},
            {"session_id": "by-subject", "subject_id": "p-out"},
            {"session_id": "numeric-id", "participant_id": 7},
            {"session_id": "other-study", "participant_id": "p-out-s2"},
        ],
        "biometrics": [{"participant_id": "p-out", "heart_rate": 70.0}],
    }


def _withdrawn_service(service: ResearchExportCompatibilityService) -> None:
    for participant, study in (
        ("p-granted", "s1"),
        ("p-out", "s1"),
        ("7", "s1"),
        ("p-out-s2", "s2"),
    ):
        service.record_consent(participant, study, "1.0", ["export"])
    for participant, study in (("p-out", "s1"), ("7", "s1"), ("p-out-s2", "s2")):
        service.withdraw_consent(participant, study, reason="asked to leave")


def _exported_session_ids(result: dict[str, Any]) -> set[str]:
    exported = json.loads(_member_text(result, "data.json"))
    return {record["session_id"] for record in exported["data"]["sessions"]}


def test_export_withholds_participants_who_withdrew_from_the_study(
    service: ResearchExportCompatibilityService,
) -> None:
    """With ``study_id``, records of a participant withdrawn from it are withheld and audited."""
    _withdrawn_service(service)
    config = ExportConfig(
        format=ExportFormat.JSON,
        deidentification_level=DeidentificationLevel.PSEUDONYMIZED,
        study_id="s1",
        compress=False,
        include_data_dictionary=False,
    )
    result = service.export_data(config, _consent_payload(), user_id="u1")

    assert _exported_session_ids(result) == {"kept", "other-study"}
    assert json.loads(_member_text(result, "data.json"))["data"]["biometrics"] == []
    assert result["withheld_records"] == 5
    assert result["record_counts"] == {"sessions": 2, "biometrics": 0}
    details = service.get_audit_log()[-1]["details"]
    assert details["withheld_records"] == 5
    assert details["withheld_participants"] == ["7", "p-out"]


def test_export_without_a_study_withholds_a_withdrawal_from_any_study(
    service: ResearchExportCompatibilityService,
) -> None:
    """Without ``study_id``, a withdrawal from any study withholds the participant."""
    _withdrawn_service(service)
    config = ExportConfig(format=ExportFormat.JSON, compress=False, include_data_dictionary=False)
    result = service.export_data(config, _consent_payload(), user_id="u1")

    assert _exported_session_ids(result) == {"kept"}
    assert result["withheld_records"] == 6
    assert service.get_audit_log()[-1]["details"]["withheld_participants"] == [
        "7",
        "p-out",
        "p-out-s2",
    ]


@pytest.mark.parametrize("study_id", ["", "  "])
def test_export_with_a_blank_study_withholds_a_withdrawal_from_any_study(
    service: ResearchExportCompatibilityService, study_id: str
) -> None:
    """A blank ``study_id`` is no study, so it cannot narrow the withholding."""
    _withdrawn_service(service)
    config = ExportConfig(
        format=ExportFormat.JSON, study_id=study_id, compress=False, include_data_dictionary=False
    )
    result = service.export_data(config, _consent_payload(), user_id="u1")

    assert _exported_session_ids(result) == {"kept"}
    assert result["withheld_records"] == 6


def test_export_withholds_participant_keys_in_any_case(
    service: ResearchExportCompatibilityService,
) -> None:
    """Keys the de-identifier reads in any case are read the same way for withholding."""
    _withdrawn_service(service)
    data = {
        "sessions": [
            {"session_id": "mixed", "Participant_ID": "p-out"},
            {"session_id": "upper", "USER_ID": " p-out "},
            {"session_id": "kept", "Subject_Id": "p-granted"},
        ]
    }
    config = ExportConfig(
        format=ExportFormat.JSON, study_id="s1", compress=False, include_data_dictionary=False
    )
    result = service.export_data(config, data, user_id="u1")

    assert _exported_session_ids(result) == {"kept"}
    assert result["withheld_records"] == 2


def test_consent_recorded_again_lets_the_records_through(
    service: ResearchExportCompatibilityService,
) -> None:
    """A participant who consents again is exported again."""
    _withdrawn_service(service)
    for participant in ("p-out", "7"):
        service.record_consent(participant, "s1", "1.1", ["export"])
    config = ExportConfig(
        format=ExportFormat.JSON, study_id="s1", compress=False, include_data_dictionary=False
    )
    result = service.export_data(config, _consent_payload(), user_id="u1")

    assert len(_exported_session_ids(result)) == 6
    assert result["withheld_records"] == 0
    assert service.get_audit_log()[-1]["details"]["withheld_participants"] == []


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
    exported = json.loads(_member_text(result, "data.json"))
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
    vhdr = _member_text(result, "_eeg.vhdr")
    assert "Ch1=AF7,,1,uV" in vhdr and "Ch2=AF8,,1,uV" in vhdr
    assert any(p.endswith("_eeg.eeg") for p in result["files"])
    assert any(p.endswith("_eeg.vmrk") for p in result["files"])
    assert not any(p.endswith("_eeg.tsv") for p in result["files"])
    eeg_meta = json.loads(_member_text(result, "_eeg.json"))
    assert eeg_meta["SoftwareFilters"] == "n/a"
    assert "34" in _member_text(result, "participants.tsv")


def test_export_bids_uses_a_declared_rate_for_a_single_plain_channel_sample(
    service: ResearchExportCompatibilityService,
) -> None:
    """One declared-rate sample exports with that rate and the identified classification at
    ``none``.
    """
    data = {
        "eeg": [
            {
                "session_id": "sess-y",
                "user_id": "p-plain",
                "channel": "Fz",
                "voltage": 5.0,
                "sampling_rate_hz": 250,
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
    assert "Fz" in _member_text(result, "_channels.tsv")
    sidecar = json.loads(_member_text(result, "_eeg.json"))
    assert sidecar["SamplingFrequency"] == 250
    assert "SamplingInterval=4000" in _member_text(result, "_eeg.vhdr")
    assert "personal_data_identified" in _member_text(result, "participants.tsv")


def test_export_bids_refuses_a_single_sample_without_a_declared_rate(
    service: ResearchExportCompatibilityService,
) -> None:
    """One sample without a declared rate is refused (v2 wrote 256 Hz)."""
    data = {"eeg": [{"session_id": "s", "user_id": "p", "channel": "Fz", "voltage": 5.0}]}
    config = ExportConfig(
        format=ExportFormat.BIDS,
        data_types=[DataType.EEG],
        deidentification_level=DeidentificationLevel.NONE,
        compress=False,
        include_data_dictionary=False,
    )
    with pytest.raises(ResearchExportRefusal, match="need a declared sampling rate"):
        service.export_data(config, data, user_id="u1")


def test_export_bids_refuses_eeg_rows_that_name_no_participant(
    service: ResearchExportCompatibilityService,
) -> None:
    """EEG rows naming no participant are refused, since consent cannot be checked (v2 invented a
    subject).
    """
    data = {"eeg": [{"session_id": "sess-z", "voltage": 1.0, "channel": "Cz"}]}
    config = ExportConfig(
        format=ExportFormat.BIDS,
        data_types=[DataType.EEG],
        deidentification_level=DeidentificationLevel.NONE,
        compress=False,
        include_data_dictionary=False,
    )
    with pytest.raises(ResearchExportRefusal, match="names no participant"):
        service.export_data(config, data, user_id="u1")


_T0 = 1_775_642_400.0


def _bids_config(level: DeidentificationLevel, study_id: str | None = None) -> ExportConfig:
    """Return a BIDS export configuration for EEG rows only."""
    return ExportConfig(
        format=ExportFormat.BIDS,
        data_types=[DataType.EEG],
        deidentification_level=level,
        study_id=study_id,
        compress=False,
        include_data_dictionary=False,
    )


def _extract(result: dict[str, Any], target: Path) -> Path:
    """Unpack an export archive into ``target`` and return it."""
    with zipfile.ZipFile(io.BytesIO(result["archive"])) as archive:
        archive.extractall(target)
    return target


def test_export_bids_leaves_out_a_withdrawn_participant_who_shares_a_session_label(
    service: ResearchExportCompatibilityService, tmp_path: Path
) -> None:
    """A withdrawn participant's samples stay out even when the session label is shared (v2 P1)."""
    for participant in ("stay", "gone"):
        service.record_consent(participant, "study-share", "1.0", ["export"])
    service.withdraw_consent("gone", "study-share")
    rows = [
        {"participant_id": who, "session_id": "shared", "timestamp": _T0 + i, "channels": {"Cz": v}}
        for i, (stay_value, gone_value) in enumerate(((1.0, 9.0), (2.0, 8.0)))
        for who, v in (("stay", stay_value), ("gone", gone_value))
    ]
    result = service.export_data(
        _bids_config(DeidentificationLevel.PSEUDONYMIZED, "study-share"),
        {"eeg": rows},
        user_id="u1",
    )
    root = _extract(result, tmp_path / "export")
    assert [d.name for d in root.glob("sub-*")] == [pseudonymise_bids_subject_id("stay")]
    _channels, _rate, samples = read_brainvision_eeg(next(root.glob("sub-*/**/eeg/*_eeg.vhdr")))
    assert samples == [[1.0], [2.0]]


def test_export_bids_full_publishes_no_field_that_full_deidentification_drops(
    service: ResearchExportCompatibilityService,
) -> None:
    """At ``full`` no file carries ``protocol_name`` (v2 P1).

    At ``pseudonymized`` the name is kept and described.
    """
    rows = [
        {
            "participant_id": "p-full",
            "session_id": "s1",
            "timestamp": _T0 + i,
            "channels": {"Cz": float(i)},
            "protocol_name": "Deep relaxation",
        }
        for i in range(2)
    ]
    full = service.export_data(
        _bids_config(DeidentificationLevel.FULL), {"eeg": rows}, user_id="u1"
    )
    with zipfile.ZipFile(io.BytesIO(full["archive"])) as archive:
        for name in archive.namelist():
            assert b"Deep relaxation" not in archive.read(name), name
    pseudonymised = service.export_data(
        _bids_config(DeidentificationLevel.PSEUDONYMIZED), {"eeg": rows}, user_id="u1"
    )
    sidecar = json.loads(_member_text(pseudonymised, "_eeg.json"))
    assert "protocol Deep relaxation" in sidecar["TaskDescription"]


def test_export_bids_writes_the_rate_of_the_sample_interval(
    service: ResearchExportCompatibilityService,
) -> None:
    """Sidecar, header and channels table carry 1 Hz for samples one second apart (v2 P1)."""
    rows = [
        {
            "participant_id": "p-rate",
            "session_id": "s",
            "timestamp": _T0 + i,
            "channels": {"Cz": 1.0},
        }
        for i in range(3)
    ]
    result = service.export_data(
        _bids_config(DeidentificationLevel.PSEUDONYMIZED), {"eeg": rows}, user_id="u1"
    )
    assert json.loads(_member_text(result, "_eeg.json"))["SamplingFrequency"] == 1.0
    assert "SamplingInterval=1000000" in _member_text(result, "_eeg.vhdr")
    assert "\t1.000\t" in _member_text(result, "_channels.tsv")


def test_export_bids_refuses_two_participants_whose_identified_labels_collide(
    service: ResearchExportCompatibilityService,
) -> None:
    """``p-1`` and ``p1`` at ``none`` refuse the export instead of overwriting (v2 P2)."""
    rows = [
        {"participant_id": who, "session_id": "s", "timestamp": _T0 + i, "channels": {"Cz": 1.0}}
        for who in ("p-1", "p1")
        for i in range(2)
    ]
    with pytest.raises(ResearchExportRefusal, match="would both be exported as sub-p1"):
        service.export_data(_bids_config(DeidentificationLevel.NONE), {"eeg": rows}, user_id="u1")


def test_a_bids_export_without_eeg_rows_writes_the_description_and_named_participants(
    service: ResearchExportCompatibilityService,
) -> None:
    """Without EEG rows only the description and the participants that rows name are written."""
    config = ExportConfig(
        format=ExportFormat.BIDS,
        data_types=[DataType.SESSIONS],
        deidentification_level=DeidentificationLevel.NONE,
        compress=False,
        include_data_dictionary=False,
    )
    named = service.export_data(
        config,
        {
            "sessions": [
                {"session_id": "s1", "participant_id": "p-7", "age": 30},
                {"session_id": "s2"},
            ]
        },
        user_id="u1",
    )
    assert json.loads(_member_text(named, "dataset_description.json"))["BIDSVersion"] == "1.9.0"
    assert _member_text(named, "participants.tsv").splitlines() == [
        "participant_id\tage",
        "sub-p7\t30",
    ]

    anonymous = service.export_data(config, {"sessions": [{"session_id": "s3"}]}, user_id="u1")
    assert not [p for p in anonymous["files"] if p.endswith("participants.tsv")]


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
