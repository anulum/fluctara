# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop band powers at each stream's own sample rate
"""The closed loop reads each EEG stream at the sample rate the stream declares.

Band powers used to be computed as if every stream ran at 256 Hz, so a 200 Hz Ganglion's
frequencies read 1.28 times too high and a 500 Hz board's 0.51 times too low. These tests use
the real engines (``BiometricsAnalyzer`` and ``ClosedLoopController``) at the rates BrainFlow
declares for real boards: Ganglion 200 Hz, Cyton 250 Hz, Muse 2 256 Hz, BioListener 500 Hz.
A 7 Hz sine is theta and a 9.5 Hz sine is alpha at every rate.
"""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
import pytest
from brainflow.board_shim import BoardIds, BoardShim

from fluctara.biometrics.processing import (
    EEG_SAMPLE_RATE_RANGE_HZ,
    MAX_RATE_PROCESSORS,
    BiometricsAnalyzer,
    ClosedLoopController,
    band_power_window,
    declared_eeg_rate,
)
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from tests.closedloop_clock_support import PacedClock

BOARDS = [
    BoardIds.GANGLION_BOARD,
    BoardIds.CYTON_BOARD,
    BoardIds.MUSE_2_BOARD,
    BoardIds.BIOLISTENER_BOARD,
]
THETA_HZ = 7.0
ALPHA_HZ = 9.5


def _rate(board: BoardIds) -> float:
    """Return the sample rate BrainFlow declares for ``board``, in hertz."""
    return float(BoardShim.get_sampling_rate(board.value))


def _sine(hz: float, rate: float, n: int, start: int = 0) -> list[float]:
    """Return ``n`` samples of a 20 uV sine at ``hz`` sampled at ``rate``, from ``start``."""
    return [20.0 * math.sin(2 * math.pi * hz * (start + i) / rate) for i in range(n)]


def test_the_boards_cover_the_rates_under_test() -> None:
    """Premise: the four boards declare 200, 250, 256 and 500 Hz in BrainFlow."""
    assert sorted(_rate(board) for board in BOARDS) == [200.0, 250.0, 256.0, 500.0]


# --- The analyser ---------------------------------------------------------------------------


@pytest.mark.parametrize("board", BOARDS, ids=lambda b: b.name)
def test_a_sine_lands_in_its_band_at_the_stream_rate(board: BoardIds) -> None:
    """7 Hz is theta and 9.5 Hz is alpha when the window is read at the stream's rate."""
    rate = _rate(board)
    analyzer = BiometricsAnalyzer()

    window = band_power_window(rate)
    theta = analyzer.eeg_band_powers(_sine(THETA_HZ, rate, window), sample_rate=rate)
    alpha = analyzer.eeg_band_powers(_sine(ALPHA_HZ, rate, window), sample_rate=rate)

    assert theta["dominant"] == "Theta"
    assert alpha["dominant"] == "Alpha"


def test_without_a_rate_the_analyser_keeps_its_configured_rate() -> None:
    """No rate, or the configured 256 Hz, keeps the configured processor."""
    analyzer = BiometricsAnalyzer()
    signal = _sine(THETA_HZ, 256.0, 256)

    assert analyzer.eeg_band_powers(signal) == analyzer.eeg_band_powers(signal, sample_rate=None)
    assert analyzer.eeg_band_powers(signal) == analyzer.eeg_band_powers(signal, sample_rate=256.0)
    assert analyzer.eeg_rate_processor_count == 0


@pytest.mark.parametrize("rate", [0.0, -1.0, math.nan, math.inf, 63.9, 4096.1, True], ids=repr)
def test_an_unusable_rate_is_refused(rate: Any) -> None:
    """A rate that is not a finite number within 64-4096 Hz is refused."""
    analyzer = BiometricsAnalyzer()
    with pytest.raises(ValueError, match="sample rate"):
        analyzer.eeg_band_powers(_sine(THETA_HZ, 256.0, 256), sample_rate=rate)


@pytest.mark.parametrize("rate", [64, 200, 250, 256, 500, 1000, 1024, 2048, 4096])
def test_every_band_keeps_a_bin_and_tones_read_in_their_band_at_every_rate(rate: int) -> None:
    """About one second of window keeps the bin width at most 1 Hz from 64 to 4096 Hz."""
    window = band_power_window(rate)
    analyzer = BiometricsAnalyzer()

    assert rate / window <= 1.0
    for tone, band in ((2.0, "Delta"), (6.0, "Theta"), (10.0, "Alpha"), (20.0, "Beta")):
        powers = analyzer.eeg_band_powers(_sine(tone, float(rate), window), sample_rate=rate)
        assert powers["dominant"] == band, (rate, tone, powers)
    low, high = EEG_SAMPLE_RATE_RANGE_HZ
    assert (low, high) == (64.0, 4096.0)


