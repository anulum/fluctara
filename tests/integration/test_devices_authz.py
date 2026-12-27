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
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any, cast

import pytest
from brainflow.board_shim import BoardShim
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

import fluctara.api.v1.devices as native_mod
import fluctara.ws.devices as ws_mod
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.device_choices import device_choices
from tests.integration.device_stream_checks import assert_eeg_sample
from tests.unit._freeeeg32 import freeeeg32_port

pytestmark = pytest.mark.usefixtures("pro_members")

_ALICE = create_token("alice", _AUTH_SECRET)
_MALLORY = create_token("mallory", _AUTH_SECRET)


@pytest.fixture
def app_client() -> Iterator[TestClient]:
    """Let each interface create its normal manager and release all devices on exit.

    The suite restores both module references after the test.
    """
    native_mod._manager = None
    ws_mod._manager = None
    with closing(TestClient(create_app())) as client:
        try:
            yield client
        finally:
            for manager in (native_mod._manager, ws_mod._manager):
                if manager is not None:
                    for device_id in manager.status()["connections"]:
                        manager.disconnect(device_id)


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
        """An anonymous request is refused."""
        kwargs: dict[str, Any] = {"json": {}} if method == "post" else {}
        assert app_client.request(method.upper(), path, **kwargs).status_code == 401

    REFUSED = {
        "/api/v3/devices/data/current",
        "/api/v3/devices/data/eeg",
        "/api/v3/devices/data/hrv",
        "/api/v3/devices/data/heart-rate",
        "/api/v3/devices/calibrate",
        "/api/v3/devices/serial-ports",
    }

    @pytest.mark.parametrize(("method", "path"), ANON_ROUTES)
    def test_authenticated_is_answered(
        self, app_client: TestClient, method: str, path: str
    ) -> None:
        """An authenticated caller gets the listing or the 501 refusal, never samples."""
        kwargs: dict[str, Any] = {"json": {}} if method == "post" else {}
        r = app_client.request(method.upper(), path, headers=_auth(app_client, _ALICE), **kwargs)
        assert r.status_code == (501 if path in self.REFUSED else 200)


# ===========================================================================
# Native REST /api/v1/devices/*
# ===========================================================================


