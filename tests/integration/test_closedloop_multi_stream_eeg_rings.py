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
    coordinator = ClosedLoopCoordinator()
    loop = ClosedLoopController(calibration_s=0.0, cooldown_s=0.0)
    loop.start()
    coordinator.configure(bio=bio if bio is not None else BiometricsAnalyzer(), loop_engine=loop)
    coordinator.start()
    return coordinator


def _focus_rule_fired(event: dict[str, Any] | None) -> bool:
    return bool(event and any(o.get("rule_name") == "focus_low_smr" for o in event["outcomes"]))


def test_interleaved_multi_rate_streams_both_compute_accurate_band_powers() -> None:
    """Interleaved 200 Hz and 500 Hz EEG streams never clear each other's windows."""
    bio = _RecordingAnalyzer()
    coordinator = _running_coordinator(bio)
    try:
        f200 = _factory("eeg:ganglion:200", 200.0)
        f500 = _factory("eeg:biolistener:500", 500.0)

        fired_200: list[int] = []
        fired_500: list[int] = []
        calls_200: list[tuple[int, float | None, str]] = []
        calls_500: list[tuple[int, float | None, str]] = []

        for k in range(30):
            before = len(bio.calls)
            ev200 = coordinator.on_data(
                f200.build(
                    [_sine(THETA_HZ, 200.0, 20, 20 * k)], ticks=time.monotonic_ns(), sequence=k + 1
                )
            )
            calls_200.extend(bio.calls[before:])
            if _focus_rule_fired(ev200):
                fired_200.append(k + 1)

            before = len(bio.calls)
            ev500 = coordinator.on_data(
                f500.build(
                    [_sine(ALPHA_HZ, 500.0, 50, 50 * k)], ticks=time.monotonic_ns(), sequence=k + 1
                )
            )
            calls_500.extend(bio.calls[before:])
            if _focus_rule_fired(ev500):
                fired_500.append(k + 1)

        # 200 Hz (256-sample window, 20 samples/packet) fills on packet 13 (260 >= 256).
        assert fired_200[:1] == [13]
        assert len(calls_200) == 18
        assert all(
            length == 256 and rate == 200.0 and dom == "Theta" for length, rate, dom in calls_200
        )

        # 500 Hz (512-sample window, 50 samples/packet) fills on packet 11 (550 >= 512) as Alpha.
        assert fired_500 == []
        assert len(calls_500) == 20
        assert all(
            length == 512 and rate == 500.0 and dom == "Alpha" for length, rate, dom in calls_500
        )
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

        dom_a: list[str] = []
        dom_b: list[str] = []
        fired_a: list[int] = []
        fired_b: list[int] = []

        for k in range(15):
            before = len(bio.calls)
            ev_a = coordinator.on_data(
                fa.build(
                    [_sine(THETA_HZ, 256.0, 25, 25 * k)], ticks=time.monotonic_ns(), sequence=k + 1
                )
            )
            if len(bio.calls) > before:
                dom_a.append(bio.calls[-1][2])
            if _focus_rule_fired(ev_a):
                fired_a.append(k + 1)

            before = len(bio.calls)
            ev_b = coordinator.on_data(
                fb.build(
                    [_sine(ALPHA_HZ, 256.0, 25, 25 * k)], ticks=time.monotonic_ns(), sequence=k + 1
                )
            )
            if len(bio.calls) > before:
                dom_b.append(bio.calls[-1][2])
            if _focus_rule_fired(ev_b):
                fired_b.append(k + 1)

        # 25 samples/packet fills 256 on packet 11 -> 5 full windows (packets 11..15).
        assert dom_a == ["Theta"] * 5
        assert dom_b == ["Alpha"] * 5
        assert fired_a[:1] == [11]
        assert fired_b == []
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
        dom_stream: list[str] = []
        dom_device: list[str] = []
        for k in range(12):
            before = len(bio.calls)
            coordinator.on_data(
                {
                    "stream_id": "sensor-1",
                    "sample_rate": 256.0,
                    "eeg_channels": [_sine(THETA_HZ, 256.0, 25, 25 * k)],
                }
            )
            if len(bio.calls) > before:
                dom_stream.append(bio.calls[-1][2])

            before = len(bio.calls)
            coordinator.on_data(
                {
                    "device_id": "sensor-1",
                    "sample_rate": 256.0,
                    "eeg_channels": [_sine(ALPHA_HZ, 256.0, 25, 25 * k)],
                }
            )
            if len(bio.calls) > before:
                dom_device.append(bio.calls[-1][2])

        assert dom_stream == ["Theta", "Theta"]
        assert dom_device == ["Alpha", "Alpha"]
        assert coordinator.eeg_ring_stream_count == 2
    finally:
        coordinator.stop()


