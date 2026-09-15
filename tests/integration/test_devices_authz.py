# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Devices Authorisation (two-token BOLA regression)
"""Two-token authorisation tests for the device surfaces (R43).

Behind the global ``AuthMiddleware`` the native ``/api/v1/devices/*`` REST +
``/ws/devices`` WebSocket surfaces (over the ``DeviceOrchestrator`` singleton) and
the ``devicescompat`` ``/api/v1`` + ``/api/v3`` shim drove every device by id
with no caller identity: one authenticated account could read another's live
EEG/HR stream, enumerate their devices, and disconnect them (DoS). These tests
reproduce the cross-user boundary with two real bearer tokens and lock the
owner-scoped contract: a foreign device is indistinguishable from a missing one
and the owner is never affected by another account."""

from __future__ import annotations

import time
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import fluctara.api.v1.devices as native_mod
import fluctara.api.v1.devicescompat as compat_mod
import fluctara.ws.devices as ws_mod
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.orchestrator import DeviceConnection, DeviceOrchestrator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ALICE = create_token("alice", _AUTH_SECRET)
_MALLORY = create_token("mallory", _AUTH_SECRET)


@pytest.fixture
def app_client() -> TestClient:
    native_mod._manager = DeviceOrchestrator()
    ws_mod._manager = DeviceOrchestrator()
    compat_mod._devices.clear()
    compat_mod._streaming.clear()
    compat_mod._device_owner.clear()
    return TestClient(create_app())


def _auth(client: TestClient, token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ===========================================================================
# Catalog / synthetic-scan / synthetic-biosignal routes require identity
# ===========================================================================


class TestUnauthenticatedCompatRoutes:
    """The device catalogue, synthetic BLE/EEG scans and synthetic biosignal
    reads (`/data/current`, `/data/eeg`, `/data/hrv`, `/data/heart-rate`) plus
    `/calibrate` answered any caller — the biosignal routes handed EEG/PPG/HRV
    samples to an anonymous request. Each now takes `Depends(get_current_user_id)`;
    an anonymous call is refused before it returns anything."""

    ANON_ROUTES = [
        ("post", "/api/v1/devices/scan"),
        ("get", "/api/v3/devices/available"),
        ("get", "/api/v3/devices/eeg/supported"),
        ("get", "/api/v3/devices/ble/scan"),
        ("get", "/api/v3/devices/data/current"),
        ("get", "/api/v3/devices/data/eeg"),
        ("get", "/api/v3/devices/data/hrv"),
        ("get", "/api/v3/devices/data/heart-rate"),
        ("post", "/api/v3/devices/calibrate"),
        ("get", "/api/v3/devices/libraries/status"),
        ("get", "/api/v3/devices/serial-ports"),
    ]

    @pytest.mark.parametrize(("method", "path"), ANON_ROUTES)
    def test_anonymous_is_401(self, app_client: TestClient, method: str, path: str) -> None:
        kwargs: dict[str, Any] = {"json": {}} if method == "post" else {}
        assert app_client.request(method.upper(), path, **kwargs).status_code == 401

    @pytest.mark.parametrize(("method", "path"), ANON_ROUTES)
    def test_authenticated_is_200(self, app_client: TestClient, method: str, path: str) -> None:
        kwargs: dict[str, Any] = {"json": {}} if method == "post" else {}
        r = app_client.request(method.upper(), path, headers=_auth(app_client, _ALICE), **kwargs)
        assert r.status_code == 200


# ===========================================================================
# Native REST /api/v1/devices/*
# ===========================================================================


class TestNativeRestAuthz:
    def test_foreign_cannot_read_enumerate_or_disconnect(self, app_client: TestClient) -> None:
        client = app_client
        r = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "synthetic_eeg", "eeg_frequency_hz": 10.0},
            headers=_auth(client, _ALICE),
        )
        assert r.status_code == 200
        dev_id = r.json()["device_id"]
        time.sleep(0.4)

        # mallory sees neither the live stream nor the connection —
        # she gets the empty default, not alice's device blob
        r = client.get("/api/v1/devices/data", headers=_auth(client, _MALLORY))
        assert r.json() == {"eeg_channels": None, "hr_rr_ms": None, "timestamp": None}
        r = client.get("/api/v1/devices/status", headers=_auth(client, _MALLORY))
        assert r.json()["connections"] == {}
        # and cannot disconnect it — indistinguishable from a missing device
        r = client.post(
            "/api/v1/devices/disconnect",
            json={"device_id": dev_id},
            headers=_auth(client, _MALLORY),
        )
        assert r.status_code == 404

        # alice's own device survived and is visible to her
        r = client.get("/api/v1/devices/status", headers=_auth(client, _ALICE))
        assert dev_id in r.json()["connections"]
        r = client.get("/api/v1/devices/data", headers=_auth(client, _ALICE))
        assert r.json()["device_id"] == dev_id

    def test_owner_disconnects_own_device(self, app_client: TestClient) -> None:
        client = app_client
        r = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "synthetic_hr"},
            headers=_auth(client, _ALICE),
        )
        dev_id = r.json()["device_id"]
        r = client.post(
            "/api/v1/devices/disconnect",
            json={"device_id": dev_id},
            headers=_auth(client, _ALICE),
        )
        assert r.status_code == 200
        assert r.json()["status"] == "disconnected"

    def test_data_empty_default_for_owner_without_device(self, app_client: TestClient) -> None:
        client = app_client
        r = client.get("/api/v1/devices/data", headers=_auth(client, _MALLORY))
        assert r.status_code == 200
        assert r.json() == {"eeg_channels": None, "hr_rr_ms": None, "timestamp": None}

    def test_catalog_is_open_reference(self, app_client: TestClient) -> None:
        client = app_client
        r = client.get("/api/v1/devices/catalog", headers=_auth(client, _MALLORY))
        assert r.status_code == 200
        assert len(r.json()["devices"]) >= 6

    def test_connect_unknown_type_400(self, app_client: TestClient) -> None:
        client = app_client
        r = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "nope"},
            headers=_auth(client, _ALICE),
        )
        assert r.status_code == 400

    def test_connect_device_without_an_adapter_409(self, app_client: TestClient) -> None:
        client = app_client
        r = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "oura_ring", "discovery_device_id": "device_alpha"},
            headers=_auth(client, _ALICE),
        )
        assert r.status_code == 409
        assert "Oura Ring cannot be connected by this server (not_integrated)" in r.json()["detail"]
        assert "Needs an Oura API application" in r.json()["detail"]

    def test_catalog_projects_integration_truth(self, app_client: TestClient) -> None:
        client = app_client
        devices = client.get("/api/v1/devices/catalog", headers=_auth(client, _ALICE)).json()[
            "devices"
        ]
        by_type = {device["device_type"]: device for device in devices}
        assert by_type["muse_2"]["server_connectable"] is True
        assert by_type["whoop_band"]["integration"] == "not_integrated"

    def test_unauthenticated_401(self, app_client: TestClient) -> None:
        r = app_client.get("/api/v1/devices/status")
        assert r.status_code == 401


