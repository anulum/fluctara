# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Device Routes
from __future__ import annotations

import json
import sys
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from types import CodeType
from typing import Any

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from sqlalchemy.orm import Session

import fluctara.api.v1.devices as devices_mod
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from tests.integration.device_stream_checks import assert_eeg_sample

pytestmark = pytest.mark.usefixtures("pro_members")

_FIXTURES = (
    Path(__file__).resolve().parents[1] / "fixtures" / "capability_descriptor_v1_examples.json"
)


@pytest.fixture(name="client")
def _device_client() -> Iterator[TestClient]:
    """Give each account a fresh route manager and release the HTTP transport."""
    devices_mod._manager = None
    with closing(TestClient(create_app())) as client:
        client.headers["Authorization"] = f"Bearer {create_token('test', _AUTH_SECRET)}"
        yield client


@pytest.fixture
def manager_holds() -> Iterator[list[CodeType]]:
    """Record successful entries into the production lock, including on request workers."""
    lock = devices_mod._MANAGER_LOCK
    holds: list[CodeType] = []

    def entered(code: CodeType, _offset: int, operation: object, receiver: object) -> None:
        if receiver is lock and operation is type(lock).__enter__:
            assert lock.locked()
            holds.append(code)

    monitor = sys.monitoring
    tool = next(number for number in (3, 4) if monitor.get_tool(number) is None)
    monitor.use_tool_id(tool, "device manager lock")
    try:
        monitor.register_callback(tool, monitor.events.C_RETURN, entered)
        for method in (devices_mod._lazy_manager, devices_mod.forget_device_biometrics):
            monitor.set_local_events(tool, method.__code__, monitor.events.CALL)
        yield holds
    finally:
        monitor.clear_tool_id(tool)
        monitor.free_tool_id(tool)


def _generated_sample(client: TestClient, device_id: str) -> dict[str, Any]:
    """Wait for this account's first populated public response."""
    deadline = time.monotonic() + 120
    while True:
        response = client.get("/api/v1/devices/data")
        assert response.status_code == 200
        sample: dict[str, Any] = response.json()
        if sample["timestamp"] is not None:
            assert_eeg_sample(sample, device_id)
            return sample
        assert time.monotonic() < deadline, "no generated sample within two minutes"
        time.sleep(0.02)


def test_get_catalog(client: TestClient) -> None:
    r = client.get("/api/v1/devices/catalog")
    assert r.status_code == 200
    devices = r.json()["devices"]
    assert len(devices) >= 6
    types = {d["device_type"] for d in devices}
    assert "synthetic_eeg" in types
    assert r.json()["authority"] == "catalogue_only"
    assert r.json()["negotiation_required_for_physical"] is True


