# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Closedloop

from __future__ import annotations

from importlib.util import find_spec
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import reset_coordinators, set_coordinator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.closedloop_clock_support import PacedClock

_HAS_RUST = find_spec("fluctara_engine") is not None

_token = None


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the loop; the biometric choice has its own tests."""
    monkeypatch.setattr(
        "fluctara.ws.closedloop.biometric_choice_refusal_reason", lambda user_id: None
    )


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _token
    reset_coordinators()
    # Tests send live data faster than real time; the paced clock stands for real delivery.
    set_coordinator("test", ClosedLoopCoordinator(monotonic=PacedClock()))
    c = TestClient(create_app())
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_status() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "running" in resp


def test_ws_rejects_an_unauthenticated_upgrade() -> None:
    client = _fresh_client()
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        client.websocket_connect("/ws/closedloop") as ws,
    ):
        ws.receive_json()

    assert rejected.value.code == 1008


def test_ws_stop() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "stop"})
        resp = ws.receive_json()
        assert resp["type"] == "stopped"


def test_ws_history() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "history"})
        resp = ws.receive_json()
        assert resp["type"] == "history"
        assert resp["events"] == []


def test_ws_unknown_action() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_ingest_when_idle_returns_null_event() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": {"hrv_coherence": 0.8}})
        resp = ws.receive_json()
        assert resp["type"] == "ingested"
        assert resp["event"] is None


def test_ws_ingest_rejects_non_dict_data() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": "not-a-dict"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "object" in resp["msg"]


@pytest.mark.skipif(not _HAS_RUST, reason="requires the Rust extension")
def test_ws_start_configures_biometrics_engine() -> None:
    """`start` wires the biometrics engine so ingested HRV can drive the rules."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "start"})
        started = ws.receive_json()
        assert started["type"] == "started"
        ws.send_json({"action": "status"})
        status = ws.receive_json()
        assert status["has_bio"] is True
        assert status["has_loop"] is True


@pytest.mark.skipif(not _HAS_RUST, reason="requires the Rust extension")
def test_ws_real_biometrics_hrv_drives_a_frequency_update() -> None:
    """End-to-end over the real Rust engine: a started session fed a stream of
    RR intervals (plus EEG) computes HRV, runs the adaptation rules, and emits
    at least one typed `frequency_update` with a numeric target."""
    client = _fresh_client()
    eeg = [[0.01 * ((i % 17) - 8) for i in range(300)]]
    # A spread of RR intervals so the HRV analyser has enough beats to score.
    rr_stream = [760.0, 1080.0, 720.0, 1100.0, 690.0, 1010.0, 880.0, 940.0, 700.0, 1120.0]
    updates: list[float] = []
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "start"})
        assert ws.receive_json()["type"] == "started"
        for rr in rr_stream:
            ws.send_json({"action": "ingest", "data": {"hr_rr_ms": rr, "eeg_channels": eeg}})
            msg = ws.receive_json()
            if msg["type"] == "adaptation" and str(msg["event"]["action"]).startswith(
                "adjust_frequency:"
            ):
                freq = ws.receive_json()
                assert freq["type"] == "frequency_update"
                assert isinstance(freq["target_hz"], (int, float))
                updates.append(freq["target_hz"])
    assert updates, "HRV ingestion did not produce any frequency_update"


class _FixedEventCoordinator(ClosedLoopCoordinator):
    """A coordinator whose every ingest yields one prepared adaptation event."""

    def __init__(self, action: str) -> None:
        super().__init__()
        self._action = action

    def on_data(self, device_data: Any) -> dict[str, Any] | None:
        return {"timestamp": 1.0, "evs_score": 55.0, "outcomes": [], "action": self._action}


def _client_with(action: str) -> TestClient:
    client = _fresh_client()
    set_coordinator("test", _FixedEventCoordinator(action))
    return client


