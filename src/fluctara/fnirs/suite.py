# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — FNIRS Suite
"""fNIRS deep integration suite — hemodynamics, neurofeedback, multimodal fusion.

Per-user state — connected devices, recording sessions and neurofeedback
trainings — is persistent: :class:`FNIRSSuite` and :class:`NeurofeedbackTrainer`
compose :class:`~fluctara.db.persistent.PersistentEngineMixin` (engine
``"fnirs"``, entity types ``device``/``session``/``training``), so records live
in the ``GenericStore`` table and survive a process restart. With ``db=None``
the mixin's in-memory fallback applies (tests/CLI). Owner confinement is
enforced on the ``GenericStore.user_id`` column and mirrored in the payload,
so a foreign owner is indistinguishable from a missing record. Neurofeedback
feedback submissions are user-paced events (not a per-sample sensor stream),
so an atomic ``_mutate`` per submission is the right granularity. The
analysis calculators (``HemodynamicAnalyzer``), the brain mapper and the
multimodal fusion helper are stateless/reference-only and hold no per-user
data.
"""

from __future__ import annotations

import math
import statistics
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class FNIRSDevice(StrEnum):
    """Supported fNIRS optical brain-imaging hardware models."""

    MENDI = "mendi"
    SENSAI = "sensai"
    ARTINIS = "artinis"
    NIRX = "nirx"
    BIOPAC = "biopac"
    HITACHI = "hitachi"
    GENERIC = "generic"


class BrainRegion(StrEnum):
    """Cortical regions mapped by fNIRS optode montages."""

    LEFT_PFC = "left_pfc"
    RIGHT_PFC = "right_pfc"
    DLPFC_LEFT = "dlpfc_left"
    DLPFC_RIGHT = "dlpfc_right"
    VMPC = "vmpc"
    ACC = "acc"
    OFC = "ofc"
    MOTOR_CORTEX = "motor_cortex"
    TEMPORAL_LEFT = "temporal_left"
    TEMPORAL_RIGHT = "temporal_right"
    PARIETAL = "parietal"


class HemodynamicMeasure(StrEnum):
    """Derived haemoglobin concentration and oxygen-exchange measures."""

    HbO = "hbo"
    HbR = "hbr"
    HbT = "hbt"
    COE = "coe"


class NeurofeedbackProtocol(StrEnum):
    """Built-in fNIRS neurofeedback training protocols."""

    PFC_UPREGULATION = "pfc_upregulation"
    ATTENTION_ENHANCEMENT = "attention_enhancement"
    EMOTIONAL_REGULATION = "emotional_regulation"
    WORKING_MEMORY = "working_memory"
    STRESS_REDUCTION = "stress_reduction"
    FOCUS_TRAINING = "focus_training"
    RELAXATION = "relaxation"
    MEDITATION_DEPTH = "meditation_depth"


class SignalQuality(StrEnum):
    """Optical channel signal-quality grades derived from coefficient of variation."""

    EXCELLENT = "excellent"
    GOOD = "good"
    ACCEPTABLE = "acceptable"
    POOR = "poor"
    UNUSABLE = "unusable"


# Modified Beer-Lambert Law constants
# Scholkmann et al. 2014, doi:10.3389/fnhum.2014.00070
DPF_VALUES: dict[int, float] = {760: 6.26, 850: 5.82, 940: 6.10}

# Decadic molar extinction coefficients in mM^-1 cm^-1: Prahl's compilation of the Gratzer and
# Kollias data (omlc.org/spectra/hemoglobin, cm^-1/M divided by 1000), at every wavelength the
# supported devices emit; 695 nm interpolates the 694 and 696 nm rows. Decadic, so optical
# density is -log10(I/I0).
EXTINCTION_COEFFICIENTS: dict[str, dict[int, float]] = {
    "hbo": {
        660: 0.3196,
        695: 0.2806,
        730: 0.3900,
        760: 0.5860,
        830: 0.9740,
        850: 1.0580,
        940: 1.2140,
    },
    "hbr": {
        660: 3.22656,
        695: 1.92330,
        730: 1.10220,
        760: 1.54852,
        830: 0.69304,
        850: 0.69132,
        940: 0.69344,
    },
}

