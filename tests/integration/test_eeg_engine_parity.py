# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Simulated EEG agrees on the Python floor and the engine
"""The simulated EEG session reads the same on both signal generators.

A simulated device is connected and a session started through the routes for targets
across every band; the snapshot's peak, dominant band, band powers and entrainment
must be equal whether the engine or the Python sum generates the signal. The import
fallback is checked on a fresh module copy.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import eeg_compat
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.unit._module_copy import fresh_copy

TARGETS = (2.0, 6.0, 10.0, 13.5, 20.0, 40.0)
COMPARED = ("peak_frequency_hz", "dominant_band", "band_powers", "entrainment_ratio")


def _snapshots(account: str) -> list[dict[str, Any]]:
    """Return the compared snapshot fields of a simulated session for each target."""
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(account, _AUTH_SECRET)}"
    connected = client.post("/api/v2/eeg/connect", json={"device_type": "simulated"})
    assert connected.status_code == 200, connected.text
    snapshots = []
    for target in TARGETS:
        started = client.post("/api/v2/eeg/session/start", json={"target_frequency": target})
        assert started.status_code == 200, started.text
        state = client.get("/api/v2/eeg/session/state").json()["state"]
        snapshots.append({key: state[key] for key in COMPARED})
        assert client.post("/api/v2/eeg/session/stop").status_code == 200
    return snapshots


def test_without_the_engine_the_signal_is_the_python_sum(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the engine absent the module source selects the Python signal generator."""
    without = fresh_copy(eeg_compat, monkeypatch, modules={"fluctara_engine": None})
    assert without._HAS_RUST is False


if eeg_compat._HAS_RUST:

    def test_both_generators_give_the_same_session_readings(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Every compared reading is identical for every target on both generators."""
        monkeypatch.setattr(eeg_compat, "_HAS_RUST", True)
        native = _snapshots("eeg-parity-native")
        monkeypatch.setattr(eeg_compat, "_HAS_RUST", False)
        floor = _snapshots("eeg-parity-python")
        assert floor == native
        assert {item["dominant_band"] for item in native} >= {"theta", "alpha", "beta"}
