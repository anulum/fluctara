# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-stream EEG Ring Isolation Tests
"""Verify ClosedLoopCoordinator isolates per-stream EEG rings across rates and sources."""

from __future__ import annotations

import math
import time
from typing import Any

from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import ClosedLoopCoordinator, _eeg_stream_key
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from tests.closedloop_clock_support import PacedClock

THETA_HZ = 7.0
ALPHA_HZ = 9.5


def _sine(hz: float, rate: float, n: int, start: int = 0) -> list[float]:
    """Return ``n`` samples of a 20 uV sine at ``hz`` sampled at ``rate``."""
    return [20.0 * math.sin(2.0 * math.pi * hz * (start + i) / rate) for i in range(n)]


def _factory(stream_id: str, rate: float) -> SignalFrameFactory:
    """Build a canonical live single-channel EEG frame factory for ``stream_id``."""
    return SignalFrameFactory(
        stream_id=stream_id,
        source_id=stream_id,
        source_kind="brainflow.eeg",
        channels=[SignalChannel("eeg.channel.0", "eeg.potential", "uV")],
        sample_rate_hz=rate,
        epoch_id=f"epoch-{stream_id}",
        simulated=False,
    )


class _RecordingAnalyzer(BiometricsAnalyzer):
    """Real BiometricsAnalyzer that records every ``eeg_band_powers`` invocation."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[int, float | None, str]] = []

    def eeg_band_powers(self, signal: list[float], sample_rate: float | Any | None = None) -> Any:
        result = super().eeg_band_powers(signal, sample_rate=sample_rate)
        self.calls.append((len(signal), sample_rate, str(result["dominant"])))
        return result


def _running_coordinator(bio: BiometricsAnalyzer | None = None) -> ClosedLoopCoordinator:
    """Create a running coordinator with real biometrics and zero-cooldown loop rules."""
    coordinator = ClosedLoopCoordinator(monotonic=PacedClock())
    loop = ClosedLoopController(calibration_s=0.0, cooldown_s=0.0)
    loop.start()
    coordinator.configure(bio=bio if bio is not None else BiometricsAnalyzer(), loop_engine=loop)
    coordinator.start()
    return coordinator


def _focus_rule_fired(event: dict[str, Any] | None) -> bool:
    return bool(event and any(o.get("rule_name") == "focus_low_smr" for o in event["outcomes"]))


def _profiles(coordinator: ClosedLoopCoordinator) -> dict[str, dict[str, float]]:
    """Each contributing stream's relative profile at the latest tick."""
    combination = coordinator.eeg_combination()
    assert combination is not None
    return {c["stream"]: c["profile"] for c in combination["contributors"]}


def _dominant(profile: dict[str, float]) -> str:
    return max(("delta", "theta", "alpha", "beta"), key=lambda band: profile[band])


def _send(coordinator: ClosedLoopCoordinator, stream: str, rate: float, hz: float, k: int) -> None:
    """Send packet ``k`` (0.1 s) of a sine at ``hz`` on ``stream``, as a legacy dictionary."""
    n = round(rate / 10)
    coordinator.on_data(
        {"stream_id": stream, "sample_rate": rate, "eeg_channels": [_sine(hz, rate, n, n * k)]}
    )


def test_interleaved_multi_rate_streams_both_compute_accurate_band_powers() -> None:
    """Interleaved 200 Hz and 500 Hz streams are each read at their own rate, unmixed."""
    bio = _RecordingAnalyzer()
    coordinator = _running_coordinator(bio)
    try:
        f200 = _factory("eeg:ganglion:200", 200.0)
        f500 = _factory("eeg:biolistener:500", 500.0)
        for k in range(30):
            coordinator.on_data(
                f200.build(
                    [_sine(THETA_HZ, 200.0, 20, 20 * k)], ticks=time.monotonic_ns(), sequence=k + 1
                )
            )
            coordinator.on_data(
                f500.build(
                    [_sine(ALPHA_HZ, 500.0, 50, 50 * k)], ticks=time.monotonic_ns(), sequence=k + 1
                )
            )
        # Ticks at 1, 2 and 3 s; both 1.28 s and 1.024 s windows are full from the 2 s tick.
        assert {(length, rate) for length, rate, _ in bio.calls} == {(256, 200.0), (512, 500.0)}
        assert all(dom == ("Theta" if rate == 200.0 else "Alpha") for _, rate, dom in bio.calls)
        profiles = _profiles(coordinator)
        assert _dominant(profiles["stream:eeg:ganglion:200"]) == "theta"
        assert _dominant(profiles["stream:eeg:biolistener:500"]) == "alpha"
        assert coordinator.eeg_ring_stream_count == 2
    finally:
        coordinator.stop()