# ===========================================================================
# Native WebSocket /ws/devices
# ===========================================================================


class TestNativeWsAuthz:
    def test_status_and_disconnect_scoped(self, app_client: TestClient) -> None:
        client = app_client
        # alice connects a device on her socket
        with client.websocket_connect(f"/ws/devices?token={_ALICE}") as a_ws:
            a_ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
            resp = a_ws.receive_json()
            assert resp["type"] == "connected"
            alice_dev = resp["device_id"]

            # mallory's socket must not see or disconnect it
            with client.websocket_connect(f"/ws/devices?token={_MALLORY}") as m_ws:
                m_ws.send_json({"action": "status"})
                resp = m_ws.receive_json()
                assert resp["type"] == "status"
                assert alice_dev not in resp["connections"]

                m_ws.send_json({"action": "disconnect", "device_id": alice_dev})
                resp = m_ws.receive_json()
                assert resp["type"] == "error"

            # alice still holds her device
            a_ws.send_json({"action": "status"})
            resp = a_ws.receive_json()
            while resp["type"] != "status":
                resp = a_ws.receive_json()
            assert alice_dev in resp["connections"]

    def test_drain_only_forwards_own_devices(self, app_client: TestClient) -> None:
        client = app_client
        mgr = ws_mod._manager
        assert mgr is not None
        # a foreign (alice-owned) device present in the same manager
        info = DEVICE_CATALOG[DeviceType.SYNTHETIC_EEG]
        mgr._connections["alice_dev_ws"] = DeviceConnection(
            device_info=info, device_id="alice_dev_ws", owner="alice"
        )
        with client.websocket_connect(f"/ws/devices?token={_MALLORY}") as m_ws:
            m_ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
            resp = m_ws.receive_json()
            assert resp["type"] == "connected"
            mine = resp["device_id"]

            # broadcast several foreign samples into every listener's queue
            for _ in range(10):
                mgr._on_device_data(
                    "alice_dev_ws", {"eeg_channels": [[0.0] * 10], "hr_rr_ms": None}
                )
            time.sleep(0.3)

            seen: set[str] = set()
            for _ in range(15):
                resp = m_ws.receive_json()
                if resp["type"] == "eeg_data":
                    seen.add(resp["device_id"])
            assert mine in seen  # own stream forwarded (True branch)
            assert "alice_dev_ws" not in seen  # foreign stream filtered (False branch)

    def test_unauthenticated_socket_is_closed(self, app_client: TestClient) -> None:
        with (
            pytest.raises(WebSocketDisconnect),
            app_client.websocket_connect("/ws/devices") as ws,
        ):
            ws.receive_json()

    def test_owner_disconnects_own_and_drain_goes_idle(self, app_client: TestClient) -> None:
        client = app_client
        with client.websocket_connect(f"/ws/devices?token={_ALICE}") as ws:
            ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
            resp = ws.receive_json()
            assert resp["type"] == "connected"
            dev_id = resp["device_id"]

            ws.send_json({"action": "disconnect", "device_id": dev_id})
            found = False
            for _ in range(20):
                resp = ws.receive_json()
                if resp["type"] == "disconnected":
                    assert resp["device_id"] == dev_id
                    found = True
                    break
            assert found
            # the device is gone, so the drain's queue.get now times out (idle path)
            time.sleep(1.2)
            ws.send_json({"action": "status"})
            resp = ws.receive_json()
            while resp["type"] != "status":
                resp = ws.receive_json()
            assert resp["connections"] == {}

    def test_ws_second_connect_reuses_drain_task(self, app_client: TestClient) -> None:
        client = app_client
        with client.websocket_connect(f"/ws/devices?token={_ALICE}") as ws:
            ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
            resp = ws.receive_json()
            while resp["type"] != "connected":
                resp = ws.receive_json()
            # a second connect finds the drain task already running (skips creation)
            ws.send_json({"action": "connect", "device_type": "synthetic_hr"})
            resp = ws.receive_json()
            while resp["type"] != "connected":
                resp = ws.receive_json()
            assert resp["type"] == "connected"


