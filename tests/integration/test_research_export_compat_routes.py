# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Export Compatibility Tests
"""Focused coverage for standalone-compatible research export routes."""

from __future__ import annotations

import io
import json
import tempfile
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fluctara.clinicalvalidation.research_export_compat as export_module
from fluctara.api.v1.researchexport import ExportPayload
from fluctara.clinicalvalidation.research_export_compat import (
    DataType,
    Deidentifier,
    _default_hmac_key,
)

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(autouse=True)
def _reset_export_services() -> None:
    export_module._services.clear()


@pytest.fixture
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the system temp directory at an empty folder for the test."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


def _members(response_body: bytes) -> dict[str, bytes]:
    """Every member of a zip response body by name."""
    with zipfile.ZipFile(io.BytesIO(response_body)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_research_export_lists_and_consent_flow(client: TestClient) -> None:
    formats = client.get("/api/v2/research-export/formats")
    assert formats.status_code == 200
    assert {item["id"] for item in formats.json()["formats"]} == {"csv", "json", "bids"}

    data_types = client.get("/api/v2/research-export/data-types")
    assert data_types.status_code == 200
    assert "sessions" in {item["id"] for item in data_types.json()["data_types"]}

    levels = client.get("/api/v2/research-export/deidentification-levels")
    assert levels.status_code == 200
    assert {item["id"] for item in levels.json()["levels"]} == {
        "none",
        "pseudonymized",
        "full",
    }

    consent = client.post(
        "/api/v2/research-export/consent/record",
        json={
            "participant_id": "participant-alpha",
            "study_id": "study-compat",
            "consent_version": "2.1",
            "consent_types": ["data_collection", "export"],
            "metadata": {"signed_by": "investigator-1"},
        },
    )
    assert consent.status_code == 200
    assert consent.json()["success"] is True
    assert consent.json()["consent"]["status"] == "granted"

    second_consent = client.post(
        "/api/v2/research-export/consent/record",
        json={
            "participant_id": "participant-beta",
            "study_id": "study-compat",
            "consent_version": "2.1",
            "consent_types": ["data_collection"],
        },
    )
    assert second_consent.status_code == 200

    checked = client.get(
        "/api/v2/research-export/consent/check",
        params={
            "participant_id": "participant-alpha",
            "study_id": "study-compat",
            "consent_type": "export",
        },
    )
    assert checked.status_code == 200
    assert checked.json()["has_valid_consent"] is True

    participants = client.get(
        "/api/v2/research-export/consent/participants",
        params={"study_id": "study-compat", "consent_type": "export"},
    )
    assert participants.status_code == 200
    assert participants.json()["participants"] == ["participant-alpha"]
    assert participants.json()["count"] == 1

    withdrawn = client.post(
        "/api/v2/research-export/consent/withdraw",
        json={
            "participant_id": "participant-alpha",
            "study_id": "study-compat",
            "reason": "requested removal",
        },
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["consent"]["status"] == "withdrawn"

    checked_after = client.get(
        "/api/v2/research-export/consent/check",
        params={
            "participant_id": "participant-alpha",
            "study_id": "study-compat",
            "consent_type": "export",
        },
    )
    assert checked_after.status_code == 200
    assert checked_after.json()["has_valid_consent"] is False


def test_research_export_json_bids_and_audit_flow(client: TestClient) -> None:
    payload = {
        "format": "json",
        "data_types": ["sessions", "questionnaires", "eeg", "biometrics"],
        "deidentification_level": "full",
        "participant_ids": ["participant-gamma"],
        "study_id": "study-export",
        "compress": True,
        "data": {
            "sessions": [
                {
                    "session_id": "session-gamma",
                    "participant_id": "participant-gamma",
                    "start_time": "2026-04-08T10:00:00+00:00",
                    "end_time": "2026-04-08T10:10:00+00:00",
                    "duration_seconds": 600,
                    "protocol_id": "deep_relaxation",
                    "email": "gamma@example.com",
                }
            ],
            "questionnaires": [
                {
                    "response_id": "resp-1",
                    "participant_id": "participant-gamma",
                    "session_id": "session-gamma",
                    "questionnaire_id": "post-session",
                    "timestamp": "2026-04-08T10:11:00+00:00",
                    "response_value": 8,
                }
            ],
            "eeg": [
                {
                    "session_id": "session-gamma",
                    "participant_id": "participant-gamma",
                    "timestamp": 1775642400.0,
                    "channel": "AF7",
                    "voltage": 12.5,
                    "device_type": "simulated",
                },
                {
                    "session_id": "session-gamma",
                    "participant_id": "participant-gamma",
                    "timestamp": 1775642400.0,
                    "channel": "AF8",
                    "voltage": 9.75,
                    "device_type": "simulated",
                },
                {
                    "session_id": "session-gamma",
                    "participant_id": "participant-gamma",
                    "timestamp": 1775642400.5,
                    "channel": "AF7",
                    "voltage": 12.5,
                    "device_type": "simulated",
                },
                {
                    "session_id": "session-gamma",
                    "participant_id": "participant-gamma",
                    "timestamp": 1775642400.5,
                    "channel": "AF8",
                    "voltage": 9.75,
                    "device_type": "simulated",
                },
            ],
            "biometrics": [
                {
                    "participant_id": "participant-gamma",
                    "timestamp": "2026-04-08T10:05:00+00:00",
                    "heart_rate": 72.0,
                    "hrv_rmssd": 41.0,
                    "email": "gamma@example.com",
                }
            ],
        },
    }

    exported = client.post("/api/v2/research-export/export", json=payload)
    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/zip"
    assert exported.headers["x-fluctara-export-format"] == "json"
    members = _members(exported.content)
    assert {"data.json", "data_dictionary.json", "data_dictionary.csv"} <= set(members)

    exported_json = json.loads(members["data.json"])
    session_record = exported_json["data"]["sessions"][0]
    biometrics_record = exported_json["data"]["biometrics"][0]
    assert session_record["participant_id"] != "participant-gamma"
    assert "email" not in session_record
    assert biometrics_record["participant_id"] != "participant-gamma"
    assert "email" not in biometrics_record

    bids_export = client.post(
        "/api/v2/research-export/export",
        json={
            "request": {
                "format": "bids",
                "data_types": ["sessions", "eeg"],
                "deidentification_level": "pseudonymized",
                "participant_ids": ["participant-gamma"],
                "study_id": "study-export",
                "compress": False,
            },
            "data": payload["data"],
        },
    )
    assert bids_export.status_code == 200
    assert bids_export.headers["x-fluctara-export-format"] == "bids"
    bids_members = _members(bids_export.content)
    assert "dataset_description.json" in bids_members
    assert "participants.tsv" in bids_members
    sidecar = json.loads(next(v for k, v in bids_members.items() if k.endswith("_eeg.json")))
    assert "session-gamma" in sidecar["TaskDescription"]
    assert sidecar["SoftwareFilters"] == "n/a"
    assert not [key for key in sidecar if key.startswith("Fluctuara")]

    audit = client.get("/api/v2/research-export/audit-log")
    assert audit.status_code == 200
    entries = audit.json()["entries"]
    assert entries
    assert entries[-1]["action"] == "export_data"
    assert entries[-1]["export_format"] == "bids"


def test_export_answers_with_the_archive_and_keeps_no_file(
    client: TestClient, temp_root: Path
) -> None:
    """The zip is the response body; the directory it was built in is gone afterwards."""
    response = client.post(
        "/api/v2/research-export/export",
        json={
            "format": "csv",
            "data_types": ["sessions"],
            "deidentification_level": "none",
            "data": {"sessions": [{"session_id": "s1", "participant_id": "p1"}]},
        },
    )
    assert response.status_code == 200
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment; filename=fluctara_research_export_")
    assert disposition.endswith(".zip")
    assert response.headers["x-fluctara-export-records"] == "1"
    assert "sessions.csv" in _members(response.content)
    assert list(temp_root.iterdir()) == []


@pytest.mark.parametrize("key", ["../../escaped", "ABSOLUTE", "data_dictionary"])
def test_export_refuses_a_data_key_that_would_name_a_path(
    client: TestClient, temp_root: Path, key: str
) -> None:
    """A data key outside the record kinds is a 400 and writes nothing, here or elsewhere."""
    target = temp_root.parent / f"{temp_root.name}-outside" / "escaped"
    data_key = str(target) if key == "ABSOLUTE" else key
    response = client.post(
        "/api/v2/research-export/export",
        json={"format": "csv", "data": {data_key: [{"a": 1}]}},
    )
    allowed = ", ".join(sorted(item.value for item in DataType if item is not DataType.ALL))
    assert (response.status_code, response.json()) == (
        400,
        {"detail": f"Invalid parameter: data keys must be among: {allowed}"},
    )
    assert list(temp_root.iterdir()) == []
    assert not target.parent.exists()
    assert not (temp_root.parent / "escaped.csv").exists()


def test_export_leaves_out_a_participant_whose_consent_is_withdrawn(client: TestClient) -> None:
    """The route withholds a withdrawn participant, counts it in a header and audits it."""
    for participant in ("participant-stays", "participant-leaves"):
        recorded = client.post(
            "/api/v2/research-export/consent/record",
            json={
                "participant_id": participant,
                "study_id": "study-consent",
                "consent_version": "1.0",
                "consent_types": ["export"],
            },
        )
        assert recorded.status_code == 200
    withdrawn = client.post(
        "/api/v2/research-export/consent/withdraw",
        json={"participant_id": "participant-leaves", "study_id": "study-consent"},
    )
    assert withdrawn.status_code == 200

    exported = client.post(
        "/api/v2/research-export/export",
        json={
            "format": "json",
            "deidentification_level": "none",
            "study_id": "study-consent",
            "include_data_dictionary": False,
            "data": {
                "sessions": [
                    {"session_id": "a", "participant_id": "participant-stays"},
                    {"session_id": "b", "participant_id": "participant-leaves"},
                ]
            },
        },
    )

    assert exported.status_code == 200
    assert exported.headers["x-fluctara-export-records"] == "1"
    assert exported.headers["x-fluctara-export-withheld"] == "1"
    sessions = json.loads(_members(exported.content)["data.json"])["data"]["sessions"]
    assert [record["participant_id"] for record in sessions] == ["participant-stays"]
    entry = client.get("/api/v2/research-export/audit-log").json()["entries"][-1]
    assert entry["details"]["withheld_participants"] == ["participant-leaves"]


def test_export_rejects_invalid_format(client: TestClient) -> None:
    response = client.post(
        "/api/v2/research-export/export",
        json={"format": "xml", "data": {}},
    )
    assert (response.status_code, response.json()) == (
        400,
        {"detail": "Invalid parameter: format must be one of: csv, json, bids, excel"},
    )


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        (
            {"deidentification_level": "partial", "data": {}},
            "deidentification_level must be one of: none, pseudonymized, full",
        ),
        ({"request": "csv", "data": {}}, "request must be an object"),
        ({"format": 5, "data": {}}, "format: Input should be a valid string"),
        (
            {"include_metadata": "maybe", "data": {}},
            "include_metadata: Input should be a valid boolean, unable to interpret input",
        ),
    ],
)
def test_export_refusals_name_the_field_without_echoing_the_input(
    client: TestClient, body: dict[str, object], detail: str
) -> None:
    """Every refusal is one sentence; no Pydantic error dump, enum repr or input echo."""
    response = client.post("/api/v2/research-export/export", json=body)
    assert (response.status_code, response.json()) == (
        400,
        {"detail": f"Invalid parameter: {detail}"},
    )
    assert "errors.pydantic.dev" not in response.text


