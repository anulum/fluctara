# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import threading
import time

import numpy as np

from fluctara.devices.neuro.synthetic import (
    SyntheticDevice,
    SyntheticEEGConfig,
    SyntheticHRConfig,
)


def test_not_running_before_start():
    dev = SyntheticDevice()
    assert not dev.is_running


def test_generates_eeg_correct_shape():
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


def test_eeg_fft_peaks_near_configured_frequency():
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


def test_stop_halts_callbacks():
    dev = SyntheticDevice(eeg_config=SyntheticEEGConfig(sample_rate=256))
    count = {"n": 0}
    dev.start(lambda d: count.__setitem__("n", count["n"] + 1))
    time.sleep(0.25)
    dev.stop()
    n_after_stop = count["n"]
    time.sleep(0.3)
    assert count["n"] == n_after_stop
    assert not dev.is_running


def test_hr_intervals_near_expected():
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


def test_hr_variability_matches_config():
    cfg = SyntheticHRConfig(bpm=60.0, rr_variability_ms=30.0)
    dev = SyntheticDevice(eeg_config=None, hr_config=cfg)
    rr_values: list[float] = []
    dev.start(lambda d: rr_values.append(d["hr_rr_ms"]) if "hr_rr_ms" in d else None)
    time.sleep(3.0)
    dev.stop()

    if len(rr_values) >= 3:
        std = np.std(rr_values)
        assert std > 1.0
