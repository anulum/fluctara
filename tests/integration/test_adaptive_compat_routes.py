# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive Compatibility Tests
"""Focused coverage for standalone-compatible adaptive entrainment routes."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from fluctara.intelligence.adaptive_session_compat import (
    AdaptationDecision,
    AdaptiveSessionCompatibilityService,
    AdjustmentType,
)


def test_service_owner_none_uses_the_plain_key() -> None:
    """The R61 opt-in: a direct caller with owner=None keeps the legacy plain
    session key, so existing non-route callers are byte-unchanged."""
    svc = AdaptiveSessionCompatibilityService()
    svc.create_session(session_id="legacy", target_frequency=10.0, target_band="alpha")
    assert "legacy" in svc.sessions  # plain key, not owner-scoped
    assert svc.sessions["legacy"].owner is None
    assert svc.get_session_state("legacy")["session_id"] == "legacy"


def test_service_owner_scoping_isolates_the_same_session_id() -> None:
    """Two owners can hold the same client session_id without colliding; each
    owner reads only their own session, and a foreign owner sees nothing."""
    svc = AdaptiveSessionCompatibilityService()
    svc.create_session(session_id="dup", target_frequency=10.0, target_band="alpha", owner="alice")
    svc.create_session(session_id="dup", target_frequency=18.0, target_band="beta", owner="bob")
    assert svc.get_session_state("dup", owner="alice")["target_band"] == "alpha"
    assert svc.get_session_state("dup", owner="bob")["target_band"] == "beta"
    # a third owner who never created "dup" cannot resolve it.
    with pytest.raises(KeyError, match="Session dup not found"):
        svc.get_session_state("dup", owner="carol")


def test_apply_frequency_shift_resolves_the_owner_scoped_eeg_source() -> None:
    """A frequency-shift adaptation on an owner-scoped session must find the EEG
    source through the owner-namespaced key — the plain session_id would KeyError.
    This is the internal half of the isolation fix: the adaptation loop stays
    within the owner's namespace."""
    svc = AdaptiveSessionCompatibilityService()
    session = svc.create_session(
        session_id="fs", target_frequency=10.0, target_band="alpha", owner="alice"
    )
    decision = AdaptationDecision(
        timestamp=datetime.now(UTC),
        adjustment_type=AdjustmentType.FREQUENCY_SHIFT,
        parameters={"new_frequency": 9.5},
        confidence=0.76,
        reasoning="declining trend",
    )
    result = svc._apply_adaptation(session, decision)
    assert result["adjustment_type"] == "frequency_shift"
    assert session.current_frequency == 9.5
    assert session.current_state.value == "adapting"
    # the owner-scoped source (not a plain-key one) received the new frequency.
    assert svc.eeg_sources[svc._scoped("fs", "alice")]._entrainment_frequency == 9.5
    assert "fs" not in svc.eeg_sources  # never keyed by the bare session_id


def test_apply_hold_steady_marks_the_session_holding() -> None:
    """The non-frequency, non-intensity adaptation branch (hold-steady) leaves the
    parameters and folds the session into the HOLDING state."""
    svc = AdaptiveSessionCompatibilityService()
    session = svc.create_session(session_id="hs", target_frequency=10.0, target_band="alpha")
    decision = AdaptationDecision(
        timestamp=datetime.now(UTC),
        adjustment_type=AdjustmentType.HOLD_STEADY,
        parameters={"frequency": 10.0, "intensity": 0.5},
        confidence=0.7,
        reasoning="improving trend",
    )
    svc._apply_adaptation(session, decision)
    assert session.current_state.value == "holding"
    assert session.current_frequency == 10.0


