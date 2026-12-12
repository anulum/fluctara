# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced Sleep Compatibility Tests
"""Focused coverage for standalone-compatible advanced sleep routes.

Audio routes pass real admission, the render queue and sealed custody (``render_client``)
with the service rendering at 1 kHz, so the shortest admitted renders stay small.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

import fluctara.sleep.advanced_sleep_compat as sleep_module
from fluctara.api.v1.advancedsleepcompat import SleepSessionRequest
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.sleep.advanced_sleep_compat import (
    AdvancedSleepCompatService,
    get_advanced_sleep_compat_service,
)
from fluctara.sleep.sleep_audio import SleepStage, frames_for_hours

_BASE = "/api/v3/advanced-sleep"
_DEBT = f"{_BASE}/debt/calculate"
_RATE = 1_000


@pytest.fixture
def slow_rate(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Render sleep audio at 1 kHz for the duration of a test."""
    monkeypatch.setattr(get_advanced_sleep_compat_service(), "_sample_rate", _RATE)
    yield


def _wav(response: Any, filename: str, frames: int) -> np.ndarray[Any, np.dtype[np.int16]]:
    """Check a queued WAV response's headers and format and return its stereo samples."""
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-fluctara-operation-id"]
    assert f"filename={filename}" in response.headers["content-disposition"]
    body = response.content
    assert len(body) == 44 + frames * 4 == int(response.headers["content-length"])
    assert struct.unpack("<HHI", body[20:28]) == (1, 2, _RATE)
    return np.frombuffer(body[44:], dtype="<i2").reshape(-1, 2)