@pytest.mark.parametrize(
    "action",
    ["no_action", "switch_protocol:deep_focus", "adjust_frequency:nan", "adjust_frequency:abc"],
)
def test_ws_events_without_a_frequency_do_not_drop_the_socket(action: str) -> None:
    """Only a finite adjust_frequency yields a frequency update; the socket keeps serving."""
    client = _client_with(action)
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": {"eeg_channels": [[0.1]]}})
        adaptation = ws.receive_json()
        assert adaptation["type"] == "adaptation"
        assert adaptation["event"]["action"] == action
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == "status"


def test_ws_adjust_frequency_event_sends_the_new_target() -> None:
    """A finite adjust_frequency action is followed by a frequency update."""
    client = _client_with("adjust_frequency:11.5")
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": {}})
        assert ws.receive_json()["type"] == "adaptation"
        update = ws.receive_json()
        assert update == {
            "type": "frequency_update",
            "target_hz": 11.5,
            "timestamp": 1.0,
            "evs_score": 55.0,
        }


def test_ws_non_object_message_is_refused_and_the_socket_stays_open() -> None:
    """A JSON array or string is answered with an error, not a dropped connection."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json([1, 2])
        assert ws.receive_json() == {"type": "error", "msg": "message must be an object"}
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == "status"


@pytest.mark.parametrize("n", ["5", 0, True, 201, 2.5])
def test_ws_history_refuses_an_invalid_count(n: object) -> None:
    """history.n must be an integer within the stored history bound."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "history", "n": n})
        assert ws.receive_json() == {
            "type": "error",
            "msg": f"history.n must be an integer from 1 to {ClosedLoopCoordinator.MAX_HISTORY}",
        }
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == "status"


def _eeg_frame_payload(sequence: int = 1, num_hz: int = 250, den: int = 1) -> dict[str, Any]:
    import math

    from fluctara.devices.frames import SignalChannel, SignalFrameFactory

    samples = [[20.0 * math.cos(math.tau * 10.0 * n / 250.0) for n in range(250)]]
    frame = SignalFrameFactory(
        stream_id="eeg.alpha",
        source_id="headset-sim",
        source_kind="eeg.headset",
        channels=[SignalChannel("pz", "eeg.alpha", "uV")],
        sample_rate_hz=250,
        epoch_id="ep-ws",
        simulated=True,
    ).build(samples, ticks=sequence * 1_000_000_000, sequence=sequence)
    payload: dict[str, Any] = frame.model_dump(mode="json", by_alias=True)
    payload["sampling_rate"] = {"numerator_hz": num_hz, "denominator": den}
    return payload