def test_rate_change_and_unusable_rate_clear_only_the_affected_stream() -> None:
    """A rate change or unreadable rate on stream A leaves stream B's partial ring intact."""
    bio = _RecordingAnalyzer()
    coordinator = _running_coordinator(bio)
    try:
        # Fill stream B with 250 samples (6 short of 256) and stream A with 250 samples.
        for k in range(10):
            coordinator.on_data(
                {
                    "stream_id": "stream-a",
                    "sample_rate": 256.0,
                    "eeg_channels": [_sine(THETA_HZ, 256.0, 25, 25 * k)],
                }
            )
            coordinator.on_data(
                {
                    "stream_id": "stream-b",
                    "sample_rate": 256.0,
                    "eeg_channels": [_sine(ALPHA_HZ, 256.0, 25, 25 * k)],
                }
            )
        assert bio.calls == []

        # Stream A delivers an unusable rate: stream A clears, stream B stays intact.
        coordinator.on_data(
            {"stream_id": "stream-a", "sample_rate": 1e9, "eeg_channels": [[0.0] * 25]}
        )
        assert coordinator.eeg_ring_stream_count == 1

        # One more 25-sample packet completes stream B immediately (250 + 25 >= 256).
        coordinator.on_data(
            {
                "stream_id": "stream-b",
                "sample_rate": 256.0,
                "eeg_channels": [_sine(ALPHA_HZ, 256.0, 25, 250)],
            }
        )
        assert len(bio.calls) == 1
        assert bio.calls[-1] == (256, 256.0, "Alpha")

        # Stream A now starts at 200 Hz (250 samples), then switches to 500 Hz on the SAME id:
        # it must clear its own 200 Hz ring and wait for 512 samples at 500 Hz.
        for k in range(10):
            coordinator.on_data(
                {
                    "stream_id": "stream-a",
                    "sample_rate": 200.0,
                    "eeg_channels": [_sine(THETA_HZ, 200.0, 25, 25 * k)],
                }
            )
        calls_before_switch = len(bio.calls)
        for k in range(21):
            coordinator.on_data(
                {
                    "stream_id": "stream-a",
                    "sample_rate": 500.0,
                    "eeg_channels": [_sine(THETA_HZ, 500.0, 25, 25 * k)],
                }
            )
            if k < 20:
                assert len(bio.calls) == calls_before_switch
        assert len(bio.calls) == calls_before_switch + 1
        assert bio.calls[-1] == (512, 500.0, "Theta")
    finally:
        coordinator.stop()


def test_unplug_sensor_stream_drops_only_unplugged_stream_rings() -> None:
    """Hot-unplugging a stream clears its EEG rings so re-plugging never splices old samples."""
    bio = _RecordingAnalyzer()
    coordinator = _running_coordinator(bio)
    try:
        for k in range(10):
            coordinator.on_data(
                {
                    "stream_id": "stream-drop",
                    "sample_rate": 256.0,
                    "eeg_channels": [_sine(THETA_HZ, 256.0, 25, 25 * k)],
                }
            )
            coordinator.on_data(
                {
                    "stream_id": "stream-keep",
                    "sample_rate": 256.0,
                    "eeg_channels": [_sine(ALPHA_HZ, 256.0, 25, 25 * k)],
                }
            )
        assert coordinator.eeg_ring_stream_count == 2

        coordinator.unplug_sensor_stream("stream-drop")
        assert coordinator.eeg_ring_stream_count == 1

        # stream-keep completes on the very next 25-sample packet.
        coordinator.on_data(
            {
                "stream_id": "stream-keep",
                "sample_rate": 256.0,
                "eeg_channels": [_sine(ALPHA_HZ, 256.0, 25, 250)],
            }
        )
        assert len(bio.calls) == 1

        # stream-drop must refill a full 256-sample window after re-plugging.
        coordinator.on_data(
            {
                "stream_id": "stream-drop",
                "sample_rate": 256.0,
                "eeg_channels": [_sine(THETA_HZ, 256.0, 25, 0)],
            }
        )
        assert len(bio.calls) == 1
    finally:
        coordinator.stop()


def test_eeg_ring_table_is_lru_bounded_and_cleared_on_start() -> None:
    """More than MAX_EEG_RING_STREAMS distinct streams evict the least recently used stream."""
    bio = _RecordingAnalyzer()
    coordinator = _running_coordinator(bio)
    try:
        cap = ClosedLoopCoordinator.MAX_EEG_RING_STREAMS
        # Prime cap streams with 250 samples each (6 short of 256).
        for idx in range(cap):
            coordinator.on_data(
                {
                    "stream_id": f"s-{idx}",
                    "sample_rate": 256.0,
                    "eeg_channels": [_sine(THETA_HZ, 256.0, 250)],
                }
            )
        assert coordinator.eeg_ring_stream_count == cap

        # Touch s-0 so s-1 becomes the least recently used entry.
        coordinator.on_data(
            {"stream_id": "s-0", "sample_rate": 256.0, "eeg_channels": [_sine(THETA_HZ, 256.0, 1)]}
        )
        # Adding one new stream must evict s-1 while keeping s-0.
        coordinator.on_data(
            {
                "stream_id": f"s-{cap}",
                "sample_rate": 256.0,
                "eeg_channels": [_sine(THETA_HZ, 256.0, 250)],
            }
        )
        assert coordinator.eeg_ring_stream_count == cap

        # s-0 only needed 5 more samples -> completes immediately.
        coordinator.on_data(
            {"stream_id": "s-0", "sample_rate": 256.0, "eeg_channels": [_sine(THETA_HZ, 256.0, 5)]}
        )
        assert len(bio.calls) == 1

        # s-1 was evicted -> 10 samples does NOT complete a window.
        coordinator.on_data(
            {"stream_id": "s-1", "sample_rate": 256.0, "eeg_channels": [_sine(THETA_HZ, 256.0, 10)]}
        )
        assert len(bio.calls) == 1

        # Restarting the session drops all stream rings.
        coordinator.start()
        assert coordinator.eeg_ring_stream_count == 0
    finally:
        coordinator.stop()