# ===========================================================================
# devicescompat /api/v1 + /api/v3
# ===========================================================================


class TestCompatAuthz:
    def _connect_alice_eeg(self, client: TestClient) -> str:
        r = client.post(
            "/api/v3/devices/eeg/connect",
            json={"device_name": "Muse 2"},
            headers=_auth(client, _ALICE),
        )
        assert r.status_code == 200
        return cast("str", r.json()["device_id"])

    def test_foreign_cannot_enumerate_or_read(self, app_client: TestClient) -> None:
        client = app_client
        did = self._connect_alice_eeg(client)

        r = client.get("/api/v1/devices", headers=_auth(client, _MALLORY))
        assert r.json()["devices"] == []
        r = client.get(f"/api/v1/devices/{did}/data", headers=_auth(client, _MALLORY))
        assert r.status_code == 404
        r = client.get(f"/api/v1/devices/{did}/health", headers=_auth(client, _MALLORY))
        assert r.status_code == 404
        r = client.get("/api/v1/devices/dashboard", headers=_auth(client, _MALLORY))
        assert r.json()["total"] == 0
        r = client.get("/api/v1/devices/health", headers=_auth(client, _MALLORY))
        assert r.json()["devices"] == []
        r = client.get("/api/v1/devices/data/aggregated", headers=_auth(client, _MALLORY))
        assert r.json()["device_count"] == 0
        r = client.get("/api/v3/devices/status", headers=_auth(client, _MALLORY))
        assert r.json()["devices_total"] == 0

    def test_foreign_cannot_disconnect_or_stream(self, app_client: TestClient) -> None:
        client = app_client
        did = self._connect_alice_eeg(client)

        # by-id DoS is refused
        r = client.post(f"/api/v1/devices/{did}/disconnect", headers=_auth(client, _MALLORY))
        assert r.status_code == 404
        r = client.post(f"/api/v1/devices/{did}/stream/start", headers=_auth(client, _MALLORY))
        assert r.status_code == 404
        # mass disconnect only touches the caller's own (zero for mallory)
        r = client.post("/api/v3/devices/eeg/disconnect", json={}, headers=_auth(client, _MALLORY))
        assert r.json()["count"] == 0
        # naming alice's real id falls through to mallory's own set (still zero) —
        # a visible-but-unowned device is not disconnected by id
        r = client.post(
            "/api/v3/devices/eeg/disconnect",
            json={"device_id": did},
            headers=_auth(client, _MALLORY),
        )
        assert r.json()["count"] == 0
        r = client.post("/api/v3/devices/disconnect-all", headers=_auth(client, _MALLORY))
        assert r.json()["count"] == 0
        # a targeted stream on a foreign id is refused
        r = client.post(
            "/api/v3/devices/stream/start",
            json={"device_id": did},
            headers=_auth(client, _MALLORY),
        )
        assert r.status_code == 404

        # alice's device is untouched throughout
        r = client.get(f"/api/v1/devices/{did}/health", headers=_auth(client, _ALICE))
        assert r.json()["connected"] is True

    def test_connect_cannot_hijack_foreign_device(self, app_client: TestClient) -> None:
        client = app_client
        # alice registers a device by a well-known id
        r = client.post("/api/v1/devices/shared-id/connect", headers=_auth(client, _ALICE))
        assert r.status_code == 200
        client.post("/api/v1/devices/shared-id/disconnect", headers=_auth(client, _ALICE))
        # mallory cannot re-connect (i.e. seize) alice's id
        r = client.post("/api/v1/devices/shared-id/connect", headers=_auth(client, _MALLORY))
        assert r.status_code == 404
        r = client.get("/api/v1/devices", headers=_auth(client, _MALLORY))
        assert r.json()["devices"] == []

    def test_list_does_not_leak_foreign_user_id(self, app_client: TestClient) -> None:
        client = app_client
        client.post("/api/v1/devices/alice-headset/connect", headers=_auth(client, _ALICE))
        r = client.get("/api/v1/devices", headers=_auth(client, _MALLORY))
        assert all(d.get("user_id") != "alice" for d in r.json()["devices"])

    def test_owner_full_lifecycle(self, app_client: TestClient) -> None:
        client = app_client
        did = self._connect_alice_eeg(client)
        r = client.get("/api/v1/devices", headers=_auth(client, _ALICE))
        assert any(d["device_id"] == did for d in r.json()["devices"])
        r = client.post(
            "/api/v3/devices/stream/start",
            json={"device_id": did},
            headers=_auth(client, _ALICE),
        )
        assert r.json()["streaming"] is True
        r = client.post("/api/v3/devices/stream/stop", json={}, headers=_auth(client, _ALICE))
        assert r.json()["count"] == 1
        r = client.post(
            "/api/v3/devices/eeg/disconnect",
            json={"device_id": did},
            headers=_auth(client, _ALICE),
        )
        assert r.json()["device_id"] == did

    def test_ble_disconnect_scoped(self, app_client: TestClient) -> None:
        client = app_client
        r = client.post(
            "/api/v3/devices/ble/connect",
            json={"address": "AA:BB:CC:DD:EE:01"},
            headers=_auth(client, _ALICE),
        )
        did = r.json()["device_id"]
        # mallory's mass ble disconnect affects none of her own
        r = client.post("/api/v3/devices/ble/disconnect", json={}, headers=_auth(client, _MALLORY))
        assert r.json()["count"] == 0
        # alice's own by-id + mass paths work
        r = client.post(
            "/api/v3/devices/ble/disconnect",
            json={"device_id": did},
            headers=_auth(client, _ALICE),
        )
        assert r.json()["device_id"] == did

    def test_stream_stop_by_id_and_global_scoped(self, app_client: TestClient) -> None:
        client = app_client
        did = self._connect_alice_eeg(client)
        client.post(
            "/api/v3/devices/stream/start",
            json={"device_id": did},
            headers=_auth(client, _ALICE),
        )
        # mallory's global stop touches none of her own
        r = client.post("/api/v3/devices/stream/stop", json={}, headers=_auth(client, _MALLORY))
        assert r.json()["count"] == 0
        # foreign targeted stop is refused
        r = client.post(
            "/api/v3/devices/stream/stop",
            json={"device_id": did},
            headers=_auth(client, _MALLORY),
        )
        assert r.status_code == 404
        # alice can stop her own by id
        r = client.post(
            "/api/v3/devices/stream/stop",
            json={"device_id": did},
            headers=_auth(client, _ALICE),
        )
        assert r.json()["device_id"] == did

    def test_unauthenticated_401(self, app_client: TestClient) -> None:
        r = app_client.get("/api/v1/devices")
        assert r.status_code == 401


