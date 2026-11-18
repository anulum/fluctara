# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Export Compatibility Tests
"""Focused coverage for standalone-compatible research export routes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fluctara.clinicalvalidation.research_export_compat as export_module
from fluctara.clinicalvalidation.research_export_compat import DataType, _default_hmac_key


@pytest.fixture(autouse=True)
def _reset_export_services() -> None:
    export_module._services.clear()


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
    export_data = exported.json()
    assert export_data["format"] == "json"
    assert export_data["compressed"] is True
    assert export_data["record_counts"]["sessions"] == 1
    assert Path(export_data["zip_file"]).exists()
    assert Path(export_data["data_dictionary"]).exists()

    data_file = next(
        Path(path)
        for path in export_data["files"]
        if path.endswith("/data.json") or path.endswith("\\data.json")
    )
    exported_json = json.loads(data_file.read_text(encoding="utf-8"))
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
    bids_data = bids_export.json()
    assert bids_data["format"] == "bids"
    assert bids_data["compressed"] is False
    assert any(path.endswith("dataset_description.json") for path in bids_data["files"])
    assert any(path.endswith("participants.tsv") for path in bids_data["files"])
    assert any(path.endswith("_eeg.json") for path in bids_data["files"])

    audit = client.get("/api/v2/research-export/audit-log")
    assert audit.status_code == 200
    entries = audit.json()["entries"]
    assert entries
    assert entries[-1]["action"] == "export_data"
    assert entries[-1]["export_format"] == "bids"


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