@pytest.mark.parametrize("field", [name for name in ExportPayload.model_fields if name != "data"])
@pytest.mark.parametrize("value", [{"a": 1}, [], "\x00", "9" * 400, -1e308])
def test_every_unusable_option_is_refused_by_name(
    client: TestClient, field: str, value: object
) -> None:
    """No option value ends as the general refusal: it is accepted or named in the answer."""
    response = client.post("/api/v2/research-export/export", json={field: value, "data": {}})
    if response.status_code != 200:
        assert response.status_code == 400
        assert response.json()["detail"].startswith(f"Invalid parameter: {field}")


def test_export_refuses_an_unknown_data_type_with_the_known_ones(client: TestClient) -> None:
    response = client.post(
        "/api/v2/research-export/export", json={"data_types": ["genome"], "data": {}}
    )
    allowed = ", ".join(member.value for member in DataType)
    assert (response.status_code, response.json()) == (
        400,
        {"detail": f"Invalid parameter: data_types must be one of: {allowed}"},
    )


def test_default_hmac_key_uses_configured_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "compat-privacy-key")
    assert _default_hmac_key() == b"compat-privacy-key"


def test_default_hmac_key_falls_back_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    assert _default_hmac_key() == b"fluctara-research-export-compat-key"


def test_production_research_export_refuses_without_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Research exports follow the same rule as the rest of pseudonymisation."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="must be explicit for research exports"):
        Deidentifier()
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "r" * 32)
    assert Deidentifier().pseudonymize_id("p1") == Deidentifier().pseudonymize_id("p1")


