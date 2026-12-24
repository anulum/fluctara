# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive Session Compatibility
"""Standalone-compatible adaptive entrainment sessions with deterministic EEG simulation."""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from statistics import fmean
from threading import RLock
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from fluctara_engine import py_weighted_effectiveness_mean as _rust_mean
else:
    try:
        from fluctara_engine import py_weighted_effectiveness_mean as _rust_mean
    except ImportError:
        _rust_mean = None

_HAS_RUST = _rust_mean is not None


class AdaptiveSessionRefusal(ValueError):
    """A deliberate adaptive-session refusal safe for an HTTP caller."""


class AdaptiveSessionStopped(AdaptiveSessionRefusal):
    """A stopped session can be read or replaced, but no longer changed."""

    detail = "This adaptive session has stopped. Create a new session to continue."


class AdaptiveSessionNotFoundError(KeyError):
    """The caller has no adaptive session with the requested id.

    A ``KeyError`` subclass, so existing lookups keep catching it; unlike a plain
    ``KeyError`` its text is the sentence itself, without the quotes ``KeyError``
    adds. Routes catch this class alone, so any other ``KeyError`` stays a
    programming error instead of reading as a missing session.
    """

    def __str__(self) -> str:
        """Return the sentence without ``KeyError`` quoting."""
        return str(self.args[0]) if self.args else "adaptive session not found"


class AdaptationMode(StrEnum):
    """How strongly a session adapts its frequency and intensity."""

    CONSERVATIVE = "conservative"
    MODERATE = "moderate"
    AGGRESSIVE = "aggressive"
    CLINICAL = "clinical"


class EntrainmentState(StrEnum):
    """Lifecycle state of an adaptive session."""

    NOT_STARTED = "not_started"
    RAMPING_UP = "ramping_up"
    ACTIVE = "active"
    ADAPTING = "adapting"
    HOLDING = "holding"
    RAMPING_DOWN = "ramping_down"
    COMPLETED = "completed"


class ResponseLevel(StrEnum):
    """How strongly the EEG follows the entrainment frequency."""

    NO_RESPONSE = "no_response"
    WEAK = "weak"
    MODERATE = "moderate"
    STRONG = "strong"
    OPTIMAL = "optimal"


class AdjustmentType(StrEnum):
    """The kind of change an adaptation decision makes."""

    FREQUENCY_SHIFT = "frequency_shift"
    INTENSITY_INCREASE = "intensity_increase"
    INTENSITY_DECREASE = "intensity_decrease"
    MODULATION_CHANGE = "modulation_change"
    HOLD_STEADY = "hold_steady"


FREQUENCY_BANDS: dict[str, tuple[float, float]] = {
    "delta": (0.5, 4.0),
    "theta": (4.0, 8.0),
    "alpha": (8.0, 12.0),
    "smr": (12.0, 15.0),
    "beta": (15.0, 30.0),
    "gamma": (30.0, 100.0),
}

TARGET_BANDS: dict[str, str] = {
    "relaxation": "alpha",
    "meditation": "theta",
    "focus": "beta",
    "sleep": "delta",
    "cognitive_enhancement": "gamma",
    "gamma_stimulation": "gamma",
    "creativity": "theta",
    "energy": "beta",
}

_RESPONSE_SCORES: dict[ResponseLevel, float] = {
    ResponseLevel.NO_RESPONSE: 0.0,
    ResponseLevel.WEAK: 1.0,
    ResponseLevel.MODERATE: 2.0,
    ResponseLevel.STRONG: 3.0,
    ResponseLevel.OPTIMAL: 4.0,
}

