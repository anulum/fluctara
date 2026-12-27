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
from dataclasses import replace
from pathlib import Path

import pytest
from brainflow.board_shim import BoardIds, BoardShim
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import devices as rest_devices
from fluctara.api.v1.privacy import biometric_choice_given, reset_rights_store
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.exg_montage import BrainFlowExgMontage
from fluctara.devices.neuro.brainflow_adapter import describe_brainflow_presets
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import ACCESS_COOKIE, create_token, get_auth_secret
from fluctara.ws import devices as socket_devices

pytestmark = pytest.mark.usefixtures("pro_members")

CYTON = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
BOARD = BoardIds.SYNTHETIC_BOARD.value
CONNECT = "/api/v1/devices/connect"
ACCOUNT = "montage-account"


@pytest.fixture
def client(app: FastAPI, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    """Use the real BrainFlow synthetic board where physical hardware would be opened."""
    monkeypatch.setenv("FLUCTARA_LOCAL_HARDWARE_ENABLED", "true")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "montage-rights.db"))
    reset_rights_store()
    BoardShim.disable_board_logger()
    info = replace(
        CYTON,
        board_id=BOARD,
        eeg_channels=tuple(BoardShim.get_eeg_channels(BOARD)),
        sample_rate=BoardShim.get_sampling_rate(BOARD),
    )
    managers = [
        DeviceOrchestrator(
            catalog={DeviceType.OPENBCI_CYTON: info},
            biometric_consent_checker=biometric_choice_given,
        )
        for _ in range(2)
    ]
    monkeypatch.setattr(rest_devices, "_manager", managers[0])
    monkeypatch.setattr(socket_devices, "_manager", managers[1])
    try:
        transport = TestClient(app)
        transport.headers.update(
            {"Authorization": f"Bearer {create_token(ACCOUNT, get_auth_secret())}"}
        )
        known = json.loads(
            Path("tests/fixtures/capability_descriptor_v1_examples.json").read_text(
                encoding="utf-8"
            )
        )["known"]
        known["identity"]["catalogue_type"] = "openbci_cyton"
        assert transport.post("/api/v1/capabilities/devices", json=known).is_success
        yield transport
    finally:
        for manager in managers:
            for device_id in manager.status(owner=ACCOUNT)["connections"]:
                manager.disconnect(device_id, owner=ACCOUNT)
        BoardShim.release_all_sessions()
        reset_rights_store()


def _grant(client: TestClient, purpose: str) -> None:
    response = client.post("/api/v1/privacy/consent", json={"purpose": purpose, "granted": True})
    assert response.is_success, response.text


def _body(row: int) -> dict[str, object]:
    return {
        "device_type": "openbci_cyton",
        "discovery_device_id": "device_alpha",
        "brainflow_exg_montage": [{"row": row, "modality": "ecg"}],
    }


def _latest_frame(client: TestClient, connection: str) -> SignalFrame:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        response = client.get("/api/v1/devices/data")
        assert response.is_success
        body = response.json()
        if body.get("device_id") == connection and body.get("frame"):
            frame = SignalFrame.model_validate(body["frame"])
            if frame.stream_id.count(":") == 1:
                return frame
        time.sleep(0.01)
    pytest.fail("BrainFlow did not deliver a default-preset frame for the connection")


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


def test_rest_montage_requires_consent_and_reconnect_returns_to_default(client: TestClient) -> None:
    """Exercise refusal, real frame relabelling, withdrawal and a fresh default connection."""
    row = BoardShim.get_eeg_channels(BOARD)[0]
    body = _body(row)
    response = client.post(CONNECT, json=body)
    assert response.status_code == 403
    assert response.json()["detail"]["purpose"] == "PUR-DEVICE"

    _grant(client, "PUR-DEVICE")
    response = client.post(CONNECT, json=body)
    assert response.status_code == 403
    assert response.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    assert "Privacy settings" in response.json()["detail"]["message"]
    assert client.get("/api/v1/devices/status").json()["connections"] == {}

    _grant(client, "PUR-BIOMETRIC")
    response = client.post(CONNECT, json=body)
    assert response.is_success, response.text
    device_id = response.json()["device_id"]
    frame = _latest_frame(client, device_id)
    assert any(channel.channel_id == f"ecg.channel.{row}" for channel in frame.channels)
    assert any(channel.measure_id == "eeg.potential" for channel in frame.channels)
    assert frame.sample_count > 0

    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").is_success
    assert client.get("/api/v1/devices/status").json()["connections"] == {}
    assert client.get("/api/v1/devices/data").json().get("frame") is None
    assert client.post(CONNECT, json=body).status_code == 403

    _grant(client, "PUR-BIOMETRIC")
    del body["brainflow_exg_montage"]
    response = client.post(CONNECT, json=body)
    assert response.is_success, response.text
    frame = _latest_frame(client, response.json()["device_id"])
    assert any(channel.channel_id == f"eeg.channel.{row}" for channel in frame.channels)
    assert all(channel.channel_id != f"ecg.channel.{row}" for channel in frame.channels)


@pytest.mark.parametrize(
    ("assignments", "status"),
    [
        ([], 422),
        ([{"row": True, "modality": "ecg"}], 422),
        ([{"row": 1, "modality": "ecg"}, {"row": 1, "modality": "emg"}], 422),
        ([{"row": 1, "modality": "ppg"}], 422),
        ([{"row": 0, "modality": "ecg"}], 400),
        ([{"preset": 2, "row": 1, "modality": "ecg"}], 400),
    ],
)
def test_rest_refuses_invalid_or_unavailable_assignments(
    client: TestClient, assignments: list[dict[str, object]], status: int
) -> None:
    """Reject invalid syntax and assignments outside shared descriptor rows without connecting."""
    _grant(client, "PUR-DEVICE")
    _grant(client, "PUR-BIOMETRIC")
    body = _body(1)
    body["brainflow_exg_montage"] = assignments
    response = client.post(CONNECT, json=body)
    assert response.status_code == status, response.text
    assert client.get("/api/v1/devices/status").json()["connections"] == {}


def test_socket_uses_the_same_montage_and_biometric_gate(client: TestClient) -> None:
    """Open and release a BrainFlow socket stream with the same assignment as REST."""
    row = BoardShim.get_eeg_channels(BOARD)[0]
    _grant(client, "PUR-DEVICE")
    access = create_token(ACCOUNT, get_auth_secret())
    with client.websocket_connect(
        "/ws/devices", headers={"cookie": f"{ACCESS_COOKIE}={access}"}
    ) as socket:
        socket.send_json({"action": "connect", **_body(row)})
        assert socket.receive_json()["purpose"] == "PUR-BIOMETRIC"
        _grant(client, "PUR-BIOMETRIC")
        body = _body(row)
        socket.send_json({"action": "connect", **body, "brainflow_exg_montage": [{"row": row}]})
        assert socket.receive_json()["msg"] == "Invalid BrainFlow ExG montage"
        socket.send_json({"action": "connect", **body})
        connected = socket.receive_json()
        assert connected["type"] == "connected"
        for _ in range(24):
            message = socket.receive_json()
            if message.get("frame"):
                frame = SignalFrame.model_validate(message["frame"])
                if frame.stream_id.count(":") == 1:
                    break
        else:
            pytest.fail("BrainFlow socket did not deliver a default-preset frame")
        assert any(channel.channel_id == f"ecg.channel.{row}" for channel in frame.channels)
        assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").is_success
        manager = socket_devices._manager
        assert manager is not None
        assert manager.status(owner=ACCOUNT)["connections"] == {}