def test_advanced_sleep_status_lists_sessions_and_chronotypes(client: TestClient) -> None:
    """Status reports phase 39 with its session types and chronotypes."""
    status = client.get("/api/v3/advanced-sleep/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["available"] is True
    assert status_data["status"]["phase"] == 39
    assert "sleep_induction" in status_data["status"]["session_types"]
    assert "lion" in status_data["status"]["chronotypes"]


@pytest.mark.usefixtures("slow_rate")
def test_induction_and_rem_enhancement_render_through_the_queue(
    render_client: TestClient,
) -> None:
    """The shortest induction (JSON body) and REM enhancement (query) are queued renders."""
    induction = render_client.post(
        f"{_BASE}/induction",
        json={"duration_minutes": 15, "start_stage": "wake", "end_stage": "n2"},
        headers={"Idempotency-Key": "sleep-induction"},
    )
    _wav(induction, "sleep_induction_15.0min.wav", 15 * 60 * _RATE)
    rem = render_client.post(
        f"{_BASE}/dream/rem-enhancement?duration_minutes=30",
        headers={"Idempotency-Key": "sleep-rem"},
    )
    _wav(rem, "rem_enhancement_30.0min.wav", 30 * 60 * _RATE)


@pytest.mark.usefixtures("slow_rate")
@pytest.mark.parametrize(
    ("delivery", "same_ears"), [("amplitude_modulation", True), ("binaural", False)]
)
def test_lucid_dream_renders_either_delivery_through_the_queue(
    render_client: TestClient, delivery: str, same_ears: bool
) -> None:
    """Amplitude modulation is equal in both ears; binaural delivery differs between them."""
    lucid = render_client.post(
        f"{_BASE}/dream/lucid?wake_duration=15&return_duration=30&delivery={delivery}",
        headers={"Idempotency-Key": f"sleep-lucid-{delivery}"},
    )
    samples = _wav(lucid, "wbtb_lucid_15_30min.wav", (15 + 30) * 60 * _RATE - 30 * _RATE)
    assert np.array_equal(samples[:, 0], samples[:, 1]) is same_ears


@pytest.mark.usefixtures("slow_rate")
def test_power_nap_renders_through_the_queue(render_client: TestClient) -> None:
    """The shortest power nap is a queued render."""
    nap = render_client.post(
        f"{_BASE}/polyphasic/power-nap?duration_minutes=10",
        headers={"Idempotency-Key": "sleep-nap"},
    )
    _wav(nap, "power_nap_10min.wav", 10 * 60 * _RATE)


def test_chronotype_routes_assess_and_recommend(client: TestClient) -> None:
    """A score of 50 is a bear; a wolf's focus protocol is 40 Hz gamma."""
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


def test_unknown_chronotype_protocol_is_a_bad_request(client: TestClient) -> None:
    """An unknown chronotype is refused with 400."""
    invalid = client.post(f"{_BASE}/chronotype/protocol?chronotype=unknown&goal=sleep")
    # The allowed values as words, not the enum's own "is not a valid Chronotype".
    assert (invalid.status_code, invalid.json()) == (
        400,
        {"detail": "chronotype must be one of: lion, bear, wolf, dolphin"},
    )


def test_advanced_sleep_routes_calculate_sleep_debt_and_recovery(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Two short nights leave 7.7 hours of moderate debt."""
    grant_biometrics("test_user")
    debt = client.post(
        _DEBT,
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
    """Scores at the lion, wolf and dolphin boundaries map to those chronotypes."""
    response = client.post(
        "/api/v3/advanced-sleep/chronotype/assess",
        json={"meq_score": score},
    )
    assert response.status_code == 200
    assert response.json()["chronotype"] == expected


_TEN_MINUTES = 10 * 60 * _RATE


@pytest.mark.usefixtures("slow_rate")
@pytest.mark.parametrize(
    ("session_type", "additional_params", "frames"),
    [
        ("sleep_induction", {"start_stage": "n1", "end_stage": "rem"}, _TEN_MINUTES),
        ("rem_enhancement", {}, _TEN_MINUTES),
        ("wbtb", {"wake_duration": 15, "return_duration": 30, "delivery": "binaural"}, 2_670_000),
        ("power_nap", {}, _TEN_MINUTES),
        ("core_sleep", {}, frames_for_hours(10 / 60.0, _RATE)),
        ("reality_check", {"interval": 5}, frames_for_hours(10 / 60.0, _RATE)),
    ],
)
def test_sleep_session_renders_every_type_through_the_queue(
    render_client: TestClient,
    session_type: str,
    additional_params: dict[str, object],
    frames: int,
) -> None:
    """Each session type renders with its own parameters and exact declared size."""
    response = render_client.post(
        f"{_BASE}/session",
        json={
            "session_type": session_type,
            "duration_minutes": 10,
            "additional_params": additional_params,
        },
        headers={"Idempotency-Key": f"sleep-session-{session_type}"},
    )
    _wav(response, f"{session_type}_10.0min.wav", frames)


def test_audio_routes_require_a_key_and_bounded_parameters(render_client: TestClient) -> None:
    """A missing key is 428; every out-of-range or unknown parameter is 422 before admission."""
    assert render_client.post(f"{_BASE}/induction", json={}).status_code == 428
    headers = {"Idempotency-Key": "sleep-invalid"}
    invalid: list[tuple[str, dict[str, Any] | None]] = [
        ("/induction", {"duration_minutes": 14}),
        ("/induction", {"end_stage": "wake"}),
        ("/dream/rem-enhancement?duration_minutes=29", None),
        ("/dream/lucid?wake_duration=14", None),
        ("/dream/lucid?delivery=mono", None),
        ("/polyphasic/power-nap?duration_minutes=31", None),
        ("/session", {"duration_minutes": 406}),
        ("/session", {"session_type": "siesta"}),
        ("/session", {"session_type": "wbtb", "additional_params": {"wake_duration": None}}),
        ("/session", {"session_type": "wbtb", "additional_params": {"return_duration": 121}}),
        ("/session", {"session_type": "reality_check", "additional_params": {"interval": 4.9}}),
        ("/session", {"session_type": "sleep_induction", "additional_params": {"end_stage": "x"}}),
    ]
    for path, body in invalid:
        response = render_client.post(f"{_BASE}{path}", json=body, headers=headers)
        assert response.status_code == 422, (path, body, response.text)


def test_session_keeps_only_the_parameters_its_type_reads() -> None:
    """Parameters are validated, completed with defaults and stripped of unused keys."""
    wbtb = SleepSessionRequest(
        session_type="wbtb",
        duration_minutes=30,
        additional_params={"wake_duration": "20", "colour": "blue"},
    )
    assert wbtb.additional_params == {
        "wake_duration": 20,
        "return_duration": 60,
        "delivery": "amplitude_modulation",
    }
    induction = SleepSessionRequest(
        session_type="sleep_induction", duration_minutes=30, additional_params={"end_stage": "rem"}
    )
    assert induction.additional_params == {
        "start_stage": SleepStage.WAKE,
        "end_stage": SleepStage.REM,
    }
    assert (
        SleepSessionRequest(
            session_type="core_sleep", duration_minutes=30, additional_params={"x": 1}
        ).additional_params
        == {}
    )


def test_service_refuses_a_sample_rate_that_cannot_carry_sleep_audio() -> None:
    """Sleep audio needs a sample rate above 820 Hz."""
    with pytest.raises(ValueError, match="820"):
        AdvancedSleepCompatService(sample_rate=800)
    assert AdvancedSleepCompatService().sample_rate == 44_100


def test_sleep_debt_empty_minimal_and_severe_paths(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """No nights mean minimal debt; eight four-hour nights count the last seven as severe."""
    grant_biometrics("test_user")
    empty = client.post(_DEBT, json=[])
    assert empty.status_code == 200
    assert empty.json()["debt"]["debt_severity"] == "minimal"
    assert empty.json()["recovery_plan"] == []

    severe = client.post(
        _DEBT,
        json=[{"date": f"2026-02-{day:02d}", "hours": 4, "quality": 1.0} for day in range(1, 9)],
    )
    assert severe.status_code == 200
    assert severe.json()["debt"]["period_days"] == 7
    assert severe.json()["debt"]["debt_severity"] == "severe"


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
    """Sleep protocols depend on hours until the lion's bedtime; other goals are fixed."""
    monkeypatch.setattr(
        sleep_module,
        "_now",
        lambda: datetime(2026, 8, 8, hour, tzinfo=UTC),
    )
    result = AdvancedSleepCompatService().get_chronotype_protocol("lion", goal)
    assert result["protocol"] == expected


def test_debt_calculate_rejects_non_numeric_hours(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A non-numeric ``hours`` coerced with ``float()`` is a client error (400), not a 500."""
    grant_biometrics("test_user")
    r = client.post(
        _DEBT,
        json=[{"date": "2026-01-30", "hours": "not-a-number", "quality": 0.8}],
    )
    assert r.status_code == 400


def test_debt_calculate_rejects_null_quality(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A null ``quality`` raises TypeError inside ``float()``; it is a 400, not a 500."""
    grant_biometrics("test_user")
    r = client.post(
        _DEBT,
        json=[{"date": "2026-01-30", "hours": 6, "quality": None}],
    )
    assert r.status_code == 400


def test_sleep_history_requires_the_callers_explicit_choice(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A non-empty history requires consent before calculation or numeric validation."""
    user = "rest-night"
    headers = {"Authorization": f"Bearer {create_token(user, get_auth_secret())}"}
    grant_biometrics("other-night")
    other_purpose = client.post(
        "/api/v1/privacy/consent",
        headers=headers,
        json={"purpose": "PUR-PERSONALISE", "granted": True},
    )
    assert other_purpose.status_code == 200
    nights = [{"hours": 5, "quality": 0.8}]
    for history in (nights, [{"hours": "invalid"}], [{"note": "personal"}]):
        denied = client.post(_DEBT, json=history, headers=headers)
        assert denied.status_code == 403
        detail = denied.json()["detail"]
        assert detail["reason"] == "missing_grant"
        assert detail["purpose"] == "PUR-BIOMETRIC"
        assert detail["code"] == "privacy_choice_required"

    empty = client.post(_DEBT, json=[], headers=headers)
    assert empty.status_code == 200
    assert empty.json()["debt"]["period_days"] == 0
    grant_biometrics(user)
    result = client.post(_DEBT, json=nights, headers=headers)
    assert result.status_code == 200
    assert result.json()["debt"]["actual_hours"] == 4.0
    assert result.json()["debt"]["debt_hours"] == 4.0
    withdrawn = client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC", headers=headers)
    assert withdrawn.json() == {"withdrawn": True}
    refused = client.post(_DEBT, json=nights, headers=headers)
    assert refused.status_code == 403
    assert refused.json()["detail"]["reason"] == "withdrawn"
    assert client.post(_DEBT, json=[], headers=headers).json() == empty.json()

    grant_biometrics(user)
    fresh = client.post(_DEBT, json=[{"hours": "8", "quality": "1"}], headers=headers)
    assert fresh.status_code == 200
    assert fresh.json()["debt"]["period_days"] == 1
    assert fresh.json()["debt"]["debt_hours"] == 0.0
    assert fresh.json()["recovery_plan"] == []


def test_sleep_history_refuses_impossible_nights(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Return a stable client error without echoing invalid personal values."""
    grant_biometrics("test_user")
    for entry in (
        {"hours": -1},
        {"hours": 24.1},
        {"hours": False},
        {"hours": "NaN"},
        {"hours": 10**350},
        {"quality": "inf"},
        {"quality": True},
        {"quality": -0.1},
        {"quality": 1.1},
    ):
        reply = client.post(_DEBT, json=[entry])
        assert reply.status_code == 400, entry
        assert reply.json() == {"detail": "Sleep hours must be 0 to 24 and quality 0 to 1."}
    bounds = client.post(_DEBT, json=[{"hours": 0, "quality": 0}, {"hours": 24, "quality": 1}])
    assert bounds.status_code == 200
    assert bounds.json()["debt"]["actual_hours"] == 24.0
