# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Synthetic Device

from __future__ import annotations

import time

import numpy as np

from fluctara.devices.neuro.synthetic import (
    SyntheticDevice,
    SyntheticEEGConfig,
    SyntheticHRConfig,
)


def test_not_running_before_start() -> None:
    dev = SyntheticDevice()
    assert not dev.is_running


def test_generates_eeg_correct_shape() -> None:
    cfg = SyntheticEEGConfig(num_channels=4, sample_rate=256)
    dev = SyntheticDevice(eeg_config=cfg)
    received = []
    dev.start(lambda d: received.append(d))
    time.sleep(0.35)
    dev.stop()
    assert len(received) > 0
    first = received[0]
    assert "eeg_channels" in first
    assert len(first["eeg_channels"]) == 4
    assert len(first["eeg_channels"][0]) > 0


def test_eeg_fft_peaks_near_configured_frequency() -> None:
    freq = 10.0
    cfg = SyntheticEEGConfig(frequency_hz=freq, noise_amplitude_uv=0.1, sample_rate=256)
    dev = SyntheticDevice(eeg_config=cfg)
    all_samples: list[float] = []
    dev.start(lambda d: all_samples.extend(d.get("eeg_channels", [[]])[0]))
    time.sleep(0.6)
    dev.stop()

    signal = np.array(all_samples[:256])
    fft = np.abs(np.fft.rfft(signal))
    freqs = np.fft.rfftfreq(len(signal), d=1.0 / 256.0)
    peak_idx = np.argmax(fft[1:]) + 1
    peak_hz = freqs[peak_idx]
    assert abs(peak_hz - freq) < 2.0


def test_stop_halts_callbacks() -> None:
    dev = SyntheticDevice(eeg_config=SyntheticEEGConfig(sample_rate=256))
    count = {"n": 0}
    dev.start(lambda d: count.__setitem__("n", count["n"] + 1))
    time.sleep(0.25)
    dev.stop()
    n_after_stop = count["n"]
    time.sleep(0.3)
    assert count["n"] == n_after_stop
    assert not dev.is_running


def test_start_is_idempotent_while_device_is_running() -> None:
    dev = SyntheticDevice()
    first_callback: list[dict[str, object]] = []
    second_callback: list[dict[str, object]] = []

    dev.start(first_callback.append)
    dev.start(second_callback.append)
    time.sleep(0.15)
    dev.stop()

    assert first_callback
    assert second_callback == []


def test_stop_before_start_is_safe() -> None:
    dev = SyntheticDevice()

    dev.stop()

    assert not dev.is_running


def test_hr_intervals_near_expected() -> None:
    bpm = 72.0
    cfg = SyntheticHRConfig(bpm=bpm, rr_variability_ms=5.0)
    dev = SyntheticDevice(eeg_config=None, hr_config=cfg)
    rr_values: list[float] = []
    dev.start(lambda d: rr_values.append(d["hr_rr_ms"]) if "hr_rr_ms" in d else None)
    time.sleep(2.0)
    dev.stop()

    expected_rr = 60000.0 / bpm
    assert len(rr_values) > 0
    mean_rr = np.mean(rr_values)
    assert abs(mean_rr - expected_rr) < 50.0


def test_hr_variability_matches_config() -> None:
    cfg = SyntheticHRConfig(bpm=180.0, rr_variability_ms=30.0)
    dev = SyntheticDevice(eeg_config=None, hr_config=cfg)
    rr_values: list[float] = []
    dev.start(lambda d: rr_values.append(d["hr_rr_ms"]) if "hr_rr_ms" in d else None)
    time.sleep(1.6)
    dev.stop()

    assert len(rr_values) >= 3
    assert np.std(rr_values) > 1.0
