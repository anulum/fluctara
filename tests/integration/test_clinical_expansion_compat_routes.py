# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Expansion Compatibility Tests
"""Focused coverage for standalone-compatible clinical expansion routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.expansion.clinical_expansion_compat import (
    get_clinical_expansion_compat_service,
)


def test_clinical_expansion_routes_return_status_and_wav_payloads(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_clinical_expansion_compat_service(), "_sample_rate", 200)

    status = client.get("/api/v3/clinical-expansion/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["available"] is True
    assert status_data["status"]["phase"] == 40
    assert "pain_management" in status_data["status"]["clinical_types"]
    assert "psilocybin" in status_data["status"]["psychedelic_substances"]

    pain = client.post(
        "/api/v3/clinical-expansion/pain-management",
        json={
            "duration_minutes": 10,
            "pain_type": "chronic_general",
            "intensity": 5,
            "location": "lower_back",
        },
    )
    assert pain.status_code == 200
    assert pain.headers["content-type"] == "audio/wav"
    assert "filename=pain_chronic_general_10.0min.wav" in pain.headers["content-disposition"]
    assert len(pain.content) > 44

    ptsd = client.post(
        "/api/v3/clinical-expansion/ptsd-support",
        json={"duration_minutes": 10, "protocol": "vagal_toning", "intensity": "gentle"},
    )
    assert ptsd.status_code == 200
    assert ptsd.headers["content-type"] == "audio/wav"
    assert "filename=ptsd_vagal_toning_10.0min.wav" in ptsd.headers["content-disposition"]
    assert len(ptsd.content) > 44


def test_clinical_expansion_routes_support_psychedelic_and_gait_paths(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_clinical_expansion_compat_service(), "_sample_rate", 200)

    psychedelic = client.post(
        "/api/v3/clinical-expansion/psychedelic-session",
        json={
            "substance": "psilocybin",
            "dose_level": "moderate",
            "duration_hours": 1,
            "setting": "clinic",
        },
    )
    assert psychedelic.status_code == 200
    assert psychedelic.headers["content-type"] == "audio/wav"
    assert "filename=psychedelic_psilocybin_1.0h.wav" in psychedelic.headers["content-disposition"]
    assert len(psychedelic.content) > 44

    gait = client.post(
        "/api/v3/clinical-expansion/parkinson-gait",
        json={
            "duration_minutes": 5,
            "target_cadence": 100,
            "cue_type": "metronome",
            "adaptive": True,
            "starting_cadence": 80,
        },
    )
    assert gait.status_code == 200
    assert gait.headers["content-type"] == "audio/wav"
    assert "filename=gait_100bpm_5.0min.wav" in gait.headers["content-disposition"]
    assert len(gait.content) > 44


def test_clinical_expansion_routes_support_addiction_and_generic_session(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_clinical_expansion_compat_service(), "_sample_rate", 200)

    addiction = client.post(
        "/api/v3/clinical-expansion/addiction-support",
        json={
            "duration_minutes": 10,
            "addiction_type": "alcohol",
            "protocol": "craving_reduction",
        },
    )
    assert addiction.status_code == 200
    assert addiction.headers["content-type"] == "audio/wav"
    assert (
        "filename=addiction_craving_reduction_10.0min.wav"
        in addiction.headers["content-disposition"]
    )

    generic = client.post(
        "/api/v3/clinical-expansion/session",
        json={
            "clinical_type": "sensory_regulation",
            "params": {"state": "balanced", "duration_minutes": 5},
        },
    )
    assert generic.status_code == 200
    assert generic.headers["content-type"] == "audio/wav"
    assert "filename=sensory_regulation.wav" in generic.headers["content-disposition"]
    assert len(generic.content) > 44


def test_clinical_session_rejects_null_param(client: TestClient) -> None:
    # params is free-form; a null value fed to float() inside the service raises
    # TypeError, which must surface as a 400 rather than an unhandled 500.
    r = client.post(
        "/api/v3/clinical-expansion/session",
        json={"clinical_type": "pain_management", "params": {"duration_minutes": None}},
    )
    assert r.status_code == 400
