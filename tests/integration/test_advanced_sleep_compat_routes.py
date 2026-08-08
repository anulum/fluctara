# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced Sleep Compatibility Tests
"""Focused coverage for standalone-compatible advanced sleep routes."""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pytest
from fastapi.testclient import TestClient

import fluctara.sleep.advanced_sleep_compat as sleep_module
from fluctara.sleep.advanced_sleep_compat import (
    AdvancedSleepCompatService,
    get_advanced_sleep_compat_service,
)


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


@pytest.mark.parametrize(
    ("score", "expected"),
    [(70, "lion"), (49, "wolf"), (16, "dolphin")],
)
def test_chronotype_assessment_covers_score_boundaries(
    client: TestClient, score: int, expected: str
) -> None:
    response = client.post(
        "/api/v3/advanced-sleep/chronotype/assess",
        json={"meq_score": score},
    )
    assert response.status_code == 200
    assert response.json()["chronotype"] == expected


@pytest.mark.parametrize(
    ("session_type", "additional_params"),
    [
        ("sleep_induction", {"start_stage": "n1", "end_stage": "n3"}),
        ("rem_enhancement", {}),
        ("power_nap", {}),
        ("core_sleep", {}),
        ("reality_check", {"interval": 2}),
    ],
)
def test_generic_sleep_session_supports_every_dispatch_path(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    session_type: str,
    additional_params: dict[str, object],
) -> None:
    monkeypatch.setattr(get_advanced_sleep_compat_service(), "_sample_rate", 100)
    response = client.post(
        "/api/v3/advanced-sleep/session",
        json={
            "session_type": session_type,
            "duration_minutes": 10,
            "additional_params": additional_params,
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert len(response.content) > 44


def test_sleep_specialist_routes_and_unknown_protocol_handling(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_advanced_sleep_compat_service(), "_sample_rate", 100)

    lucid = client.post("/api/v3/advanced-sleep/dream/lucid?wake_duration=15&return_duration=30")
    assert lucid.status_code == 200
    assert "filename=wbtb_lucid_15_30min.wav" in lucid.headers["content-disposition"]

    nap = client.post("/api/v3/advanced-sleep/polyphasic/power-nap?duration_minutes=10")
    assert nap.status_code == 200
    assert "filename=power_nap_10min.wav" in nap.headers["content-disposition"]

    invalid = client.post(
        "/api/v3/advanced-sleep/chronotype/protocol?chronotype=unknown&goal=sleep"
    )
    assert invalid.status_code == 400


def test_sleep_debt_empty_minimal_and_severe_paths(client: TestClient) -> None:
    empty = client.post("/api/v3/advanced-sleep/debt/calculate", json=[])
    assert empty.status_code == 200
    assert empty.json()["debt"]["debt_severity"] == "minimal"
    assert empty.json()["recovery_plan"] == []

    severe = client.post(
        "/api/v3/advanced-sleep/debt/calculate",
        json=[{"date": f"2026-02-{day:02d}", "hours": 4, "quality": 1.0} for day in range(1, 9)],
    )
    assert severe.status_code == 200
    assert severe.json()["debt"]["period_days"] == 7
    assert severe.json()["debt"]["debt_severity"] == "severe"


def test_sleep_helpers_cover_python_noise_and_unshifted_stereo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sleep_module, "_HAS_RUST", False)
    pink = sleep_module._noise("pink", 64, 7)
    assert pink.shape == (64,)
    assert np.max(np.abs(pink)) == pytest.approx(1.0)

    mono = np.arange(4, dtype=np.float32)
    left, right = sleep_module._mono_to_stereo(mono)
    assert np.array_equal(left, mono)
    assert np.array_equal(right, mono)


@pytest.mark.parametrize(
    ("hour", "goal", "expected"),
    [
        (20, "sleep", "deep_relaxation"),
        (18, "sleep", "wind_down"),
        (12, "sleep", "light_relaxation"),
        (12, "wake", "energize"),
        (12, "other", "default"),
    ],
)
def test_chronotype_protocol_is_time_and_goal_sensitive(
    monkeypatch: pytest.MonkeyPatch,
    hour: int,
    goal: str,
    expected: str,
) -> None:
    monkeypatch.setattr(
        sleep_module,
        "_now",
        lambda: datetime(2026, 8, 8, hour, tzinfo=UTC),
    )
    result = AdvancedSleepCompatService(sample_rate=10).get_chronotype_protocol("lion", goal)
    assert result["protocol"] == expected


def test_unknown_sleep_session_is_rejected_by_service() -> None:
    with pytest.raises(ValueError, match="Unknown session type"):
        AdvancedSleepCompatService(sample_rate=10).generate_sleep_session_wav("unknown", 10)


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
