# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EEG Telemetry Compatibility
"""In-process EEG telemetry compatibility service backing ``/api/v2/eeg``.

Exposes the device catalogue, one simulated connection and one recording session with
band-power snapshots. Only the simulated source connects here: it generates a signal at
the session's target frequency, so its band powers, peak frequency and entrainment ratio
describe the generator, not a person, and every snapshot and summary says so. A physical
EEG type is refused with 501; physical devices connect through ``/api/v1/devices``.
Earlier versions accepted any catalogued EEG type, labelled the generated signal with that
device's name, and without the Rust engine reported band powers from a curve centred on
the target frequency and the target itself as the peak.

One service instance is held per token subject (``_get_eeg_service``) so no tenant can
read or stop another's recording.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import RLock
from typing import TYPE_CHECKING, Any, cast

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.retention import checked
from fluctara.biometrics.processing import BiometricsAnalyzer
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceCategory, DeviceType
from fluctara.devices.provider_integration import (
    ProviderIntegrationUnavailable,
    catalogue_requirement,
)

if TYPE_CHECKING:
    from fluctara_engine import py_synthetic_eeg_signal as _rust_synth_eeg
else:
    try:
        from fluctara_engine import py_synthetic_eeg_signal as _rust_synth_eeg
    except AttributeError, ImportError:
        _rust_synth_eeg = None

_HAS_RUST = _rust_synth_eeg is not None


_BANDS: tuple[dict[str, Any], ...] = (
    {
        "id": "delta",
        "name": "Delta",
        "range_hz": [0.5, 4.0],
        "description": "Deep sleep and restorative physiology.",
    },
    {
        "id": "theta",
        "name": "Theta",
        "range_hz": [4.0, 8.0],
        "description": "Meditation, creativity, and memory encoding.",
    },
    {
        "id": "alpha",
        "name": "Alpha",
        "range_hz": [8.0, 13.0],
        "description": "Relaxed wakefulness and calm focus.",
    },
    {
        "id": "beta",
        "name": "Beta",
        "range_hz": [13.0, 30.0],
        "description": "Active thinking and task engagement.",
    },
    {
        "id": "gamma",
        "name": "Gamma",
        "range_hz": [30.0, 100.0],
        "description": "High-frequency integration and cognition.",
    },
    {
        "id": "smr",
        "name": "Sensorimotor rhythm",
        "range_hz": [12.0, 15.0],
        "description": (
            "Sub-band over the sensorimotor cortex; it overlaps alpha and beta, so its power "
            "is reported beside the five bands and is not part of their total."
        ),
    },
)

_BAND_LIMITS: tuple[tuple[str, float, float], ...] = (
    ("delta", 0.5, 4.0),
    ("theta", 4.0, 8.0),
    ("alpha", 8.0, 13.0),
    ("beta", 13.0, 30.0),
    ("gamma", 30.0, 100.0),
)


_PRIMARY_BANDS: tuple[str, ...] = tuple(band for band, _, _ in _BAND_LIMITS)

# The Rust ``EEGProcessor.band_powers`` (fluctara-signal ``eeg.rs``) measures the five bands
# half-open, so a bin on a shared edge belongs to the upper band, with gamma closed at
# 100 Hz, and the overlapping SMR sub-band with both edges included. The pure-Python
# spectrum mirrors it so both paths report the same numbers.
_SMR_LIMITS = (12.0, 15.0)

SIMULATED_BASIS = (
    "Generated signal at the target frequency; band powers, peak and entrainment describe "
    "the generator, not a person."
)
_SIMULATED_TYPE = "synthetic_eeg"
_PHYSICAL_ROUTE_REQUIREMENT = (
    "This route records only the simulated source; connect physical EEG through "
    "/api/v1/devices and /ws/devices."
)


def _now() -> datetime:
    """Return the current UTC time."""
    return datetime.now(UTC)


def _power_spectrum(signal: list[float], sample_rate: int) -> tuple[np.ndarray, np.ndarray]:
    """Return the one-sided Hann-windowed power spectrum the Rust FFT processor computes."""
    n = len(signal)
    spectrum = np.fft.fft(np.asarray(signal, dtype=float) * np.hanning(n))
    half = n // 2 + 1
    freqs = np.arange(half, dtype=float) * sample_rate / n
    power = np.abs(spectrum[:half]) ** 2 / float(n * n)
    return freqs, power


def _spectrum_band_powers(signal: list[float], sample_rate: int) -> dict[str, float]:
    """Sum spectrum power in the five half-open bands and the closed SMR sub-band."""
    freqs, power = _power_spectrum(signal, sample_rate)
    powers = {
        band: float(
            power[(freqs >= low) & ((freqs <= high) if band == "gamma" else (freqs < high))].sum()
        )
        for band, low, high in _BAND_LIMITS
    }
    low, high = _SMR_LIMITS
    powers["smr"] = float(power[(freqs >= low) & (freqs <= high)].sum())
    return powers


def _spectrum_peak_frequency(signal: list[float], sample_rate: int) -> float:
    """Return the frequency of maximum power in 0.5–100 Hz, the last one on ties."""
    freqs, power = _power_spectrum(signal, sample_rate)
    mask = (freqs >= 0.5) & (freqs <= 100.0)
    in_range_freqs = freqs[mask]
    in_range_power = power[mask]
    last = len(in_range_power) - 1 - int(np.argmax(in_range_power[::-1]))
    return float(in_range_freqs[last])


def _target_band_for_frequency(frequency_hz: float | None) -> str:
    """Return the documented band containing the target, or the nearest band outside them."""
    freq = frequency_hz or 10.0
    for band, low, high in _BAND_LIMITS:
        if low <= freq < high:
            return band
    return "gamma" if freq >= 30.0 else "delta"


def _dominant_band(powers: dict[str, float]) -> str:
    """Return the primary band with the most power; the SMR sub-band never dominates."""
    return max(_PRIMARY_BANDS, key=lambda band: powers[band])


@dataclass
class EEGSessionRecord:
    """Count every snapshot and keep the last state for the session summary."""

    session_id: str
    device_type: str
    target_frequency: float | None
    metadata: dict[str, Any]
    started_at: datetime
    snapshots: list[dict[str, Any]] = field(default_factory=list)
    snapshot_count: int = field(default=0, init=False)
    entrained_count: int = field(default=0, init=False)
    _ratio_sum: float = field(default=0.0, init=False)
    _correction: float = field(default=0.0, init=False)

    def __post_init__(self) -> None:
        """Include readings provided to the original record constructor."""
        for state in self.snapshots:
            self._count(float(state["entrainment_ratio"]))

    def _count(self, ratio: float) -> None:
        """Use compensated addition to match summing the original list of floats."""
        self.snapshot_count += 1
        self.entrained_count += int(ratio >= 0.45)
        total = self._ratio_sum + ratio
        if abs(self._ratio_sum) >= abs(ratio):
            self._correction += (self._ratio_sum - total) + ratio
        else:
            self._correction += (ratio - total) + self._ratio_sum
        self._ratio_sum = total

    def record(self, state: dict[str, Any]) -> None:
        """Include one more reading and keep only the latest snapshot."""
        self._count(float(state["entrainment_ratio"]))
        self.snapshots = [state]

    @property
    def average_entrainment(self) -> float:
        """Return the percentage with the same rounding as the batch mean."""
        if not self.snapshot_count:
            return 0.0
        total = self._ratio_sum + self._correction
        return round(total / self.snapshot_count * 100.0, 1)


class EEGCompatibilityService:
    """One account's simulated EEG connection and session."""

    def __init__(self) -> None:
        """Start disconnected, using the Rust analyser when it is installed."""
        self._lock = RLock()
        self._connected_device: str | None = None
        self._active_session: EEGSessionRecord | None = None
        self._last_summary: dict[str, Any] | None = None
        try:
            self._engine: BiometricsAnalyzer | None = BiometricsAnalyzer()
        except RuntimeError:
            self._engine = None

    def get_available_devices(self) -> list[dict[str, Any]]:
        """List the simulated source and the catalogue's EEG devices with their status."""
        devices = [
            {
                "device_type": info.device_type.value,
                "display_name": info.display_name,
                "sample_rate": info.sample_rate,
                "eeg_channels": len(info.eeg_channels),
                "board_id": info.board_id,
                "category": info.category.value,
                "integration": info.integration.value,
                "connects_here": info.device_type is DeviceType.SYNTHETIC_EEG,
            }
            for info in DEVICE_CATALOG.values()
            if info.category == DeviceCategory.EEG
        ]
        devices.sort(key=lambda item: item["display_name"])
        devices.insert(
            0,
            {
                "device_type": "simulated",
                "display_name": "Simulated EEG",
                "sample_rate": 256,
                "eeg_channels": 8,
                "board_id": -1,
                "category": "eeg",
                "integration": "simulated_unqualified",
                "connects_here": True,
            },
        )
        return devices

    def get_brainwave_bands(self) -> list[dict[str, Any]]:
        """Return the documented brainwave bands."""
        return [dict(item) for item in _BANDS]

    def is_connected(self) -> bool:
        """Report whether the simulated source is connected."""
        with self._lock:
            return self._connected_device is not None

    def is_recording(self) -> bool:
        """Report whether a session is active."""
        with self._lock:
            return self._active_session is not None

    def connect_device(self, device_type: str, port: str | None = None) -> bool:
        """Connect the simulated source; refuse a physical EEG type; reject an unknown one.

        Returns ``False`` for a type that is not a catalogued EEG device, and raises
        :class:`ProviderIntegrationUnavailable` for a physical one.
        """
        del port  # Only the simulated source connects. It has no hardware port.
        normalized = device_type.strip().lower()
        if normalized == "simulated":
            normalized = _SIMULATED_TYPE
        eeg_types = {
            info.device_type.value: info.device_type
            for info in DEVICE_CATALOG.values()
            if info.category == DeviceCategory.EEG
        }
        if normalized not in eeg_types:
            return False
        if normalized != _SIMULATED_TYPE:
            catalogued = eeg_types[normalized]
            raise ProviderIntegrationUnavailable(
                catalogued.value,
                "Recording physical EEG through /api/v2/eeg",
                f"{_PHYSICAL_ROUTE_REQUIREMENT} {catalogue_requirement(catalogued)}",
            )
        with self._lock:
            self._connected_device = normalized
        return True

    def disconnect_device(self) -> None:
        """Stop any session and disconnect."""
        with self._lock:
            if self._active_session is not None:
                self.stop_session()
            self._connected_device = None

    def start_session(
        self, target_frequency: float | None = None, metadata: dict[str, Any] | None = None
    ) -> str | None:
        """Start a simulated session, or return ``None`` when nothing is connected."""
        with self._lock:
            if not self.is_connected():
                return None
            self._active_session = EEGSessionRecord(
                session_id=uuid.uuid4().hex[:16],
                device_type=_SIMULATED_TYPE,
                target_frequency=target_frequency,
                metadata=checked(metadata or {}),
                started_at=_now(),
            )
            self._active_session.record(self._snapshot(self._active_session))
            return self._active_session.session_id

    def stop_session(self) -> dict[str, Any] | None:
        """Stop the session and return its summary, or ``None`` when none is active."""
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            session.record(self._snapshot(session))
            summary = self._build_summary(session, is_active=False)
            self._last_summary = summary
            self._active_session = None
            return summary

    def get_current_state(self) -> dict[str, Any] | None:
        """Take and return a new snapshot of the active session."""
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            snapshot = self._snapshot(session)
            session.record(snapshot)
            return snapshot

    def get_session_summary(self) -> dict[str, Any] | None:
        """Return the active session's summary, or the last finished one."""
        with self._lock:
            if self._active_session is not None:
                return self._build_summary(self._active_session, is_active=True)
            return self._last_summary

    def _snapshot(self, session: EEGSessionRecord) -> dict[str, Any]:
        """Analyse a newly generated signal at the session's target frequency."""
        target_frequency = session.target_frequency or 10.0
        signal = self._synthetic_signal(target_frequency)
        powers = self._compute_band_powers(signal)
        peak_frequency = self._compute_peak_frequency(signal)
        target_band = _target_band_for_frequency(target_frequency)
        total_power = sum(powers[band] for band in _PRIMARY_BANDS) or 1.0
        entrainment_ratio = min(1.0, max(0.0, powers.get(target_band, 0.0) / total_power))
        elapsed = max(0.0, (_now() - session.started_at).total_seconds())
        return {
            "timestamp": _now().isoformat(),
            "device_type": session.device_type,
            "target_frequency": target_frequency,
            "peak_frequency_hz": round(peak_frequency, 2),
            "dominant_band": _dominant_band(powers),
            "band_powers": {k: round(v, 4) for k, v in powers.items()},
            "entrainment_ratio": round(entrainment_ratio, 3),
            "artifact_detected": False,
            "elapsed_seconds": round(elapsed, 2),
            "simulated": True,
            "basis": SIMULATED_BASIS,
        }

    @staticmethod
    def _synthetic_signal(
        target_frequency: float, sample_rate: int = 256, n: int = 256
    ) -> list[float]:
        """Generate the simulated signal: the target, a 10 Hz component and a harmonic."""
        if _HAS_RUST:
            return list(_rust_synth_eeg(target_frequency, sample_rate, n))
        signal: list[float] = []
        for i in range(n):
            t = i / sample_rate
            value = (
                math.sin(2 * math.pi * target_frequency * t)
                + 0.35 * math.sin(2 * math.pi * 10.0 * t)
                + 0.15 * math.sin(2 * math.pi * 2.0 * target_frequency * t)
            )
            signal.append(value)
        return signal

    def _compute_band_powers(self, signal: list[float]) -> dict[str, float]:
        """Return band powers from the Rust analyser, or from the identical Python spectrum."""
        if self._engine is not None:
            raw = self._engine.eeg_band_powers(signal)
            spectrum = {
                "delta": raw["delta"],
                "theta": raw["theta"],
                "alpha": raw["alpha"],
                "beta": raw["beta"],
                "gamma": raw["gamma"],
                "smr": raw["smr"],
            }
            return {band: spectrum[band] for band in (*_PRIMARY_BANDS, "smr")}
        return _spectrum_band_powers(signal, 256)

    def _compute_peak_frequency(self, signal: list[float]) -> float:
        """Return the peak frequency from the Rust analyser, or from the Python spectrum."""
        if self._engine is not None:
            # The generated signal always has power inside 0.5–100 Hz, so the analyser
            # returns a peak and never its no-bins ``None``.
            return float(cast(float, self._engine.eeg_peak_frequency(signal)))
        return _spectrum_peak_frequency(signal, 256)

    @staticmethod
    def _build_summary(session: EEGSessionRecord, *, is_active: bool) -> dict[str, Any]:
        """Summarise a session's snapshots."""
        count = session.snapshot_count
        return {
            "session_id": session.session_id,
            "device_type": session.device_type,
            "target_frequency": session.target_frequency,
            "is_active": is_active,
            "duration_seconds": round((_now() - session.started_at).total_seconds(), 2),
            "average_entrainment": session.average_entrainment,
            "entrainment_percentage": round(session.entrained_count / count * 100.0, 1),
            "snapshot_count": count,
            "last_state": session.snapshots[-1],
            "metadata": session.metadata,
            "simulated": True,
            "basis": SIMULATED_BASIS,
        }


class EEGConnectRequest(BaseModel):
    """Device type to connect; only ``simulated`` connects here."""

    device_type: str = Field(default="simulated", description="EEG device type")
    port: str | None = Field(default=None, description="Optional port for hardware devices")


class EEGSessionStartRequest(BaseModel):
    """Target frequency and metadata for a simulated session."""

    model_config = ConfigDict(allow_inf_nan=False)
    target_frequency: float | None = Field(default=None, description="Target frequency in Hz")
    metadata: dict[str, Any] | None = Field(default=None, description="Optional session metadata")


# One service per token subject; ``owner=None`` keeps a single shared legacy
# instance so direct/unit callers stay byte-unchanged.
_SERVICES_LOCK = RLock()
_eeg_services: dict[str | None, EEGCompatibilityService] = {}


def _get_eeg_service(owner: str | None = None) -> EEGCompatibilityService:
    """Return the service for ``owner``, creating it on first use."""
    with _SERVICES_LOCK:
        service = _eeg_services.get(owner)
        if service is None:
            service = EEGCompatibilityService()
            _eeg_services[owner] = service
        return service


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s process-memory EEG compatibility service instance."""
    with _SERVICES_LOCK:
        return int(_eeg_services.pop(user_id, None) is not None)