_MODE_SETTINGS: dict[AdaptationMode, dict[str, float]] = {
    AdaptationMode.CONSERVATIVE: {
        "frequency_step": 0.15,
        "intensity_step": 0.03,
        "max_frequency_shift": 0.45,
    },
    AdaptationMode.MODERATE: {
        "frequency_step": 0.25,
        "intensity_step": 0.06,
        "max_frequency_shift": 0.75,
    },
    AdaptationMode.AGGRESSIVE: {
        "frequency_step": 0.4,
        "intensity_step": 0.1,
        "max_frequency_shift": 1.2,
    },
    AdaptationMode.CLINICAL: {
        "frequency_step": 0.1,
        "intensity_step": 0.025,
        "max_frequency_shift": 0.35,
    },
}


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    if _HAS_RUST:
        return float(_rust_mean(values, [1.0] * len(values)))
    return fmean(values)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _band_center(band: str) -> float:
    low, high = FREQUENCY_BANDS[band]
    return (low + high) / 2.0


def _band_width(band: str) -> float:
    low, high = FREQUENCY_BANDS[band]
    return max(high - low, 0.5)


@dataclass(slots=True)
class EEGSnapshot:
    """One EEG reading: band powers, dominant frequency (Hz), signal quality (0–1), artefacts."""

    timestamp: datetime
    band_powers: dict[str, float]
    dominant_frequency: float
    signal_quality: float
    artifacts_detected: bool = False

    @property
    def total_power(self) -> float:
        """Sum of the band powers."""
        return sum(self.band_powers.values())

    def relative_power(self, band: str) -> float:
        """Return a band's share of the total power; 0 when the total is not positive."""
        total = self.total_power
        if total <= 0:
            return 0.0
        return self.band_powers.get(band, 0.0) / total