def test_an_integer_rate_of_any_integer_type_is_accepted() -> None:
    """A numpy integer is an integer rate; only booleans are refused among integers."""
    assert declared_eeg_rate({"sample_rate": np.int64(250)}) == (True, 250.0)
    assert declared_eeg_rate({"sample_rate": True}) == (False, None)
    analyzer = BiometricsAnalyzer()
    powers = analyzer.eeg_band_powers(_sine(THETA_HZ, 500.0, 512), sample_rate=np.int64(500))
    assert powers["dominant"] == "Theta"


def test_a_thousand_distinct_rates_keep_only_a_bounded_set_of_processors() -> None:
    """Rates come from clients; each processor is kept only up to a fixed cap, oldest out."""
    analyzer = BiometricsAnalyzer()
    rates = [64.0 + 3.9 * i for i in range(1000)]
    signal = _sine(THETA_HZ, 256.0, band_power_window(max(rates)))
    for rate in rates:
        analyzer.eeg_band_powers(signal, sample_rate=rate)
        assert analyzer.eeg_rate_processor_count <= MAX_RATE_PROCESSORS

    assert MAX_RATE_PROCESSORS == 8
    assert analyzer.eeg_rate_processor_count == MAX_RATE_PROCESSORS
    # An evicted rate is rebuilt and still reads correctly.
    first = rates[0]
    theta = analyzer.eeg_band_powers(
        _sine(THETA_HZ, first, band_power_window(first)), sample_rate=first
    )
    assert theta["dominant"] == "Theta"


# --- The closed loop ------------------------------------------------------------------------


def _running_loop() -> ClosedLoopCoordinator:
    """Return a started coordinator with the engines /ws/closedloop attaches.

    The data is sent faster than real time, so a paced wall clock stands for live delivery.
    """
    coordinator = ClosedLoopCoordinator(monotonic=PacedClock())
    coordinator.configure(loop_engine=ClosedLoopController(), bio=BiometricsAnalyzer())
    coordinator.start()
    return coordinator