def test_adaptive_routes_support_session_baseline_sampling_and_summary(client: TestClient) -> None:
    status = client.get("/api/v2/adaptive/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["service"] == "adaptive_entrainment"
    assert "adaptive_frequency" in status_data["features"]
    assert "moderate" in status_data["adaptation_modes"]

    bands = client.get("/api/v2/adaptive/frequency-bands")
    assert bands.status_code == 200
    bands_data = bands.json()
    assert bands_data["bands"]["alpha"]["low"] == 8.0
    assert bands_data["bands"]["alpha"]["high"] == 12.0
    assert bands_data["target_bands"]["relaxation"] == "alpha"

    created = client.post(
        "/api/v2/adaptive/session/create",
        json={
            "session_id": "adaptive-compat-1",
            "target_frequency": 10.0,
            "target_band": "alpha",
            "adaptation_mode": "moderate",
            "initial_intensity": 0.5,
        },
    )
    assert created.status_code == 200
    created_data = created.json()
    assert created_data["current_state"] == "not_started"
    assert created_data["target_band"] == "alpha"
    assert created_data["baseline_ready"] is False

    started = client.post("/api/v2/adaptive/session/adaptive-compat-1/start")
    assert started.status_code == 200
    assert started.json()["state"] == "ramping_up"

    baseline = client.post(
        "/api/v2/adaptive/session/adaptive-compat-1/baseline",
        json={"session_id": "adaptive-compat-1", "duration_seconds": 3},
    )
    assert baseline.status_code == 200
    baseline_data = baseline.json()
    assert baseline_data["baseline_set"] is True
    assert baseline_data["baseline_samples"] == 12
    assert baseline_data["average_powers"]["alpha"] > 0

    responsiveness = client.put(
        "/api/v2/adaptive/session/adaptive-compat-1/responsiveness",
        json={"session_id": "adaptive-compat-1", "level": 0.9},
    )
    assert responsiveness.status_code == 200
    assert responsiveness.json()["responsiveness"] == 0.9

    weak_sample = client.post(
        "/api/v2/adaptive/session/adaptive-compat-1/sample",
        json={
            "session_id": "adaptive-compat-1",
            "eeg_data": {
                "band_powers": {
                    "delta": 24.0,
                    "theta": 19.0,
                    "alpha": 11.0,
                    "smr": 8.0,
                    "beta": 13.0,
                    "gamma": 4.0,
                },
                "dominant_frequency": 7.6,
                "signal_quality": 0.96,
            },
        },
    )
    assert weak_sample.status_code == 200
    weak_data = weak_sample.json()
    assert weak_data["response"]["response_level"] in {"no_response", "weak", "moderate"}
    assert weak_data["adaptation"] is not None
    assert weak_data["adaptation"]["adjustment_type"] in {
        "intensity_increase",
        "frequency_shift",
        "hold_steady",
    }

    strong_sample = client.post(
        "/api/v2/adaptive/session/adaptive-compat-1/sample",
        json={
            "session_id": "adaptive-compat-1",
            "eeg_data": {
                "band_powers": {
                    "delta": 18.0,
                    "theta": 12.0,
                    "alpha": 39.0,
                    "smr": 9.0,
                    "beta": 11.0,
                    "gamma": 3.0,
                },
                "dominant_frequency": 10.1,
                "signal_quality": 0.98,
            },
        },
    )
    assert strong_sample.status_code == 200
    strong_data = strong_sample.json()
    assert strong_data["response"]["response_level"] in {"strong", "optimal"}
    assert strong_data["current_frequency"] >= 8.0

    state = client.get("/api/v2/adaptive/session/adaptive-compat-1/state")
    assert state.status_code == 200
    state_data = state.json()
    assert state_data["baseline_ready"] is True
    assert state_data["samples_processed"] == 2
    assert state_data["responsiveness"] == 0.9
    assert state_data["total_adaptations"] >= 1

    stopped = client.post("/api/v2/adaptive/session/adaptive-compat-1/stop")
    assert stopped.status_code == 200
    stopped_data = stopped.json()
    assert stopped_data["baseline_ready"] is True
    assert stopped_data["samples_processed"] == 2
    assert stopped_data["adaptation_history"]
    assert stopped_data["peak_response_level"] in {"moderate", "strong", "optimal"}


def test_adaptive_routes_validate_errors(client: TestClient) -> None:
    invalid = client.post(
        "/api/v2/adaptive/session/create",
        json={
            "session_id": "adaptive-invalid",
            "target_frequency": 10.0,
            "target_band": "bogus",
            "adaptation_mode": "moderate",
            "initial_intensity": 0.5,
        },
    )
    assert invalid.status_code == 400

    missing = client.get("/api/v2/adaptive/session/does-not-exist/state")
    assert missing.status_code == 404
