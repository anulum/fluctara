# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow ExG montage connections
"""Exercise per-connection ExG assignment with BrainFlow and real API consent."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from brainflow.board_shim import BoardShim
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import devices as rest_devices
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.exg_montage import BrainFlowExgMontage
from fluctara.devices.neuro.brainflow_adapter import describe_brainflow_presets
from fluctara.platform.auth import ACCESS_COOKIE, create_token, get_auth_secret
from fluctara.ws import devices as socket_devices
from tests.unit._freeeeg32 import FreeEEG32Port, freeeeg32_port

pytestmark = pytest.mark.usefixtures("pro_members")

CYTON = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
COUNTS = range(-16, 16)
CONNECT = "/api/v1/devices/connect"
ACCOUNT = "montage-account"


@pytest.fixture
def client(app: FastAPI, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    """Use an authenticated account with its own consent store."""
    monkeypatch.setenv("FLUCTARA_LOCAL_HARDWARE_ENABLED", "true")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "montage-rights.db"))
    reset_rights_store()
    transport = TestClient(app)
    try:
        transport.headers.update(
            {"Authorization": f"Bearer {create_token(ACCOUNT, get_auth_secret())}"}
        )
        yield transport
    finally:
        transport.close()
        reset_rights_store()


@pytest.fixture
def serial(client: TestClient) -> Iterator[FreeEEG32Port]:
    """Register a serial device and disconnect its sessions before releasing the port."""
    known = json.loads(
        Path("tests/fixtures/capability_descriptor_v1_examples.json").read_text(encoding="utf-8")
    )["known"]
    known["identity"]["catalogue_type"] = "freeeeg32"
    known["permissions"][0]["scope"] = "serial sensor input"
    assert client.post("/api/v1/capabilities/devices", json=known).is_success
    with freeeeg32_port() as port:
        try:
            yield port
        finally:
            rest_devices.disconnect_physical_devices(ACCOUNT)
            socket_devices.disconnect_physical_devices(ACCOUNT)


def _grant(client: TestClient, purpose: str) -> None:
    response = client.post("/api/v1/privacy/consent", json={"purpose": purpose, "granted": True})
    assert response.is_success, response.text


def _body(port: FreeEEG32Port) -> dict[str, object]:
    return {
        "device_type": "freeeeg32",
        "serial_port": port.path,
        "discovery_device_id": "device_alpha",
        "brainflow_exg_montage": [
            {"row": 1, "modality": "ecg"},
            {"row": 32, "modality": "emg"},
        ],
    }


def _latest_data(client: TestClient, connection: str) -> dict[str, Any]:
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        response = client.get("/api/v1/devices/data")
        assert response.is_success
        body = response.json()
        if body.get("device_id") == connection and body.get("frame"):
            return dict(body)
        time.sleep(0.01)
    pytest.fail("BrainFlow did not deliver the serial sample for the connection")


def _check_scan(data: dict[str, Any], *, configured: bool) -> None:
    """Check raw electrode order and the separate projections sent to clients."""
    frame = SignalFrame.model_validate(data["frame"])
    assert frame.source.simulated is False
    assert frame.stream_id == frame.source.source_id == "brainflow:freeeeg32"
    assert frame.sample_count == 1
    assert len(frame.channels) == 33
    assert frame.channels[-1].measure_id == "event.marker"
    labels = ["eeg"] * 32
    if configured:
        labels[0], labels[-1] = "ecg", "emg"
    for row, label in enumerate(labels, start=1):
        channel = frame.channels[row - 1]
        assert channel.channel_id == f"{label}.channel.{row}"
        assert channel.measure_id == f"{label}.potential"
        assert channel.unit_ucum == "uV"
    scale = 2.5 / 8 * 1e6 / (2**23 - 1)
    expected = [count * scale for count in COUNTS]
    assert frame.samples.values[:-1] == pytest.approx(expected)
    if configured:
        assert len(data["ecg_channels"]) == len(data["emg_channels"]) == 1
        assert data["ecg_channels"][0] == pytest.approx(expected[:1])
        assert data["emg_channels"][0] == pytest.approx(expected[-1:])
        expected = expected[1:-1]
    else:
        assert "ecg_channels" not in data and "emg_channels" not in data
    assert [values[0] for values in data["eeg_channels"]] == pytest.approx(expected)


def test_shared_cyton_rows_retain_audited_units_and_keep_their_order() -> None:
    """Relabel only one shared Cyton row and leave adjacent channels intact."""
    standard = describe_brainflow_presets(CYTON.board_id)[0]
    row = BoardShim.get_eeg_channels(CYTON.board_id)[0]
    montage = BrainFlowExgMontage.model_validate([{"row": row, "modality": "emg"}])
    configured = describe_brainflow_presets(CYTON.board_id, exg_montage=montage)[0]
    index = standard.row_indices.index(row)
    assert configured.row_indices == standard.row_indices
    assert configured.channels[index].channel_id == f"emg.channel.{row}"
    assert configured.channels[index].measure_id == "emg.potential"
    assert configured.channels[index].unit_ucum == standard.channels[index].unit_ucum == "uV"
    assert configured.channels[index].body_site is None
    assert configured.channels[index + 1 :] == standard.channels[index + 1 :]


def test_rest_montage_requires_consent_and_reconnect_returns_to_default(
    client: TestClient, serial: FreeEEG32Port
) -> None:
    """Exercise refusal, real frame relabelling, withdrawal and a fresh default connection."""
    body = _body(serial)
    response = client.post(CONNECT, json=body)
    assert response.status_code == 403
    assert response.json()["detail"]["purpose"] == "PUR-DEVICE"
    assert not serial.board.is_prepared()

    _grant(client, "PUR-DEVICE")
    response = client.post(CONNECT, json=body)
    assert response.status_code == 403
    assert response.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    assert "Privacy settings" in response.json()["detail"]["message"]
    assert client.get("/api/v1/devices/status").json()["connections"] == {}
    assert not serial.board.is_prepared()

    _grant(client, "PUR-BIOMETRIC")
    response = client.post(CONNECT, json=body)
    assert response.is_success, response.text
    device_id = response.json()["device_id"]
    assert serial.board.is_prepared()
    serial.send([COUNTS])
    _check_scan(_latest_data(client, device_id), configured=True)

    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").is_success
    assert client.get("/api/v1/devices/status").json()["connections"] == {}
    assert not serial.board.is_prepared()
    assert client.get("/api/v1/devices/data").json().get("frame") is None
    assert client.post(CONNECT, json=body).status_code == 403

    _grant(client, "PUR-BIOMETRIC")
    del body["brainflow_exg_montage"]
    response = client.post(CONNECT, json=body)
    assert response.is_success, response.text
    fresh = response.json()["device_id"]
    assert fresh != device_id
    assert serial.board.is_prepared()
    serial.send([COUNTS])
    _check_scan(_latest_data(client, fresh), configured=False)
    assert client.post("/api/v1/devices/disconnect", json={"device_id": fresh}).is_success
    assert not serial.board.is_prepared()


@pytest.mark.parametrize(
    ("assignments", "status"),
    [
        ([], 422),
        ([{"row": True, "modality": "ecg"}], 422),
        ([{"row": 1, "modality": "ecg"}, {"row": 1, "modality": "emg"}], 422),
        ([{"row": 1, "modality": "ppg"}], 422),
        ([{"row": 0, "modality": "ecg"}], 400),
        ([{"row": 1, "modality": "eog"}], 400),
        ([{"preset": 2, "row": 1, "modality": "ecg"}], 400),
    ],
)
def test_rest_refuses_invalid_or_unavailable_assignments(
    client: TestClient, serial: FreeEEG32Port, assignments: list[dict[str, object]], status: int
) -> None:
    """Reject invalid syntax and assignments outside shared descriptor rows without connecting."""
    _grant(client, "PUR-DEVICE")
    _grant(client, "PUR-BIOMETRIC")
    body = _body(serial)
    body["brainflow_exg_montage"] = assignments
    response = client.post(CONNECT, json=body)
    assert response.status_code == status, response.text
    assert client.get("/api/v1/devices/status").json()["connections"] == {}
    assert not serial.board.is_prepared()


def test_socket_uses_the_same_montage_and_biometric_gate(
    client: TestClient, serial: FreeEEG32Port
) -> None:
    """Open and release a BrainFlow socket stream with the same assignment as REST."""
    body = _body(serial)
    _grant(client, "PUR-DEVICE")
    access = create_token(ACCOUNT, get_auth_secret())
    with client.websocket_connect(
        "/ws/devices", headers={"cookie": f"{ACCESS_COOKIE}={access}"}
    ) as socket:
        socket.send_json({"action": "connect", **body})
        assert socket.receive_json()["purpose"] == "PUR-BIOMETRIC"
        assert not serial.board.is_prepared()
        _grant(client, "PUR-BIOMETRIC")
        socket.send_json({"action": "connect", **body, "brainflow_exg_montage": [{"row": 1}]})
        assert socket.receive_json()["msg"] == "Invalid BrainFlow ExG montage"
        assert not serial.board.is_prepared()
        socket.send_json({"action": "connect", **body})
        connected = socket.receive_json()
        assert connected["type"] == "connected"
        assert serial.board.is_prepared()
        serial.send([COUNTS])
        message = socket.receive_json()
        assert message["type"] == "eeg_data"
        assert message["device_id"] == connected["device_id"]
        _check_scan(message, configured=True)
        assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").is_success
        assert not serial.board.is_prepared()
        socket.send_json({"action": "status"})
        assert socket.receive_json() == {"type": "status", "connections": {}}