def _frames(board: BoardIds, hz: float, packets: int) -> list[Any]:
    """Live-shaped frames: the board's EEG channel count and rate, 0.1 s per packet."""
    rate = _rate(board)
    n_channels = len(BoardShim.get_eeg_channels(board.value))
    per_packet = int(rate // 10)
    factory = SignalFrameFactory(
        stream_id=f"brainflow:{board.name.lower()}",
        source_id=f"brainflow:{board.name.lower()}",
        source_kind="brainflow.eeg",
        channels=[
            SignalChannel(f"eeg.channel.{i}", "eeg.potential", "uV") for i in range(n_channels)
        ],
        sample_rate_hz=rate,
        epoch_id=f"epoch-{board.name}-{hz}",
        simulated=False,
    )
    return [
        factory.build(
            [_sine(hz, rate, per_packet, start=k * per_packet)] * n_channels,
            ticks=time.monotonic_ns(),
            sequence=k + 1,
        )
        for k in range(packets)
    ]


def _fired(coordinator: ClosedLoopCoordinator, frames: list[Any]) -> list[int]:
    """Return the 1-based packet numbers at which the focus rule fired."""
    fired = []
    for number, frame in enumerate(frames, start=1):
        event = coordinator.ingest_sensor_frame(frame)["event"]
        outcomes = (event or {}).get("outcomes") or []
        if any(o.get("rule_name") == "focus_low_smr" for o in outcomes):
            fired.append(number)
    return fired


@pytest.mark.parametrize("board", BOARDS, ids=lambda b: b.name)
def test_the_closed_loop_reads_theta_and_alpha_at_each_board_rate(board: BoardIds) -> None:
    """Theta fires the focus rule and alpha does not, whatever rate the board runs at."""
    packets = 30
    theta_loop = _running_loop()
    alpha_loop = _running_loop()
    try:
        assert _fired(theta_loop, _frames(board, THETA_HZ, packets)), "theta must fire"
        assert _fired(alpha_loop, _frames(board, ALPHA_HZ, packets)) == []
    finally:
        theta_loop.stop()
        alpha_loop.stop()


def _single_channel_frames(rate: float, hz: float, per_packet: int, packets: int) -> list[Any]:
    """Return ``packets`` one-channel EEG frames of ``per_packet`` samples at ``rate``."""
    factory = SignalFrameFactory(
        stream_id=f"brainflow:single:{rate:g}",
        source_id=f"brainflow:single:{rate:g}",
        source_kind="brainflow.eeg",
        channels=[SignalChannel("eeg.channel.0", "eeg.potential", "uV")],
        sample_rate_hz=rate,
        epoch_id=f"epoch-single-{rate:g}",
        simulated=False,
    )
    return [
        factory.build(
            [_sine(hz, rate, per_packet, start=k * per_packet)],
            ticks=time.monotonic_ns(),
            sequence=k + 1,
        )
        for k in range(packets)
    ]


def test_a_change_of_rate_starts_a_new_window() -> None:
    """Samples at one rate never share a band-power window with samples at another."""
    coordinator = _running_loop()
    try:
        # 250 samples at 200 Hz: short of its 256-sample window.
        assert _fired(coordinator, _single_channel_frames(200.0, THETA_HZ, 10, 25)) == []
        # Then 25-sample packets at 500 Hz restart the stream at 1.25 s of session time. The
        # new 512-sample window fills on the 21st packet (2.3 s); the rules next run at the
        # 3.0 s tick (the restarted stream's first packet ends at 1.25 s, so its anchor is
        # 1.2 s), the 36th packet, and the full window fires the focus rule there.
        assert _fired(coordinator, _single_channel_frames(500.0, THETA_HZ, 25, 50))[:1] == [36]
    finally:
        coordinator.stop()


def test_a_reading_with_an_unusable_rate_computes_no_band_powers() -> None:
    """A declared rate outside 64-4096 Hz yields no bands and no command, and no error."""
    coordinator = _running_loop()
    try:
        events = [
            coordinator.on_data(
                {"eeg_channels": [_sine(THETA_HZ, 256.0, 25, start=25 * k)], "sample_rate": 1e9}
            )
            for k in range(12)
        ]
        assert events == [None] * 12
    finally:
        coordinator.stop()


def test_a_reading_without_a_rate_is_read_at_256_hz() -> None:
    """Legacy readings carry no rate; they keep the analyser's 256 Hz."""
    coordinator = _running_loop()
    try:
        events = [
            coordinator.on_data({"eeg_channels": [_sine(THETA_HZ, 256.0, 25, start=25 * k)]})
            for k in range(12)
        ]
        fired = [
            number
            for number, event in enumerate(events, start=1)
            if event and any(o.get("rule_name") == "focus_low_smr" for o in event["outcomes"])
        ]
        assert fired[:1] == [11]
    finally:
        coordinator.stop()


@pytest.mark.parametrize("rate", [1000.0, 2048.0, 4000.0])
def test_the_closed_loop_reads_theta_and_alpha_above_one_kilohertz(rate: float) -> None:
    """Above 1 kHz the loop still reads theta as theta and alpha as alpha.

    4000 Hz is the highest rate the loop's sensor projector admits; the analyser alone is
    checked up to 4096 Hz above.
    """
    per_packet = int(rate // 10)
    theta_loop = _running_loop()
    alpha_loop = _running_loop()
    try:
        assert _fired(theta_loop, _single_channel_frames(rate, THETA_HZ, per_packet, 20))
        assert _fired(alpha_loop, _single_channel_frames(rate, ALPHA_HZ, per_packet, 20)) == []
    finally:
        theta_loop.stop()
        alpha_loop.stop()


def test_a_reading_with_an_unusable_rate_starts_new_windows() -> None:
    """Samples on either side of an unreadable packet never share a window."""
    coordinator = _running_loop()
    try:
        before = [
            coordinator.on_data(
                {"eeg_channels": [_sine(THETA_HZ, 256.0, 25, start=25 * k)], "sample_rate": 256.0}
            )
            for k in range(10)
        ]
        coordinator.on_data({"eeg_channels": [_sine(THETA_HZ, 256.0, 25)], "sample_rate": 1e9})
        after = [
            coordinator.on_data(
                {"eeg_channels": [_sine(THETA_HZ, 256.0, 25, start=25 * k)], "sample_rate": 256.0}
            )
            for k in range(12)
        ]
        fired = [
            number
            for number, event in enumerate(after, start=1)
            if event and any(o.get("rule_name") == "focus_low_smr" for o in event["outcomes"])
        ]
        assert before == [None] * 10
        # The restarted stream's first packet ends at 0.977 s (anchor 0.879 s); its window
        # fills on the 11th packet and the 2.0 s tick falls on the 12th.
        assert fired[:1] == [12]
    finally:
        coordinator.stop()
