# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced Sleep Compatibility Tests
"""Focused coverage for standalone-compatible advanced sleep routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.sleep.advanced_sleep_compat import get_advanced_sleep_compat_service


def test_advanced_sleep_routes_return_status_protocols_and_wav_payloads(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_advanced_sleep_compat_service(), "_sample_rate", 100)

    status = client.get("/api/v3/advanced-sleep/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["available"] is True
    assert status_data["status"]["phase"] == 39
    assert "sleep_induction" in status_data["status"]["session_types"]
    assert "lion" in status_data["status"]["chronotypes"]

    induction = client.post(
        "/api/v3/advanced-sleep/induction",
        json={"duration_minutes": 15, "start_stage": "wake", "end_stage": "n2"},
    )
    assert induction.status_code == 200
    assert induction.headers["content-type"] == "audio/wav"
    assert "filename=sleep_induction_15.0min.wav" in induction.headers["content-disposition"]
    assert len(induction.content) > 44

    rem = client.post("/api/v3/advanced-sleep/dream/rem-enhancement?duration_minutes=30")
    assert rem.status_code == 200
    assert rem.headers["content-type"] == "audio/wav"
    assert "filename=rem_enhancement_30.0min.wav" in rem.headers["content-disposition"]
    assert len(rem.content) > 44


def test_advanced_sleep_routes_support_chronotype_and_generic_session(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_advanced_sleep_compat_service(), "_sample_rate", 100)

    chronotype = client.post("/api/v3/advanced-sleep/chronotype/assess", json={"meq_score": 50})
    assert chronotype.status_code == 200
    chronotype_data = chronotype.json()
    assert chronotype_data["chronotype"] == "bear"
    assert chronotype_data["profile"]["ideal_sleep_time"] == "23:00"

    protocol = client.post("/api/v3/advanced-sleep/chronotype/protocol?chronotype=wolf&goal=focus")
    assert protocol.status_code == 200
    protocol_data = protocol.json()
    assert protocol_data["protocol"] == "focus_enhancement"
    assert protocol_data["binaural_freq"] == 40.0

    session = client.post(
        "/api/v3/advanced-sleep/session",
        json={
            "session_type": "wbtb",
            "duration_minutes": 15,
            "additional_params": {"wake_duration": 15, "return_duration": 30},
        },
    )
    assert session.status_code == 200
    assert session.headers["content-type"] == "audio/wav"
    assert "filename=wbtb_15.0min.wav" in session.headers["content-disposition"]
    assert len(session.content) > 44


def test_advanced_sleep_routes_calculate_sleep_debt_and_recovery(client: TestClient) -> None:
    debt = client.post(
        "/api/v3/advanced-sleep/debt/calculate",
        json=[
            {"date": "2026-01-30", "hours": 6, "quality": 0.8},
            {"date": "2026-01-31", "hours": 5, "quality": 0.7},
        ],
    )
    assert debt.status_code == 200
    debt_data = debt.json()
    assert debt_data["debt"]["period_days"] == 2
    assert debt_data["debt"]["debt_hours"] == 7.7
    assert debt_data["debt"]["debt_severity"] == "moderate"
    assert debt_data["recovery_plan"][0]["recommended_sleep"] == 10.0


def test_debt_calculate_rejects_non_numeric_hours(client: TestClient) -> None:
    # 'hours' is coerced with float(); a non-numeric string must be a client
    # error (400), never an unhandled 500.
    r = client.post(
        "/api/v3/advanced-sleep/debt/calculate",
        json=[{"date": "2026-01-30", "hours": "not-a-number", "quality": 0.8}],
    )
    assert r.status_code == 400


def test_debt_calculate_rejects_null_quality(client: TestClient) -> None:
    # A null 'quality' raises TypeError inside float(); it must be a 400, not a 500.
    r = client.post(
        "/api/v3/advanced-sleep/debt/calculate",
        json=[{"date": "2026-01-30", "hours": 6, "quality": None}],
    )
    assert r.status_code == 400


def test_session_rejects_null_additional_param(client: TestClient) -> None:
    # wbtb coerces wake_duration with int(); a null value raises TypeError, which
    # must surface as a 400 rather than a 500.
    r = client.post(
        "/api/v3/advanced-sleep/session",
        json={
            "session_type": "wbtb",
            "duration_minutes": 15,
            "additional_params": {"wake_duration": None},
        },
    )
    assert r.status_code == 400