def test_ws_closedloop_kuramoto_attach_canonical_frame_ingest_summary_and_unplug() -> None:
    """`/ws/closedloop` attaches Kuramoto, projects canonical `SignalFrame`s, and hot-unplugs."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json(
            {
                "action": "attach_kuramoto",
                "objective": "phase_synchronisation",
                "seed": 11,
                "channel_bindings": [
                    {
                        "stream_id": "eeg.alpha",
                        "channel_index": 0,
                        "mode": "causal_quadrature_pll",
                        "center_hz": 10.0,
                        "transport_latency_s": 0.004,
                        "transport_jitter_s": 0.001,
                        "kuramoto_obs_idx": 0,
                    },
                    {
                        "stream_id": "eeg.alpha",
                        "channel_index": 1,
                    },
                ],
            }
        )
        attached = ws.receive_json()
        assert attached["type"] == "kuramoto_attached"
        assert len(attached["program_sha256"]) == 64

        ws.send_json({"action": "ingest", "frame": _eeg_frame_payload(sequence=1)})
        ingested = ws.receive_json()
        assert ingested["type"] == "ingested"
        assert ingested["admitted"] is True
        assert ingested["projection"]["channels"][0]["tier"] == "tier1_sub_cycle_phase_lock"

        ws.send_json({"action": "sensor_summary"})
        summary = ws.receive_json()
        assert summary["type"] == "sensor_summary"
        assert summary["data"]["has_kuramoto"] is True
        assert summary["data"]["active_stream_count"] == 1

        ws.send_json({"action": "unplug_sensor", "stream_id": "eeg.alpha"})
        unplugged = ws.receive_json()
        assert unplugged == {
            "type": "sensor_unplugged",
            "stream_id": "eeg.alpha",
            "detached_kuramoto_slots": [0],
        }


@pytest.mark.parametrize(
    ("existing", "invalid"),
    [
        (False, {"stream_id": "second", "center_hz": 0}),
        (True, {"stream_id": "second", "kuramoto_obs_idx": 64}),
        (True, {"stream_id": "bad\x7fname"}),
        (True, {"stream_id": "second", "channel_index": False}),
    ],
)
def test_refused_attachment_preserves_other_socket(
    existing: bool, invalid: dict[str, object]
) -> None:
    """A rejected batch must leave the account's bridge and its first binding untouched."""
    client = _fresh_client()
    url = _ws_url("/ws/closedloop")
    with client.websocket_connect(url) as reader, client.websocket_connect(url) as writer:
        binding = {"stream_id": "eeg.alpha", "kuramoto_obs_idx": 0}
        if existing:
            reader.send_json({"action": "attach_kuramoto", "channel_bindings": [binding]})
            assert reader.receive_json()["type"] == "kuramoto_attached"
        writer.send_json(
            {
                "action": "attach_kuramoto",
                "seed": 11,
                "channel_bindings": [{**binding, "kuramoto_obs_idx": 1}, invalid],
            }
        )
        assert writer.receive_json()["type"] == "error"
        reader.send_json({"action": "sensor_summary"})
        assert reader.receive_json()["data"]["has_kuramoto"] is existing
        reader.send_json({"action": "ingest", "frame": _eeg_frame_payload()})
        assert reader.receive_json()["admitted"] is True
        reader.send_json({"action": "unplug_sensor", "stream_id": "eeg.alpha"})
        assert reader.receive_json()["detached_kuramoto_slots"] == ([0] if existing else [])
        writer.send_json({"action": "attach_kuramoto", "channel_bindings": [binding]})
        assert writer.receive_json()["type"] == "kuramoto_attached"


def test_ws_closedloop_frame_adaptation_and_validation_refusals() -> None:
    """Canonical `SignalFrame` adaptation emits `frequency_update`; bad payloads return errors."""

    class _FrameEventCoordinator(ClosedLoopCoordinator):
        def ingest_sensor_frame(self, frame: Any) -> dict[str, Any]:
            outcome = super().ingest_sensor_frame(frame)
            outcome["event"] = {
                "timestamp": 2.0,
                "evs_score": 61.0,
                "outcomes": [],
                "action": "adjust_frequency:9.25",
            }
            return outcome

    client = _fresh_client()
    set_coordinator("test", _FrameEventCoordinator())
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "frame": _eeg_frame_payload(sequence=1)})
        adapt = ws.receive_json()
        assert adapt["type"] == "adaptation"
        assert adapt["projection"]["stream_id"] == "eeg.alpha"
        freq = ws.receive_json()
        assert freq == {
            "type": "frequency_update",
            "target_hz": 9.25,
            "timestamp": 2.0,
            "evs_score": 61.0,
        }

        for bad_msg in (
            {"action": "attach_kuramoto", "objective": "unknown"},
            {"action": "attach_kuramoto", "seed": -1},
            {"action": "attach_kuramoto", "channel_bindings": "bad"},
            {"action": "attach_kuramoto", "channel_bindings": ["bad"]},
            {"action": "attach_kuramoto", "channel_bindings": [{"stream_id": ""}]},
            {
                "action": "attach_kuramoto",
                "channel_bindings": [{"stream_id": "s", "channel_index": -1}],
            },
            {
                "action": "attach_kuramoto",
                "channel_bindings": [{"stream_id": "s", "mode": 5}],
            },
            {
                "action": "attach_kuramoto",
                "channel_bindings": [{"stream_id": "s", "center_hz": True}],
            },
            {
                "action": "attach_kuramoto",
                "channel_bindings": [{"stream_id": "s", "center_hz": 10**400}],
            },
            {
                "action": "attach_kuramoto",
                "channel_bindings": [{"stream_id": "s", "kuramoto_obs_idx": True}],
            },
            {"action": "unplug_sensor", "stream_id": ""},
            {"action": "ingest", "frame": "not-an-object"},
            {"action": "ingest", "frame": {"schema": "broken"}},
            {"action": "ingest", "frame": _eeg_frame_payload(sequence=2, num_hz=1, den=2)},
        ):
            ws.send_json(bad_msg)
            assert ws.receive_json()["type"] == "error"
        ws.send_text(
            '{"action": "attach_kuramoto", '
            '"channel_bindings": [{"stream_id": "s", "center_hz": 1e400}]}'
        )
        assert ws.receive_json()["type"] == "error"


