# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive Compatibility Tests
"""Focused coverage for standalone-compatible adaptive entrainment routes."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.intelligence.adaptive_session_compat import (
    AdaptationDecision,
    AdaptiveSessionCompatibilityService,
    AdaptiveSessionNotFoundError,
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
    with pytest.raises(AdaptiveSessionNotFoundError) as missing:
        svc.get_session_state("dup", owner="carol")
    # A KeyError subclass whose text is the plain sentence, without KeyError quoting.
    assert isinstance(missing.value, KeyError)
    assert str(missing.value) == "Session dup not found"
    assert str(AdaptiveSessionNotFoundError()) == "adaptive session not found"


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


def test_adaptive_routes_support_session_baseline_sampling_and_summary(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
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

    path = "/api/v2/adaptive/session/adaptive-compat-1"
    eeg = {"band_powers": {"alpha": 20.0, "beta": 10.0}}
    for operation, body in (("baseline", {"eeg_samples": [eeg]}), ("sample", {"eeg_data": eeg})):
        refused = client.post(f"{path}/{operation}", json=body)
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"
    unchanged = client.get(path + "/state").json()
    assert unchanged["baseline_ready"] is False
    assert unchanged["samples_processed"] == 0

    # A simulated baseline is available without a biometric choice.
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

    grant_biometrics("test_user")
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
    assert (invalid.status_code, invalid.json()) == (
        400,
        {"detail": "Unsupported target band: bogus"},
    )

    missing = client.get("/api/v2/adaptive/session/does-not-exist/state")
    assert (missing.status_code, missing.json()) == (
        404,
        {"detail": "Adaptive session not found."},
    )


@pytest.fixture
def refusal_client(client: TestClient) -> Iterator[TestClient]:
    """Observe real application 500 bodies without re-raising their server faults."""
    caller = TestClient(client.app, headers=dict(client.headers), raise_server_exceptions=False)
    try:
        yield caller
    finally:
        caller.close()


def test_adaptive_route_keeps_an_unrelated_key_error_a_server_fault(
    refusal_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a missing session reads as 404; any other KeyError is a programming error."""

    class _BrokenService:
        def get_session_state(self, session_id: str, owner: str | None = None) -> None:
            raise KeyError("internal-lookup-marker")

    monkeypatch.setattr("fluctara.api.v1.adaptivecompat._service", _BrokenService)
    response = refusal_client.get("/api/v2/adaptive/session/any/state")
    assert response.status_code == 500
    assert "internal-lookup-marker" not in response.text
    assert "Adaptive session not found." not in response.text


@pytest.mark.parametrize("operation,field", [("sample", "eeg_data"), ("baseline", "eeg_samples")])
@pytest.mark.parametrize(
    "malformed",
    [
        {"band_powers": 5},
        {"band_powers": {"alpha": "private-eeg-marker"}},
        {"band_powers": [["alpha", 1], ["broken"]]},
        {"dominant_frequency": []},
        {"dominant_frequency": "NaN"},
        {"signal_quality": "-Infinity"},
        {"band_powers": {"alpha": "1e999"}},
        {"band_powers": {"alpha": 1e308, "beta": 1e308}},
        {"dominant_frequency": 10**400},
    ],
)
def test_adaptive_http_refuses_malformed_eeg_without_mutation(
    refusal_client: TestClient,
    operation: str,
    field: str,
    malformed: dict[str, object],
    grant_biometrics: Callable[[str], None],
) -> None:
    """Refuse structural, numeric and nonfinite samples before any stored state changes."""
    grant_biometrics("test_user")
    caller = refusal_client
    base = "/api/v2/adaptive/session"
    identity = "refusal-" + uuid4().hex
    assert (
        caller.post(
            base + "/create",
            json={"session_id": identity, "target_frequency": 10, "target_band": "alpha"},
        ).status_code
        == 200
    )
    assert caller.post(base + f"/{identity}/start").status_code == 200
    valid = {"band_powers": {"alpha": "20", "beta": 10}, "signal_quality": "0.95"}
    assert (
        caller.post(base + f"/{identity}/baseline", json={"eeg_samples": [valid]}).status_code
        == 200
    )
    before = caller.get(base + f"/{identity}/state").json()
    body = {field: [valid, malformed] if operation == "baseline" else malformed}
    result = caller.post(base + f"/{identity}/{operation}", json=body)
    assert result.status_code == 400, result.text
    assert result.json() == {"detail": "EEG sample values must be finite numbers."}
    after = caller.get(base + f"/{identity}/state").json()
    assert {key: value for key, value in after.items() if key != "duration_seconds"} == {
        key: value for key, value in before.items() if key != "duration_seconds"
    }
    repaired = caller.post(
        base + f"/{identity}/{operation}",
        json={field: [valid] if operation == "baseline" else valid},
    )
    assert repaired.status_code == 200, repaired.text


def test_adaptive_http_preserves_authored_band_refusal_and_default_samples(
    client: TestClient,
    grant_biometrics: Callable[[str], None],
) -> None:
    """Keep intentional domain text and the simulator's empty/all-zero sample semantics."""
    base = "/api/v2/adaptive"
    assert client.get(base + "/status").status_code == 200
    assert client.get(base + "/frequency-bands").status_code == 200
    refused = client.post(
        base + "/session/create",
        json={"session_id": uuid4().hex, "target_frequency": 10, "target_band": "bogus"},
    )
    assert refused.status_code == 400
    assert refused.json() == {"detail": "Unsupported target band: bogus"}
    identity = uuid4().hex
    assert (
        client.post(
            base + "/session/create",
            json={"session_id": identity, "target_frequency": 10, "target_band": "alpha"},
        ).status_code
        == 200
    )
    grant_biometrics("test_user")
    for sample in [{}, {"alpha": 0}, {"band_powers": {"alpha": -1}, "signal_quality": 2}]:
        response = client.post(base + f"/session/{identity}/sample", json={"eeg_data": sample})
        assert response.status_code == 200, response.text
