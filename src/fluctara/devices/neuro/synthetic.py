# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Synthetic EEG + HR generator for testing without hardware."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class SyntheticEEGConfig:
    frequency_hz: float = 10.0
    amplitude_uv: float = 30.0
    noise_amplitude_uv: float = 5.0
    sample_rate: int = 256
    num_channels: int = 8
    seed: int = 42


@dataclass
class SyntheticHRConfig:
    bpm: float = 72.0
    rr_variability_ms: float = 30.0
    seed: int = 42


@dataclass
class SyntheticDevice:
    eeg_config: SyntheticEEGConfig | None = field(default_factory=SyntheticEEGConfig)
    hr_config: SyntheticHRConfig | None = None
    _stop_event: threading.Event = field(default_factory=threading.Event, repr=False)
    _thread: threading.Thread | None = field(default=None, repr=False)
    _sample_index: int = field(default=0, repr=False)

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, callback: Callable[[dict[str, Any]], None]) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self._sample_index = 0
        self._thread = threading.Thread(target=self._run, args=(callback,), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _run(self, callback: Callable[[dict[str, Any]], None]) -> None:
        eeg_rng = np.random.default_rng(self.eeg_config.seed if self.eeg_config else 42)
        hr_rng = np.random.default_rng(self.hr_config.seed if self.hr_config else 43)

        batch_size = max(1, (self.eeg_config.sample_rate if self.eeg_config else 256) // 10)
        batch_interval = 0.1
        hr_interval = 60.0 / self.hr_config.bpm if self.hr_config else None
        hr_next = time.monotonic() + hr_interval if hr_interval else None

        while not self._stop_event.is_set():
            now = time.monotonic()
            data: dict[str, Any] = {"timestamp": time.time()}

            if self.eeg_config:
                cfg = self.eeg_config
                t = (self._sample_index + np.arange(batch_size)) / cfg.sample_rate
                channels = []
                for _ in range(cfg.num_channels):
                    signal = cfg.amplitude_uv * np.sin(2.0 * np.pi * cfg.frequency_hz * t)
                    signal += cfg.noise_amplitude_uv * eeg_rng.standard_normal(batch_size)
                    channels.append(signal.tolist())
                data["eeg_channels"] = channels
                data["sample_rate"] = cfg.sample_rate
                self._sample_index += batch_size

            if self.hr_config and hr_next is not None and now >= hr_next:
                mean_rr = 60000.0 / self.hr_config.bpm
                rr_ms = mean_rr + self.hr_config.rr_variability_ms * hr_rng.standard_normal()
                data["hr_rr_ms"] = max(300.0, min(2000.0, rr_ms))
                hr_next = now + (rr_ms / 1000.0)

            callback(data)
            self._stop_event.wait(batch_interval)
