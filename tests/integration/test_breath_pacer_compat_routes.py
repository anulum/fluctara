# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath Pacer Compatibility Tests
"""Focused coverage for standalone-compatible breath-pacer routes."""

from __future__ import annotations

import time
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.protocols.breath_pacer import INVALID_RR_ERROR
from fluctara.protocols.breath_pacer_compat import get_breath_pacer_compat_service
from fluctara.server import _AUTH_SECRET
from tests.unit._rr_series import rhythm


@pytest.fixture(autouse=True)
def _biometric_choice_given(grant_biometrics: Callable[[str], None]) -> None:
    """Exercise the pacer routes with a real grant for the authenticated test account."""
    grant_biometrics("test_user")


@pytest.fixture(autouse=True)
def _reset_breath_pacer_service() -> None:
    """Isolate each test: the compat service is a module-global singleton, so its
    sessions, tests and per-user resonance would otherwise leak between tests (and
    make branch coverage depend on execution order)."""
    service = get_breath_pacer_compat_service()
    service._sessions.clear()
    service._resonance_tests.clear()
    service._user_resonance_frequencies.clear()
    service._session_owner.clear()
    service._test_owner.clear()


def test_breath_pacer_coherence_level_thresholds() -> None:
    # Classify a known coherence value directly, independent of the HRV maths (which
    # differ between the Rust and pure-Python coherence back-ends) so the band
    # boundaries are asserted deterministically in any environment.
    service = get_breath_pacer_compat_service()
    assert service._get_coherence_level(0.90) == "excellent"
    assert service._get_coherence_level(0.75) == "high"
    assert service._get_coherence_level(0.55) == "medium"
    assert service._get_coherence_level(0.35) == "low"
    assert service._get_coherence_level(0.10) == "minimal"