# ===========================================================================
# Physical connection through a discovered capability descriptor
# ===========================================================================


def _known_descriptor(catalogue_type: str = "muse_2") -> dict[str, Any]:
    """Return the known-device descriptor fixture bound to one catalogue type."""
    import json
    from pathlib import Path

    examples = json.loads(
        Path("tests/fixtures/capability_descriptor_v1_examples.json").read_text(encoding="utf-8")
    )
    descriptor = cast(dict[str, Any], examples["known"])
    descriptor["identity"]["catalogue_type"] = catalogue_type
    return descriptor


class TestPhysicalConnectThroughDescriptor:
    """The REST and WebSocket paths the app uses for a physical device, end to end."""

    def _grant_devices(self, client: TestClient, token: str) -> None:
        """Grant the connected-device purpose for one account."""
        response = client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-DEVICE", "granted": True},
            headers=_auth(client, token),
        )
        assert response.status_code == 200, response.text

    def test_rest_connects_a_discovered_device_with_an_unqualified_adapter(
        self, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from unittest.mock import MagicMock

        adapter = MagicMock()
        monkeypatch.setattr(
            "fluctara.devices.orchestrator.BrainFlowAdapter", MagicMock(return_value=adapter)
        )
        client = app_client
        recorded = client.post(
            "/api/v1/capabilities/devices", json=_known_descriptor(), headers=_auth(client, _ALICE)
        )
        assert recorded.status_code == 200, recorded.text
        self._grant_devices(client, _ALICE)

        missing = client.post(
            "/api/v1/devices/connect", json={"device_type": "muse_2"}, headers=_auth(client, _ALICE)
        )
        assert missing.status_code == 409
        assert "discovered capability descriptor" in missing.json()["detail"]
        unknown = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "muse_2", "discovery_device_id": "device_missing"},
            headers=_auth(client, _ALICE),
        )
        assert unknown.status_code == 404
        mismatch = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "muse_s", "discovery_device_id": "device_alpha"},
            headers=_auth(client, _ALICE),
        )
        assert mismatch.status_code == 409
        assert "does not match" in mismatch.json()["detail"]

        connected = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "muse_2", "discovery_device_id": "device_alpha"},
            headers=_auth(client, _ALICE),
        )
        assert connected.status_code == 200, connected.text
        body = connected.json()
        assert body["qualification"] == "adapter_implemented_unqualified"
        assert body["capability_device_id"] == "device_alpha"
        adapter.connect.assert_called_once()

    def test_rest_reports_an_adapter_failure_without_a_connection(
        self, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from unittest.mock import MagicMock

        adapter = MagicMock()
        adapter.connect.side_effect = RuntimeError("brainflow not installed")
        monkeypatch.setattr(
            "fluctara.devices.orchestrator.BrainFlowAdapter", MagicMock(return_value=adapter)
        )
        client = app_client
        client.post(
            "/api/v1/capabilities/devices", json=_known_descriptor(), headers=_auth(client, _ALICE)
        )
        self._grant_devices(client, _ALICE)
        failed = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "muse_2", "discovery_device_id": "device_alpha"},
            headers=_auth(client, _ALICE),
        )
        assert failed.status_code == 400
        assert failed.json()["detail"] == "brainflow not installed"
        assert client.get("/api/v1/devices/status", headers=_auth(client, _ALICE)).json() == {
            "connections": {}
        }

    def test_websocket_connects_a_discovered_device(
        self, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from unittest.mock import MagicMock

        monkeypatch.setattr(
            "fluctara.devices.orchestrator.BrainFlowAdapter", MagicMock(return_value=MagicMock())
        )
        client = app_client
        client.post(
            "/api/v1/capabilities/devices", json=_known_descriptor(), headers=_auth(client, _ALICE)
        )
        with client.websocket_connect(f"/ws/devices?token={_ALICE}") as ws:
            ws.send_json(
                {"action": "connect", "device_type": "muse_2", "discovery_device_id": "device_nope"}
            )
            assert ws.receive_json()["type"] == "error"
            ws.send_json(
                {
                    "action": "connect",
                    "device_type": "muse_2",
                    "discovery_device_id": "device_alpha",
                }
            )
            reply = ws.receive_json()
            assert reply["type"] == "connected"
            assert reply["qualification"] == "adapter_implemented_unqualified"
