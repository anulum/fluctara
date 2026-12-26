# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS Closed-Loop Compatibility Tests
"""Focused coverage for standalone-compatible ARSIS closed-loop integration routes."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.closedloop import compat as clc
from fluctara.intelligence import arsis_closedloop_compat as arc

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(autouse=True)
def _bridge_owner(grant_biometrics: Callable[[str], None]) -> Iterator[None]:
    """Give this caller a choice and release the monitor even after a failed assertion."""
    grant_biometrics("test_user")
    try:
        yield
    finally:
        bridge = arc._bridges.pop("test_user", None)
        if bridge is not None:
            bridge.stop()
        loop = clc._orchestrators.pop("test_user", None)
        if loop is not None:
            loop.stop()


def test_arsis_closedloop_manual_apply_and_effectiveness_flow(client: TestClient) -> None:
    """Persist a manual adaptation and rating through authenticated closed-loop routes."""
    client.post("/api/v2/arsis-closedloop/stop")

    status = client.get("/api/v2/arsis-closedloop/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["enabled"] is False
    assert "closedloop_state" in status_data

    closedloop = client.post(
        "/api/v2/closedloop/start",
        json={
            "aggressiveness": 0.5,
            "initial_frequency": 10.0,
            "initial_amplitude": 0.7,
            "verification_enabled": True,
        },
    )
    assert closedloop.status_code == 200

    started = client.post(
        "/api/v2/arsis-closedloop/start",
        params={"session_id": "arsis_bridge_manual"},
    )
    assert started.status_code == 200
    assert started.json()["session_id"] == "arsis_bridge_manual"

    refused = client.post("/api/v2/arsis-closedloop/mode", json={"mode": "autopilot"})
    assert (refused.status_code, refused.json()) == (
        400,
        {"detail": "Invalid mode: autopilot. Valid modes: manual, semi_auto, full_auto"},
    )

    mode = client.post("/api/v2/arsis-closedloop/mode", json={"mode": "manual"})
    assert mode.status_code == 200
    assert mode.json()["mode"] == "manual"

    applied = client.post(
        "/api/v2/arsis-closedloop/apply",
        json={
            "goal": "focus",
            "protocol_name": "beta_focus",
            "frequency_hz": 18.0,
            "duration_minutes": 20,
            "confidence": 0.92,
        },
    )
    assert applied.status_code == 200
    applied_data = applied.json()
    assert applied_data["success"] is True
    assert applied_data["parameters"]["primary_frequency"] == 15.0
    assert applied_data["applied_updates"]["primary_frequency"] == 15.0
    assert applied_data["decisions"]

    effect = client.post("/api/v2/arsis-closedloop/effectiveness", json={"score": 0.88})
    assert effect.status_code == 200
    # The bridge response is authoritative for the recorded effectiveness; the
    # general /arsis/user/{id}/stats route is now token-scoped and no longer
    # exposes the bridge's internal automation user by path.
    assert effect.json()["average_effectiveness"] >= 0.88

    stopped = client.post("/api/v2/arsis-closedloop/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "stopped"


def test_arsis_closedloop_full_auto_applies_recommendation_from_biometrics(
    client: TestClient,
) -> None:
    """Apply a qualifying editorial recommendation from actual ingested stress samples."""
    client.post("/api/v2/arsis-closedloop/stop")
    started_loop = client.post(
        "/api/v2/closedloop/start",
        json={
            "aggressiveness": 0.6,
            "initial_frequency": 10.0,
            "initial_amplitude": 0.7,
            "verification_enabled": True,
        },
    )

    assert started_loop.status_code == 200
    assert started_loop.json()["success"] is True
    for index in range(30):
        sample = client.post(
            "/api/v2/closedloop/ingest",
            json={
                "heart_rate": 70 + (index % 3),
                "hrv_rmssd": 42.0 + (index % 4),
                "hrv_sdnn": 48.0 + (index % 2),
                "coherence": 0.55,
                "source_device": "arsis_bridge_calibration",
            },
        )
        assert sample.status_code == 200

    for _ in range(60):
        stressed = client.post(
            "/api/v2/closedloop/ingest",
            json={
                "heart_rate": 102.0,
                "hrv_rmssd": 8.0,
                "hrv_sdnn": 12.0,
                "coherence": 0.05,
                "eeg_alpha": 0.18,
                "eeg_theta": 0.32,
                "eeg_beta": 0.42,
                "source_device": "arsis_bridge_trigger",
            },
        )
        assert stressed.status_code == 200

    context = client.get("/api/v2/closedloop/status")
    assert context.status_code == 200
    signature = context.json()["signature"]
    assert signature["components"]["hrv_rmssd"] < 20.0
    assert signature["stress_level"] > 0.55
    assert signature["coherence_index"] < 0.3

    mode = client.post("/api/v2/arsis-closedloop/mode", json={"mode": "full_auto"})
    assert mode.status_code == 200

    started = client.post(
        "/api/v2/arsis-closedloop/start",
        params={"session_id": "arsis_bridge_auto"},
    )
    assert started.status_code == 200

    status_data = None
    for _ in range(40):
        time.sleep(0.05)
        status = client.get("/api/v2/arsis-closedloop/status")
        assert status.status_code == 200
        status_data = status.json()
        if status_data["adaptations_this_hour"] >= 1:
            break

    assert status_data is not None
    assert status_data["adaptations_this_hour"] >= 1
    assert status_data["last_adaptation"] is not None
    assert status_data["pending_recommendation"] is not None
    assert status_data["pending_recommendation"]["confidence"] >= 0.6
    assert status_data["last_result"]["automatic"] is True
    assert status_data["last_result"]["applied_updates"]
    assert (
        status_data["current_parameters"]["primary_frequency"] != 10.0
        or status_data["current_parameters"]["amplitude"] != 0.7
    )

    stopped = client.post("/api/v2/arsis-closedloop/stop")
    assert stopped.status_code == 200
