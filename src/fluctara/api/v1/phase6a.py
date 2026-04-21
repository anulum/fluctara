# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 6A Compatibility
"""CCW Standalone Phase 6A scientific-validation compatibility routes."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import RLock
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Body, HTTPException, Query

try:
    from fluctara_engine import py_synthetic_eeg_signal as _rust_synth_eeg  # type: ignore[import-untyped]

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False
from pydantic import BaseModel, Field

from fluctara.api.v1.genus import GENUS_PROTOCOL
from fluctara.biometrics.engine import BiometricsEngine
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceCategory
from fluctara.intelligence.effectiveness import (
    DEFAULT_WEIGHTS,
    GOAL_WEIGHTS,
    LEVELS,
    SessionMeasurements,
    score_session,
)
from fluctara.intelligence.effectiveness import (
    BiometricBaseline as EffectivenessBaseline,
)
from fluctara.protocols.engine import ClinicalProtocolEngine, GammaConfig

if TYPE_CHECKING:
    from fluctara.intelligence.effectiveness import EffectivenessScore as CoreEffectivenessScore


eeg_router = APIRouter(prefix="/api/v2/eeg", tags=["EEG Integration"])
gamma_router = APIRouter(prefix="/api/v2/gamma", tags=["40Hz Gamma Protocol"])
effectiveness_router = APIRouter(prefix="/api/v2/effectiveness", tags=["Objective Effectiveness"])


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

_GAMMA_PRESETS: dict[str, dict[str, Any]] = {
    "genus_40hz": {
        "id": "genus_40hz",
        "name": GENUS_PROTOCOL["name"],
        "frequency_hz": 40.0,
        "duration_min": 60,
        "modality": "audio_visual",
        "audio_method": "combined",
        "visual_pattern": "square_flicker",
        "carrier_frequency": 250.0,
        "modulation_depth": 0.8,
        "include_binaural": True,
        "include_visual": True,
        "description": GENUS_PROTOCOL["description"],
        "contraindications": GENUS_PROTOCOL["contraindications"],
    },
    "genus_audio_only": {
        "id": "genus_audio_only",
        "name": "GENUS Audio-Only",
        "frequency_hz": 40.0,
        "duration_min": 45,
        "modality": "audio_only",
        "audio_method": "combined",
        "visual_pattern": None,
        "carrier_frequency": 220.0,
        "modulation_depth": 0.7,
        "include_binaural": True,
        "include_visual": False,
        "description": "Audio-dominant 40 Hz gamma stimulation without photic input.",
        "contraindications": ["severe hearing impairment"],
    },
    "genus_gentle_visual": {
        "id": "genus_gentle_visual",
        "name": "GENUS Gentle Visual",
        "frequency_hz": 40.0,
        "duration_min": 30,
        "modality": "audio_visual",
        "audio_method": "binaural",
        "visual_pattern": "soft_pulse",
        "carrier_frequency": 180.0,
        "modulation_depth": 0.6,
        "include_binaural": True,
        "include_visual": True,
        "description": "Shorter, lower-intensity gamma session for cautious onboarding.",
        "contraindications": GENUS_PROTOCOL["contraindications"],
    },
}

_GAMMA_AUDIO_METHODS: tuple[dict[str, str], ...] = (
    {"id": "binaural", "name": "Binaural Beats"},
    {"id": "isochronic", "name": "Isochronic Pulses"},
    {"id": "combined", "name": "Combined Binaural + Isochronic"},
)

_GAMMA_VISUAL_PATTERNS: tuple[dict[str, str], ...] = (
    {"id": "square_flicker", "name": "Square Flicker"},
    {"id": "soft_pulse", "name": "Soft Pulse"},
    {"id": "mandala", "name": "Mandala Bloom"},
    {"id": "radial_wave", "name": "Radial Wave"},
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
            self._engine: BiometricsEngine | None = BiometricsEngine()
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


@dataclass
class GammaSessionRecord:
    session_id: str
    preset_id: str
    config: dict[str, Any]
    started_at: datetime
    paused_at: datetime | None = None
    paused_total_s: float = 0.0
    status: str = "active"
    updates: int = 0


class GammaCompatibilityService:
    def __init__(self) -> None:
        self._lock = RLock()
        self._engine = ClinicalProtocolEngine()
        self._active_session: GammaSessionRecord | None = None
        self._history: list[dict[str, Any]] = []

    def get_presets(self) -> list[dict[str, Any]]:
        return [dict(value) for value in _GAMMA_PRESETS.values()]

    def get_preset_config(self, preset_id: str) -> dict[str, Any] | None:
        preset = _GAMMA_PRESETS.get(preset_id)
        return dict(preset) if preset else None

    @staticmethod
    def get_modalities() -> list[dict[str, str]]:
        return [
            {"id": "audio_only", "name": "Audio Only"},
            {"id": "audio_visual", "name": "Audio + Visual"},
            {"id": "multimodal", "name": "Multimodal"},
        ]

    @staticmethod
    def get_audio_methods() -> list[dict[str, str]]:
        return [dict(item) for item in _GAMMA_AUDIO_METHODS]

    @staticmethod
    def get_visual_patterns() -> list[dict[str, str]]:
        return [dict(item) for item in _GAMMA_VISUAL_PATTERNS]

    @staticmethod
    def get_contraindication_list() -> list[str]:
        contras = GENUS_PROTOCOL.get("contraindications", [])
        if isinstance(contras, list):
            return [str(item) for item in contras]
        return []

    def check_safety(
        self,
        preset_id: str | None = None,
        custom_config: dict[str, Any] | None = None,
        user_conditions: list[str] | None = None,
    ) -> dict[str, Any]:
        config = self._resolve_config(preset_id, custom_config)
        conditions = {condition.strip().lower() for condition in (user_conditions or [])}
        contraindications = {item.lower() for item in config.get("contraindications", [])}
        blocked = sorted(conditions & contraindications)

        warnings: list[str] = []
        if config.get("include_visual") and blocked:
            warnings.append(
                "Visual gamma stimulation is contraindicated for the supplied conditions."
            )
        if config.get("duration_min", 60) > 60:
            warnings.append("Sessions above 60 minutes should be clinically supervised.")
        if float(config.get("frequency_hz", 40.0)) > 45.0:
            warnings.append("Frequencies above 45 Hz are outside the GENUS evidence base.")

        return {
            "safe": not blocked,
            "blocked_conditions": blocked,
            "warnings": warnings,
            "preset_id": config.get("id", preset_id or "custom"),
            "recommended_max_duration_minutes": 30 if blocked else min(60, config["duration_min"]),
            "checked_conditions": sorted(conditions),
        }

    def start_session(
        self,
        preset_id: str | None = None,
        custom_config: dict[str, Any] | None = None,
        user_conditions: list[str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            config = self._resolve_config(preset_id, custom_config)
            safety = self.check_safety(preset_id, custom_config, user_conditions)
            if not safety["safe"]:
                return {
                    "success": False,
                    "error": "Gamma session blocked by contraindication check",
                    "safety": safety,
                }

            core_session = self._engine.start_session("gamma", config)
            self._active_session = GammaSessionRecord(
                session_id=core_session.session_id,
                preset_id=config["id"],
                config=config,
                started_at=_now(),
            )
            preview = self._engine.generate_gamma(
                10.0,
                GammaConfig(
                    frequency=float(config["frequency_hz"]),
                    carrier_frequency=float(config["carrier_frequency"]),
                    modulation_depth=float(config["modulation_depth"]),
                    include_binaural=bool(config["include_binaural"]),
                ),
            )
            return {
                "success": True,
                "session_id": core_session.session_id,
                "preset_id": config["id"],
                "config": config,
                "preview": preview,
                "safety": safety,
            }

    def get_current_state(self) -> dict[str, Any] | None:
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            return self._state_payload(session)

    def update_session(self) -> dict[str, Any] | None:
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            session.updates += 1
            return self._state_payload(session)

    def pause_session(self) -> dict[str, Any]:
        with self._lock:
            session = self._require_session()
            if session.status == "paused":
                return {"success": True, "session_id": session.session_id, "status": "paused"}
            session.status = "paused"
            session.paused_at = _now()
            return {"success": True, "session_id": session.session_id, "status": "paused"}

    def resume_session(self) -> dict[str, Any]:
        with self._lock:
            session = self._require_session()
            if session.status != "paused":
                return {"success": True, "session_id": session.session_id, "status": session.status}
            if session.paused_at is not None:
                session.paused_total_s += (_now() - session.paused_at).total_seconds()
            session.paused_at = None
            session.status = "active"
            return {"success": True, "session_id": session.session_id, "status": "active"}

    def stop_session(self) -> dict[str, Any]:
        with self._lock:
            session = self._require_session()
            if session.paused_at is not None:
                session.paused_total_s += (_now() - session.paused_at).total_seconds()
                session.paused_at = None
            session.status = "completed"
            self._engine.stop_session(session.session_id)
            payload = self._state_payload(session)
            payload.update({"success": True, "status": "completed"})
            self._history.insert(0, payload)
            self._history = self._history[:50]
            self._active_session = None
            return payload

    def get_visual_frame(self, timestamp: float | None = None) -> dict[str, Any] | None:
        session = self._active_session
        if session is None:
            return None
        elapsed = timestamp if timestamp is not None else self._elapsed_seconds(session)
        phase = (elapsed * float(session.config["frequency_hz"])) % 1.0
        brightness = round(0.5 + 0.5 * math.sin(2 * math.pi * phase), 3)
        return {
            "pattern": session.config.get("visual_pattern"),
            "frequency_hz": session.config["frequency_hz"],
            "phase": round(phase, 3),
            "brightness": brightness,
        }

    def get_audio_parameters(self) -> dict[str, Any] | None:
        session = self._active_session
        if session is None:
            return None
        return {
            "carrier_frequency_hz": session.config["carrier_frequency"],
            "beat_frequency_hz": session.config["frequency_hz"],
            "audio_method": session.config["audio_method"],
            "include_binaural": session.config["include_binaural"],
            "modulation_depth": session.config["modulation_depth"],
        }

    def get_session_history(self, limit: int = 10) -> list[dict[str, Any]]:
        return [dict(item) for item in self._history[:limit]]

    def _resolve_config(
        self, preset_id: str | None, custom_config: dict[str, Any] | None
    ) -> dict[str, Any]:
        if preset_id:
            preset = self.get_preset_config(preset_id)
            if preset is None:
                raise HTTPException(status_code=404, detail=f"Preset not found: {preset_id}")
            return preset

        config = dict(_GAMMA_PRESETS["genus_40hz"])
        if custom_config:
            config.update(custom_config)
        config.setdefault("id", "custom")
        config.setdefault("name", "Custom Gamma Session")
        config.setdefault("frequency_hz", 40.0)
        config.setdefault("duration_min", 60)
        config.setdefault("audio_method", "combined")
        config.setdefault("visual_pattern", "square_flicker")
        config.setdefault("carrier_frequency", 250.0)
        config.setdefault("modulation_depth", 0.8)
        config.setdefault("include_binaural", True)
        config.setdefault("include_visual", True)
        config.setdefault("contraindications", GENUS_PROTOCOL["contraindications"])
        return config

    def _require_session(self) -> GammaSessionRecord:
        if self._active_session is None:
            raise HTTPException(status_code=400, detail="No active gamma session")
        return self._active_session

    def _elapsed_seconds(self, session: GammaSessionRecord) -> float:
        elapsed = (_now() - session.started_at).total_seconds() - session.paused_total_s
        if session.paused_at is not None:
            elapsed -= (_now() - session.paused_at).total_seconds()
        return max(0.0, elapsed)

    def _state_payload(self, session: GammaSessionRecord) -> dict[str, Any]:
        elapsed = self._elapsed_seconds(session)
        duration_seconds = float(session.config["duration_min"]) * 60.0
        progress = min(100.0, (elapsed / duration_seconds) * 100.0) if duration_seconds else 0.0
        return {
            "session_id": session.session_id,
            "preset_id": session.preset_id,
            "status": session.status,
            "elapsed_seconds": round(elapsed, 2),
            "progress_pct": round(progress, 2),
            "frequency_hz": session.config["frequency_hz"],
            "include_visual": session.config["include_visual"],
            "audio_method": session.config["audio_method"],
            "updates": session.updates,
            "estimated_remaining_seconds": round(max(0.0, duration_seconds - elapsed), 2),
        }


@dataclass
class StoredBaseline:
    heart_rate_avg: float = 70.0
    heart_rate_std: float = 10.0
    hrv_rmssd: float = 40.0
    hrv_sdnn: float = 50.0
    stress_index: float = 50.0
    coherence_ratio: float = 0.3
    alpha_power: float = 0.0
    theta_power: float = 0.0
    beta_power: float = 0.0
    gamma_power: float = 0.0
    dominant_band: str | None = None
    timestamp: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "heart_rate_avg": self.heart_rate_avg,
            "heart_rate_std": self.heart_rate_std,
            "hrv_rmssd": self.hrv_rmssd,
            "hrv_sdnn": self.hrv_sdnn,
            "stress_index": self.stress_index,
            "coherence_ratio": self.coherence_ratio,
            "alpha_power": self.alpha_power,
            "theta_power": self.theta_power,
            "beta_power": self.beta_power,
            "gamma_power": self.gamma_power,
            "dominant_band": self.dominant_band,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


@dataclass
class StoredMetricScore:
    metric_type: str
    score: float
    confidence: float
    baseline_value: float | None = None
    current_value: float | None = None
    change_percent: float | None = None
    interpretation: str = ""
    data_points: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric_type": self.metric_type,
            "score": round(self.score, 1),
            "confidence": round(self.confidence, 2),
            "baseline_value": self.baseline_value,
            "current_value": self.current_value,
            "change_percent": round(self.change_percent, 1)
            if self.change_percent is not None
            else None,
            "interpretation": self.interpretation,
            "data_points": self.data_points,
        }


@dataclass
class StoredEffectivenessScore:
    session_id: str
    user_id: str
    overall_score: float
    level: str
    confidence: float
    metrics: dict[str, StoredMetricScore]
    weights_used: dict[str, float]
    calculation_time: datetime
    data_quality: str
    recommendations: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "overall_score": round(self.overall_score, 1),
            "level": self.level,
            "confidence": round(self.confidence, 2),
            "metrics": {key: value.to_dict() for key, value in self.metrics.items()},
            "weights_used": self.weights_used,
            "calculation_time": self.calculation_time.isoformat(),
            "data_quality": self.data_quality,
            "recommendations": self.recommendations,
        }


class EffectivenessCompatibilityService:
    def __init__(self) -> None:
        self._lock = RLock()
        self._user_baselines: dict[str, StoredBaseline] = {}
        self._session_scores: dict[str, StoredEffectivenessScore] = {}
        self._user_sessions: dict[str, list[str]] = {}

    def set_baseline(self, user_id: str, baseline: StoredBaseline) -> None:
        with self._lock:
            if baseline.timestamp is None:
                baseline.timestamp = _now()
            self._user_baselines[user_id] = baseline

    def get_baseline(self, user_id: str) -> StoredBaseline | None:
        return self._user_baselines.get(user_id)

    def calculate_session_effectiveness(
        self,
        session_id: str,
        user_id: str,
        measurements: list[dict[str, Any]],
        session_data: dict[str, Any],
        goal: str | None = None,
    ) -> StoredEffectivenessScore:
        with self._lock:
            baseline = self._user_baselines.get(user_id, StoredBaseline())
            goal_key = self._goal_key(goal)
            aggregated = self._aggregate_measurements(measurements, session_data)
            score = score_session(
                EffectivenessBaseline(
                    hrv_rmssd=baseline.hrv_rmssd,
                    hrv_sdnn=baseline.hrv_sdnn,
                    stress_index=baseline.stress_index,
                    coherence_ratio=baseline.coherence_ratio,
                    alpha_power=baseline.alpha_power,
                    theta_power=baseline.theta_power,
                ),
                aggregated,
                goal_key,
            )
            confidence = min(1.0, max(0.2, len(measurements) / 10.0))
            data_quality = self._data_quality(len(measurements))
            stored = StoredEffectivenessScore(
                session_id=session_id,
                user_id=user_id,
                overall_score=score.total,
                level=score.level,
                confidence=confidence,
                metrics=self._build_metric_scores(score, baseline, aggregated, len(measurements)),
                weights_used=dict(GOAL_WEIGHTS.get(goal_key or "", DEFAULT_WEIGHTS)),
                calculation_time=_now(),
                data_quality=data_quality,
                recommendations=list(score.recommendations),
            )
            self._session_scores[session_id] = stored
            self._user_sessions.setdefault(user_id, []).append(session_id)
            return stored

    def get_session_score(self, session_id: str) -> StoredEffectivenessScore | None:
        return self._session_scores.get(session_id)

    def get_user_statistics(self, user_id: str, limit: int = 10) -> dict[str, Any]:
        session_ids = self._user_sessions.get(user_id, [])[-limit:]
        scores = [self._session_scores[sid] for sid in session_ids if sid in self._session_scores]
        if not scores:
            return {
                "user_id": user_id,
                "session_count": 0,
                "average_score": 0,
                "trend": "unknown",
            }
        values = [score.overall_score for score in scores]
        if len(values) >= 3:
            recent = _mean(values[-3:])
            older = _mean(values[:-3]) if len(values) > 3 else values[0]
            if recent > older + 5:
                trend = "improving"
            elif recent < older - 5:
                trend = "declining"
            else:
                trend = "stable"
        else:
            trend = "insufficient_data"
        distribution = {name: 0 for _, name in LEVELS}
        for score in scores:
            distribution[score.level] = distribution.get(score.level, 0) + 1
        return {
            "user_id": user_id,
            "session_count": len(scores),
            "average_score": round(_mean(values), 1),
            "best_score": round(max(values), 1),
            "trend": trend,
            "level_distribution": distribution,
        }

    @staticmethod
    def get_metric_definitions() -> list[dict[str, Any]]:
        return [
            {
                "id": "hrv_improvement",
                "name": "HRV Improvement",
                "description": (
                    "Heart rate variability improvement indicating parasympathetic activation"
                ),
                "unit": "RMSSD (ms)",
                "better": "higher",
            },
            {
                "id": "stress_reduction",
                "name": "Stress Reduction",
                "description": "Reduction in physiological stress indicators",
                "unit": "Stress Index (0-100)",
                "better": "lower",
            },
            {
                "id": "coherence_increase",
                "name": "Coherence",
                "description": "Heart-brain coherence ratio (HeartMath method)",
                "unit": "Ratio (0-1)",
                "better": "higher",
            },
            {
                "id": "entrainment_quality",
                "name": "Entrainment Quality",
                "description": "How well brainwaves synchronized to target frequency",
                "unit": "Percentage",
                "better": "higher",
            },
            {
                "id": "session_engagement",
                "name": "Session Engagement",
                "description": "Level of engagement throughout the session",
                "unit": "Score (0-100)",
                "better": "higher",
            },
            {
                "id": "relaxation_depth",
                "name": "Relaxation Depth",
                "description": "Depth of relaxation based on alpha/theta activity",
                "unit": "Score (0-100)",
                "better": "higher",
            },
        ]

    @staticmethod
    def get_effectiveness_levels() -> list[dict[str, Any]]:
        return [
            {"id": "exceptional", "name": "Exceptional", "range": "90-100", "color": "#22c55e"},
            {"id": "excellent", "name": "Excellent", "range": "80-89", "color": "#84cc16"},
            {"id": "good", "name": "Good", "range": "70-79", "color": "#eab308"},
            {"id": "moderate", "name": "Moderate", "range": "50-69", "color": "#f97316"},
            {"id": "minimal", "name": "Minimal", "range": "25-49", "color": "#ef4444"},
            {"id": "none", "name": "None", "range": "0-24", "color": "#6b7280"},
        ]

    @staticmethod
    def get_goal_options() -> list[dict[str, str]]:
        return [
            {"id": "relaxation", "name": "Relaxation", "description": "Stress relief and calm"},
            {"id": "focus", "name": "Focus", "description": "Concentration and attention"},
            {"id": "sleep", "name": "Sleep", "description": "Sleep preparation"},
            {"id": "meditation", "name": "Meditation", "description": "Mindfulness and presence"},
            {"id": "gamma", "name": "Gamma/GENUS", "description": "40Hz cognitive enhancement"},
        ]

    @staticmethod
    def _goal_key(goal: str | None) -> str | None:
        if goal == "gamma":
            return "focus"
        return goal

    @staticmethod
    def _data_quality(measurement_count: int) -> str:
        if measurement_count >= 10:
            return "excellent"
        if measurement_count >= 5:
            return "good"
        if measurement_count >= 3:
            return "fair"
        return "poor"

    @staticmethod
    def _aggregate_measurements(
        measurements: list[dict[str, Any]], session_data: dict[str, Any]
    ) -> SessionMeasurements:
        def values(key: str) -> list[float]:
            return [float(item[key]) for item in measurements if item.get(key) is not None]

        entrainment_ratios = values("entrainment_ratio")
        coherence_values = values("coherence_ratio")
        entrained_count = sum(1 for item in measurements if item.get("is_entrained"))
        measurement_count = len(measurements) or 1
        duration_s = float(
            session_data.get("duration_s")
            or (session_data.get("duration_minutes") or 0) * 60
            or measurement_count * 5
        )
        target_duration_s = float(session_data.get("target_duration_s") or duration_s or 1.0)
        completed = bool(session_data.get("completed", True))
        completion_pct = min(1.0, duration_s / target_duration_s) if target_duration_s else 1.0
        if not completed:
            completion_pct *= 0.8
        return SessionMeasurements(
            hrv_rmssd_avg=_mean(values("hrv_rmssd")),
            hrv_sdnn_avg=_mean(values("hrv_sdnn")),
            stress_index_avg=_mean(values("stress_index")),
            coherence_ratio_avg=_mean(coherence_values),
            coherence_peak=max(coherence_values) if coherence_values else 0.0,
            alpha_power_avg=_mean(values("alpha_power")),
            theta_power_avg=_mean(values("theta_power")),
            entrainment_ratio_avg=_mean(entrainment_ratios),
            entrained_pct=(entrained_count / measurement_count) * 100.0,
            completion_pct=completion_pct,
            pause_count=int(session_data.get("pause_count", 0)),
            duration_s=duration_s,
            target_duration_s=target_duration_s,
        )

    @staticmethod
    def _build_metric_scores(
        score: CoreEffectivenessScore,
        baseline: StoredBaseline,
        aggregated: SessionMeasurements,
        measurement_count: int,
    ) -> dict[str, StoredMetricScore]:
        confidence = min(1.0, max(0.2, measurement_count / 10.0))
        metric_map = {
            "hrv_improvement": (
                baseline.hrv_rmssd,
                aggregated.hrv_rmssd_avg,
                "Higher post-session RMSSD indicates stronger parasympathetic recovery.",
            ),
            "stress_reduction": (
                baseline.stress_index,
                aggregated.stress_index_avg,
                "Lower stress index after the session indicates better down-regulation.",
            ),
            "coherence_increase": (
                baseline.coherence_ratio,
                aggregated.coherence_ratio_avg,
                "Higher coherence reflects stronger heart-brain synchrony.",
            ),
            "entrainment_quality": (
                baseline.gamma_power,
                aggregated.entrainment_ratio_avg * 100.0,
                "Higher entrainment ratio indicates tighter synchronization to the target.",
            ),
            "relaxation_depth": (
                baseline.alpha_power,
                aggregated.alpha_power_avg,
                "Alpha and theta support depth of relaxation and meditative absorption.",
            ),
            "session_engagement": (
                100.0,
                aggregated.completion_pct * 100.0,
                "Completion and low interruption improve engagement quality.",
            ),
        }
        built: dict[str, StoredMetricScore] = {}
        for metric_name, metric_score in score.metrics.items():
            baseline_value, current_value, interpretation = metric_map.get(
                metric_name,
                (None, None, "Objective session metric."),
            )
            change_percent = None
            if baseline_value is not None and baseline_value != 0 and current_value is not None:
                change_percent = ((current_value - baseline_value) / baseline_value) * 100.0
            built[metric_name] = StoredMetricScore(
                metric_type=metric_name,
                score=metric_score,
                confidence=confidence,
                baseline_value=baseline_value,
                current_value=current_value,
                change_percent=change_percent,
                interpretation=interpretation,
                data_points=measurement_count,
            )
        return built


_eeg_service: EEGCompatibilityService | None = None
_gamma_service: GammaCompatibilityService | None = None
_effectiveness_service: EffectivenessCompatibilityService | None = None


def _get_eeg_service() -> EEGCompatibilityService:
    global _eeg_service
    if _eeg_service is None:
        _eeg_service = EEGCompatibilityService()
    return _eeg_service


def _get_gamma_service() -> GammaCompatibilityService:
    global _gamma_service
    if _gamma_service is None:
        _gamma_service = GammaCompatibilityService()
    return _gamma_service


def _get_effectiveness_service() -> EffectivenessCompatibilityService:
    global _effectiveness_service
    if _effectiveness_service is None:
        _effectiveness_service = EffectivenessCompatibilityService()
    return _effectiveness_service


class EEGConnectRequest(BaseModel):
    device_type: str = Field(default="simulated", description="EEG device type")
    port: str | None = Field(default=None, description="Optional port for hardware devices")


class EEGSessionStartRequest(BaseModel):
    target_frequency: float | None = Field(default=None, description="Target frequency in Hz")
    metadata: dict[str, Any] | None = Field(default=None, description="Optional session metadata")


class GammaSessionStartRequest(BaseModel):
    preset_id: str | None = Field(default=None, description="Gamma preset identifier")
    custom_config: dict[str, Any] | None = Field(default=None, description="Custom gamma config")
    user_conditions: list[str] | None = Field(
        default=None,
        description="Safety-relevant conditions",
    )


class BaselineRequest(BaseModel):
    user_id: str
    heart_rate_avg: float = 70.0
    heart_rate_std: float = 10.0
    hrv_rmssd: float = 40.0
    hrv_sdnn: float = 50.0
    stress_index: float = 50.0
    coherence_ratio: float = 0.3
    alpha_power: float = 0.0
    theta_power: float = 0.0
    beta_power: float = 0.0
    gamma_power: float = 0.0
    dominant_band: str | None = None


class EffectivenessCalculateRequest(BaseModel):
    session_id: str
    user_id: str
    measurements: list[dict[str, Any]] = Field(default_factory=list)
    session_data: dict[str, Any] = Field(default_factory=dict)
    goal: str | None = Field(default=None, description="Session goal")


@eeg_router.get("/devices")
def list_eeg_devices() -> dict[str, Any]:
    service = _get_eeg_service()
    return {
        "devices": service.get_available_devices(),
        "connected": service.is_connected(),
        "recording": service.is_recording(),
    }


@eeg_router.get("/bands")
def get_brainwave_bands() -> dict[str, Any]:
    return {"bands": _get_eeg_service().get_brainwave_bands()}


@eeg_router.post("/connect")
def connect_eeg_device(request: EEGConnectRequest) -> dict[str, Any]:
    if not _get_eeg_service().connect_device(request.device_type, request.port):
        raise HTTPException(status_code=400, detail=f"Invalid device type: {request.device_type}")
    return {
        "success": True,
        "device_type": request.device_type,
        "message": f"Connected to {request.device_type}",
    }


@eeg_router.post("/disconnect")
def disconnect_eeg_device() -> dict[str, Any]:
    _get_eeg_service().disconnect_device()
    return {"success": True, "message": "Device disconnected"}


@eeg_router.post("/session/start")
def start_eeg_session(request: EEGSessionStartRequest) -> dict[str, Any]:
    service = _get_eeg_service()
    if not service.is_connected():
        raise HTTPException(status_code=400, detail="No device connected")
    session_id = service.start_session(request.target_frequency, request.metadata)
    if session_id is None:
        raise HTTPException(status_code=500, detail="Failed to start session")
    return {
        "success": True,
        "session_id": session_id,
        "target_frequency": request.target_frequency,
    }


@eeg_router.post("/session/stop")
def stop_eeg_session() -> dict[str, Any]:
    session_data = _get_eeg_service().stop_session()
    if session_data is None:
        raise HTTPException(status_code=400, detail="No active session")
    return {
        "success": True,
        "session_id": session_data["session_id"],
        "duration_seconds": session_data["duration_seconds"],
        "average_entrainment": session_data["average_entrainment"],
        "entrainment_percentage": session_data["entrainment_percentage"],
    }


@eeg_router.get("/session/state")
def get_eeg_state() -> dict[str, Any]:
    state = _get_eeg_service().get_current_state()
    if state is None:
        return {"recording": False, "state": None}
    return {"recording": True, "state": state}


@eeg_router.get("/session/summary")
def get_eeg_session_summary() -> dict[str, Any]:
    summary = _get_eeg_service().get_session_summary()
    if summary is None:
        return {"active_session": False, "summary": None}
    return {"active_session": bool(summary["is_active"]), "summary": summary}


@gamma_router.get("/presets")
def list_gamma_presets() -> dict[str, Any]:
    return {"presets": _get_gamma_service().get_presets()}


@gamma_router.get("/presets/{preset_id}")
def get_gamma_preset(preset_id: str) -> dict[str, Any]:
    config = _get_gamma_service().get_preset_config(preset_id)
    if config is None:
        raise HTTPException(status_code=404, detail=f"Preset not found: {preset_id}")
    return {"preset_id": preset_id, "config": config}


@gamma_router.get("/modalities")
def list_gamma_modalities() -> dict[str, Any]:
    return {"modalities": _get_gamma_service().get_modalities()}


@gamma_router.get("/audio-methods")
def list_audio_methods() -> dict[str, Any]:
    return {"methods": _get_gamma_service().get_audio_methods()}


@gamma_router.get("/visual-patterns")
def list_visual_patterns() -> dict[str, Any]:
    return {"patterns": _get_gamma_service().get_visual_patterns()}


@gamma_router.post("/safety-check")
def check_gamma_safety(
    preset_id: str | None = Body(default=None),
    custom_config: dict[str, Any] | None = Body(default=None),
    user_conditions: list[str] = Body(default_factory=list),
) -> dict[str, Any]:
    return _get_gamma_service().check_safety(preset_id, custom_config, user_conditions)


@gamma_router.get("/contraindications")
def get_contraindications() -> list[str]:
    return _get_gamma_service().get_contraindication_list()


@gamma_router.post("/session/start")
def start_gamma_session(request: GammaSessionStartRequest) -> dict[str, Any]:
    result = _get_gamma_service().start_session(
        request.preset_id,
        request.custom_config,
        request.user_conditions,
    )
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error", "Failed to start session"))
    return result


@gamma_router.get("/session/state")
def get_gamma_session_state() -> dict[str, Any]:
    state = _get_gamma_service().get_current_state()
    if state is None:
        return {"active_session": False, "state": None}
    return {"active_session": True, "state": state}


@gamma_router.post("/session/update")
def update_gamma_session() -> dict[str, Any]:
    state = _get_gamma_service().update_session()
    if state is None:
        return {"active_session": False}
    return {"active_session": True, "state": state}


@gamma_router.post("/session/pause")
def pause_gamma_session() -> dict[str, Any]:
    return _get_gamma_service().pause_session()


@gamma_router.post("/session/resume")
def resume_gamma_session() -> dict[str, Any]:
    return _get_gamma_service().resume_session()


@gamma_router.post("/session/stop")
def stop_gamma_session() -> dict[str, Any]:
    return _get_gamma_service().stop_session()


@gamma_router.get("/session/visual-frame")
def get_visual_frame(timestamp: float | None = None) -> dict[str, Any]:
    frame = _get_gamma_service().get_visual_frame(timestamp)
    if frame is None:
        return {"active": False, "frame": None}
    return {"active": True, "frame": frame}


@gamma_router.get("/session/audio-params")
def get_audio_params() -> dict[str, Any]:
    params = _get_gamma_service().get_audio_parameters()
    if params is None:
        return {"active": False, "params": None}
    return {"active": True, "params": params}


@gamma_router.get("/history")
def get_gamma_history(limit: int = Query(default=10, ge=1, le=100)) -> dict[str, Any]:
    return {"sessions": _get_gamma_service().get_session_history(limit)}


@effectiveness_router.get("/metrics")
def list_effectiveness_metrics() -> dict[str, Any]:
    return {"metrics": _get_effectiveness_service().get_metric_definitions()}


@effectiveness_router.get("/levels")
def list_effectiveness_levels() -> dict[str, Any]:
    return {"levels": _get_effectiveness_service().get_effectiveness_levels()}


@effectiveness_router.get("/goals")
def list_session_goals() -> dict[str, Any]:
    return {"goals": _get_effectiveness_service().get_goal_options()}


@effectiveness_router.post("/baseline")
def set_user_baseline(request: BaselineRequest) -> dict[str, Any]:
    baseline = StoredBaseline(
        heart_rate_avg=request.heart_rate_avg,
        heart_rate_std=request.heart_rate_std,
        hrv_rmssd=request.hrv_rmssd,
        hrv_sdnn=request.hrv_sdnn,
        stress_index=request.stress_index,
        coherence_ratio=request.coherence_ratio,
        alpha_power=request.alpha_power,
        theta_power=request.theta_power,
        beta_power=request.beta_power,
        gamma_power=request.gamma_power,
        dominant_band=request.dominant_band,
    )
    _get_effectiveness_service().set_baseline(request.user_id, baseline)
    return {"success": True, "user_id": request.user_id, "baseline": baseline.to_dict()}


@effectiveness_router.get("/baseline/{user_id}")
def get_user_baseline(user_id: str) -> dict[str, Any]:
    baseline = _get_effectiveness_service().get_baseline(user_id)
    if baseline is None:
        return {"user_id": user_id, "has_baseline": False, "baseline": None}
    return {"user_id": user_id, "has_baseline": True, "baseline": baseline.to_dict()}


@effectiveness_router.post("/calculate")
def calculate_effectiveness(request: EffectivenessCalculateRequest) -> dict[str, Any]:
    score = _get_effectiveness_service().calculate_session_effectiveness(
        session_id=request.session_id,
        user_id=request.user_id,
        measurements=request.measurements,
        session_data=request.session_data,
        goal=request.goal,
    )
    return score.to_dict()


@effectiveness_router.get("/session/{session_id}")
def get_session_effectiveness(session_id: str) -> dict[str, Any]:
    score = _get_effectiveness_service().get_session_score(session_id)
    if score is None:
        raise HTTPException(status_code=404, detail=f"No score found for session: {session_id}")
    return score.to_dict()


@effectiveness_router.get("/statistics/{user_id}")
def get_effectiveness_statistics(
    user_id: str,
    limit: int = Query(default=10, ge=1, le=100),
) -> dict[str, Any]:
    return _get_effectiveness_service().get_user_statistics(user_id, limit)