def test_bids_export_route_enforces_consent_withdrawal_and_validates_brainvision(
    client: TestClient,
    tmp_path: Path,
) -> None:
    """BIDS export route emits validated BrainVision files and honours consent withdrawal."""
    from fluctara.research import (
        pseudonymise_bids_subject_id,
        read_brainvision_eeg,
        validate_bids_eeg_dataset,
    )

    for participant in ("participant-stay", "participant-withdraw"):
        rec = client.post(
            "/api/v2/research-export/consent/record",
            json={
                "participant_id": participant,
                "study_id": "study-bids-live",
                "consent_version": "1.0",
                "consent_types": ["export"],
            },
        )
        assert rec.status_code == 200

    eeg_payload = {
        "eeg": [
            {
                "session_id": "sess-stay",
                "participant_id": "participant-stay",
                "timestamp": 1775642400.0,
                "channels": {"Fp1": 1.25, "Fp2": -0.75},
            },
            {
                "session_id": "sess-stay",
                "participant_id": "participant-stay",
                "timestamp": 1775642401.0,
                "channels": {"Fp1": 2.5, "Fp2": 0.5},
            },
            {
                "session_id": "sess-drop",
                "participant_id": "participant-withdraw",
                "timestamp": 1775642400.0,
                "channels": {"Fp1": 9.0, "Fp2": -9.0},
            },
            {
                "session_id": "sess-drop",
                "participant_id": "participant-withdraw",
                "timestamp": 1775642401.0,
                "channels": {"Fp1": 8.0, "Fp2": -8.0},
            },
        ]
    }

    first = client.post(
        "/api/v2/research-export/export",
        json={
            "format": "bids",
            "data_types": ["eeg"],
            "deidentification_level": "pseudonymized",
            "study_id": "study-bids-live",
            "include_data_dictionary": True,
            "data": eeg_payload,
        },
    )
    assert first.status_code == 200, first.text
    assert first.headers["x-fluctara-export-format"] == "bids"
    assert first.headers["x-fluctara-export-withheld"] == "0"

    run1 = tmp_path / "run1"
    run1.mkdir()
    with zipfile.ZipFile(io.BytesIO(first.content)) as zf:
        zf.extractall(run1)
    rep1 = validate_bids_eeg_dataset(
        run1,
        forbidden_raw_ids=("participant-stay", "participant-withdraw"),
    )
    assert rep1.valid, (rep1.errors, rep1.pii_findings)
    assert len(list(run1.glob("sub-*"))) == 2
    assert not list(run1.glob("sub-*/**/eeg/*_eeg.tsv"))

    # Withdraw participant-withdraw and re-export
    withdrew = client.post(
        "/api/v2/research-export/consent/withdraw",
        json={
            "participant_id": "participant-withdraw",
            "study_id": "study-bids-live",
            "reason": "subject withdrew",
        },
    )
    assert withdrew.status_code == 200

    second = client.post(
        "/api/v2/research-export/export",
        json={
            "format": "bids",
            "data_types": ["eeg"],
            "deidentification_level": "pseudonymized",
            "study_id": "study-bids-live",
            "include_data_dictionary": True,
            "data": eeg_payload,
        },
    )
    assert second.status_code == 200, second.text
    assert second.headers["x-fluctara-export-withheld"] == "2"

    run2 = tmp_path / "run2"
    run2.mkdir()
    with zipfile.ZipFile(io.BytesIO(second.content)) as zf:
        zf.extractall(run2)
    rep2 = validate_bids_eeg_dataset(
        run2,
        forbidden_raw_ids=("participant-stay", "participant-withdraw"),
    )
    assert rep2.valid, (rep2.errors, rep2.pii_findings)
    subs2 = [d.name for d in run2.glob("sub-*")]
    assert subs2 == [pseudonymise_bids_subject_id("participant-stay")]
    withdrawn_sub = pseudonymise_bids_subject_id("participant-withdraw")
    for path in run2.rglob("*"):
        if path.is_file() and path.suffix in {".json", ".tsv", ".jsonl", ".vhdr", ".vmrk"}:
            body = path.read_text(encoding="utf-8")
            assert withdrawn_sub not in body
            assert "participant-withdraw" not in body

    vhdr = next(run2.glob("sub-*/**/eeg/*_eeg.vhdr"))
    channels, _sfreq, rows = read_brainvision_eeg(vhdr)
    assert channels == ["Fp1", "Fp2"]
    assert rows[0] == pytest.approx([1.25, -0.75])
    assert rows[1] == pytest.approx([2.5, 0.5])
