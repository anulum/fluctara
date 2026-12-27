# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test LSL Adapter
"""Tests for the Lab Streaming Layer inlet adapter.

Covers stream resolution (type match, optional name filter, and the
not-installed and no-stream error paths), the connect/disconnect lifecycle, the
polling stream (channel-major transpose, sample counting, empty-chunk skip), the
not-connected guard, and the sample-major → channel-major helper. ``pylsl`` is
faked with ``MagicMock`` and the ``HAS_PYLSL`` flag flipped, so the whole
adapter runs in CI without the native ``liblsl`` library — the module's
own optional import is the only environment-dependent line.
"""

from __future__ import annotations

import threading
import time
from typing import Any
from unittest.mock import MagicMock

import pytest

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro import lsl_adapter
from fluctara.devices.neuro.lsl_adapter import LslAdapter, _to_channel_major
from tests.unit._module_copy import fresh_copy


def _fake_stream(*, stream_type: str = "EEG", name: str = "MuseEEG", srate: float = 256.0) -> Any:
    """A MagicMock LSL StreamInfo with the accessors the adapter calls."""
    info = MagicMock()
    info.type.return_value = stream_type
    info.name.return_value = name
    info.nominal_srate.return_value = srate
    return info


def _install_fake_pylsl(monkeypatch: Any, *, streams: Any, chunk: Any = None) -> Any:
    """Wire a fake ``pylsl`` module and enable the adapter's live path."""
    fake = MagicMock()
    fake.resolve_streams.return_value = streams
    inlet = MagicMock()
    if streams:
        inlet.info.return_value = streams[0]
    inlet.pull_chunk.return_value = (chunk if chunk is not None else [], [])
    fake.StreamInlet.return_value = inlet
    monkeypatch.setattr(lsl_adapter, "pylsl", fake, raising=False)
    monkeypatch.setattr(lsl_adapter, "HAS_PYLSL", True)
    return fake, inlet


class TestConnect:
    """Stream discovery, filtering, and missing-dependency refusal tests for LslAdapter."""

    def test_not_installed_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Absent pylsl degrades HAS_PYLSL to False at import and refuses connect()."""
        copy = fresh_copy(lsl_adapter, monkeypatch, modules={"pylsl": None})
        assert copy.HAS_PYLSL is False
        transport_errors = copy._TRANSPORT_ERRORS
        assert transport_errors == (OSError,)
        with pytest.raises(RuntimeError, match="pylsl not installed"):
            copy.LslAdapter().connect()

        monkeypatch.setattr(lsl_adapter, "HAS_PYLSL", False)
        adapter = LslAdapter()
        with pytest.raises(RuntimeError, match="pylsl not installed"):
            adapter.connect()

    def test_resolves_and_opens_inlet(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Connecting to a matching stream opens the inlet and records nominal sample rate."""
        _install_fake_pylsl(monkeypatch, streams=[_fake_stream(srate=256.0)])
        adapter = LslAdapter(stream_type="EEG")
        adapter.connect()
        assert adapter.is_connected is True
        assert adapter.sample_rate == 256.0

    def test_filters_by_name(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Connecting with a name filter selects the matching stream from candidates."""
        streams = [_fake_stream(name="Other"), _fake_stream(name="Muse")]
        _install_fake_pylsl(monkeypatch, streams=streams)
        adapter = LslAdapter(name="Muse")
        adapter.connect()
        assert adapter.is_connected is True

    def test_no_matching_type_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Connecting raises RuntimeError when no resolved stream matches the requested type."""
        _install_fake_pylsl(monkeypatch, streams=[_fake_stream(stream_type="ECG")])
        adapter = LslAdapter(stream_type="EEG")
        with pytest.raises(RuntimeError, match="no LSL stream found"):
            adapter.connect()

    def test_no_matching_name_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Connecting raises RuntimeError when no resolved stream matches the requested name."""
        _install_fake_pylsl(monkeypatch, streams=[_fake_stream(name="Other")])
        adapter = LslAdapter(name="Muse")
        with pytest.raises(RuntimeError, match="no LSL stream found"):
            adapter.connect()


class TestLifecycle:
    """Connection teardown and pre-connect guard tests for LslAdapter."""

    def test_disconnect_closes_inlet(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Disconnecting an active adapter closes its inlet and marks it disconnected."""
        _, inlet = _install_fake_pylsl(monkeypatch, streams=[_fake_stream()])
        adapter = LslAdapter()
        adapter.connect()
        adapter.disconnect()
        assert adapter.is_connected is False
        inlet.close_stream.assert_called_once()

    def test_disconnect_without_connect_is_safe(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Disconnecting before any connection leaves the adapter disconnected without raising."""
        monkeypatch.setattr(lsl_adapter, "HAS_PYLSL", False)
        adapter = LslAdapter()
        adapter.disconnect()
        assert adapter.is_connected is False

    def test_start_stream_requires_connect(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Starting a stream before connect() raises RuntimeError."""
        monkeypatch.setattr(lsl_adapter, "HAS_PYLSL", False)
        adapter = LslAdapter()
        with pytest.raises(RuntimeError, match="Not connected"):
            adapter.start_stream(lambda _packet: None)


class TestStreaming:
    """Polling thread emission and empty-chunk handling tests for LslAdapter."""

    def test_emits_channel_major_packets(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Non-empty LSL chunks emit channel-major canonical frames and count samples."""
        # Two samples of two channels each -> transposed to two channels.
        chunk = [[1.0, 2.0], [3.0, 4.0]]
        _install_fake_pylsl(monkeypatch, streams=[_fake_stream(srate=128.0)], chunk=chunk)
        adapter = LslAdapter()
        adapter.connect()

        got = threading.Event()
        packets: list[SignalFrame] = []
        lock = threading.Lock()

        def sink(packet: Any) -> Any:
            with lock:
                packets.append(packet)
            got.set()

        adapter.start_stream(sink)
        assert got.wait(120.0)
        adapter.stop_stream()

        assert adapter.is_streaming is False
        with lock:
            first = packets[0]
        assert signal_frame_channels(first) == [[1.0, 3.0], [2.0, 4.0]]
        assert first.sampling_rate.numerator_hz == 128
        assert first.quality[0].code == "lsl_source_clock_unverified"
        assert first.source.simulated is False
        assert adapter.samples_received >= 2

    def test_skips_empty_chunks(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Empty LSL poll responses deliver no frames and keep sample count at zero."""
        _install_fake_pylsl(monkeypatch, streams=[_fake_stream()], chunk=[])
        adapter = LslAdapter()
        adapter.connect()

        packets: list[SignalFrame] = []
        adapter.start_stream(packets.append)
        time.sleep(0.05)
        adapter.stop_stream()

        assert packets == []
        assert adapter.samples_received == 0


class TestTranspose:
    """Sample-major to channel-major matrix transposition tests."""

    def test_channel_major(self) -> None:
        """Multi-sample chunks transpose into one list per channel."""
        assert _to_channel_major([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]) == [
            [1.0, 4.0],
            [2.0, 5.0],
            [3.0, 6.0],
        ]

    def test_single_sample(self) -> None:
        """Single-sample chunks transpose into single-element channel lists."""
        assert _to_channel_major([[7.0, 8.0]]) == [[7.0], [8.0]]