def test_ws_closedloop_runtime_error_surfaces_safe_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`RuntimeError` across `start` and sensor actions maps to a fixed safe sentence."""
    import fluctara.biometrics.processing as bio_mod

    class _FaultingCoordinator(ClosedLoopCoordinator):
        def attach_kuramoto(self, bridge: Any, *, bindings: tuple[Any, ...] = ()) -> None:
            """Simulate a missing runtime at the coordinator boundary."""
            raise RuntimeError("engine unavailable")

        def unplug_sensor_stream(self, _stream_id: str) -> list[Any]:
            raise RuntimeError("engine unavailable")

        def sensor_bus_summary(self) -> dict[str, Any]:
            raise RuntimeError("engine unavailable")

        def ingest_sensor_frame(self, _frame: Any) -> dict[str, Any]:
            raise RuntimeError("engine unavailable")

    def _raise_no_rust(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("no rust")

    monkeypatch.setattr(bio_mod, "ClosedLoopController", _raise_no_rust)
    client = _fresh_client()
    set_coordinator("test", _FaultingCoordinator())
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        for cmd in (
            {"action": "start"},
            {"action": "attach_kuramoto"},
            {"action": "unplug_sensor", "stream_id": "eeg.alpha"},
            {"action": "sensor_summary"},
            {"action": "ingest", "frame": _eeg_frame_payload(sequence=1)},
        ):
            ws.send_json(cmd)
            assert ws.receive_json() == {"type": "error", "msg": "Rust engine not available"}


def test_bridge_replacement_keeps_live_channels_outside_the_batch() -> None:
    """Replacing the bridge must not replace the projector or reset an unrelated stream."""
    client = _fresh_client()
    url = _ws_url("/ws/closedloop")
    with client.websocket_connect(url) as reader, client.websocket_connect(url) as writer:
        reader.send_json(
            {
                "action": "attach_kuramoto",
                "channel_bindings": [{"stream_id": "eeg.alpha", "kuramoto_obs_idx": 0}],
            }
        )
        assert reader.receive_json()["type"] == "kuramoto_attached"
        reader.send_json({"action": "ingest", "frame": _eeg_frame_payload()})
        assert reader.receive_json()["admitted"] is True
        reader.send_json({"action": "sensor_summary"})
        before = reader.receive_json()["data"]
        assert before["active_stream_count"] == 1

        writer.send_json(
            {
                "action": "attach_kuramoto",
                "seed": 11,
                "channel_bindings": [{"stream_id": "other", "kuramoto_obs_idx": 1}],
            }
        )
        assert writer.receive_json()["type"] == "kuramoto_attached"
        reader.send_json({"action": "sensor_summary"})
        assert reader.receive_json()["data"] == before
        for stream, slot in (("eeg.alpha", 0), ("other", 1)):
            reader.send_json({"action": "unplug_sensor", "stream_id": stream})
            assert reader.receive_json()["detached_kuramoto_slots"] == [slot]