def test_catalog_reference_covers_each_device_without_a_connection(client: TestClient) -> None:
    """Check the wire format, identities and read-only authority through the real route."""
    payload = client.get("/api/v1/devices/catalog").json()
    reference = payload["reference"]
    path = (
        Path(__file__).resolve().parents[2] / "schemas" / "fluctara.device-reference.v1.schema.json"
    )
    schema = json.loads(path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(reference)
    covered = [key for group in reference["profiles"] for key in group["devices"]]
    assert sorted(covered) == sorted(row["device_type"] for row in payload["devices"])
    assert set(covered) == {device.value for device in DeviceType}
    assert client.get("/api/v1/devices/status").json() == {"connections": {}}


def test_connect_synthetic_eeg(client: TestClient) -> None:
    # Before any sample arrives, /data returns the empty placeholder fields.
    empty = client.get("/api/v1/devices/data")
    assert empty.status_code == 200
    assert empty.json() == {"eeg_channels": None, "hr_rr_ms": None, "timestamp": None}

    r = client.post(
        "/api/v1/devices/connect",
        json={"device_type": "synthetic_eeg", "eeg_frequency_hz": 10.0},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "connected"
    assert "device_id" in r.json()
    assert r.json()["qualification"] == "simulated_unqualified"
    assert r.json()["capability_device_id"] is None
    device_id = r.json()["device_id"]
    try:
        first = _generated_sample(client, device_id)
        # The generator goes on, so the route answers with this sample or a later one.
        sample = client.get("/api/v1/devices/data")
        assert sample.status_code == 200
        assert_eeg_sample(sample.json(), device_id)
        assert sample.json()["timestamp"] >= first["timestamp"]
        assert len(sample.json()["eeg_channels"]) == len(first["eeg_channels"])
        status = client.get("/api/v1/devices/status")
        assert status.status_code == 200
        signals = status.json()["connections"][device_id]["recent_signals"]
        assert set(signals["eeg"]) == {"channels", "simulated", "remaining_ms"}
        assert signals["eeg"]["channels"] == len(first["eeg_channels"])
        assert signals["eeg"]["simulated"] is True
        assert 0 < signals["eeg"]["remaining_ms"] <= 4500
    finally:
        gone = client.post("/api/v1/devices/disconnect", json={"device_id": device_id})
    assert gone.json() == {"status": "disconnected"}
    assert client.get("/api/v1/devices/data").json() == empty.json()
    assert client.get("/api/v1/devices/status").json() == {"connections": {}}


def test_connect_unknown_device_returns_400(client: TestClient) -> None:
    r = client.post("/api/v1/devices/connect", json={"device_type": "nonexistent"})
    assert (r.status_code, r.json()) == (400, {"detail": "Unknown device type: nonexistent"})


def test_connect_unconnectable_device_keeps_the_catalogue_sentence(client: TestClient) -> None:
    """A cloud import has no live adapter and is refused before device discovery."""
    info = DEVICE_CATALOG[DeviceType.OURA_RING]
    assert not info.server_connectable
    response = client.post("/api/v1/devices/connect", json={"device_type": "oura_ring"})
    assert (response.status_code, response.json()) == (
        409,
        {"detail": str(DeviceNotIntegratedError(info))},
    )
    assert client.get("/api/v1/devices/status").json() == {"connections": {}}


def test_connect_physical_requires_consent_then_discovered_descriptor(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_LOCAL_HARDWARE_ENABLED", "0")
    reset_rights_store()
    r = client.post("/api/v1/devices/connect", json={"device_type": "muse_2"})
    assert r.status_code == 403
    assert r.json()["detail"]["reason"] == "missing_grant"

    get_rights_store().record_grant(
        "test",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        granted=True,
        decision_code="test.granted",
    )
    r = client.post("/api/v1/devices/connect", json={"device_type": "muse_2"})
    assert r.status_code == 409
    assert "discovered capability descriptor" in r.json()["detail"]

    # Unknown discovery_device_id returns 404.
    missing_desc = client.post(
        "/api/v1/devices/connect",
        json={"device_type": "muse_2", "discovery_device_id": "missing_device"},
    )
    assert missing_desc.status_code == 404
    assert missing_desc.json()["detail"] == "capability device not found"

    # Register a real muse_2 capability descriptor for this user.
    descriptor = json.loads(_FIXTURES.read_text(encoding="utf-8"))["known"]
    reg = client.post("/api/v1/capabilities/devices", json=descriptor)
    assert reg.status_code in {200, 201}

    # Mismatched catalogue device_type against the discovered descriptor returns 409.
    mismatch = client.post(
        "/api/v1/devices/connect",
        json={"device_type": "muse_s", "discovery_device_id": descriptor["descriptor_id"]},
    )
    assert mismatch.status_code == 409
    assert "does not match" in mismatch.json()["detail"]

    # Matching descriptor passes capability validation and reaches the local-hardware guard (409).
    local_only = client.post(
        "/api/v1/devices/connect",
        json={"device_type": "muse_2", "discovery_device_id": descriptor["descriptor_id"]},
    )
    assert local_only.status_code == 409
    assert "local" in local_only.json()["detail"].lower()
    reset_rights_store()


def test_disconnect_returns_200(client: TestClient) -> None:
    r = client.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    device_id = r.json()["device_id"]
    r = client.post("/api/v1/devices/disconnect", json={"device_id": device_id})
    assert r.status_code == 200
    assert r.json()["status"] == "disconnected"


def test_disconnect_bad_id_returns_404(client: TestClient) -> None:
    r = client.post("/api/v1/devices/disconnect", json={"device_id": "bad_id"})
    assert r.status_code == 404


def test_get_status(client: TestClient) -> None:
    r = client.get("/api/v1/devices/status")
    assert r.status_code == 200
    assert "connections" in r.json()


def test_lazy_manager_initialises_when_unset(
    client: TestClient, manager_holds: list[CodeType]
) -> None:
    """Both lookup and erasure must enter the same real lock before reading the manager."""
    erase = devices_mod.forget_device_biometrics
    lookup = devices_mod._lazy_manager.__code__
    with Session() as session:
        assert erase("test", session) == 0
    assert manager_holds == [erase.__code__]
    assert devices_mod._manager is None

    manager_holds.clear()
    assert client.get("/api/v1/devices/catalog").status_code == 200
    assert devices_mod._manager is not None
    assert manager_holds == [lookup]

    manager_holds.clear()
    assert devices_mod.disconnect_physical_devices("test") == 0
    assert manager_holds == [lookup]

    conn = client.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    assert conn.status_code == 200
    device_id = conn.json()["device_id"]
    try:
        cached = _generated_sample(client, device_id)
        manager_holds.clear()
        with Session() as session:
            assert erase("test", session) == 1
        assert manager_holds == [erase.__code__]
        # The generator remains active and can deliver a new sample after erasure.
        left = client.get("/api/v1/devices/data").json()["timestamp"]
        assert left is None or left > cached["timestamp"]
    finally:
        gone = client.post("/api/v1/devices/disconnect", json={"device_id": device_id})
        assert gone.status_code == 200


def test_connect_synthetic_hr_with_bpm(client: TestClient) -> None:
    r = client.post(
        "/api/v1/devices/connect",
        json={"device_type": "synthetic_hr", "hr_bpm": 65.0},
    )
    assert r.status_code == 200
    device_id = r.json()["device_id"]
    try:
        deadline = time.monotonic() + 120
        while True:
            status = client.get("/api/v1/devices/status")
            assert status.status_code == 200
            connection = status.json()["connections"][device_id]
            if connection["samples_received"]:
                break
            assert time.monotonic() < deadline, "no heart interval within two minutes"
            time.sleep(0.1)
        signal = connection["recent_signals"]["rr"]
        assert signal["channels"] == 1
        assert signal["simulated"] is True
        assert 0 < signal["remaining_ms"] <= 4500
    finally:
        gone = client.post("/api/v1/devices/disconnect", json={"device_id": device_id})
        assert gone.json() == {"status": "disconnected"}


def test_connect_manager_error_returns_400(client: TestClient) -> None:
    """A generator has no BrainFlow rows. Reject the montage without starting it."""
    response = client.post(
        "/api/v1/devices/connect",
        json={
            "device_type": "synthetic_eeg",
            "brainflow_exg_montage": [{"row": 1, "modality": "ecg"}],
        },
    )
    assert (response.status_code, response.json()) == (
        400,
        {"detail": "Unable to connect this device"},
    )
    assert client.get("/api/v1/devices/status").json() == {"connections": {}}