def test_interleaved_same_rate_streams_do_not_mix_samples() -> None:
    """Two 256 Hz streams (7 Hz theta and 9.5 Hz alpha) never interleave into one window."""
    bio = _RecordingAnalyzer()
    coordinator = _running_coordinator(bio)
    try:
        fa = _factory("eeg:stream-theta", 256.0)
        fb = _factory("eeg:stream-alpha", 256.0)
        for k in range(30):
            coordinator.on_data(
                fa.build(
                    [_sine(THETA_HZ, 256.0, 25, 25 * k)], ticks=time.monotonic_ns(), sequence=k + 1
                )
            )
            coordinator.on_data(
                fb.build(
                    [_sine(ALPHA_HZ, 256.0, 25, 25 * k)], ticks=time.monotonic_ns(), sequence=k + 1
                )
            )
        profiles = _profiles(coordinator)
        assert _dominant(profiles["stream:eeg:stream-theta"]) == "theta"
        assert _dominant(profiles["stream:eeg:stream-alpha"]) == "alpha"
        assert sorted({dom for _, _, dom in bio.calls}) == ["Alpha", "Theta"]
    finally:
        coordinator.stop()


def test_stream_id_and_device_id_legacy_dicts_are_isolated() -> None:
    """Top-level stream_id and device_id dicts keep separate rings and namespaces."""
    assert _eeg_stream_key({"frame": {"stream_id": "s1"}, "device_id": "d1"}) == ("stream", "s1")
    assert _eeg_stream_key({"frame": {"stream_id": ""}, "stream_id": "s2"}) == ("stream", "s2")
    assert _eeg_stream_key({"stream_id": "s1"}) == ("stream", "s1")
    assert _eeg_stream_key({"device_id": "d1"}) == ("device", "d1")
    assert _eeg_stream_key({"frame": "not-a-dict", "stream_id": "", "device_id": 42}) is None
    assert _eeg_stream_key({"eeg_channels": [[0.0]]}) is None

    bio = _RecordingAnalyzer()
    coordinator = _running_coordinator(bio)
    try:
        # Deliberately reuse the same raw string "sensor-1" across stream_id vs device_id.
        # Two ticks: a stream whose packet lands just after a tick joins at the next one.
        for k in range(22):
            _send(coordinator, "sensor-1", 256.0, THETA_HZ, k)
            coordinator.on_data(
                {
                    "device_id": "sensor-1",
                    "sample_rate": 256.0,
                    "eeg_channels": [_sine(ALPHA_HZ, 256.0, 26, 26 * k)],
                }
            )
        profiles = _profiles(coordinator)
        assert _dominant(profiles["stream:sensor-1"]) == "theta"
        assert _dominant(profiles["device:sensor-1"]) == "alpha"
        assert coordinator.eeg_ring_stream_count == 2
    finally:
        coordinator.stop()