@dataclass(slots=True)
class EntrainmentResponse:
    """The EEG response to one sample: level, phase locking, power increase and latency."""

    timestamp: datetime
    response_level: ResponseLevel
    phase_lock_value: float
    power_increase: float
    frequency_following: bool
    response_latency_ms: float
    target_relative_power: float

    def to_dict(self) -> dict[str, Any]:
        """Return the response in its wire shape, values rounded."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "response_level": self.response_level.value,
            "phase_lock_value": round(self.phase_lock_value, 3),
            "power_increase": round(self.power_increase, 3),
            "frequency_following": self.frequency_following,
            "response_latency_ms": round(self.response_latency_ms, 1),
            "target_relative_power": round(self.target_relative_power, 3),
        }


@dataclass(slots=True)
class AdaptationDecision:
    """One adaptation decision: its type, parameters, confidence, reasoning and whether applied."""

    timestamp: datetime
    adjustment_type: AdjustmentType
    parameters: dict[str, Any]
    confidence: float
    reasoning: str
    applied: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return the decision in its wire shape."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "adjustment_type": self.adjustment_type.value,
            "parameters": self.parameters.copy(),
            "confidence": round(self.confidence, 3),
            "reasoning": self.reasoning,
            "applied": self.applied,
        }


@dataclass(slots=True)
class AdaptiveSessionState:
    """An adaptive session: targets, current settings, baseline, EEG history and decisions."""

    session_id: str
    start_time: datetime
    current_state: EntrainmentState
    target_frequency: float
    current_frequency: float
    target_band: str
    adaptation_mode: AdaptationMode
    intensity: float
    total_adaptations: int = 0
    avg_response_level: float = 0.0
    peak_response_level: ResponseLevel = ResponseLevel.NO_RESPONSE
    responsiveness: float = 0.5
    #: The authenticated token owner this session belongs to (None for legacy
    #: direct callers that key by the plain session_id). Never serialised — it is
    #: the isolation boundary, folded into the internal storage key, not client data.
    owner: str | None = None
    baseline_powers: dict[str, float] = field(default_factory=dict)
    baseline_samples: int = 0
    eeg_history: list[EEGSnapshot] = field(default_factory=list)
    responses: list[EntrainmentResponse] = field(default_factory=list)
    decisions: list[AdaptationDecision] = field(default_factory=list)
    stopped_at: datetime | None = None

    def duration_seconds(self) -> float:
        """Return elapsed time from creation, frozen at the first stop."""
        end = self.stopped_at or datetime.now(UTC)
        return round((end - self.start_time).total_seconds(), 3)

    def to_dict(self) -> dict[str, Any]:
        """Return the session in its wire shape (never the owner or the raw histories)."""
        return {
            "session_id": self.session_id,
            "start_time": self.start_time.isoformat(),
            "current_state": self.current_state.value,
            "target_frequency": round(self.target_frequency, 3),
            "current_frequency": round(self.current_frequency, 3),
            "target_band": self.target_band,
            "adaptation_mode": self.adaptation_mode.value,
            "intensity": round(self.intensity, 3),
            "total_adaptations": self.total_adaptations,
            "avg_response_level": round(self.avg_response_level, 3),
            "peak_response_level": self.peak_response_level.value,
            "baseline_ready": bool(self.baseline_powers),
            "baseline_samples": self.baseline_samples,
            "samples_processed": len(self.responses),
            "responsiveness": round(self.responsiveness, 3),
            "duration_seconds": self.duration_seconds(),
        }


class SimulatedEEGSource:
    """Deterministic simulator so compatibility tests stay stable across runs."""

    _BASE_POWERS: dict[str, float] = {
        "delta": 20.0,
        "theta": 15.0,
        "alpha": 25.0,
        "smr": 10.0,
        "beta": 18.0,
        "gamma": 5.0,
    }

    def __init__(self, session_id: str) -> None:
        """Seed the simulator from the session id, so the same id gives the same readings."""
        digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()
        self._rng = random.Random(int(digest[:16], 16))
        self._phase = 0
        self._entrainment_frequency: float | None = None
        self._responsiveness = 0.5

    def set_entrainment(self, frequency: float) -> None:
        """Set the frequency (Hz) the simulated EEG drifts towards."""
        self._entrainment_frequency = frequency

    def set_responsiveness(self, level: float) -> None:
        """Set how strongly the simulated EEG follows the entrainment, clamped to 0–1."""
        self._responsiveness = _clamp(level, 0.0, 1.0)

    def generate_snapshot(self) -> EEGSnapshot:
        """Return the next simulated reading: noisy base powers, boosted in the entrained band."""
        self._phase += 1
        band_powers = {}
        for offset, (band, base_power) in enumerate(self._BASE_POWERS.items()):
            noise = self._rng.uniform(-0.07, 0.07)
            rhythm = 0.04 * math.sin((self._phase / 4.0) + offset)
            band_powers[band] = base_power * (1.0 + noise + rhythm)

        if self._entrainment_frequency is not None:
            target_band = next(
                (
                    band
                    for band, (low, high) in FREQUENCY_BANDS.items()
                    if low <= self._entrainment_frequency <= high
                ),
                "alpha",
            )
            effect_strength = min(1.0, 0.18 + self._phase / 40.0) * self._responsiveness
            band_powers[target_band] *= 1.0 + 0.45 * effect_strength
            for band in band_powers:
                if band != target_band:
                    band_powers[band] *= 1.0 - 0.08 * effect_strength

        dominant_band = max(band_powers, key=lambda b: band_powers[b])
        dominant_frequency = _band_center(dominant_band)
        if self._entrainment_frequency is not None:
            dominant_frequency = dominant_frequency * 0.7 + self._entrainment_frequency * 0.3

        signal_quality = _clamp(
            0.92 + self._rng.uniform(-0.04, 0.04),
            0.78,
            0.99,
        )
        artifacts_detected = signal_quality < 0.8 and self._rng.random() < 0.5
        return EEGSnapshot(
            timestamp=datetime.now(UTC),
            band_powers={band: round(value, 5) for band, value in band_powers.items()},
            dominant_frequency=round(dominant_frequency, 5),
            signal_quality=round(signal_quality, 5),
            artifacts_detected=artifacts_detected,
        )


class AdaptiveSessionCompatibilityService:
    """Adaptive entrainment sessions in process memory, keyed by owner and session id."""

    def __init__(self) -> None:
        """Start with no sessions and no simulators."""
        self.sessions: dict[str, AdaptiveSessionState] = {}
        self.eeg_sources: dict[str, SimulatedEEGSource] = {}
        self.initialized = True
        self._locks = tuple(RLock() for _ in range(64))

    def _owner_lock(self, owner: str | None) -> RLock:
        """Serialise writes and snapshots with owner-wide withdrawal using bounded locks."""
        return self._locks[hash(owner) % len(self._locks)]

    def status_payload(self, *, owner: str | None = None) -> dict[str, Any]:
        """Count unfinished sessions for one owner alongside the service features.

        Direct callers without an owner see only sessions created without one.
        Take a snapshot before filtering so a concurrent create or withdrawal
        cannot resize the dictionary during iteration.
        """
        with self._owner_lock(owner):
            active_sessions = sum(
                1
                for session in tuple(self.sessions.values())
                if session.owner == owner
                and session.current_state is not EntrainmentState.COMPLETED
            )
        return {
            "service": "adaptive_entrainment",
            "status": "operational",
            "initialized": self.initialized,
            "active_sessions": active_sessions,
            "features": [
                "eeg_response_analysis",
                "phase_lock_detection",
                "adaptive_frequency",
                "adaptive_intensity",
                "response_trend_analysis",
                "deterministic_simulated_eeg",
                "external_sample_ingestion",
            ],
            "adaptation_modes": [mode.value for mode in AdaptationMode],
        }

    @staticmethod
    def _scoped(session_id: str, owner: str | None) -> str:
        """Scope a storage key to its authenticated owner.

        Fold the authenticated owner into the internal storage key so a client-chosen
        session_id resolves only within the caller's own namespace. owner=None keeps
        the plain key, leaving direct/unit callers byte-unchanged. Cross-user access
        is structurally impossible (a different key), not merely refused — there is no
        existence oracle to probe.
        """
        return session_id if owner is None else f"{owner}\x1f{session_id}"

    def create_session(
        self,
        *,
        session_id: str,
        target_frequency: float,
        target_band: str,
        adaptation_mode: AdaptationMode = AdaptationMode.MODERATE,
        initial_intensity: float = 0.5,
        owner: str | None = None,
    ) -> AdaptiveSessionState:
        """Create a session for ``owner``; ``AdaptiveSessionRefusal`` for an unknown band."""
        if target_band not in FREQUENCY_BANDS:
            raise AdaptiveSessionRefusal(f"Unsupported target band: {target_band}")
        session = AdaptiveSessionState(
            session_id=session_id,
            start_time=datetime.now(UTC),
            current_state=EntrainmentState.NOT_STARTED,
            target_frequency=target_frequency,
            current_frequency=target_frequency,
            target_band=target_band,
            adaptation_mode=adaptation_mode,
            intensity=_clamp(initial_intensity, 0.1, 1.0),
            owner=owner,
        )
        with self._owner_lock(owner):
            key = self._scoped(session_id, owner)
            self.sessions[key] = session
            self.eeg_sources[key] = SimulatedEEGSource(session_id)
            return session

    def forget_owner(self, owner: str) -> int:
        """Drop every session of ``owner`` with its EEG history, baseline and responses.

        A session can mix generated and supplied EEG snapshots, so the whole session goes.
        Returns how many sessions were dropped.
        """
        with self._owner_lock(owner):
            keys = [key for key, session in tuple(self.sessions.items()) if session.owner == owner]
            for key in keys:
                del self.sessions[key]
                self.eeg_sources.pop(key, None)
            return len(keys)

    def start_session(self, session_id: str, owner: str | None = None) -> dict[str, Any]:
        """Begin ramping up at the current frequency.

        Raises ``AdaptiveSessionNotFoundError`` for an unknown or foreign id.
        """
        with self._owner_lock(owner):
            session = self._open_session(session_id, owner)
            source = self._require_source(session_id, owner)
            session.current_state = EntrainmentState.RAMPING_UP
            source.set_entrainment(session.current_frequency)
            source.set_responsiveness(session.responsiveness)
            return {
                "session_id": session_id,
                "state": session.current_state.value,
                "current_frequency": round(session.current_frequency, 3),
                "intensity": round(session.intensity, 3),
            }

    def collect_baseline(
        self,
        session_id: str,
        duration_seconds: int = 30,
        eeg_samples: list[dict[str, Any]] | None = None,
        owner: str | None = None,
    ) -> dict[str, Any]:
        """Record a baseline from given readings, else from ``4 × duration_seconds`` simulated."""
        with self._owner_lock(owner):
            session = self._open_session(session_id, owner)
            samples_per_second = 4
            sample_count = max(1, duration_seconds * samples_per_second)
            if eeg_samples:
                baseline_samples = [self._snapshot_from_payload(payload) for payload in eeg_samples]
            else:
                source = self._require_source(session_id, owner)
                baseline_samples = [source.generate_snapshot() for _ in range(sample_count)]

            session.baseline_samples = len(baseline_samples)
            session.baseline_powers = {
                band: _mean([snapshot.band_powers.get(band, 0.0) for snapshot in baseline_samples])
                for band in FREQUENCY_BANDS
            }
            average_powers = {
                band: round(power, 2) for band, power in session.baseline_powers.items()
            }
            return {
                "session_id": session_id,
                "baseline_samples": session.baseline_samples,
                "average_powers": average_powers,
                "baseline_set": True,
            }

    def process_eeg_sample(
        self,
        session_id: str,
        eeg_data: dict[str, Any] | None = None,
        owner: str | None = None,
    ) -> dict[str, Any]:
        """Analyse one reading (given or simulated) and adapt the session to the response."""
        with self._owner_lock(owner):
            session = self._open_session(session_id, owner)
            snapshot = (
                self._snapshot_from_payload(eeg_data)
                if eeg_data
                else self._require_source(session_id, owner).generate_snapshot()
            )
            session.eeg_history.append(snapshot)
            if len(session.eeg_history) > 1000:
                session.eeg_history = session.eeg_history[-1000:]

            if snapshot.artifacts_detected:
                return {
                    "session_id": session_id,
                    "status": "artifact_detected",
                    "adaptation": None,
                }

            response = self._analyze_response(session, snapshot)
            session.responses.append(response)
            session.avg_response_level = _mean(
                [_RESPONSE_SCORES[item.response_level] for item in session.responses]
            )
            if (
                _RESPONSE_SCORES[response.response_level]
                > _RESPONSE_SCORES[session.peak_response_level]
            ):
                session.peak_response_level = response.response_level

            trend = self._response_trend(session.responses)
            decision = self._decide_adaptation(session, response, trend, snapshot)
            adaptation_payload = None
            if decision is not None:
                adaptation_payload = self._apply_adaptation(session, decision)

            if session.current_state is EntrainmentState.RAMPING_UP and len(session.responses) >= 1:
                session.current_state = EntrainmentState.ACTIVE
            elif decision is None and response.response_level in {
                ResponseLevel.STRONG,
                ResponseLevel.OPTIMAL,
            }:
                session.current_state = EntrainmentState.HOLDING

            return {
                "session_id": session_id,
                "response": response.to_dict(),
                "avg_response": round(session.avg_response_level, 3),
                "response_trend": trend,
                "adaptation": adaptation_payload,
                "current_frequency": round(session.current_frequency, 3),
                "current_intensity": round(session.intensity, 3),
            }

    def stop_session(self, session_id: str, owner: str | None = None) -> dict[str, Any]:
        """Complete the session and return its summary.

        Raises ``AdaptiveSessionNotFoundError`` for an unknown or foreign id.
        """
        with self._owner_lock(owner):
            session = self._require_session(session_id, owner)
            if session.stopped_at is None:
                session.stopped_at = datetime.now(UTC)
                session.current_state = EntrainmentState.COMPLETED
            return {
                "session_id": session_id,
                "duration_seconds": session.duration_seconds(),
                "total_adaptations": session.total_adaptations,
                "avg_response_level": round(session.avg_response_level, 3),
                "peak_response_level": session.peak_response_level.value,
                "final_frequency": round(session.current_frequency, 3),
                "final_intensity": round(session.intensity, 3),
                "frequency_drift": round(session.current_frequency - session.target_frequency, 3),
                "baseline_ready": bool(session.baseline_powers),
                "baseline_samples": session.baseline_samples,
                "samples_processed": len(session.responses),
                "adaptation_history": [decision.to_dict() for decision in session.decisions[-10:]],
            }

    def get_session_state(self, session_id: str, owner: str | None = None) -> dict[str, Any]:
        """Return the session in its wire shape.

        Raises ``AdaptiveSessionNotFoundError`` for an unknown or foreign id.
        """
        with self._owner_lock(owner):
            return self._require_session(session_id, owner).to_dict()

    def set_responsiveness(
        self, session_id: str, level: float, owner: str | None = None
    ) -> dict[str, Any]:
        """Set the session's simulated responsiveness, clamped to 0–1."""
        with self._owner_lock(owner):
            session = self._open_session(session_id, owner)
            session.responsiveness = _clamp(level, 0.0, 1.0)
            self._require_source(session_id, owner).set_responsiveness(session.responsiveness)
            return {
                "session_id": session_id,
                "responsiveness": round(session.responsiveness, 3),
            }

    def frequency_bands_payload(self) -> dict[str, Any]:
        """Return each EEG band's range and centre in Hz, and the bands a session may target."""
        return {
            "bands": {
                band: {
                    "low": low,
                    "high": high,
                    "center": round((low + high) / 2.0, 3),
                }
                for band, (low, high) in FREQUENCY_BANDS.items()
            },
            "target_bands": TARGET_BANDS,
        }

    def _require_session(self, session_id: str, owner: str | None = None) -> AdaptiveSessionState:
        try:
            return self.sessions[self._scoped(session_id, owner)]
        except KeyError as exc:
            raise AdaptiveSessionNotFoundError(f"Session {session_id} not found") from exc

    def _open_session(self, session_id: str, owner: str | None) -> AdaptiveSessionState:
        """Check ownership before state, while holding the same lock as the write."""
        session = self._require_session(session_id, owner)
        if session.stopped_at is not None:
            raise AdaptiveSessionStopped(AdaptiveSessionStopped.detail)
        return session

    def _require_source(self, session_id: str, owner: str | None = None) -> SimulatedEEGSource:
        return self.eeg_sources[self._scoped(session_id, owner)]

    def _snapshot_from_payload(self, payload: dict[str, Any] | None) -> EEGSnapshot:
        """Validate interpreted numeric fields before baseline or sample state changes."""
        data = dict(payload or {})
        raw_band_powers = data.get("band_powers")
        if raw_band_powers is None:
            raw_band_powers = {
                band: data.get(f"{band}_power", data.get(band, 0.0)) for band in FREQUENCY_BANDS
            }
        try:
            powers = dict(raw_band_powers)
            values = {band: float(powers.get(band, 0.0)) for band in FREQUENCY_BANDS}
            band_powers = {band: max(0.0, value) for band, value in values.items()}
            if not any(band_powers.values()):
                band_powers = {band: 1.0 for band in FREQUENCY_BANDS}
            dominant_frequency = float(
                data.get(
                    "dominant_frequency",
                    _band_center(max(band_powers, key=lambda b: band_powers[b])),
                )
            )
            quality = float(data.get("signal_quality", 0.95))
        except (TypeError, ValueError, OverflowError) as exc:
            raise AdaptiveSessionRefusal("EEG sample values must be finite numbers.") from exc
        if not all(
            math.isfinite(value) for value in (*values.values(), dominant_frequency, quality)
        ) or not math.isfinite(sum(band_powers.values())):
            raise AdaptiveSessionRefusal("EEG sample values must be finite numbers.")
        signal_quality = _clamp(quality, 0.0, 1.0)
        artifacts_detected = bool(data.get("artifacts_detected", signal_quality < 0.55))
        return EEGSnapshot(
            timestamp=datetime.now(UTC),
            band_powers=band_powers,
            dominant_frequency=dominant_frequency,
            signal_quality=signal_quality,
            artifacts_detected=artifacts_detected,
        )

    def _analyze_response(
        self,
        session: AdaptiveSessionState,
        snapshot: EEGSnapshot,
    ) -> EntrainmentResponse:
        baseline_target = session.baseline_powers.get(
            session.target_band,
            snapshot.band_powers[session.target_band],
        )
        target_power = snapshot.band_powers.get(session.target_band, 0.0)
        power_increase = (
            (target_power - baseline_target) / baseline_target if baseline_target > 0 else 0.0
        )
        target_relative_power = snapshot.relative_power(session.target_band)
        band_width = _band_width(session.target_band)
        frequency_delta = abs(snapshot.dominant_frequency - session.current_frequency)
        phase_lock_value = _clamp(1.0 - (frequency_delta / max(1.0, band_width * 0.9)), 0.0, 1.0)
        frequency_following = frequency_delta <= max(0.8, band_width * 0.25)
        responsiveness_bias = 0.15 * session.responsiveness
        score = (
            0.45 * _clamp(power_increase + 0.25, 0.0, 1.4)
            + 0.35 * phase_lock_value
            + 0.15 * target_relative_power
            + responsiveness_bias
        )
        if frequency_following:
            score += 0.08
        if score >= 0.95:
            response_level = ResponseLevel.OPTIMAL
        elif score >= 0.72:
            response_level = ResponseLevel.STRONG
        elif score >= 0.48:
            response_level = ResponseLevel.MODERATE
        elif score >= 0.24:
            response_level = ResponseLevel.WEAK
        else:
            response_level = ResponseLevel.NO_RESPONSE

        latency = 700.0 - (session.responsiveness * 220.0) - (phase_lock_value * 180.0)
        latency -= _clamp(power_increase, -0.2, 0.8) * 140.0
        return EntrainmentResponse(
            timestamp=snapshot.timestamp,
            response_level=response_level,
            phase_lock_value=phase_lock_value,
            power_increase=power_increase,
            frequency_following=frequency_following,
            response_latency_ms=_clamp(latency, 120.0, 1200.0),
            target_relative_power=target_relative_power,
        )

    def _response_trend(self, responses: list[EntrainmentResponse]) -> str:
        if len(responses) < 4:
            return "stable"
        tail = [_RESPONSE_SCORES[item.response_level] for item in responses[-6:]]
        midpoint = len(tail) // 2
        previous = _mean(tail[:midpoint])
        current = _mean(tail[midpoint:])
        delta = current - previous
        if delta > 0.35:
            return "improving"
        if delta < -0.35:
            return "declining"
        return "stable"

    def _decide_adaptation(
        self,
        session: AdaptiveSessionState,
        response: EntrainmentResponse,
        trend: str,
        snapshot: EEGSnapshot,
    ) -> AdaptationDecision | None:
        settings = _MODE_SETTINGS[session.adaptation_mode]
        band_low, band_high = FREQUENCY_BANDS[session.target_band]
        dominant_offset = snapshot.dominant_frequency - session.current_frequency
        target_center = _band_center(session.target_band)

        if response.response_level in {ResponseLevel.NO_RESPONSE, ResponseLevel.WEAK}:
            if session.intensity < 1.0:
                new_intensity = _clamp(
                    session.intensity + settings["intensity_step"],
                    0.1,
                    1.0,
                )
                return AdaptationDecision(
                    timestamp=datetime.now(UTC),
                    adjustment_type=AdjustmentType.INTENSITY_INCREASE,
                    parameters={"new_intensity": round(new_intensity, 3)},
                    confidence=0.82,
                    reasoning="Low entrainment response detected, increasing stimulus intensity",
                )
            adjusted_frequency = _clamp(
                session.current_frequency + _clamp(dominant_offset, -1.0, 1.0) * 0.4,
                max(band_low, target_center - settings["max_frequency_shift"]),
                min(band_high, target_center + settings["max_frequency_shift"]),
            )
            if round(adjusted_frequency, 3) != round(session.current_frequency, 3):
                return AdaptationDecision(
                    timestamp=datetime.now(UTC),
                    adjustment_type=AdjustmentType.FREQUENCY_SHIFT,
                    parameters={"new_frequency": round(adjusted_frequency, 3)},
                    confidence=0.74,
                    reasoning="Weak response persisted, nudging frequency toward dominant activity",
                )

        if response.response_level in {ResponseLevel.STRONG, ResponseLevel.OPTIMAL}:
            if response.power_increase > 0.55 and session.intensity > 0.18:
                new_intensity = _clamp(
                    session.intensity - settings["intensity_step"],
                    0.1,
                    1.0,
                )
                return AdaptationDecision(
                    timestamp=datetime.now(UTC),
                    adjustment_type=AdjustmentType.INTENSITY_DECREASE,
                    parameters={"new_intensity": round(new_intensity, 3)},
                    confidence=0.78,
                    reasoning="Response is strong and target power is elevated, easing intensity",
                )
            if trend == "improving":
                return AdaptationDecision(
                    timestamp=datetime.now(UTC),
                    adjustment_type=AdjustmentType.HOLD_STEADY,
                    parameters={
                        "frequency": round(session.current_frequency, 3),
                        "intensity": round(session.intensity, 3),
                    },
                    confidence=0.7,
                    reasoning="Response trend is improving, holding current parameters steady",
                )

        if trend == "declining":
            direction = dominant_offset if dominant_offset else 1.0
            new_frequency = _clamp(
                session.current_frequency + math.copysign(settings["frequency_step"], direction),
                band_low,
                band_high,
            )
            if round(new_frequency, 3) != round(session.current_frequency, 3):
                return AdaptationDecision(
                    timestamp=datetime.now(UTC),
                    adjustment_type=AdjustmentType.FREQUENCY_SHIFT,
                    parameters={"new_frequency": round(new_frequency, 3)},
                    confidence=0.76,
                    reasoning=(
                        "Response trend declined, adjusting carrier frequency within target band"
                    ),
                )
        return None

    def _apply_adaptation(
        self,
        session: AdaptiveSessionState,
        decision: AdaptationDecision,
    ) -> dict[str, Any]:
        decision.applied = True
        if decision.adjustment_type is AdjustmentType.FREQUENCY_SHIFT:
            session.current_frequency = float(decision.parameters["new_frequency"])
            self._require_source(session.session_id, session.owner).set_entrainment(
                session.current_frequency
            )
            session.current_state = EntrainmentState.ADAPTING
        elif decision.adjustment_type in {
            AdjustmentType.INTENSITY_INCREASE,
            AdjustmentType.INTENSITY_DECREASE,
        }:
            session.intensity = float(decision.parameters["new_intensity"])
            session.current_state = EntrainmentState.ADAPTING
        else:
            session.current_state = EntrainmentState.HOLDING
        session.decisions.append(decision)
        session.total_adaptations += 1
        return decision.to_dict()


_service: AdaptiveSessionCompatibilityService | None = None
_service_lock = RLock()


def get_adaptive_session_service() -> AdaptiveSessionCompatibilityService:
    """Return the process-wide adaptive session service, created on first use."""
    global _service
    with _service_lock:
        if _service is None:
            _service = AdaptiveSessionCompatibilityService()
        return _service


def forget_adaptive_sessions(user_id: str, db: Session) -> int:
    """Drop ``user_id``'s adaptive sessions; returns how many went.

    The sessions live in process memory, so ``db`` is not needed, and the service is not
    created when it was never used.
    """
    del db
    if _service is None:
        return 0
    return _service.forget_owner(user_id)
