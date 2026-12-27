# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test EDF Replay Source
"""Tests for replaying an EDF recording as a live-shaped device source.

Covers synchronous ``drain`` (packet shape, batching, count, timestamps, the
final short batch), channel resolution (auto-select by shared rate, explicit
selection, the mismatched-rate and empty-selection errors), the
constructor guards, the paced ``start``/``stop`` thread (full drain, the
start-while-running no-op, mid-replay stop, and idempotent stop before start),
and that the emitted packets drive a real closed-loop coordinator. Recordings
are built hermetically with the shared ``_edf_fixture`` writer — no hardware and
no real corpus.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.replay_source import ReplayDevice
from fluctara.replay.edf import EdfReader
from tests.unit._edf_fixture import write_edf


def _write_recording(
    path: Path,
    *,
    samples_per_record: Sequence[int],
    n_records: int = 2,
    record_duration: float = 1.0,
) -> Any:
    """Write a hermetic multi-channel EDF of detuned sine waves."""
    channels = []
    for i, spr in enumerate(samples_per_record):
        total = spr * n_records
        t = np.arange(total, dtype=np.float64)
        channels.append(40.0 * np.sin(2.0 * np.pi * (8.0 + i) * t / spr))
    return write_edf(
        path,
        channels,
        list(samples_per_record),
        n_records,
        record_duration=record_duration,
    )


def _even_reader(tmp_path: Any) -> Any:
    """Two 256 Hz channels, 512 samples each (16 packets of 32 at 0.125 s)."""
    path = _write_recording(tmp_path / "even.edf", samples_per_record=[256, 256])
    return EdfReader(path)


class TestDrain:
    def test_packet_shape_and_count(self, tmp_path: Path) -> None:
        with _even_reader(tmp_path) as reader:
            device = ReplayDevice(reader, batch_seconds=0.125)
            packets: list[SignalFrame] = []
            emitted = device.drain(packets.append)

        assert emitted == device.batch_count == 16
        assert len(packets) == 16
        first = packets[0]
        assert first.frame_type == "signal"
        assert first.source.simulated is True
        assert first.sampling_rate.numerator_hz == 256
        assert len(first.channels) == 2
        assert len(signal_frame_channels(first)[0]) == 32
        assert first.time.ticks == 0
        assert packets[1].time.ticks == 125_000_000

    def test_final_short_batch(self, tmp_path: Path) -> None:
        with _even_reader(tmp_path) as reader:
            # 512 samples, batch_size = round(256 * 0.1) = 26 -> 20 packets,
            # last carries 512 - 19*26 = 18 samples.
            device = ReplayDevice(reader, batch_seconds=0.1)
            packets: list[SignalFrame] = []
            device.drain(packets.append)

        assert device.batch_count == 20
        assert len(packets) == 20
        assert len(signal_frame_channels(packets[-1])[0]) == 18

    def test_explicit_single_channel(self, tmp_path: Path) -> None:
        with _even_reader(tmp_path) as reader:
            device = ReplayDevice(reader, channels=(1,), batch_seconds=0.125)
            packets: list[SignalFrame] = []
            device.drain(packets.append)

        assert device.channels == (1,)
        assert all(len(p.channels) == 1 for p in packets)


class TestChannelResolution:
    def test_auto_selects_shared_rate(self, tmp_path: Path) -> None:
        # Channel 0 at 256 Hz, channel 1 at 128 Hz — auto picks only channel 0.
        path = _write_recording(tmp_path / "mixed.edf", samples_per_record=[256, 128])
        with EdfReader(path) as reader:
            device = ReplayDevice(reader)
            assert device.channels == (0,)
            assert device.sample_rate == 256.0

    def test_mismatched_rates_rejected(self, tmp_path: Path) -> None:
        path = _write_recording(tmp_path / "mixed.edf", samples_per_record=[256, 128])
        with EdfReader(path) as reader, pytest.raises(ValueError, match="share a sample rate"):
            ReplayDevice(reader, channels=(0, 1))

    def test_empty_selection_rejected(self, tmp_path: Path) -> None:
        with (
            _even_reader(tmp_path) as reader,
            pytest.raises(ValueError, match="no channels selected"),
        ):
            ReplayDevice(reader, channels=())


class TestConstructorGuards:
    @pytest.mark.parametrize("bad", [0.0, -0.5])
    def test_batch_seconds_must_be_positive(self, tmp_path: Any, bad: Any) -> None:
        with (
            _even_reader(tmp_path) as reader,
            pytest.raises(ValueError, match="batch_seconds must be positive"),
        ):
            ReplayDevice(reader, batch_seconds=bad)

    def test_speed_must_be_non_negative(self, tmp_path: Path) -> None:
        with (
            _even_reader(tmp_path) as reader,
            pytest.raises(ValueError, match="speed must be non-negative"),
        ):
            ReplayDevice(reader, speed=-1.0)


class TestPacedReplay:
    def test_start_emits_all_packets(self, tmp_path: Path) -> None:
        with _even_reader(tmp_path) as reader:
            device = ReplayDevice(reader, batch_seconds=0.125, speed=0.0)
            lock = threading.Lock()
            packets: list[SignalFrame] = []

            def sink(packet: Any) -> Any:
                with lock:
                    packets.append(packet)

            device.start(sink)
            for _ in range(400):
                if not device.is_running:
                    break
                time.sleep(0.01)

            assert device.is_running is False
            with lock:
                assert len(packets) == device.batch_count

    def test_start_while_running_is_noop(self, tmp_path: Path) -> None:
        with _even_reader(tmp_path) as reader:
            device = ReplayDevice(reader, batch_seconds=0.125, speed=1.0)
            gate = threading.Event()
            entered = threading.Event()
            count = {"n": 0}

            def blocking_sink(_packet: Any) -> Any:
                count["n"] += 1
                entered.set()
                gate.wait(120.0)

            device.start(blocking_sink)
            assert entered.wait(120.0)
            assert device.is_running is True
            device.start(blocking_sink)  # no-op: already running
            gate.set()
            device.stop()
            assert device.is_running is False

    def test_stop_halts_mid_replay(self, tmp_path: Path) -> None:
        with _even_reader(tmp_path) as reader:
            # Real-time pacing at 0.5 s/packet: only the first packet emits
            # before stop fires.
            device = ReplayDevice(reader, batch_seconds=0.5, speed=1.0)
            lock = threading.Lock()
            packets: list[SignalFrame] = []

            def sink(packet: Any) -> Any:
                with lock:
                    packets.append(packet)

            device.start(sink)
            time.sleep(0.05)
            device.stop()

            assert device.is_running is False
            with lock:
                assert 0 < len(packets) < device.batch_count

    def test_stop_before_start_is_safe(self, tmp_path: Path) -> None:
        with _even_reader(tmp_path) as reader:
            device = ReplayDevice(reader)
            device.stop()
            assert device.is_running is False


class TestPipelineDrive:
    def test_drives_closed_loop_coordinator(self, tmp_path: Path) -> None:
        from fluctara.closedloop.coordinator import ClosedLoopCoordinator

        coordinator = ClosedLoopCoordinator(base_frequency=10.0)
        coordinator.start()
        with _even_reader(tmp_path) as reader:
            device = ReplayDevice(reader, batch_seconds=0.125)
            emitted = device.drain(coordinator.on_data)

        assert emitted == 16
        status = coordinator.status()
        assert isinstance(status, dict)