def test_rate_change_and_unusable_rate_clear_only_the_affected_stream() -> None:
    """A rate change or unreadable rate on stream A leaves stream B's windows intact."""
    bio = _RecordingAnalyzer()
    coordinator = _running_coordinator(bio)
    try:
        for k in range(22):
            _send(coordinator, "stream-a", 256.0, THETA_HZ, k)
            _send(coordinator, "stream-b", 256.0, ALPHA_HZ, k)
        assert set(_profiles(coordinator)) == {"stream:stream-a", "stream:stream-b"}

        # Stream A delivers an unusable rate: its windows go, stream B's stay.
        coordinator.on_data(
            {"stream_id": "stream-a", "sample_rate": 1e9, "eeg_channels": [[0.0] * 25]}
        )
        assert coordinator.eeg_ring_stream_count == 1
        for k in range(22, 32):
            _send(coordinator, "stream-b", 256.0, ALPHA_HZ, k)
        assert set(_profiles(coordinator)) == {"stream:stream-b"}

        # Stream A restarts at 200 Hz, then switches to 500 Hz on the same id: only its own
        # windows restart, and it is read at 500 Hz once a 512-sample window is full.
        for k in range(32, 47):
            _send(coordinator, "stream-a", 200.0, THETA_HZ, k)
            _send(coordinator, "stream-b", 256.0, ALPHA_HZ, k)
        for k in range(47, 77):
            _send(coordinator, "stream-a", 500.0, THETA_HZ, k)
            _send(coordinator, "stream-b", 256.0, ALPHA_HZ, k)
        profiles = _profiles(coordinator)
        assert _dominant(profiles["stream:stream-a"]) == "theta"
        assert _dominant(profiles["stream:stream-b"]) == "alpha"
        assert (512, 500.0, "Theta") in bio.calls
        reasons = [e.get("reason") for e in coordinator.status()["eeg_membership_log"]]
        assert "rate_unusable" in reasons and "rate_changed" in reasons
    finally:
        coordinator.stop()


def test_unplug_sensor_stream_drops_only_unplugged_stream_rings() -> None:
    """Hot-unplugging a stream clears its EEG rings so re-plugging never splices old samples."""
    bio = _RecordingAnalyzer()
    coordinator = _running_coordinator(bio)
    try:
        for k in range(22):
            _send(coordinator, "stream-drop", 256.0, THETA_HZ, k)
            _send(coordinator, "stream-keep", 256.0, ALPHA_HZ, k)
        assert coordinator.eeg_ring_stream_count == 2

        coordinator.unplug_sensor_stream("stream-drop")
        assert coordinator.eeg_ring_stream_count == 1
        for k in range(22, 32):
            _send(coordinator, "stream-keep", 256.0, ALPHA_HZ, k)
        assert set(_profiles(coordinator)) == {"stream:stream-keep"}

        # Re-plugged, stream-drop starts an empty window: it does not contribute until full.
        for k in range(32, 36):
            _send(coordinator, "stream-drop", 256.0, THETA_HZ, k)
            _send(coordinator, "stream-keep", 256.0, ALPHA_HZ, k)
        assert set(_profiles(coordinator)) == {"stream:stream-keep"}
        unplugged = [
            (e["stream"], e["event"], e.get("reason"))
            for e in coordinator.status()["eeg_membership_log"]
            if e.get("reason") == "unplugged"
        ]
        assert unplugged == [("stream:stream-drop", "excluded", "unplugged")]
    finally:
        coordinator.stop()


def test_eeg_ring_table_is_lru_bounded_and_cleared_on_start() -> None:
    """More than MAX_EEG_RING_STREAMS distinct streams evict the least recently used stream."""
    bio = _RecordingAnalyzer()
    coordinator = _running_coordinator(bio)
    try:
        cap = ClosedLoopCoordinator.MAX_EEG_RING_STREAMS
        for k in range(3):
            for idx in range(cap):
                _send(coordinator, f"s-{idx}", 256.0, THETA_HZ, k)
        assert coordinator.eeg_ring_stream_count == cap

        # Touch s-0 so s-1 becomes the least recently used; a new stream evicts s-1.
        _send(coordinator, "s-0", 256.0, THETA_HZ, 3)
        _send(coordinator, f"s-{cap}", 256.0, THETA_HZ, 0)
        assert coordinator.eeg_ring_stream_count == cap
        evicted = [
            e["stream"]
            for e in coordinator.status()["eeg_membership_log"]
            if e.get("reason") == "evicted"
        ]
        assert evicted == ["stream:s-1"]

        # Restarting the session drops all stream rings.
        coordinator.start()
        assert coordinator.eeg_ring_stream_count == 0
    finally:
        coordinator.stop()