class TestNativeRestAuthz:
    """Native REST device routes confine devices to their owner."""

    def test_foreign_cannot_read_enumerate_or_disconnect(self, app_client: TestClient) -> None:
        """Another account can neither read, list nor disconnect the owner's device."""
        client = app_client
        r = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "synthetic_eeg", "eeg_frequency_hz": 10.0},
            headers=_auth(client, _ALICE),
        )
        assert r.status_code == 200
        dev_id = r.json()["device_id"]
        deadline = time.monotonic() + 120
        while True:
            sample = client.get("/api/v1/devices/data", headers=_auth(client, _ALICE))
            assert sample.status_code == 200
            if sample.json()["timestamp"] is not None:
                break
            assert time.monotonic() < deadline, "Alice has not received an EEG batch"
            time.sleep(0.02)
        assert_eeg_sample(sample.json(), dev_id)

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
        assert_eeg_sample(r.json(), dev_id)

    def test_owner_disconnects_own_device(self, app_client: TestClient) -> None:
        """The owner can disconnect their own device."""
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
        """An account without a device reads the empty default."""
        client = app_client
        r = client.get("/api/v1/devices/data", headers=_auth(client, _MALLORY))
        assert r.status_code == 200
        assert r.json() == {"eeg_channels": None, "hr_rr_ms": None, "timestamp": None}

    def test_catalog_is_open_reference(self, app_client: TestClient) -> None:
        """Any authenticated account can read the catalogue."""
        client = app_client
        r = client.get("/api/v1/devices/catalog", headers=_auth(client, _MALLORY))
        assert r.status_code == 200
        assert len(r.json()["devices"]) >= 6

    def test_connect_unknown_type_400(self, app_client: TestClient) -> None:
        """An unknown device type is 400."""
        client = app_client
        r = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "nope"},
            headers=_auth(client, _ALICE),
        )
        assert r.status_code == 400

    def test_connect_device_without_an_adapter_409(self, app_client: TestClient) -> None:
        """A device without a server adapter is refused with 409 and its requirement."""
        client = app_client
        r = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "garmin", "discovery_device_id": "device_alpha"},
            headers=_auth(client, _ALICE),
        )
        assert r.status_code == 409
        assert "Garmin cannot be connected by this server (not_integrated)" in r.json()["detail"]
        assert "Needs Garmin Health API partner approval" in r.json()["detail"]

    @pytest.mark.parametrize(
        ("kind", "provider"),
        [
            ("fitbit", "Google Health"),
            ("oura_ring", "Oura"),
            ("whoop_band", "WHOOP"),
            ("withings", "Withings"),
        ],
    )
    def test_cloud_import_is_not_a_live_connection(
        self, app_client: TestClient, kind: str, provider: str
    ) -> None:
        """The catalogue and direct connect refusal point to the same cloud import."""
        headers = _auth(app_client, _ALICE)
        response = app_client.get("/api/v1/devices/catalog", headers=headers)
        assert response.status_code == 200
        (device,) = [d for d in response.json()["devices"] if d["device_type"] == kind]
        assert device["integration"] == "adapter_implemented_unqualified"
        assert device["server_connectable"] is False
        (path,) = device["paths"]
        assert path["transport"] == "cloud_oauth"
        assert path["status"] == device["integration"]
        assert f"Settings → Integrations → {provider}" in path["requirement"]
        assert "OAuth consent" in path["requirement"]

        refused = app_client.post(
            "/api/v1/devices/connect",
            json={"device_type": kind, "discovery_device_id": "device_alpha"},
            headers=headers,
        )
        assert refused.status_code == 409
        assert path["requirement"] in refused.json()["detail"]

    def test_emotibit_refusal_matches_catalogue_on_rest_and_websocket(
        self, app_client: TestClient
    ) -> None:
        """The hold applies even when a user accepts unqualified hardware."""
        headers = _auth(app_client, _ALICE)
        response = app_client.get("/api/v1/devices/catalog", headers=headers)
        assert response.status_code == 200
        (entry,) = [d for d in response.json()["devices"] if d["device_type"] == "emotibit"]
        assert entry["integration"] == "not_integrated"
        assert entry["server_connectable"] is False
        (path,) = entry["paths"]
        assert path["transport"] == "brainflow_local"
        assert path["status"] == "not_integrated"
        assert "does not limit the size of an EmotiBit packet" in path["requirement"]
        expected = (
            "EmotiBit cannot be connected by this server (not_integrated). " + path["requirement"]
        )
        request = {
            "device_type": "emotibit",
            "discovery_device_id": "device_alpha",
            "allow_unqualified_device": True,
        }
        refusal = app_client.post("/api/v1/devices/connect", headers=headers, json=request)
        assert refusal.status_code == 409
        assert refusal.json()["detail"] == expected
        with app_client.websocket_connect(f"/ws/devices?token={_ALICE}") as ws:
            ws.send_json({"action": "connect", **request})
            assert ws.receive_json() == {"type": "error", "msg": expected}
            ws.send_json({"action": "status"})
            assert ws.receive_json()["connections"] == {}
        assert app_client.get("/api/v1/devices/status", headers=headers).json()["connections"] == {}

    def test_catalog_projects_integration_truth(self, app_client: TestClient) -> None:
        """The catalogue reports each device's integration and server connectability."""
        client = app_client
        devices = client.get("/api/v1/devices/catalog", headers=_auth(client, _ALICE)).json()[
            "devices"
        ]
        by_type = {device["device_type"]: device for device in devices}
        assert by_type["muse_2"]["server_connectable"] is True
        assert by_type["whoop_band"]["integration"] == "adapter_implemented_unqualified"
        assert by_type["whoop_band"]["server_connectable"] is False

    def test_unauthenticated_401(self, app_client: TestClient) -> None:
        """An anonymous status request is refused."""
        r = app_client.get("/api/v1/devices/status")
        assert r.status_code == 401


