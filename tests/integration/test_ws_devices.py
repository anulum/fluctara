# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Devices

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

import fluctara.ws.devices as ws_devices_mod
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import DEVICE_CONNECT_UNAVAILABLE, DeviceNotIntegratedError
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _token
    ws_devices_mod._manager = DeviceOrchestrator()
    c = TestClient(create_app())
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_connect_and_status() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "connections" in resp


def test_ws_stream_receives_eeg_data() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
        resp = ws.receive_json()
        assert resp["type"] == "connected"
        device_id = resp["device_id"]

        time.sleep(0.4)

        ws.send_json({"action": "disconnect", "device_id": device_id})
        resp = ws.receive_json()
        assert resp["type"] in ("eeg_data", "disconnected")


def test_ws_disconnect() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
        resp = ws.receive_json()
        device_id = resp["device_id"]

        ws.send_json({"action": "disconnect", "device_id": device_id})
        found_disconnect = False
        for _ in range(10):
            resp = ws.receive_json()
            if resp["type"] == "disconnected":
                found_disconnect = True
                break
        assert found_disconnect


def _control_reply(ws: WebSocketTestSession) -> dict[str, Any]:
    """Read the next control reply while the connected source keeps producing samples."""
    for _ in range(100):
        frame: dict[str, Any] = ws.receive_json()
        if frame["type"] != "eeg_data":
            return frame
    raise AssertionError("No device control response among 100 frames")


def test_malformed_messages_preserve_the_live_device() -> None:
    """Refuse invalid frames without disconnecting the account's active stream."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
        device_id = _control_reply(ws)["device_id"]
        payload: Mapping[str, object]
        for payload in (
            {"action": []},
            {"action": {"type": "status"}},
            {"action": None},
            {"action": "disconnect", "device_id": {}},
            {"action": "disconnect", "device_id": []},
            {"action": "disconnect", "device_id": ""},
            {"action": "connect"},
        ):
            ws.send_json(payload)
            assert _control_reply(ws)["type"] == "error"
        ws.send_text('{"action":')
        assert _control_reply(ws)["type"] == "error"
        ws.send_bytes(b'{"action":"status"}')
        assert _control_reply(ws)["type"] == "error"
        ws.send_json({"action": "status"})
        assert list(_control_reply(ws)["connections"]) == [device_id]
        ws.send_json({"action": "disconnect", "device_id": device_id})
        assert _control_reply(ws)["type"] == "disconnected"


def test_strict_connection_inputs_on_both_transports() -> None:
    """Reject ambiguous overrides and unusable synthetic rates before starting a driver."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        invalid: Mapping[str, object]
        for invalid in (
            {"allow_unqualified_device": "false"},
            {"allow_unqualified_device": 1},
            {"hr_bpm": 0},
            {"hr_bpm": -1},
            {"hr_bpm": True},
            {"hr_bpm": "70"},
            {"eeg_frequency_hz": []},
            {"eeg_frequency_hz": 0},
            {"serial_port": {}},
            {"mac_address": 5},
            {"device_type": []},
        ):
            params = {"device_type": "synthetic_hr", **invalid}
            ws.send_json({"action": "connect", **params})
            assert _control_reply(ws)["type"] == "error"
            assert client.post("/api/v1/devices/connect", json=params).status_code == 422
        overflow = client.post(
            "/api/v1/devices/connect",
            content='{"device_type":"synthetic_hr","hr_bpm":1e400}',
            headers={"content-type": "application/json"},
        )
        assert overflow.status_code == 422
        ws.send_text('{"action":"connect","device_type":"synthetic_hr","hr_bpm":1e400}')
        assert _control_reply(ws)["type"] == "error"
        ws.send_json({"action": "status"})
        assert _control_reply(ws)["connections"] == {}
        ws.send_json(
            {
                "action": "connect",
                "device_type": "synthetic_hr",
                "hr_bpm": 75,
                "allow_unqualified_device": False,
            }
        )
        assert _control_reply(ws)["type"] == "connected"


def test_ws_unknown_action() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


