# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Closed-Loop Replay Validation
"""Exercise the replay-driven closed-loop harness against the real controller."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from fluctara.closedloop.frequency_controller import FrequencyController
from fluctara.replay.closed_loop import validate_closed_loop
from fluctara.replay.edf import EdfReader
from tests.unit._edf_fixture import write_edf

_FS = 256


def _edf(
    path: Path,
    *,
    freqs: tuple[float, ...] = (10.0, 10.0),
    seconds: float = 8.0,
    amp: float = 30.0,
    samples_per_record: list[int] | None = None,
) -> Path:
    n_records = int(seconds)
    spr = samples_per_record or [_FS] * len(freqs)
    time = np.arange(spr[0] * n_records) / _FS
    channels = [
        amp * np.sin(2 * np.pi * freq * time[: spr[i] * n_records] + 0.2 * i)
        for i, freq in enumerate(freqs)
    ]
    return write_edf(path, channels, spr, n_records)


def test_loop_stays_in_band_and_tracks_coherence(tmp_path: Path) -> None:
    # Two slightly detuned tones → the phase relation drifts → coherence varies.
    path = _edf(tmp_path / "eeg.edf", freqs=(10.0, 10.5))
    with EdfReader(path) as reader:
        report = validate_closed_loop(
            reader, channels=(0, 1), control_rate_hz=128.0, window_seconds=2.0
        )
    assert report.n_windows >= 2
    assert report.n_adjustments == report.n_windows  # default controller updates every window
    assert report.in_band is True
    assert report.beat_min_hz >= FrequencyController.MIN_BEAT_HZ
    assert report.beat_max_hz <= FrequencyController.MAX_BEAT_HZ
    assert report.latency_within_budget is True
    assert report.n_protocol_switches == 0


def test_default_channels_take_first_two(tmp_path: Path) -> None:
    path = _edf(tmp_path / "eeg3.edf", freqs=(10.0, 10.5, 11.0))
    with EdfReader(path) as reader:
        report = validate_closed_loop(reader, control_rate_hz=128.0, window_seconds=2.0)
    assert report.n_channels == 2


def test_dead_channels_use_uniform_weighting_and_flat_coherence(tmp_path: Path) -> None:
    # Both channels flat → quality weights sum to zero → uniform-weight fallback (no
    # divide-by-zero) and a perfectly constant order parameter → the correlation guard
    # path (no variance to correlate) reports tracking true.
    path = write_edf(
        tmp_path / "dead.edf",
        [np.zeros(_FS * 8), np.zeros(_FS * 8)],
        [_FS, _FS],
        8,
    )
    with EdfReader(path) as reader:
        report = validate_closed_loop(
            reader, channels=(0, 1), control_rate_hz=128.0, window_seconds=2.0
        )
    assert report.n_windows >= 1
    assert np.isfinite(report.coherence_mean)
    assert report.coherence_beat_correlation == 0.0
    assert report.tracks_coherence is True


def test_injected_controller_min_interval_limits_updates(tmp_path: Path) -> None:
    path = _edf(tmp_path / "eeg.edf", freqs=(10.0, 10.5))
    slow = FrequencyController(min_interval_s=5.0)  # replay is far faster than 5 s
    with EdfReader(path) as reader:
        report = validate_closed_loop(
            reader, channels=(0, 1), control_rate_hz=128.0, window_seconds=2.0, controller=slow
        )
    # Only the first window clears the interval gate; the rest return None.
    assert report.n_adjustments == 1
    assert report.n_windows > 1


def test_protocol_switch_applies_and_stays_in_band(tmp_path: Path) -> None:
    path = _edf(tmp_path / "eeg.edf", freqs=(10.0, 10.5))
    with EdfReader(path) as reader:
        report = validate_closed_loop(
            reader,
            channels=(0, 1),
            control_rate_hz=128.0,
            window_seconds=2.0,
            protocol_switches={1: 20.0},  # a large rule delta that must be clamped
        )
    assert report.n_protocol_switches == 1
    assert report.in_band is True
    assert report.beat_max_hz <= FrequencyController.MAX_BEAT_HZ


def test_max_windows_caps_iterations(tmp_path: Path) -> None:
    path = _edf(tmp_path / "eeg.edf", freqs=(10.0, 10.5), seconds=8.0)
    with EdfReader(path) as reader:
        report = validate_closed_loop(
            reader, channels=(0, 1), control_rate_hz=128.0, window_seconds=1.0, max_windows=2
        )
    assert report.n_windows == 2


def test_max_samples_caps_read(tmp_path: Path) -> None:
    path = _edf(tmp_path / "eeg.edf", freqs=(10.0, 10.5), seconds=8.0)
    with EdfReader(path) as reader:
        full = validate_closed_loop(
            reader, channels=(0, 1), control_rate_hz=128.0, window_seconds=2.0
        )
    with EdfReader(path) as reader:
        capped = validate_closed_loop(
            reader,
            channels=(0, 1),
            control_rate_hz=128.0,
            window_seconds=2.0,
            max_samples=_FS * 4,
        )
    assert capped.n_windows < full.n_windows


def test_tiny_budget_flags_latency(tmp_path: Path) -> None:
    path = _edf(tmp_path / "eeg.edf", freqs=(10.0, 10.5))
    with EdfReader(path) as reader:
        report = validate_closed_loop(
            reader,
            channels=(0, 1),
            control_rate_hz=128.0,
            window_seconds=2.0,
            latency_budget_ms=0.0,  # nothing runs in zero time
        )
    assert report.latency_within_budget is False


def test_requires_two_channels(tmp_path: Path) -> None:
    path = _edf(tmp_path / "eeg.edf")
    with EdfReader(path) as reader, pytest.raises(ValueError, match="at least two channels"):
        validate_closed_loop(reader, channels=(0,))


def test_channels_must_share_sample_rate(tmp_path: Path) -> None:
    path = _edf(tmp_path / "mixed.edf", freqs=(10.0, 10.0), samples_per_record=[_FS, _FS // 2])
    with EdfReader(path) as reader, pytest.raises(ValueError, match="share one sample rate"):
        validate_closed_loop(reader, channels=(0, 1))


def test_recording_shorter_than_window_raises(tmp_path: Path) -> None:
    path = _edf(tmp_path / "short.edf", freqs=(10.0, 10.5), seconds=1.0)
    with (
        EdfReader(path) as reader,
        pytest.raises(ValueError, match="shorter than one control window"),
    ):
        validate_closed_loop(reader, channels=(0, 1), control_rate_hz=128.0, window_seconds=10.0)