# ===========================================================================
# Native WebSocket /ws/devices
# ===========================================================================


def _connect_eeg(ws: WebSocketTestSession) -> str:
    """Start a synthetic source and return the ID assigned by the server."""
    ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
    reply = ws.receive_json()
    assert reply["type"] == "connected"
    device_id = reply["device_id"]
    assert isinstance(device_id, str) and device_id
    return device_id


def _require_eeg(ws: WebSocketTestSession, device_id: str, count: int) -> None:
    """Check every batch up to a status reply, including any queued before the request."""
    deadline = time.monotonic() + 120
    received = 0
    while received < count:
        ws.send_json({"action": "status"})
        while True:
            frame = ws.receive_json()
            assert time.monotonic() < deadline, f"received {received} of {count} EEG batches"
            if frame["type"] == "status":
                assert list(frame["connections"]) == [device_id]
                break
            assert frame["type"] == "eeg_data"
            assert_eeg_sample(frame, device_id)
            received += 1
        if received < count:
            time.sleep(0.05)


class TestNativeWsAuthz:
    """The device WebSocket confines status, control and data to the socket's account."""

    def test_status_and_disconnect_scoped(self, app_client: TestClient) -> None:
        """Another account's socket neither sees nor disconnects the owner's device."""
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
        """Two accounts stream at the same time and receive only their own batches."""
        with (
            app_client.websocket_connect(f"/ws/devices?token={_ALICE}") as alice,
            app_client.websocket_connect(f"/ws/devices?token={_MALLORY}") as mallory,
        ):
            first = _connect_eeg(alice)
            second = _connect_eeg(mallory)
            assert first != second
            _require_eeg(alice, first, 15)
            _require_eeg(mallory, second, 15)

    def test_drain_drops_samples_queued_before_disconnect(self, app_client: TestClient) -> None:
        """A second socket must discard readings queued while the first source was active."""
        url = f"/ws/devices?token={_ALICE}"
        with app_client.websocket_connect(url) as waiting:
            # Register this listener without starting its drain.
            waiting.send_json({"action": "status"})
            assert waiting.receive_json() == {"type": "status", "connections": {}}
            with app_client.websocket_connect(url) as source:
                old = _connect_eeg(source)
                # Both listeners belong to Alice. Only the source has started reading.
                _require_eeg(source, old, 1)
            waiting.send_json({"action": "status"})
            assert waiting.receive_json() == {"type": "status", "connections": {}}
            current = _connect_eeg(waiting)
            assert current != old
            _require_eeg(waiting, current, 1)

    def test_unauthenticated_socket_is_closed(self, app_client: TestClient) -> None:
        """A socket without a token is closed."""
        with (
            pytest.raises(WebSocketDisconnect),
            app_client.websocket_connect("/ws/devices") as ws,
        ):
            ws.receive_json()

    def test_owner_disconnects_own_and_drain_goes_idle(self, app_client: TestClient) -> None:
        """The owner's disconnect is confirmed and the drain goes idle."""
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
        """A second connect on one socket reuses the running drain task."""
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
    """The compat shim stores nothing, so no account can create what another could reach."""

    def test_refused_connects_leave_nothing_for_another_account(
        self, app_client: TestClient
    ) -> None:
        """Alice's refused connects leave Mallory with no device to list, read or stop."""
        client = app_client
        eeg = client.post(
            "/api/v3/devices/eeg/connect",
            json={"device_name": "Muse 2"},
            headers=_auth(client, _ALICE),
        )
        assert eeg.status_code == 501
        by_id = client.post("/api/v1/devices/dev_alice/connect", headers=_auth(client, _ALICE))
        assert by_id.status_code == 501
        for token in (_ALICE, _MALLORY):
            assert client.get("/api/v1/devices", headers=_auth(client, token)).json() == {
                "devices": []
            }
            assert (
                client.get(
                    "/api/v1/devices/dev_alice/data", headers=_auth(client, token)
                ).status_code
                == 404
            )
            assert (
                client.post(
                    "/api/v3/devices/stream/stop",
                    json={"device_id": "dev_alice"},
                    headers=_auth(client, token),
                ).status_code
                == 404
            )

    def test_unauthenticated_401(self, app_client: TestClient) -> None:
        """The compat device list refuses an anonymous caller."""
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


