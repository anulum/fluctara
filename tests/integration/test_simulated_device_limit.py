# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Number of simulated devices
"""An account runs eight simulated devices; one more waits for a free place."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.devices.catalog import DeviceType
from fluctara.devices.orchestrator import MAX_SIMULATED_PER_ACCOUNT, DeviceOrchestrator
from fluctara.platform.auth import create_token, get_auth_secret

REFUSAL = "Your account runs 8 simulated devices already. Disconnect one, then connect again."


@pytest.fixture
def signed_in(app: FastAPI) -> Iterator[TestClient]:
    """Sign in a new account and disconnect what it left connected."""
    client = TestClient(app)
    token = create_token(uuid.uuid4().hex, get_auth_secret())
    client.headers["Authorization"] = f"Bearer {token}"
    try:
        yield client
    finally:
        for device_id in client.get("/api/v1/devices/status").json()["connections"]:
            client.post("/api/v1/devices/disconnect", json={"device_id": device_id})


def test_the_ninth_simulated_device_waits_for_a_place(signed_in: TestClient) -> None:
    """Both kinds count together, and a disconnected device gives its place back."""
    kinds = ("synthetic_eeg", "synthetic_hr")
    ids = []
    for number in range(8):
        reply = signed_in.post("/api/v1/devices/connect", json={"device_type": kinds[number % 2]})
        assert reply.status_code == 200, reply.text
        ids.append(reply.json()["device_id"])
    refused = signed_in.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    assert (refused.status_code, refused.json()["detail"]) == (400, REFUSAL)
    assert signed_in.post("/api/v1/devices/disconnect", json={"device_id": ids[0]}).is_success
    again = signed_in.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    assert again.status_code == 200


def test_accounts_have_places_of_their_own_and_the_server_has_no_limit() -> None:
    """A connection without an owner is made by the server itself and is not counted."""
    manager = DeviceOrchestrator()
    connected = []
    try:
        for owner in ("alice", None):
            for _ in range(MAX_SIMULATED_PER_ACCOUNT):
                reply = manager.connect(DeviceType.SYNTHETIC_HR, owner=owner)
                connected.append(reply["device_id"])
        for owner in ("bob", None):
            reply = manager.connect(DeviceType.SYNTHETIC_HR, owner=owner)
            connected.append(reply["device_id"])
        with pytest.raises(ValueError, match="runs 8 simulated devices already"):
            manager.connect(DeviceType.SYNTHETIC_HR, owner="alice")
        assert len(manager.status(owner="alice")["connections"]) == MAX_SIMULATED_PER_ACCOUNT
    finally:
        for device_id in connected:
            manager.disconnect(device_id)


@pytest.mark.parametrize(
    "rate", [{"eeg_frequency_hz": 128.5}, {"hr_bpm": 300.5}, {"eeg_frequency_hz": 0.0}]
)
def test_a_rate_that_the_simulation_cannot_show_is_refused(
    signed_in: TestClient, rate: dict[str, float]
) -> None:
    """The limits of the two rates are part of the request model."""
    body = {"device_type": "synthetic_eeg", **rate}
    assert signed_in.post("/api/v1/devices/connect", json=body).status_code == 422