_DEVICE_CONFIGS: dict[str, dict[str, Any]] = {
    FNIRSDevice.MENDI: {
        "wavelengths": [660, 940],
        "channels": 1,
        "sampling_rate": 4.0,
        "separation_mm": 30,
    },
    FNIRSDevice.SENSAI: {
        "wavelengths": [760, 850],
        "channels": 16,
        "sampling_rate": 7.8125,
        "separation_mm": 30,
    },
    FNIRSDevice.ARTINIS: {
        "wavelengths": [760, 850],
        "channels": 24,
        "sampling_rate": 50.0,
        "separation_mm": 30,
    },
    FNIRSDevice.NIRX: {
        "wavelengths": [760, 850],
        "channels": 32,
        "sampling_rate": 62.5,
        "separation_mm": 30,
    },
    FNIRSDevice.BIOPAC: {
        "wavelengths": [730, 850],
        "channels": 8,
        "sampling_rate": 100.0,
        "separation_mm": 30,
    },
    FNIRSDevice.HITACHI: {
        "wavelengths": [695, 830],
        "channels": 52,
        "sampling_rate": 10.0,
        "separation_mm": 30,
    },
    FNIRSDevice.GENERIC: {
        "wavelengths": [760, 850],
        "channels": 8,
        "sampling_rate": 10.0,
        "separation_mm": 30,
    },
}

_PROTOCOL_CONFIGS: dict[str, dict[str, Any]] = {
    NeurofeedbackProtocol.PFC_UPREGULATION: {
        "target_measure": HemodynamicMeasure.HbO,
        "target_region": BrainRegion.LEFT_PFC,
        "description": "Increase prefrontal oxygenation for executive function.",
        "threshold_sd": 1.5,
    },
    NeurofeedbackProtocol.ATTENTION_ENHANCEMENT: {
        "target_measure": HemodynamicMeasure.HbO,
        "target_region": BrainRegion.DLPFC_LEFT,
        "description": "Upregulate dorsolateral PFC for sustained attention.",
        "threshold_sd": 1.5,
    },
    NeurofeedbackProtocol.EMOTIONAL_REGULATION: {
        "target_measure": HemodynamicMeasure.HbO,
        "target_region": BrainRegion.VMPC,
        "description": "Train ventromedial PFC for emotion modulation.",
        "threshold_sd": 1.0,
    },
    NeurofeedbackProtocol.WORKING_MEMORY: {
        "target_measure": HemodynamicMeasure.HbO,
        "target_region": BrainRegion.DLPFC_RIGHT,
        "description": "Bilateral DLPFC activation for working memory.",
        "threshold_sd": 2.0,
    },
    NeurofeedbackProtocol.STRESS_REDUCTION: {
        "target_measure": HemodynamicMeasure.HbR,
        "target_region": BrainRegion.LEFT_PFC,
        "description": "Decrease HbR in PFC as stress proxy.",
        "threshold_sd": 1.0,
        "direction": -1,
    },
    NeurofeedbackProtocol.FOCUS_TRAINING: {
        "target_measure": HemodynamicMeasure.HbO,
        "target_region": BrainRegion.DLPFC_LEFT,
        "description": "Sustained DLPFC upregulation for focus.",
        "threshold_sd": 1.5,
    },
    NeurofeedbackProtocol.RELAXATION: {
        "target_measure": HemodynamicMeasure.HbT,
        "target_region": BrainRegion.PARIETAL,
        "description": "Total Hb decrease indicating cortical deactivation.",
        "threshold_sd": 1.0,
        "direction": -1,
    },
    NeurofeedbackProtocol.MEDITATION_DEPTH: {
        "target_measure": HemodynamicMeasure.HbO,
        "target_region": BrainRegion.ACC,
        "description": "ACC activation correlated with meditation depth.",
        "threshold_sd": 1.5,
    },
}


def _protocol_config(protocol: str) -> dict[str, Any]:
    """Return the protocol's configuration; an unknown protocol trains as focus training.

    ``direction`` is +1 when the target measure should rise and -1 when it should fall.
    """
    return _PROTOCOL_CONFIGS.get(protocol, _PROTOCOL_CONFIGS[NeurofeedbackProtocol.FOCUS_TRAINING])