@pytest.fixture
def serial_endpoint() -> Iterator[tuple[str, BoardShim]]:
    """Observe the native FreeEEG32 session on a private serial endpoint."""
    with freeeeg32_port() as port:
        yield port.path, port.board


class TestPhysicalConnectThroughDescriptor:
    """The REST and WebSocket paths the app uses for a physical device, end to end."""

    @pytest.fixture(autouse=True, params=["memory", "file"])
    def _journal(self, request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[None]:
        """Run grants and withdrawals with both process-local and file-backed coordination."""
        with device_choices(":memory:" if request.param == "memory" else tmp_path / "rights.db"):
            yield

    def _grant_devices(self, client: TestClient, token: str) -> None:
        """Grant the connected-device purpose for one account."""
        response = client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-DEVICE", "granted": True},
            headers=_auth(client, token),
        )
        assert response.status_code == 200, response.text

    def _register(self, client: TestClient) -> None:
        """Publish a serial capability to the test account through discovery."""
        descriptor = _known_descriptor("freeeeg32")
        descriptor["permissions"][0]["scope"] = "serial sensor input"
        reply = client.post(
            "/api/v1/capabilities/devices", json=descriptor, headers=_auth(client, _ALICE)
        )
        assert reply.status_code == 200, reply.text

    def test_rest_connects_a_discovered_device_with_an_unqualified_adapter(
        self, app_client: TestClient, serial_endpoint: tuple[str, BoardShim]
    ) -> None:
        """A matching descriptor lets REST open and release a native unqualified board."""
        client = app_client
        port, board = serial_endpoint
        self._register(client)
        self._grant_devices(client, _ALICE)
        request = {"device_type": "freeeeg32", "serial_port": port}
        headers = _auth(client, _ALICE)
        route = "/api/v1/devices/connect"
        missing = client.post(route, json=request, headers=headers)
        assert missing.status_code == 409
        assert "discovered capability descriptor" in missing.json()["detail"]
        unknown = client.post(
            route, json={**request, "discovery_device_id": "device_missing"}, headers=headers
        )
        assert unknown.status_code == 404
        mismatch = client.post(
            route,
            json={"device_type": "muse_s", "discovery_device_id": "device_alpha"},
            headers=headers,
        )
        assert mismatch.status_code == 409
        assert "does not match" in mismatch.json()["detail"]
        assert not board.is_prepared()

        connected = client.post(
            route, json={**request, "discovery_device_id": "device_alpha"}, headers=headers
        )
        assert connected.status_code == 200, connected.text
        body = connected.json()
        assert body["qualification"] == "adapter_implemented_unqualified"
        assert body["capability_device_id"] == "device_alpha"
        assert board.is_prepared()
        stopped = client.post(
            "/api/v1/devices/disconnect", json={"device_id": body["device_id"]}, headers=headers
        )
        assert stopped.status_code == 200
        assert not board.is_prepared()

    def test_rest_reports_an_adapter_failure_without_a_connection(
        self, app_client: TestClient, tmp_path: Path
    ) -> None:
        """A missing serial endpoint produces a fixed 503 without creating a connection."""
        client = app_client
        self._register(client)
        self._grant_devices(client, _ALICE)
        failed = client.post(
            "/api/v1/devices/connect",
            json={
                "device_type": "freeeeg32",
                "discovery_device_id": "device_alpha",
                "serial_port": str(tmp_path / "missing"),
            },
            headers=_auth(client, _ALICE),
        )
        assert (failed.status_code, failed.json()) == (
            503,
            {"detail": "The device could not be connected right now. Please try again later."},
        )
        assert client.get("/api/v1/devices/status", headers=_auth(client, _ALICE)).json() == {
            "connections": {}
        }

    def test_websocket_connects_a_discovered_device(
        self,
        app_client: TestClient,
        tmp_path: Path,
        serial_endpoint: tuple[str, BoardShim],
    ) -> None:
        """WebSocket physical connect requires PUR-DEVICE and stops on withdrawal."""
        from fluctara.ws.auth import DEVICE_CHOICE_REQUIRED, device_choice_required_frame

        client = app_client
        port, board = serial_endpoint
        request = {
            "action": "connect",
            "device_type": "freeeeg32",
            "discovery_device_id": "device_alpha",
            "serial_port": port,
        }
        self._register(client)
        with client.websocket_connect(f"/ws/devices?token={_ALICE}") as ws:
            # Without PUR-DEVICE, physical connect is refused with privacy_choice_required.
            ws.send_json(request)
            assert ws.receive_json() == DEVICE_CHOICE_REQUIRED
            assert not board.is_prepared()

            # Grant PUR-DEVICE and verify unknown descriptor refusal + valid connect.
            self._grant_devices(client, _ALICE)
            # A text flag must never open a discovered device, even with consent.
            ws.send_json(
                {
                    **request,
                    "allow_unqualified_device": "false",
                }
            )
            assert ws.receive_json() == {
                "type": "error",
                "msg": "Invalid connection field: allow_unqualified_device",
            }
            assert not board.is_prepared()
            ws.send_json({**request, "discovery_device_id": "device_nope"})
            assert ws.receive_json()["type"] == "error"
            ws.send_json({**request, "serial_port": str(tmp_path / "missing")})
            assert ws.receive_json() == {
                "type": "error",
                "msg": "The device could not be connected right now. Please try again later.",
            }
            ws.send_json({"action": "status"})
            assert ws.receive_json()["connections"] == {}
            assert not board.is_prepared()
            ws.send_json(request)
            reply = ws.receive_json()
            assert reply["type"] == "connected"
            assert reply["qualification"] == "adapter_implemented_unqualified"
            assert reply["capability_device_id"] == "device_alpha"
            assert board.is_prepared()
            physical_id = reply["device_id"]

            # Connect a synthetic device on the same socket so withdrawal must spare it.
            ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
            syn_reply = ws.receive_json()
            while syn_reply["type"] != "connected":
                syn_reply = ws.receive_json()
            synthetic_id = syn_reply["device_id"]

            # Withdrawing PUR-DEVICE stops the WebSocket manager's physical connection only.
            withdrawn = client.post(
                "/api/v1/privacy/consent/withdraw/PUR-DEVICE",
                headers=_auth(client, _ALICE),
            )
            assert withdrawn.status_code == 200
            assert withdrawn.json() == {"withdrawn": True}
            assert not board.is_prepared()

            ws.send_json({"action": "status"})
            status_reply = ws.receive_json()
            while status_reply["type"] != "status":
                status_reply = ws.receive_json()
            assert physical_id not in status_reply["connections"]
            assert synthetic_id in status_reply["connections"]

            # Re-connecting a physical device after withdrawal reports the withdrawn reason.
            ws.send_json(request)
            refused_after = ws.receive_json()
            while refused_after["type"] == "eeg_data":
                refused_after = ws.receive_json()
            assert refused_after == device_choice_required_frame("withdrawn")
            assert refused_after["reason"] == "withdrawn"
            assert not board.is_prepared()