class _FaultingManager(DeviceOrchestrator):
    def connect(self, *args: object, **kwargs: object) -> dict[str, object]:
        raise RuntimeError("brainflow not installed. Install with: pip install 'fluctara[devices]'")


def test_ws_connect_driver_fault_sends_a_fixed_frame(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A driver fault reads as a fixed sentence on the socket; the cause is logged."""
    client = _fresh_client()
    ws_devices_mod._manager = _FaultingManager()
    # create_app() reconfigures the root handlers, so capture on the socket's own logger.
    socket_logger = logging.getLogger("fluctara.ws.devices")
    monkeypatch.setattr(socket_logger, "handlers", [*socket_logger.handlers, caplog.handler])
    with (
        caplog.at_level(logging.WARNING, logger="fluctara.ws.devices"),
        client.websocket_connect(_ws_url("/ws/devices")) as ws,
    ):
        ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
        resp = ws.receive_json()
    assert resp == {"type": "error", "msg": DEVICE_CONNECT_UNAVAILABLE}
    assert "brainflow not installed" in caplog.text


def test_ws_connect_unknown_device_names_it() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "connect", "device_type": "nonexistent"})
        resp = ws.receive_json()
    assert resp == {"type": "error", "msg": "Unknown device: nonexistent"}


class _UnconnectableManager(DeviceOrchestrator):
    def connect(self, *args: object, **kwargs: object) -> dict[str, object]:
        raise DeviceNotIntegratedError(DEVICE_CATALOG[DeviceType("oura_ring")])


def test_ws_connect_unconnectable_device_keeps_the_catalogue_sentence() -> None:
    client = _fresh_client()
    ws_devices_mod._manager = _UnconnectableManager()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
        resp = ws.receive_json()
    expected = str(DeviceNotIntegratedError(DEVICE_CATALOG[DeviceType("oura_ring")]))
    assert resp == {"type": "error", "msg": expected}


def _live_ble_rr_frame_payload(
    sequence: int = 1,
    num_hz: int = 1,
    den: int = 1,
    *,
    simulated: bool = True,
    epoch: str = "ep-ble",
) -> dict[str, object]:
    from fluctara.devices.frames import SignalChannel, SignalFrameFactory

    frame = SignalFrameFactory(
        stream_id="ble.hr",
        source_id="polar-h10-sim" if simulated else "polar-h10-hw",
        source_kind="wearable.ble",
        channels=[SignalChannel("rr", "cardiac.rr", "ms")],
        sample_rate_hz=1,
        epoch_id=epoch,
        simulated=simulated,
    ).build([[840.0, 860.0]], ticks=sequence * 1_000_000_000, sequence=sequence)
    payload: dict[str, object] = frame.model_dump(mode="json", by_alias=True)
    payload["sampling_rate"] = {"numerator_hz": num_hz, "denominator": den}
    return payload


def test_ws_devices_sensor_bus_configure_ingest_summary_and_unplug(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`/ws/devices` supports live `SignalFrame` setup, ingestion, summary, and hot-unplug."""
    from fluctara.api.v1.privacy import reset_rights_store
    from fluctara.closedloop.provider import reset_coordinators

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    reset_coordinators()
    client = _fresh_client()
    try:
        grant = client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
        )
        assert grant.status_code == 200
        with client.websocket_connect(_ws_url("/ws/devices")) as ws:
            ws.send_json([1, 2, 3])
            assert ws.receive_json() == {"type": "error", "msg": "message must be an object"}

            ws.send_json(
                {
                    "action": "configure_sensor_bus",
                    "stream_id": "ble.hr",
                    "channel_index": 0,
                    "mode": "interval_beat_to_phase",
                    "center_hz": 1.2,
                    "transport_latency_s": 0.015,
                    "transport_jitter_s": 0.004,
                    "kuramoto_obs_idx": 2,
                }
            )
            assert ws.receive_json() == {
                "type": "sensor_bus_configured",
                "stream_id": "ble.hr",
                "channel_index": 0,
            }

            ws.send_json(
                {"action": "ingest_frame", "frame": _live_ble_rr_frame_payload(sequence=1)}
            )
            ingested = ws.receive_json()
            assert ingested["type"] == "frame_ingested"
            assert ingested["admitted"] is True
            assert (
                ingested["projection"]["channels"][0]["resolved_mode"] == "interval_beat_to_phase"
            )

            ws.send_json({"action": "sensor_bus_summary"})
            summary = ws.receive_json()
            assert summary["type"] == "sensor_bus_summary"
            assert summary["data"]["active_stream_count"] == 1

            ws.send_json({"action": "unplug_sensor_stream", "stream_id": "ble.hr"})
            unplugged = ws.receive_json()
            assert unplugged == {
                "type": "sensor_stream_unplugged",
                "stream_id": "ble.hr",
                "detached_kuramoto_slots": [2],
            }
    finally:
        reset_rights_store()
        reset_coordinators()