@dataclass
class FNIRSChannel:
    """Single source-detector fNIRS optical channel specification."""

    id: str
    brain_region: str
    wavelengths: list[int]
    separation_mm: int
    source_pos: tuple[float, float]
    detector_pos: tuple[float, float]


@dataclass
class HemodynamicSample:
    """Single timestamped hemodynamic concentration sample."""

    timestamp: str
    channel_id: str
    hbo: float
    hbr: float
    hbt: float
    coe: float
    signal_quality: str


@dataclass
class FNIRSSession:
    """Metadata and channel montage for an fNIRS recording session."""

    id: str
    user_id: str
    device: str
    channels: list[FNIRSChannel]
    samples_count: int
    protocol: str | None
    baseline_established: bool
    started_at: str
    ended_at: str | None
    _samples: list[HemodynamicSample] = field(default_factory=list, repr=False)


@dataclass
class NeurofeedbackTarget:
    """Target metric and threshold snapshot for a neurofeedback protocol."""

    protocol: str
    target_measure: str
    target_region: str
    baseline: float
    current: float
    threshold: float


@dataclass
class MultiModalFusion:
    """Combined fNIRS, EEG, and HRV state snapshot with coherence and confidence."""

    timestamp: str
    fnirs_state: dict[str, Any]
    eeg_state: dict[str, Any] | None
    hrv_state: dict[str, Any] | None
    unified_state: dict[str, Any]
    coherence_score: float
    confidence: float


class HemodynamicAnalyzer:
    """Modified Beer-Lambert Law (MBLL) hemodynamic, quality, and laterality calculator."""

    def calculate_hemodynamics(
        self,
        raw_intensities: list[float],
        baseline_intensities: list[float],
        wavelengths: list[int] | None = None,
        separation_mm: int = 30,
    ) -> dict[str, Any]:
        """Compute ΔHbO, ΔHbR, ΔHbT, and Kato COE (µM) via the decadic MBLL."""
        if wavelengths is None:
            wavelengths = [760, 850]
        if len(raw_intensities) < 2 or len(baseline_intensities) < 2 or len(wavelengths) < 2:
            return {
                "hbo": 0.0,
                "hbr": 0.0,
                "hbt": 0.0,
                "coe": 0.0,
                "error": "insufficient_channels",
            }
        if separation_mm <= 0:
            return {
                "hbo": 0.0,
                "hbr": 0.0,
                "hbt": 0.0,
                "coe": 0.0,
                "error": "invalid_separation",
            }
        if not all(math.isfinite(val) for val in (*raw_intensities[:2], *baseline_intensities[:2])):
            return {
                "hbo": 0.0,
                "hbr": 0.0,
                "hbt": 0.0,
                "coe": 0.0,
                "error": "invalid_intensity",
            }

        wl0, wl1 = wavelengths[0], wavelengths[1]
        if any(wl not in EXTINCTION_COEFFICIENTS["hbo"] for wl in (wl0, wl1)):
            # A guessed coefficient silently mis-scales both chromophores.
            return {
                "hbo": 0.0,
                "hbr": 0.0,
                "hbt": 0.0,
                "coe": 0.0,
                "error": "unsupported_wavelength",
            }

        od = []
        for i, wl in enumerate(wavelengths[:2]):
            raw = max(raw_intensities[i], 1e-9)
            base = max(baseline_intensities[i], 1e-9)
            dpf = DPF_VALUES.get(wl, 6.0)
            # Modified Beer-Lambert with decadic coefficients:
            # ΔOD = -log10(I/I0) = (ε_HbO·ΔHbO + ε_HbR·ΔHbR) · DPF · d.
            delta_od = -math.log10(raw / base)
            od.append(delta_od / (dpf * separation_mm * 0.1))  # convert mm to cm

        e_hbo_0 = EXTINCTION_COEFFICIENTS["hbo"][wl0]
        e_hbr_0 = EXTINCTION_COEFFICIENTS["hbr"][wl0]
        e_hbo_1 = EXTINCTION_COEFFICIENTS["hbo"][wl1]
        e_hbr_1 = EXTINCTION_COEFFICIENTS["hbr"][wl1]

        det = e_hbo_0 * e_hbr_1 - e_hbo_1 * e_hbr_0
        if abs(det) < 1e-12:
            return {"hbo": 0.0, "hbr": 0.0, "hbt": 0.0, "coe": 0.0, "error": "singular_matrix"}

        hbo = (e_hbr_1 * od[0] - e_hbr_0 * od[1]) / det
        hbr = (e_hbo_0 * od[1] - e_hbo_1 * od[0]) / det
        return {
            "hbo": round(hbo * 1000, 4),  # µM
            "hbr": round(hbr * 1000, 4),
            "hbt": round((hbo + hbr) * 1000, 4),
            # Cerebral oxygen exchange (Kato 2004), µM: (ΔHbR − ΔHbO)/√2. The earlier
            # ΔHbO/(ΔHbO + ΔHbR) ratio divided by a change that is often near zero.
            "coe": round((hbr - hbo) / math.sqrt(2.0) * 1000, 4),
        }

    def assess_signal_quality(self, raw_data: list[float], sampling_rate: float) -> str:
        """Grade a raw optical intensity trace from its coefficient of variation."""
        if len(raw_data) < 4:
            return SignalQuality.UNUSABLE
        mean_val = statistics.mean(raw_data)
        if mean_val <= 0:
            return SignalQuality.UNUSABLE
        cv = statistics.stdev(raw_data) / (mean_val + 1e-9)
        if cv < 0.02:
            return SignalQuality.EXCELLENT
        if cv < 0.05:
            return SignalQuality.GOOD
        if cv < 0.10:
            return SignalQuality.ACCEPTABLE
        if cv < 0.20:
            return SignalQuality.POOR
        return SignalQuality.UNUSABLE

    def detect_activation(
        self, baseline: float, current: float, threshold_sd: float = 2.0
    ) -> dict[str, Any]:
        """Compare ``current`` against ``baseline`` and flag activation or deactivation."""
        delta = current - baseline
        z = delta / (abs(baseline) * 0.1 + 1e-9)
        return {
            "delta": round(delta, 4),
            "z_score": round(z, 3),
            "activated": z > threshold_sd,
            "deactivated": z < -threshold_sd,
        }

    def calculate_laterality_index(self, left: float, right: float) -> dict[str, Any]:
        """Compute hemispheric laterality index ``(L - R) / (|L| + |R|)`` and dominance."""
        total = abs(left) + abs(right) + 1e-9
        li = (left - right) / total
        return {
            "left": left,
            "right": right,
            "laterality_index": round(li, 4),
            "dominant": "left" if li > 0.2 else "right" if li < -0.2 else "bilateral",
        }