def test_breath_pacer_status_patterns_and_recommendation(client: TestClient) -> None:
    status = client.get("/api/v2/breath-pacer/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["service"] == "breath_pacer"
    assert "resonance_frequency_detection" in status_data["features"]

    patterns = client.get("/api/v2/breath-pacer/patterns")
    assert patterns.status_code == 200
    patterns_data = patterns.json()
    assert patterns_data["count"] == 5
    assert set(patterns_data["patterns"]) == {
        "coherence",
        "box",
        "relaxation",
        "physiological_sigh",
        "resonance_test",
    }

    recommendation = client.get(
        "/api/v2/breath-pacer/recommend",
        params={"goal": "sleep support"},
    )
    assert recommendation.status_code == 200
    recommendation_data = recommendation.json()
    assert recommendation_data["recommended_pattern"]["id"] == "relaxation"
    assert recommendation_data["user_resonance_applied"] is False


def test_breath_pacer_session_lifecycle_and_personalised_resonance(client: TestClient) -> None:
    save_resonance = client.post(
        "/api/v2/breath-pacer/resonance/user/test_user",
        params={"frequency_hz": 0.08},
    )
    assert save_resonance.status_code == 200
    assert save_resonance.json()["status"] == "saved"

    start = client.post(
        "/api/v2/breath-pacer/session/start",
        params={"user_id": "test_user"},
        json={"pattern_id": "coherence", "duration_minutes": 5.0},
    )
    assert start.status_code == 200
    start_data = start.json()
    session_id = start_data["session_id"]
    assert start_data["pattern"]["frequency_hz"] == 0.08

    state = client.get(f"/api/v2/breath-pacer/session/{session_id}")
    assert state.status_code == 200
    state_data = state.json()
    assert state_data["is_active"] is True
    assert state_data["pattern_id"] == "coherence"

    hrv = client.post(
        f"/api/v2/breath-pacer/session/{session_id}/hrv",
        json={"rr_intervals": [810, 790, 820, 800, 805, 795, 815, 785, 825, 805]},
    )
    assert hrv.status_code == 200
    assert hrv.json()["sample_count"] == 1

    pause = client.post(f"/api/v2/breath-pacer/session/{session_id}/pause")
    assert pause.status_code == 200
    assert pause.json()["status"] == "paused"

    paused_state = client.get(f"/api/v2/breath-pacer/session/{session_id}")
    assert paused_state.status_code == 200
    assert paused_state.json()["is_paused"] is True

    resume = client.post(f"/api/v2/breath-pacer/session/{session_id}/resume")
    assert resume.status_code == 200
    assert resume.json()["status"] == "resumed"

    stop = client.post(f"/api/v2/breath-pacer/session/{session_id}/stop")
    assert stop.status_code == 200
    stop_data = stop.json()
    assert stop_data["session_id"] == session_id
    assert "coherence_average" in stop_data

    resonance = client.get("/api/v2/breath-pacer/resonance/user/test_user")
    assert resonance.status_code == 200
    assert resonance.json()["resonance_frequency_hz"] == 0.08


def test_breath_pacer_refuses_lists_longer_than_it_reads(client: TestClient) -> None:
    """The longest list that is allowed passes the model; one value more is a 422."""
    base = "/api/v2/breath-pacer"
    start = f"{base}/resonance/test/start"
    rates = {"test_duration_per_frequency_seconds": 1.0, "frequencies_to_test": [0.1] * 32}
    assert client.post(start, json=rates).status_code == 200
    rates["frequencies_to_test"] = [0.1] * 33
    refused = client.post(start, json=rates)
    assert (refused.status_code, refused.json()["detail"][0]["type"]) == (422, "too_long")
    beats = f"{base}/session/unknown/hrv"
    assert client.post(beats, json={"rr_intervals": [800.0] * 4096}).status_code != 422
    refused = client.post(beats, json={"rr_intervals": [800.0] * 4097})
    assert (refused.status_code, refused.json()["detail"][0]["type"]) == (422, "too_long")


def test_breath_pacer_custom_pattern_resonance_test_and_ws(
    app: FastAPI, client: TestClient
) -> None:
    custom = client.post(
        "/api/v2/breath-pacer/session/start",
        json={
            "duration_minutes": 2.0,
            "custom_inhale": 3.0,
            "custom_hold_in": 1.0,
            "custom_exhale": 4.0,
            "custom_hold_out": 1.0,
        },
    )
    assert custom.status_code == 200
    custom_data = custom.json()
    assert custom_data["pattern"]["id"] == "custom"

    resonance_start = client.post(
        "/api/v2/breath-pacer/resonance/test/start",
        params={"user_id": "test_user"},
        json={
            "test_duration_per_frequency_seconds": 0.01,
            "baseline_duration_seconds": 0.01,
            "frequencies_to_test": [0.07, 0.1],
        },
    )
    assert resonance_start.status_code == 200
    test_id = resonance_start.json()["test_id"]

    first = client.post(
        f"/api/v2/breath-pacer/resonance/test/{test_id}/hrv",
        json={"rr_intervals": [810, 790, 820, 800, 805, 795, 815, 785, 825, 805]},
    )
    assert first.status_code == 200

    second = client.post(
        f"/api/v2/breath-pacer/resonance/test/{test_id}/hrv",
        json={"rr_intervals": [800, 780, 810, 790, 795, 785, 805, 775, 815, 795]},
    )
    assert second.status_code == 200

    third = client.post(
        f"/api/v2/breath-pacer/resonance/test/{test_id}/hrv",
        json={"rr_intervals": [805, 785, 815, 795, 800, 790, 810, 780, 820, 800]},
    )
    assert third.status_code == 200

    resonance_state = client.get(f"/api/v2/breath-pacer/resonance/test/{test_id}")
    assert resonance_state.status_code == 200
    assert resonance_state.json()["phase"] in {"testing", "complete"}

    # The custom session above was created by the fixture caller (test_user); the
    # compat WS is owner-scoped, so it streams only to that same account.
    token = create_token("test_user", _AUTH_SECRET)
    with (
        TestClient(app) as test_client,
        test_client.websocket_connect(
            f"/api/v2/breath-pacer/ws/{custom_data['session_id']}?token={token}"
        ) as ws,
    ):
        message = ws.receive_json()
        assert message["type"] in {"phase_update", "session_complete"}
        if message["type"] == "phase_update":
            assert "phase" in message
            assert "coherence" in message


def test_breath_pacer_patterns_follow_their_sources(client: TestClient) -> None:
    """Cyclic sighing is two inhales, then its longest phase, an exhale; uncited ones are gone."""
    patterns = client.get("/api/v2/breath-pacer/patterns").json()["patterns"]
    sigh = patterns["physiological_sigh"]
    assert (sigh["inhale"], sigh["inhale2"], sigh["exhale"], sigh["hold_out"]) == (
        1.5,
        1.5,
        6.0,
        0.0,
    )
    assert sigh["phases"] == [["inhale", 1.5], ["inhale2", 1.5], ["exhale", 6.0]]
    assert sigh["timing_source"] == "self_paced"
    assert sigh["citation"].startswith("Balban MY")
    assert patterns["box"]["citation"] == sigh["citation"]
    for uncited in ("energizing", "vagal_toning"):
        assert client.get(f"/api/v2/breath-pacer/patterns/{uncited}").status_code == 404


def test_breath_pacer_unknown_pattern_is_404(client: TestClient) -> None:
    resp = client.get("/api/v2/breath-pacer/patterns/does-not-exist")
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"]


def test_breath_pacer_recommendation_covers_each_goal_branch(client: TestClient) -> None:
    cases = {
        "calm my panic": "physiological_sigh",
        "morning energy": "coherence",
        "focus at work": "box",
        "vagal recovery": "coherence",
        "something unlabelled": "coherence",
    }
    for goal, expected in cases.items():
        resp = client.get("/api/v2/breath-pacer/recommend", params={"goal": goal})
        assert resp.status_code == 200
        assert resp.json()["recommended_pattern"]["id"] == expected
    # Energy and vagal tone have no cited pattern; the reason says the default was chosen.
    energy = client.get("/api/v2/breath-pacer/recommend", params={"goal": "morning energy"})
    assert energy.json()["reason"].startswith("No pattern is matched to the goal")


def test_breath_pacer_recommendation_applies_own_stored_resonance(client: TestClient) -> None:
    client.post("/api/v2/breath-pacer/resonance/user/test_user", params={"frequency_hz": 0.09})
    resp = client.get(
        "/api/v2/breath-pacer/recommend",
        params={"goal": "focus", "user_id": "test_user"},
    )
    assert resp.status_code == 200
    assert resp.json()["user_resonance_applied"] is True


def test_breath_pacer_short_hrv_sample_yields_zero_coherence(client: TestClient) -> None:
    start = client.post(
        "/api/v2/breath-pacer/session/start",
        json={"pattern_id": "coherence", "duration_minutes": 5.0},
    )
    session_id = start.json()["session_id"]
    hrv = client.post(
        f"/api/v2/breath-pacer/session/{session_id}/hrv",
        json={"rr_intervals": [800, 810, 790]},
    )
    assert hrv.status_code == 200
    assert hrv.json()["coherence"] == 0.0


def test_breath_pacer_double_inhale_pattern_reports_phase(client: TestClient) -> None:
    start = client.post(
        "/api/v2/breath-pacer/session/start",
        json={"pattern_id": "physiological_sigh", "duration_minutes": 5.0},
    )
    session_id = start.json()["session_id"]
    state = client.get(f"/api/v2/breath-pacer/session/{session_id}")
    assert state.status_code == 200
    assert state.json()["is_active"] is True


def test_breath_pacer_stopped_session_reports_completed_summary(client: TestClient) -> None:
    start = client.post(
        "/api/v2/breath-pacer/session/start",
        json={"pattern_id": "coherence", "duration_minutes": 5.0},
    )
    session_id = start.json()["session_id"]
    client.post(f"/api/v2/breath-pacer/session/{session_id}/stop")
    state = client.get(f"/api/v2/breath-pacer/session/{session_id}")
    assert state.status_code == 200
    body = state.json()
    assert body["is_active"] is False
    assert body["is_complete"] is True


def test_breath_pacer_elapsed_session_completes_on_read(client: TestClient) -> None:
    start = client.post(
        "/api/v2/breath-pacer/session/start",
        json={"pattern_id": "coherence", "duration_minutes": 0.001},
    )
    session_id = start.json()["session_id"]
    time.sleep(0.08)
    state = client.get(f"/api/v2/breath-pacer/session/{session_id}")
    assert state.status_code == 200
    assert state.json()["is_complete"] is True


def test_breath_pacer_resonance_test_reports_testing_phase_pattern(client: TestClient) -> None:
    started = client.post(
        "/api/v2/breath-pacer/resonance/test/start",
        json={
            "test_duration_per_frequency_seconds": 60.0,
            "baseline_duration_seconds": 0.001,
            "frequencies_to_test": [0.08, 0.1],
        },
    )
    test_id = started.json()["test_id"]
    rr = [810, 790, 820, 800, 805, 795, 815, 785, 825, 805]
    # One HRV sample past the tiny baseline advances the test into TESTING.
    client.post(f"/api/v2/breath-pacer/resonance/test/{test_id}/hrv", json={"rr_intervals": rr})
    # A second sample lands mid-TESTING: the long per-frequency interval is not yet
    # complete, so the test stays on the current frequency.
    second = client.post(
        f"/api/v2/breath-pacer/resonance/test/{test_id}/hrv", json={"rr_intervals": rr}
    )
    assert second.status_code == 200
    assert second.json()["phase"] == "testing"
    state = client.get(f"/api/v2/breath-pacer/resonance/test/{test_id}")
    assert state.status_code == 200
    assert state.json()["phase"] == "testing"
    assert state.json()["current_pattern"] is not None


def test_breath_pacer_ws_without_token_is_rejected(app: FastAPI) -> None:
    with (
        pytest.raises(WebSocketDisconnect),
        TestClient(app) as test_client,
        test_client.websocket_connect("/api/v2/breath-pacer/ws/whatever") as ws,
    ):
        ws.receive_json()


def test_breath_pacer_ws_streams_session_complete_for_stopped_session(
    app: FastAPI, client: TestClient
) -> None:
    start = client.post(
        "/api/v2/breath-pacer/session/start",
        json={"pattern_id": "coherence", "duration_minutes": 5.0},
    )
    session_id = start.json()["session_id"]
    client.post(f"/api/v2/breath-pacer/session/{session_id}/stop")
    token = create_token("test_user", _AUTH_SECRET)
    with (
        TestClient(app) as test_client,
        test_client.websocket_connect(f"/api/v2/breath-pacer/ws/{session_id}?token={token}") as ws,
    ):
        message = ws.receive_json()
        assert message["type"] == "session_complete"


def test_breath_pacer_hrv_streams_into_a_rolling_window(client: TestClient) -> None:
    """Ten-beat chunks accumulate: scoring starts once the window spans 25 s."""
    start = client.post(
        "/api/v2/breath-pacer/session/start",
        json={"pattern_id": "coherence", "duration_minutes": 5.0},
    )
    session_id = start.json()["session_id"]
    stream = rhythm(120)
    bodies = [
        client.post(
            f"/api/v2/breath-pacer/session/{session_id}/hrv",
            json={"rr_intervals": stream[i : i + 10]},
        ).json()
        for i in range(0, 120, 10)
    ]
    assert [body["sample_count"] for body in bodies] == list(range(1, 13))
    assert [body["coherence"] for body in bodies[:2]] == [0.0, 0.0]
    assert all(body["coherence"] > 0.0 for body in bodies[2:])
    assert bodies[-1]["coherence"] > 0.6

    summary = client.post(f"/api/v2/breath-pacer/session/{session_id}/stop").json()
    assert summary["hrv_samples_collected"] == 12
    # Only the ten measured windows count; the two early zeros are not scores.
    measured = [body["coherence"] for body in bodies[2:]]
    assert summary["coherence_average"] == pytest.approx(sum(measured) / 10, abs=1e-3)


def test_breath_pacer_hrv_refuses_non_positive_intervals(client: TestClient) -> None:
    # Non-finite session configuration values are refused as finite_number errors (422).
    for bad_cfg in (
        {"pattern_id": "coherence", "duration_minutes": "NaN"},
        {"pattern_id": "coherence", "custom_inhale": "Infinity"},
    ):
        resp = client.post("/api/v2/breath-pacer/session/start", json=bad_cfg)
        assert resp.status_code == 422
        assert resp.json()["detail"][0]["type"] == "finite_number"
    start = client.post(
        "/api/v2/breath-pacer/session/start",
        json={"pattern_id": "coherence", "duration_minutes": 5.0},
    )
    session_id = start.json()["session_id"]
    refused = client.post(
        f"/api/v2/breath-pacer/session/{session_id}/hrv", json={"rr_intervals": [800, -5]}
    )
    assert refused.status_code == 400
    assert refused.json()["detail"] == INVALID_RR_ERROR
    accepted = client.post(
        f"/api/v2/breath-pacer/session/{session_id}/hrv", json={"rr_intervals": [800, 810]}
    )
    assert accepted.json()["sample_count"] == 1


def test_breath_pacer_resonance_refuses_non_positive_intervals(client: TestClient) -> None:
    started = client.post("/api/v2/breath-pacer/resonance/test/start", json={})
    test_id = started.json()["test_id"]
    refused = client.post(
        f"/api/v2/breath-pacer/resonance/test/{test_id}/hrv", json={"rr_intervals": [800, 0]}
    )
    assert refused.status_code == 400
    assert refused.json()["detail"] == INVALID_RR_ERROR


def test_breath_pacer_resonance_scores_each_step_from_its_own_beats(client: TestClient) -> None:
    """Baseline beats never score the first tested frequency: the window restarts."""
    started = client.post(
        "/api/v2/breath-pacer/resonance/test/start",
        json={
            "test_duration_per_frequency_seconds": 60.0,
            "baseline_duration_seconds": 0.001,
            "frequencies_to_test": [0.08, 0.1],
        },
    )
    test_id = started.json()["test_id"]
    stream = rhythm(60)
    url = f"/api/v2/breath-pacer/resonance/test/{test_id}/hrv"
    baseline = client.post(url, json={"rr_intervals": stream[:20]}).json()
    assert baseline["phase"] == "testing"
    # 20 s since the restart: too short, although 40 s of beats have arrived.
    early = client.post(url, json={"rr_intervals": stream[20:40]}).json()
    assert early["current_coherence"] == 0.0
    later = client.post(url, json={"rr_intervals": stream[40:60]}).json()
    assert later["current_coherence"] > 0.0
    state = client.get(f"/api/v2/breath-pacer/resonance/test/{test_id}").json()
    assert state["results_so_far"]["0.08"] == later["current_coherence"]


def test_breath_pacer_resonance_restarts_the_window_at_each_frequency(
    client: TestClient,
) -> None:
    """Beats breathed at one tested frequency never score the next one."""
    started = client.post(
        "/api/v2/breath-pacer/resonance/test/start",
        json={
            "test_duration_per_frequency_seconds": 0.01,
            "baseline_duration_seconds": 0.01,
            "frequencies_to_test": [0.08, 0.1],
        },
    )
    test_id = started.json()["test_id"]
    stream = rhythm(100)
    url = f"/api/v2/breath-pacer/resonance/test/{test_id}/hrv"
    time.sleep(0.02)
    assert client.post(url, json={"rr_intervals": stream[:40]}).json()["phase"] == "testing"
    time.sleep(0.02)
    first = client.post(url, json={"rr_intervals": stream[40:80]}).json()
    assert first["current_coherence"] > 0.0
    assert first["current_frequency_idx"] == 1
    # 20 s at the second frequency: too short, although 60 s of beats have arrived.
    second = client.post(url, json={"rr_intervals": stream[80:100]}).json()
    assert second["current_coherence"] == 0.0


def test_breath_pacer_resonance_flat_sweep_has_no_optimum(client: TestClient) -> None:
    """Windows without variation measure 0 everywhere: no frequency is optimal."""
    started = client.post(
        "/api/v2/breath-pacer/resonance/test/start",
        json={
            "test_duration_per_frequency_seconds": 0.01,
            "baseline_duration_seconds": 0.01,
            "frequencies_to_test": [0.08, 0.1],
        },
    )
    test_id = started.json()["test_id"]
    url = f"/api/v2/breath-pacer/resonance/test/{test_id}/hrv"
    body: dict[str, object] = {}
    for _ in range(3):
        time.sleep(0.02)
        body = client.post(url, json={"rr_intervals": [1000.0] * 40}).json()
    assert body["phase"] == "complete"
    assert body["optimal_frequency"] is None
    state = client.get(f"/api/v2/breath-pacer/resonance/test/{test_id}").json()
    assert state["results_so_far"] == {"0.08": 0.0, "0.1": 0.0}
