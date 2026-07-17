# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EEG Telemetry Compatibility
"""In-process EEG telemetry compatibility service backing ``/api/v2/eeg``.

Exposes the device catalogue, a single connection, and one synthetic-or-hardware
recording session with band-power snapshots. One service instance is held per
token subject (``_get_eeg_service``) so no tenant can read or stop another's
recording.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from fluctara.biometrics.processing import BiometricsAnalyzer
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceCategory

try:
    from fluctara_engine import py_synthetic_eeg_signal as _rust_synth_eeg

    _HAS_RUST = True
except (AttributeError, ImportError):
    _HAS_RUST = False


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
)

_BAND_LIMITS: tuple[tuple[str, float, float], ...] = (
    ("delta", 0.5, 4.0),
    ("theta", 4.0, 8.0),
    ("alpha", 8.0, 13.0),
    ("beta", 13.0, 30.0),
    ("gamma", 30.0, 100.0),
)


def _now() -> datetime:
    return datetime.now(UTC)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _target_band_for_frequency(frequency_hz: float | None) -> str:
    freq = frequency_hz or 10.0
    for band, low, high in _BAND_LIMITS:
        if low <= freq < high:
            return band
    return "gamma" if freq >= 30.0 else "alpha"


def _dominant_band(powers: dict[str, float]) -> str:
    if not powers:
        return "alpha"
    return max(powers, key=lambda band: powers[band])


@dataclass
class EEGSessionRecord:
    session_id: str
    device_type: str
    target_frequency: float | None
    metadata: dict[str, Any]
    started_at: datetime
    snapshots: list[dict[str, Any]] = field(default_factory=list)


class EEGCompatibilityService:
    def __init__(self) -> None:
        self._lock = RLock()
        self._connected_device: str | None = None
        self._connected_port: str | None = None
        self._active_session: EEGSessionRecord | None = None
        self._last_summary: dict[str, Any] | None = None
        try:
            self._engine: BiometricsAnalyzer | None = BiometricsAnalyzer()
        except RuntimeError:
            self._engine = None

    def get_available_devices(self) -> list[dict[str, Any]]:
        devices = [
            {
                "device_type": info.device_type.value,
                "display_name": info.display_name,
                "sample_rate": info.sample_rate,
                "eeg_channels": len(info.eeg_channels),
                "board_id": info.board_id,
                "category": info.category.value,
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
            },
        )
        return devices

    def get_brainwave_bands(self) -> list[dict[str, Any]]:
        return [dict(item) for item in _BANDS]

    def is_connected(self) -> bool:
        return self._connected_device is not None

    def is_recording(self) -> bool:
        return self._active_session is not None

    def connect_device(self, device_type: str, port: str | None = None) -> bool:
        normalized = device_type.strip().lower()
        if normalized == "simulated":
            normalized = "synthetic_eeg"
        if normalized not in {d["device_type"] for d in self.get_available_devices()}:
            return False
        with self._lock:
            self._connected_device = normalized
            self._connected_port = port
        return True

    def disconnect_device(self) -> None:
        with self._lock:
            if self._active_session is not None:
                self.stop_session()
            self._connected_device = None
            self._connected_port = None

    def start_session(
        self, target_frequency: float | None = None, metadata: dict[str, Any] | None = None
    ) -> str | None:
        with self._lock:
            if not self.is_connected():
                return None
            self._active_session = EEGSessionRecord(
                session_id=uuid.uuid4().hex[:16],
                device_type=self._connected_device or "synthetic_eeg",
                target_frequency=target_frequency,
                metadata=metadata or {},
                started_at=_now(),
            )
            self._active_session.snapshots.append(self._snapshot(self._active_session))
            return self._active_session.session_id

    def stop_session(self) -> dict[str, Any] | None:
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            session.snapshots.append(self._snapshot(session))
            summary = self._build_summary(session, is_active=False)
            self._last_summary = summary
            self._active_session = None
            return summary

    def get_current_state(self) -> dict[str, Any] | None:
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            snapshot = self._snapshot(session)
            session.snapshots.append(snapshot)
            return snapshot

    def get_session_summary(self) -> dict[str, Any] | None:
        with self._lock:
            if self._active_session is not None:
                return self._build_summary(self._active_session, is_active=True)
            return self._last_summary

    def _snapshot(self, session: EEGSessionRecord) -> dict[str, Any]:
        target_frequency = session.target_frequency or 10.0
        signal = self._synthetic_signal(target_frequency)
        powers = self._compute_band_powers(signal, target_frequency)
        peak_frequency = self._compute_peak_frequency(signal, target_frequency)
        target_band = _target_band_for_frequency(target_frequency)
        total_power = sum(powers.values()) or 1.0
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
        }

    @staticmethod
    def _synthetic_signal(
        target_frequency: float, sample_rate: int = 256, n: int = 256
    ) -> list[float]:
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

    def _compute_band_powers(
        self, signal: list[float], target_frequency: float
    ) -> dict[str, float]:
        if self._engine is not None:
            try:
                raw = self._engine.eeg_band_powers(signal)
                return {
                    band: float(raw.get(band, 0.0))
                    for band in ("delta", "theta", "alpha", "beta", "gamma")
                }
            except Exception:
                pass

        powers: dict[str, float] = {}
        for band, low, high in _BAND_LIMITS:
            center = (low + high) / 2.0
            width = max(0.8, (high - low) / 2.0)
            distance = abs(target_frequency - center)
            powers[band] = 1.0 / (1.0 + (distance / width) ** 2)
        return powers

    def _compute_peak_frequency(self, signal: list[float], target_frequency: float) -> float:
        if self._engine is not None:
            try:
                peak = self._engine.eeg_peak_frequency(signal)
                if peak is not None:
                    return float(peak)
            except Exception:
                pass
        return target_frequency

    @staticmethod
    def _build_summary(session: EEGSessionRecord, *, is_active: bool) -> dict[str, Any]:
        snapshots = session.snapshots or []
        ratios = [float(s["entrainment_ratio"]) for s in snapshots]
        entrained = [r for r in ratios if r >= 0.45]
        latest_state = snapshots[-1] if snapshots else None
        return {
            "session_id": session.session_id,
            "device_type": session.device_type,
            "target_frequency": session.target_frequency,
            "is_active": is_active,
            "duration_seconds": round((_now() - session.started_at).total_seconds(), 2),
            "average_entrainment": round(_mean(ratios) * 100.0, 1),
            "entrainment_percentage": round((len(entrained) / len(ratios)) * 100.0, 1)
            if ratios
            else 0.0,
            "snapshot_count": len(snapshots),
            "last_state": latest_state,
            "metadata": session.metadata,
        }


class EEGConnectRequest(BaseModel):
    device_type: str = Field(default="simulated", description="EEG device type")
    port: str | None = Field(default=None, description="Optional port for hardware devices")


class EEGSessionStartRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    target_frequency: float | None = Field(default=None, description="Target frequency in Hz")
    metadata: dict[str, Any] | None = Field(default=None, description="Optional session metadata")


# One service per token subject; ``owner=None`` keeps a single shared legacy
# instance so direct/unit callers stay byte-unchanged.
_eeg_services: dict[str | None, EEGCompatibilityService] = {}


def _get_eeg_service(owner: str | None = None) -> EEGCompatibilityService:
    service = _eeg_services.get(owner)
    if service is None:
        service = EEGCompatibilityService()
        _eeg_services[owner] = service
    return service