class NeurofeedbackTrainer(PersistentEngineMixin):
    """Runs neurofeedback trainings: baseline, z-score feedback, scoring.

    Trainings persist as ``training`` entities in the shared ``"fnirs"``
    engine namespace. Feedback submissions run through the mixin's atomic
    ``_mutate``, so two concurrent submissions on one training cannot lose a
    sample or an increment. Owner confinement folds a foreign or missing
    training into the same ``KeyError`` the route maps to a 404.
    """

    _engine_name = "fnirs"

    _seal_at_rest = True

    """These rows describe a person's body or mind; they are sealed at rest."""

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the trainer with an optional SQLAlchemy session."""
        self._init_persistent(db)

    def start_training(
        self, session_id: str, protocol: str, user_id: str, difficulty: int = 3
    ) -> dict[str, Any]:
        """Create an owner-bound fNIRS training session with bounded difficulty."""
        cfg = _protocol_config(protocol)
        clamped_difficulty = max(1, min(6, difficulty))
        training_id = uuid.uuid4().hex[:16]
        training = {
            "id": training_id,
            "session_id": session_id,
            "user_id": user_id,
            "protocol": protocol,
            "target_measure": cfg["target_measure"],
            "target_region": cfg["target_region"],
            "difficulty": clamped_difficulty,
            "threshold_sd": cfg["threshold_sd"] * (0.5 + clamped_difficulty * 0.1),
            "baseline": 0.0,
            "current": 0.0,
            "score": 0.0,
            "started_at": datetime.now(UTC).isoformat(),
            "samples": [],
        }
        self._store("training", training_id, training, user_id=user_id)
        return {k: v for k, v in training.items() if k != "samples"}

    def process_feedback(
        self, training_id: str, values: dict[str, Any], user_id: str | None = None
    ) -> dict[str, Any]:
        """Ingest one hemodynamic sample, update training score, and return feedback cues."""
        response: dict[str, Any] = {}

        def _apply(t: dict[str, Any]) -> dict[str, Any] | None:
            if user_id is not None and t["user_id"] != user_id:
                return None
            measure = t["target_measure"]
            current = values.get(measure, 0.0)
            t["current"] = current
            t["samples"].append(current)

            if len(t["samples"]) == 5:
                t["baseline"] = statistics.mean(t["samples"])

            # A decrease protocol (stress reduction, relaxation) succeeds when the measure
            # falls; derived from the protocol so trainings stored earlier score the same way.
            direction = _protocol_config(t["protocol"]).get("direction", 1)
            if t["baseline"] != 0.0:
                delta = current - t["baseline"]
                z = delta / (abs(t["baseline"]) * 0.1 + 1e-9)
                success = direction * z > t["threshold_sd"]
                t["score"] = max(0.0, min(100.0, t["score"] + (5.0 if success else -1.0)))
            else:
                z = 0.0
                success = False

            response.update(
                {
                    "training_id": training_id,
                    "current": current,
                    "z_score": round(z, 3),
                    "target_direction": "decrease" if direction < 0 else "increase",
                    "success": success,
                    "score": t["score"],
                    "visual": {
                        "color": "#00ff88" if success else "#ff4444",
                        "size": 1.0 + max(0.0, direction * z) * 0.2,
                        "opacity": 0.8,
                    },
                    "audio": {
                        "frequency": 440 + (direction * z * 20) if success else 220.0,
                        "volume": 0.7 if success else 0.3,
                    },
                }
            )
            return t

        updated = self._mutate("training", training_id, _apply, user_id=user_id)
        if updated is None:
            raise KeyError(training_id)
        return response

    def end_training(self, training_id: str, user_id: str | None = None) -> dict[str, Any]:
        """Summarise a completed training run for its owner, raising ``KeyError`` if absent."""
        t = self._load("training", training_id)
        if t is None or (user_id is not None and t["user_id"] != user_id):
            raise KeyError(training_id)
        samples = t["samples"]
        return {
            "training_id": training_id,
            "protocol": t["protocol"],
            "final_score": t["score"],
            "samples_collected": len(samples),
            "avg_value": round(statistics.mean(samples), 4) if samples else 0.0,
            "baseline": t["baseline"],
            "ended_at": datetime.now(UTC).isoformat(),
        }


class BrainMapper:
    """Projects per-region hemodynamic values onto normalised maps and 2D cortical heatmaps."""

    def create_activation_map(self, channel_values: dict[str, float]) -> dict[str, Any]:
        """Normalise regional values to ``[-1.0, 1.0]`` and identify the peak region."""
        return {
            "regions": {
                region: {"value": val, "normalized": min(1.0, max(-1.0, val / 10.0))}
                for region, val in channel_values.items()
            },
            "peak_region": max(channel_values, key=lambda k: channel_values[k])
            if channel_values
            else None,
            "generated_at": datetime.now(UTC).isoformat(),
        }

    def create_heatmap(
        self, activation_map: dict[str, Any], resolution: int = 50
    ) -> dict[str, Any]:
        """Render a signed 2D cortical heatmap in ``[-1.0, 1.0]`` preserving deactivation."""
        regions = activation_map.get("regions", {})
        grid = [[0.0] * resolution for _ in range(resolution)]
        region_coords = {
            BrainRegion.LEFT_PFC: (0.3, 0.2),
            BrainRegion.RIGHT_PFC: (0.7, 0.2),
            BrainRegion.DLPFC_LEFT: (0.25, 0.3),
            BrainRegion.DLPFC_RIGHT: (0.75, 0.3),
            BrainRegion.ACC: (0.5, 0.35),
            BrainRegion.VMPC: (0.5, 0.25),
            BrainRegion.OFC: (0.5, 0.15),
            BrainRegion.MOTOR_CORTEX: (0.5, 0.5),
            BrainRegion.TEMPORAL_LEFT: (0.1, 0.55),
            BrainRegion.TEMPORAL_RIGHT: (0.9, 0.55),
            BrainRegion.PARIETAL: (0.5, 0.65),
        }
        for region, data in regions.items():
            coords = region_coords.get(region)
            if not coords:
                continue
            cx = int(coords[0] * resolution)
            cy = int(coords[1] * resolution)
            val = float(data.get("normalized", 0.0))
            for dy in range(-3, 4):
                for dx in range(-3, 4):
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < resolution and 0 <= ny < resolution:
                        weight = max(0.0, 1.0 - math.sqrt(dx**2 + dy**2) / 4.0)
                        contrib = val * weight
                        if abs(contrib) > abs(grid[ny][nx]):
                            grid[ny][nx] = contrib
        return {"grid": grid, "resolution": resolution, "min": -1.0, "max": 1.0}


class FNIRSSuite(PersistentEngineMixin):
    """Facade over fNIRS devices, sessions, hemodynamics, neurofeedback and brain mapping.

    Devices and sessions persist as ``device``/``session`` entities in the
    ``"fnirs"`` engine namespace; the neurofeedback trainer shares the same
    database session. Owner confinement is enforced on the store's
    ``user_id`` column (and mirrored in the payload), so listings and by-id
    reads are scoped to the caller and a foreign record is indistinguishable
    from a missing one. Since 2026-11-25 devices and sessions are sealed at rest,
    like the trainer's rows of the same engine; rows stored earlier are sealed by
    ``fluctara ops phi-reseal``.
    """

    _engine_name = "fnirs"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the fNIRS suite with an optional SQLAlchemy session."""
        self._init_persistent(db)
        self._analyzer = HemodynamicAnalyzer()
        self._neurofeedback = NeurofeedbackTrainer(db)
        self._mapper = BrainMapper()

    def connect_device(self, device: str, user_id: str, port: str | None = None) -> dict[str, Any]:
        """Register a connected fNIRS device record owned by ``user_id``."""
        cfg = _DEVICE_CONFIGS.get(device, _DEVICE_CONFIGS[FNIRSDevice.GENERIC])
        device_id = uuid.uuid4().hex[:12]
        info = {
            "id": device_id,
            "device": device,
            "user_id": user_id,
            "port": port,
            "config": cfg,
            "connected_at": datetime.now(UTC).isoformat(),
        }
        self._store("device", device_id, info, user_id=user_id)
        return info

    def disconnect_device(self, device_id: str, user_id: str | None = None) -> dict[str, Any]:
        """Disconnect and remove an owned fNIRS device record, raising ``KeyError`` if absent."""
        info = self._load("device", device_id)
        if info is None or (user_id is not None and info["user_id"] != user_id):
            raise KeyError(device_id)
        self._delete("device", device_id)
        return {"disconnected": True, "device_id": device_id, "device": info["device"]}

    def start_session(
        self, user_id: str, device: str, protocol: str | None = None
    ) -> dict[str, Any]:
        """Start and persist a new fNIRS recording session for ``user_id``."""
        cfg = _DEVICE_CONFIGS.get(device, _DEVICE_CONFIGS[FNIRSDevice.GENERIC])
        channels = [
            FNIRSChannel(
                id=f"ch{i:02d}",
                brain_region=list(BrainRegion)[i % len(list(BrainRegion))].value,
                wavelengths=cfg["wavelengths"],
                separation_mm=cfg["separation_mm"],
                source_pos=(float(i % 4) * 0.25, float(i // 4) * 0.25),
                detector_pos=(float(i % 4) * 0.25 + 0.03, float(i // 4) * 0.25),
            )
            for i in range(min(cfg["channels"], 8))
        ]
        session = FNIRSSession(
            id=uuid.uuid4().hex[:16],
            user_id=user_id,
            device=device,
            channels=channels,
            samples_count=0,
            protocol=protocol,
            baseline_established=False,
            started_at=datetime.now(UTC).isoformat(),
            ended_at=None,
        )
        result = asdict(session)
        result.pop("_samples", None)
        self._store("session", session.id, result, user_id=user_id)
        return result

    def stop_session(self, session_id: str, user_id: str | None = None) -> dict[str, Any]:
        """Stamp ``ended_at`` on an owned fNIRS recording session."""

        def _end(s: dict[str, Any]) -> dict[str, Any] | None:
            if user_id is not None and s["user_id"] != user_id:
                return None
            s["ended_at"] = datetime.now(UTC).isoformat()
            return s

        updated = self._mutate("session", session_id, _end, user_id=user_id)
        if updated is None:
            raise KeyError(session_id)
        return updated

    def get_session(self, session_id: str, user_id: str | None = None) -> dict[str, Any]:
        """Return an owned fNIRS recording session, raising ``KeyError`` if absent."""
        s = self._load("session", session_id)
        if s is None or (user_id is not None and s["user_id"] != user_id):
            raise KeyError(session_id)
        return s

    def list_devices(self, user_id: str | None = None) -> list[dict[str, Any]]:
        """List connected fNIRS devices, optionally scoped to ``user_id``."""
        return self._list_entities("device", user_id=user_id)

    def list_sessions(self, user_id: str | None = None) -> list[dict[str, Any]]:
        """List fNIRS recording sessions, optionally scoped to ``user_id``."""
        return self._list_entities("session", user_id=user_id)

    def forget_biometric(self, user_id: str) -> int:
        """Delete the account's recording sessions and neurofeedback trainings.

        Both are biometric: sessions describe recordings and trainings keep the
        hemodynamic values fed back to them. Connected-device records are equipment,
        not readings, and stay. Returns how many records were deleted.
        """
        deleted = 0
        for entity_type, owner in (("session", self), ("training", self._neurofeedback)):
            for record in owner._list_entities(entity_type, user_id=user_id, limit=None):
                deleted += int(owner._delete_owned(entity_type, str(record["id"]), user_id))
        return deleted

    def list_protocols(self) -> list[dict[str, Any]]:
        """Return public metadata for all built-in neurofeedback protocols."""
        return [
            {"id": k, **{kk: vv for kk, vv in v.items() if kk != "threshold_sd"}}
            for k, v in _PROTOCOL_CONFIGS.items()
        ]

    def fuse_modalities(
        self,
        fnirs: dict[str, Any],
        eeg: dict[str, Any] | None = None,
        hrv: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Combine fNIRS, optional EEG, and optional HRV snapshots into a unified state."""
        hbo = fnirs.get("hbo", 0.0)
        fnirs_state = {
            "hbo": hbo,
            "hbr": fnirs.get("hbr", 0.0),
            "region": fnirs.get("region", "pfc"),
        }

        contributions = [abs(hbo)]
        if eeg:
            contributions.append(abs(eeg.get("alpha_power", 0.0)))
        if hrv:
            contributions.append(hrv.get("rmssd", 0.0) / 100.0)

        coherence = (
            min(1.0, statistics.mean(contributions) / (max(contributions) + 1e-9))
            if len(contributions) > 1
            else 0.5
        )
        confidence = 0.4 + 0.2 * len(contributions)

        unified = {
            "arousal": max(0.0, min(1.0, 0.5 + hbo / 20.0)),
            "valence": eeg.get("frontal_asymmetry", 0.0) if eeg else 0.0,
            "cognitive_load": fnirs.get("hbt", 0.0) / 20.0,
            "stress": 1.0 - (hrv.get("rmssd", 50.0) / 100.0) if hrv else 0.5,
        }
        return asdict(
            MultiModalFusion(
                timestamp=datetime.now(UTC).isoformat(),
                fnirs_state=fnirs_state,
                eeg_state=eeg,
                hrv_state=hrv,
                unified_state=unified,
                coherence_score=round(coherence, 3),
                confidence=round(confidence, 3),
            )
        )

    @property
    def analyzer(self) -> HemodynamicAnalyzer:
        """Return the stateless hemodynamic analyzer."""
        return self._analyzer

    @property
    def neurofeedback(self) -> NeurofeedbackTrainer:
        """Return the persistent neurofeedback trainer."""
        return self._neurofeedback

    @property
    def mapper(self) -> BrainMapper:
        """Return the cortical activation and heatmap mapper."""
        return self._mapper


def forget_fnirs_readings(user_id: str, db: Session) -> int:
    """Delete ``user_id``'s fNIRS recording sessions and trainings; returns how many."""
    return FNIRSSuite(db).forget_biometric(user_id)
