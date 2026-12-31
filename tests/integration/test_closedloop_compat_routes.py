# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-Loop Compatibility Tests
"""Focused coverage for standalone-compatible closed-loop routes."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.usefixtures("pro_members")


def test_closedloop_routes_support_control_state_and_histories(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    status = client.get("/api/v2/closedloop/status")
    assert status.status_code == 200
    assert "state" in status.json()
    assert "parameters" in status.json()
    assert "metrics" in status.json()

    parameters = client.get("/api/v2/closedloop/parameters")
    assert parameters.status_code == 200
    assert "primary_frequency" in parameters.json()
    assert "amplitude" in parameters.json()
    assert "carrier_frequency" in parameters.json()

    rules = client.get("/api/v2/closedloop/rules")
    assert rules.status_code == 200
    rules_data = rules.json()
    assert isinstance(rules_data, list)
    assert len(rules_data) >= 5
    assert {"rule_id", "trigger_metric", "threshold"} <= set(rules_data[0])
    # Playback never gets louder on its own.
    assert "amplitude" not in {rule["parameter"] for rule in rules_data}

    denied = client.post("/api/v2/closedloop/start", json={"aggressiveness": 0.6})
    assert denied.status_code == 403
    assert denied.json()["detail"]["reason"] == "missing_grant"
    refused = client.post("/api/v2/closedloop/ingest", json={"heart_rate": 70})
    assert refused.status_code == 403
    assert refused.json()["detail"]["reason"] == "missing_grant"
    unchanged = client.get("/api/v2/closedloop/status").json()
    assert unchanged["state"] == status.json()["state"]
    assert unchanged["metrics"]["total_samples"] == status.json()["metrics"]["total_samples"]

    grant_biometrics("test_user")
    started = client.post(
        "/api/v2/closedloop/start",
        json={
            "aggressiveness": 0.6,
            "initial_frequency": 10.0,
            "initial_amplitude": 0.7,
            "verification_enabled": True,
        },
    )
    assert started.status_code == 200
    assert started.json()["success"] is True
    assert "calibrating" in started.json()["state"]

    for index in range(30):
        sample = client.post(
            "/api/v2/closedloop/ingest",
            json={
                "heart_rate": 72 + (index % 4),
                "hrv_rmssd": 40 + (index % 5),
                "hrv_sdnn": 48 + (index % 3),
                "coherence": 0.52,
                "source_device": "calibration_test",
            },
        )
        assert sample.status_code == 200

    adapted = client.post(
        "/api/v2/closedloop/ingest",
        json={
            "heart_rate": 96,
            "hrv_rmssd": 18.0,
            "hrv_sdnn": 22.0,
            "coherence": 0.24,
            "respiratory_rate": 15.0,
            "eeg_alpha": 0.18,
            "eeg_theta": 0.34,
            "eeg_beta": 0.41,
            "eeg_gamma": 0.08,
            "source_device": "stress_test",
        },
    )
    assert adapted.status_code == 200
    adapted_data = adapted.json()
    assert adapted_data["state"] == "running"
    assert adapted_data["signature"] is not None
    assert adapted_data["metrics"]["total_samples"] >= 31

    current_status = client.get("/api/v2/closedloop/status")
    assert current_status.status_code == 200
    status_data = current_status.json()
    assert status_data["metrics"]["total_samples"] >= 31

    adaptation_history = client.get("/api/v2/closedloop/history/adaptations", params={"limit": 5})
    assert adaptation_history.status_code == 200
    adaptation_items = adaptation_history.json()
    assert isinstance(adaptation_items, list)
    assert adaptation_items
    assert adaptation_items[-1]["rule_id"]
    assert adaptation_items[-1]["parameter"]
    parameter_name = adaptation_items[-1]["parameter"]
    assert status_data["parameters"][parameter_name] is not None

    signature_history = client.get("/api/v2/closedloop/history/signatures", params={"limit": 5})
    assert signature_history.status_code == 200
    signature_items = signature_history.json()
    assert isinstance(signature_items, list)
    assert signature_items
    assert "stress_level" in signature_items[-1]

    changed = client.post("/api/v2/closedloop/aggressiveness/0.7")
    assert changed.status_code == 200
    assert changed.json()["aggressiveness"] == 0.7

    invalid_low = client.post("/api/v2/closedloop/aggressiveness/0.05")
    assert invalid_low.status_code == 400
    invalid_high = client.post("/api/v2/closedloop/aggressiveness/1.5")
    assert invalid_high.status_code == 400

    stopped = client.post("/api/v2/closedloop/stop")
    assert stopped.status_code == 200
    assert stopped.json()["success"] is True
    assert stopped.json()["metrics"]["current_state"] == "idle"