def test_a_sensor_shows_its_readings_after_every_pairing(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """The socket stays open and admits the second frame, also at the twentieth pairing."""
    owner = uuid.uuid4().hex
    grant_biometrics(owner)
    address = f"/ws/devices?token={create_token(owner, _AUTH_SECRET)}"
    with TestClient(app).websocket_connect(address) as ws:
        for pairing in range(20):
            admitted = []
            for sequence in (1, 2):
                frame = _live_ble_rr_frame_payload(sequence, epoch=f"pairing-{pairing}")
                ws.send_json({"action": "ingest_frame", "frame": frame})
                admitted.append(ws.receive_json()["admitted"])
            assert admitted == [pairing == 0, True]
            ws.send_json({"action": "unplug_sensor_stream", "stream_id": "ble.hr"})
            assert ws.receive_json()["type"] == "sensor_stream_unplugged"


def test_ws_devices_sensor_bus_validation_and_engine_fault_refusals(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Malformed sensor-bus inputs and unavailable engines return safe error frames."""
    import fluctara.closedloop.provider as provider_mod
    from fluctara.api.v1.privacy import reset_rights_store

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    provider_mod.reset_coordinators()
    client = _fresh_client()
    try:
        grant = client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
        )
        assert grant.status_code == 200
        with client.websocket_connect(_ws_url("/ws/devices")) as ws:
            ws.send_json({"action": "ingest_frame", "frame": "bad"})
            assert ws.receive_json() == {
                "type": "error",
                "msg": "ingest_frame.frame must be an object",
            }

            ws.send_json({"action": "ingest_frame", "frame": {"schema": "broken"}})
            assert ws.receive_json() == {"type": "error", "msg": "invalid signal frame"}

            ws.send_json(
                {
                    "action": "ingest_frame",
                    "frame": _live_ble_rr_frame_payload(sequence=1, num_hz=1, den=2),
                }
            )
            rate_err = ws.receive_json()
            assert rate_err["type"] == "error"
            assert "outside supported" in rate_err["msg"]

            for bad_cfg in (
                {"action": "configure_sensor_bus", "stream_id": ""},
                {"action": "configure_sensor_bus", "stream_id": "s", "channel_index": True},
                {"action": "configure_sensor_bus", "stream_id": "s", "mode": 123},
                {"action": "configure_sensor_bus", "stream_id": "s", "center_hz": True},
                {"action": "configure_sensor_bus", "stream_id": "s", "center_hz": 10**400},
                {"action": "configure_sensor_bus", "stream_id": "s", "transport_latency_s": -1.0},
                {"action": "configure_sensor_bus", "stream_id": "s", "kuramoto_obs_idx": "0"},
                {"action": "unplug_sensor_stream", "stream_id": ""},
            ):
                ws.send_json(bad_cfg)
                assert ws.receive_json()["type"] == "error"
            ws.send_text('{"action": "configure_sensor_bus", "stream_id": "s", "center_hz": 1e400}')
            assert ws.receive_json()["type"] == "error"

        class _FaultingCoord:
            def ingest_sensor_frame(self, _frame: object) -> dict[str, object]:
                raise RuntimeError("stale binary")

            def configure_sensor_channel(self, *_args: object) -> None:
                raise RuntimeError("stale binary")

            def unplug_sensor_stream(self, _stream_id: str) -> list[object]:
                raise RuntimeError("stale binary")

            def sensor_bus_summary(self) -> dict[str, object]:
                raise RuntimeError("stale binary")

        monkeypatch.setattr(provider_mod, "get_coordinator", lambda _uid: _FaultingCoord())
        with client.websocket_connect(_ws_url("/ws/devices")) as ws:
            for cmd in (
                {"action": "ingest_frame", "frame": _live_ble_rr_frame_payload(sequence=2)},
                {"action": "configure_sensor_bus", "stream_id": "s"},
                {"action": "unplug_sensor_stream", "stream_id": "s"},
                {"action": "sensor_bus_summary"},
            ):
                ws.send_json(cmd)
                assert ws.receive_json() == {
                    "type": "error",
                    "msg": "Sensor projection engine is currently unavailable",
                }
    finally:
        reset_rights_store()
        provider_mod.reset_coordinators()


def test_ws_devices_ingest_frame_requires_biometric_choice_even_when_marked_simulated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Every ``ingest_frame`` into the account coordinator requires ``PUR-BIOMETRIC``."""
    from fluctara.api.v1.privacy import reset_rights_store
    from fluctara.closedloop.provider import reset_coordinators
    from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED, biometric_choice_required_frame

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    reset_coordinators()
    ws_devices_mod._manager = DeviceOrchestrator()
    client = TestClient(create_app())
    uid = "ws-devices-biometric-gate-user"
    tok = create_token(uid, _AUTH_SECRET)
    headers = {"Authorization": f"Bearer {tok}"}

    try:
        with client.websocket_connect(f"/ws/devices?token={tok}") as ws:
            # Both live and client-marked simulated frames are refused without PUR-BIOMETRIC.
            for simulated in (False, True):
                ws.send_json(
                    {
                        "action": "ingest_frame",
                        "frame": _live_ble_rr_frame_payload(sequence=1, simulated=simulated),
                    }
                )
                assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED

            ws.send_json({"action": "sensor_bus_summary"})
            summary = ws.receive_json()
            assert summary["type"] == "sensor_bus_summary"
            assert summary["data"]["active_stream_count"] == 0

            # Grant PUR-BIOMETRIC and verify frames are now admitted.
            grant = client.post(
                "/api/v1/privacy/consent",
                json={"purpose": "PUR-BIOMETRIC", "granted": True},
                headers=headers,
            )
            assert grant.status_code == 200, grant.text

            ws.send_json(
                {
                    "action": "ingest_frame",
                    "frame": _live_ble_rr_frame_payload(sequence=1, simulated=True),
                }
            )
            sim_reply = ws.receive_json()
            assert sim_reply["type"] == "frame_ingested"
            assert sim_reply["admitted"] is True

            ws.send_json(
                {
                    "action": "ingest_frame",
                    "frame": _live_ble_rr_frame_payload(sequence=2, simulated=False),
                }
            )
            live_reply = ws.receive_json()
            assert live_reply["type"] == "frame_ingested"
            assert live_reply["admitted"] is True

            # Withdraw PUR-BIOMETRIC: coordinator state is forgotten and all frames are refused.
            withdrawn = client.post(
                "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC",
                headers=headers,
            )
            assert withdrawn.status_code == 200
            assert withdrawn.json() == {"withdrawn": True}

            ws.send_json({"action": "sensor_bus_summary"})
            after_withdraw = ws.receive_json()
            assert after_withdraw["type"] == "sensor_bus_summary"
            assert after_withdraw["data"]["active_stream_count"] == 0

            for simulated in (False, True):
                ws.send_json(
                    {
                        "action": "ingest_frame",
                        "frame": _live_ble_rr_frame_payload(sequence=3, simulated=simulated),
                    }
                )
                refused_after = ws.receive_json()
                assert refused_after == biometric_choice_required_frame("withdrawn")
                assert refused_after["reason"] == "withdrawn"
    finally:
        reset_rights_store()
        reset_coordinators()
