# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Expansion Compatibility Tests
"""Focused coverage for standalone-compatible clinical expansion routes."""

from __future__ import annotations

import numpy as np
import pytest
from fastapi.testclient import TestClient

import fluctara.expansion.clinical_expansion_compat as clinical_module
from fluctara.expansion.clinical_expansion_compat import (
    ClinicalExpansionCompatService,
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


@pytest.mark.parametrize(
    ("clinical_type", "params"),
    [
        ("endorphin_release", {"duration_minutes": 0.02}),
        (
            "psychedelic_session",
            {
                "substance": "mdma",
                "dose_level": "low",
                "duration_hours": 0.001,
                "setting": "home",
            },
        ),
        ("psychedelic_integration", {"duration_minutes": 0.02}),
        (
            "neuroplasticity",
            {"duration_minutes": 0.02, "addiction_type": "nicotine"},
        ),
        ("grounding", {"duration_minutes": 0.02}),
        ("social_anxiety_support", {"duration_minutes": 0.02}),
        (
            "gait_entrainment",
            {"duration_minutes": 0.02, "target_cadence": 90, "cue_type": "drum"},
        ),
        (
            "adaptive_gait",
            {"duration_minutes": 0.02, "starting_cadence": 70, "target_cadence": 100},
        ),
    ],
)
def test_generic_clinical_session_dispatches_supported_protocols(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    clinical_type: str,
    params: dict[str, object],
) -> None:
    monkeypatch.setattr(get_clinical_expansion_compat_service(), "_sample_rate", 200)
    response = client.post(
        "/api/v3/clinical-expansion/session",
        json={"clinical_type": clinical_type, "params": params},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert len(response.content) > 44


def test_clinical_specialist_routes_cover_integration_and_sensory_states(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_clinical_expansion_compat_service(), "_sample_rate", 200)

    for path in (
        "/api/v3/clinical-expansion/endorphin-release?duration_minutes=10",
        "/api/v3/clinical-expansion/psychedelic-integration?duration_minutes=15",
        "/api/v3/clinical-expansion/autism-sensory?state=understimulated&duration_minutes=5",
        "/api/v3/clinical-expansion/autism-sensory?state=balanced&duration_minutes=5",
    ):
        response = client.post(path)
        assert response.status_code == 200
        assert response.headers["content-type"] == "audio/wav"
        assert len(response.content) > 44


@pytest.mark.parametrize("cue_type", ["drum", "tone"])
def test_nonadaptive_gait_supports_each_cue_shape(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    cue_type: str,
) -> None:
    monkeypatch.setattr(get_clinical_expansion_compat_service(), "_sample_rate", 200)
    response = client.post(
        "/api/v3/clinical-expansion/parkinson-gait",
        json={
            "duration_minutes": 5,
            "target_cadence": 90,
            "cue_type": cue_type,
            "adaptive": False,
            "starting_cadence": 80,
        },
    )
    assert response.status_code == 200
    assert len(response.content) > 44


def test_clinical_session_rejects_unknown_protocol(client: TestClient) -> None:
    response = client.post(
        "/api/v3/clinical-expansion/session",
        json={"clinical_type": "unknown", "params": {}},
    )
    assert response.status_code == 400


def test_clinical_python_lowpass_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clinical_module, "_HAS_RUST", False)
    signal = np.sin(np.linspace(0.0, 20.0, 128, dtype=np.float32))
    filtered = clinical_module._lowpass(signal, cutoff_hz=20.0, sample_rate=200)
    assert filtered.shape == signal.shape
    assert filtered.dtype == np.float32


@pytest.mark.parametrize(
    "pain_type",
    ["neuropathic", "inflammatory", "fibromyalgia", "migraine", "phantom"],
)
def test_pain_protocols_cover_each_modulation_shape(pain_type: str) -> None:
    service = ClinicalExpansionCompatService(sample_rate=100)
    wav = service.generate_pain_management_wav(0.02, pain_type, 6, "test")
    assert len(wav) > 44


@pytest.mark.parametrize("substance", ["ayahuasca", "dmt"])
def test_psychedelic_profiles_render_specialized_music_styles(substance: str) -> None:
    service = ClinicalExpansionCompatService(sample_rate=100)
    wav = service.generate_psychedelic_session_wav(substance, "low", 0.001, "clinic")
    assert len(wav) > 44


def test_remaining_clinical_dispatch_paths() -> None:
    service = ClinicalExpansionCompatService(sample_rate=100)
    for clinical_type, params in (
        ("craving_reduction", {"duration_minutes": 0.02}),
        ("vagal_toning", {"duration_minutes": 0.02, "intensity": "moderate"}),
        ("sensory_regulation", {"duration_minutes": 0.02, "state": "overstimulated"}),
        (
            "gait_entrainment",
            {"duration_minutes": 0.02, "target_cadence": 90, "cue_type": "metronome"},
        ),
    ):
        assert len(service.generate_clinical_session_wav(clinical_type, params)) > 44


def test_clinical_session_rejects_null_param(client: TestClient) -> None:
    # params is free-form; a null value fed to float() inside the service raises
    # TypeError, which must surface as a 400 rather than an unhandled 500.
    r = client.post(
        "/api/v3/clinical-expansion/session",
        json={"clinical_type": "pain_management", "params": {"duration_minutes": None}},
    )
    assert r.status_code == 400
