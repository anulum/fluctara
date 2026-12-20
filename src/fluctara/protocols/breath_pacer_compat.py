# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath Pacer Compatibility
"""Standalone-compatible breath pacer service backed by FLUCTARA timing and coherence logic."""

from __future__ import annotations

import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from fluctara.protocols.breath_pacer import (
    INVALID_RR_ERROR,
    RESONANCE_TEST_FREQS,
    extend_rr_window,
    valid_rr_chunk,
    window_coherence,
)
from fluctara.protocols.breath_patterns import PATTERNS as CITED_PATTERNS
from fluctara.protocols.breath_patterns import CitedBreathPattern, PhaseKind

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from fluctara.protocols.breath_persistence import BreathResonanceStore, ResonanceSource

if TYPE_CHECKING:
    from fluctara_engine import py_breath_cycle_phase as _rust_cycle_phase
else:
    try:
        from fluctara_engine import py_breath_cycle_phase as _rust_cycle_phase
    except ImportError:
        _rust_cycle_phase = None

_HAS_RUST = _rust_cycle_phase is not None

RESONANCE_FREQ_MIN = 0.04
RESONANCE_FREQ_MAX = 0.15
RESONANCE_FREQ_DEFAULT = 0.1

COHERENCE_LOW = 0.3
COHERENCE_MEDIUM = 0.5
COHERENCE_HIGH = 0.7
COHERENCE_EXCELLENT = 0.85


class BreathPhase(StrEnum):
    """The phase of a breath cycle a pacer is in."""

    IDLE = "idle"
    INHALE = "inhale"
    HOLD_IN = "hold_in"
    INHALE2 = "inhale2"
    EXHALE = "exhale"
    HOLD_OUT = "hold_out"


class ResonanceTestPhase(StrEnum):
    """Stage of a resonance-frequency test: baseline, a sweep over rates, analysis, done."""

    NOT_STARTED = "not_started"
    BASELINE = "baseline"
    TESTING = "testing"
    ANALYSIS = "analysis"
    COMPLETE = "complete"


#: The phase names this engine reports where they differ from the catalogue's.
_COMPAT_PHASE_NAMES: dict[PhaseKind, str] = {PhaseKind.INHALE_TOP_UP: "inhale2"}

#: This engine's id for each pattern of the cited catalogue, and the texts it has always
#: shown with it. Timing, rate, name and source come from the catalogue.
_COMPAT_PATTERNS: dict[str, tuple[str, dict[str, Any]]] = {
    "coherence": (
        "coherence",
        {
            "description": "Optimal 0.1 Hz resonance for HRV synchronisation",
            "benefits": ["Heart-brain sync", "Stress reduction", "Emotional balance"],
            "recommended_for": ["daily_practice", "stress_relief", "meditation"],
        },
    ),
    "box": (
        "box",
        {
            "description": "Equal phases for calm focus",
            "benefits": ["Acute stress relief", "Mental clarity", "Parasympathetic activation"],
            "recommended_for": ["anxiety", "focus", "performance"],
        },
    ),
    "relaxation_478": (
        "relaxation",
        {
            "description": "Extended exhale for deep relaxation and sleep",
            "benefits": ["Sleep preparation", "Anxiety relief", "Vagal tone"],
            "recommended_for": ["sleep", "anxiety", "evening"],
        },
    ),
    "physiological_sigh": (
        "physiological_sigh",
        {
            "description": "Double inhale plus long exhale for rapid calm",
            "benefits": ["Rapid stress relief", "CO2 offload", "Immediate calm"],
            "recommended_for": ["acute_stress", "panic", "quick_relief"],
        },
    ),
}


def _compat_pattern(
    compat_id: str, pattern: CitedBreathPattern, texts: dict[str, Any]
) -> dict[str, Any]:
    """Project a catalogue pattern into this engine's pattern shape.

    The four classic keys keep their meaning; a topping-up inhale is ``inhale2`` with
    ``has_double_inhale``, and ``phases`` carries the whole cycle in order under the phase
    names this engine reports (``inhale2`` for the topping-up inhale).
    """
    served: dict[str, Any] = {
        "id": compat_id,
        "name": pattern.name,
        "description": texts["description"],
        "inhale": pattern.seconds(PhaseKind.INHALE),
        "hold_in": pattern.seconds(PhaseKind.HOLD_IN),
        "exhale": pattern.seconds(PhaseKind.EXHALE),
        "hold_out": pattern.seconds(PhaseKind.HOLD_OUT),
        "frequency_hz": round(pattern.frequency_hz, 4),
        "breaths_per_min": round(pattern.breaths_per_minute, 2),
        "benefits": list(texts["benefits"]),
        "recommended_for": list(texts["recommended_for"]),
        "phases": [
            [_COMPAT_PHASE_NAMES.get(phase.kind, phase.kind.value), phase.seconds]
            for phase in pattern.phases
        ],
        "citation": pattern.citation,
        "timing_source": pattern.timing_source.value,
        "source_protocol": pattern.source_protocol,
    }
    top_up = pattern.seconds(PhaseKind.INHALE_TOP_UP)
    if top_up > 0:
        served["inhale2"] = top_up
        served["has_double_inhale"] = True
    return served


#: Every pattern of the cited catalogue under this engine's ids, plus the adaptive
#: resonance test that paces like ``coherence``. A pattern without a source supporting
#: its timing is not served.
BREATH_PATTERNS: dict[str, dict[str, Any]] = {
    compat_id: _compat_pattern(compat_id, CITED_PATTERNS[catalogue_id], texts)
    for catalogue_id, (compat_id, texts) in _COMPAT_PATTERNS.items()
}
BREATH_PATTERNS["resonance_test"] = {
    **BREATH_PATTERNS["coherence"],
    "id": "resonance_test",
    "name": "Find Your Resonance",
    "description": "Discover your personal resonance frequency",
    "benefits": ["Personalised optimisation", "HRV analysis", "Peak coherence"],
    "recommended_for": ["initial_assessment", "optimisation"],
    "is_adaptive": True,
}


@dataclass
class BreathSession:
    """A paced-breathing session: its pattern, clocks, pause state, beat window and scores."""

    session_id: str
    pattern: dict[str, Any]
    start_monotonic: float
    started_at_epoch: float
    duration_seconds: float
    cycle_count: int = 0
    hrv_sample_count: int = 0
    rr_window: deque[float] = field(default_factory=deque)
    coherence_scores: list[float] = field(default_factory=list)
    is_active: bool = True
    is_paused: bool = False
    paused_at_monotonic: float | None = None
    paused_total_seconds: float = 0.0
    summary: dict[str, Any] | None = None


@dataclass
class ResonanceTest:
    """A resonance test: the breathing rates swept, coherence scored per rate, and the optimum."""

    test_id: str
    phase: ResonanceTestPhase = ResonanceTestPhase.NOT_STARTED
    current_frequency_idx: int = 0
    test_frequencies: list[float] = field(default_factory=lambda: list(RESONANCE_TEST_FREQS))
    coherence_by_frequency: dict[float, list[float]] = field(default_factory=dict)
    optimal_frequency: float | None = None
    start_monotonic: float | None = None
    started_at_epoch: float | None = None
    frequency_start_monotonic: float | None = None
    duration_per_freq_seconds: float = 120.0
    baseline_duration_seconds: float = 60.0
    user_id: str | None = None
    rr_window: deque[float] = field(default_factory=deque)

    choice_sequence: int | None = None

    def forget_readings(self) -> bool:
        """Clear beats and derived values while keeping phase, timing and tested rates."""
        changed = bool(self.rr_window) or self.optimal_frequency is not None
        self.rr_window.clear()
        self.optimal_frequency = None
        self.choice_sequence = None
        for scores in self.coherence_by_frequency.values():
            changed = changed or bool(scores)
            scores.clear()
        return changed


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _scored(window: deque[float]) -> float | None:
    """Return rounded coherence of a window of at least ten beats spanning 25 s, else ``None``."""
    if len(window) < 10:
        return None
    coherence = window_coherence(window)
    return None if coherence is None else round(coherence, 3)


class BreathPacerCompatibilityService:
    """Breath-pacer sessions and resonance tests, scoped to the account that owns them.

    Sessions and resonance tests carry live HRV coherence — biometric signal — under
    an opaque id. The id alone is not an authorisation: every by-id operation is bound
    to the ``owner`` (the authenticated caller) recorded at creation, so one account
    cannot read, drive, pause, stop or complete another account's session or test.
    A foreign or unknown id is folded into a single indistinguishable "not found".
    Ownership is held in a side map, off the returned records, so the wire shape is
    unchanged for the owning caller.
    """

    def __init__(self) -> None:
        """Start with no sessions, no tests and no stored resonance frequencies."""
        self._sessions: dict[str, BreathSession] = {}
        self._resonance_tests: dict[str, ResonanceTest] = {}
        self._user_resonance_frequencies: dict[str, float] = {}
        self._session_owner: dict[str, str] = {}
        self._test_owner: dict[str, str] = {}

    def _session_owned_by(self, session_id: str, caller: str) -> bool:
        return self._session_owner.get(session_id) == caller

    def _test_owned_by(self, test_id: str, caller: str) -> bool:
        return self._test_owner.get(test_id) == caller

    def status(self) -> dict[str, Any]:
        """Describe the service: features, pattern ids and the resonance frequency range."""
        return {
            "service": "breath_pacer",
            "status": "operational",
            "version": "1.0.0",
            "features": [
                "hrv_resonance_targeting",
                "multiple_breath_patterns",
                "resonance_frequency_detection",
                "real_time_coherence",
            ],
            "available_patterns": list(BREATH_PATTERNS.keys()),
            "resonance_frequency_range_hz": [RESONANCE_FREQ_MIN, RESONANCE_FREQ_MAX],
            "default_resonance_hz": RESONANCE_FREQ_DEFAULT,
        }

    def get_pattern(self, pattern_id: str) -> dict[str, Any] | None:
        """Return a copy of a built-in breath pattern, or ``None`` when the id is unknown."""
        pattern = BREATH_PATTERNS.get(pattern_id)
        return dict(pattern) if pattern else None

    def get_all_patterns(self) -> dict[str, Any]:
        """Return every built-in breath pattern with their count."""
        return {"patterns": BREATH_PATTERNS, "count": len(BREATH_PATTERNS)}

    def create_session(
        self,
        *,
        pattern_id: str,
        duration_minutes: float,
        custom_inhale: float | None,
        custom_hold_in: float | None,
        custom_exhale: float | None,
        custom_hold_out: float | None,
        user_id: str | None,
        owner: str,
        store: BreathResonanceStore | None = None,
    ) -> dict[str, Any]:
        """Start a session owned by ``owner`` with a built-in or custom pattern.

        A custom inhale makes a custom pattern (a missing exhale repeats the inhale, missing holds
        are 0 s); an unknown pattern id falls back to ``coherence``. When ``user_id`` has a stored
        resonance frequency, the pattern is retimed to it.
        """
        self._ensure_resonance_loaded(user_id, store)
        if custom_inhale is not None:
            pattern = self._create_custom_pattern(
                custom_inhale,
                custom_hold_in or 0.0,
                custom_exhale or custom_inhale,
                custom_hold_out or 0.0,
            )
        else:
            pattern = dict(BREATH_PATTERNS.get(pattern_id, BREATH_PATTERNS["coherence"]))

        if user_id and user_id in self._user_resonance_frequencies:
            pattern = self._adjust_pattern_to_frequency(
                pattern, self._user_resonance_frequencies[user_id]
            )

        session = BreathSession(
            session_id=uuid.uuid4().hex[:8],
            pattern=pattern,
            start_monotonic=time.monotonic(),
            started_at_epoch=time.time(),
            duration_seconds=duration_minutes * 60.0,
        )
        self._sessions[session.session_id] = session
        self._session_owner[session.session_id] = owner
        return {
            "session_id": session.session_id,
            "pattern": session.pattern,
            "duration_seconds": session.duration_seconds,
            "started_at": self._iso(session.started_at_epoch),
        }

    def get_session_state(self, session_id: str, caller: str) -> dict[str, Any] | None:
        """Return the live state of the caller's session; ``None`` for an unknown or foreign id."""
        session = self._sessions.get(session_id)
        if session is None or not self._session_owned_by(session_id, caller):
            return None
        if not session.is_active:
            return {
                "session_id": session_id,
                "is_active": False,
                "is_complete": True,
                "summary": session.summary or self._generate_session_summary(session),
            }

        elapsed = self._active_elapsed(session)
        if elapsed >= session.duration_seconds:
            session.is_active = False
            session.summary = self._generate_session_summary(session)
            return {
                "session_id": session_id,
                "is_active": False,
                "is_complete": True,
                "summary": session.summary,
            }

        phase_info = self._calculate_phase(session.pattern, elapsed)
        recent = session.coherence_scores[-10:]
        coherence = round(_mean(recent), 3)
        return {
            "session_id": session_id,
            "is_active": True,
            "is_paused": session.is_paused,
            "pattern_id": session.pattern["id"],
            "pattern_name": session.pattern["name"],
            "current_phase": phase_info["phase"],
            "phase_progress": phase_info["progress"],
            "phase_duration": phase_info["duration"],
            "cycle_count": session.cycle_count,
            "elapsed_seconds": round(elapsed, 3),
            "remaining_seconds": round(max(0.0, session.duration_seconds - elapsed), 3),
            "coherence": coherence,
            "coherence_level": self._get_coherence_level(coherence),
            "target_frequency_hz": session.pattern["frequency_hz"],
            "breaths_per_min": session.pattern["breaths_per_min"],
        }

    def update_hrv(self, session_id: str, rr_intervals: list[float], caller: str) -> dict[str, Any]:
        """Add R-R intervals (ms) to the session's window and score its coherence.

        Coherence is 0 until the window spans 25 s; an unknown, foreign or ended session, or an
        invalid chunk, returns an ``error`` entry instead.
        """
        session = self._sessions.get(session_id)
        if (
            session is None
            or not self._session_owned_by(session_id, caller)
            or not session.is_active
        ):
            return {"error": "Session not found or inactive"}
        chunk = valid_rr_chunk(rr_intervals)
        if chunk is None:
            return {"error": INVALID_RR_ERROR}
        # Coherence is scored over the session's rolling window of recent beats; a
        # window still under 25 s reports 0 and records no score.
        session.hrv_sample_count += 1
        extend_rr_window(session.rr_window, chunk)
        scored = _scored(session.rr_window)
        if scored is not None:
            session.coherence_scores.append(scored)
        coherence = scored or 0.0
        avg = round(_mean(session.coherence_scores[-10:]), 3)
        return {
            "coherence": coherence,
            "coherence_avg": avg,
            "coherence_level": self._get_coherence_level(coherence),
            "sample_count": session.hrv_sample_count,
        }

    def pause_session(self, session_id: str, caller: str) -> bool:
        """Pause the caller's active session; ``False`` if unknown, foreign, ended or paused."""
        session = self._sessions.get(session_id)
        if (
            session is None
            or not self._session_owned_by(session_id, caller)
            or not session.is_active
            or session.is_paused
        ):
            return False
        session.is_paused = True
        session.paused_at_monotonic = time.monotonic()
        return True

    def resume_session(self, session_id: str, caller: str) -> bool:
        """Resume the caller's paused session; ``False`` when it is not paused or not theirs."""
        session = self._sessions.get(session_id)
        if (
            session is None
            or not self._session_owned_by(session_id, caller)
            or not session.is_active
            or not session.is_paused
        ):
            return False
        assert session.paused_at_monotonic is not None
        session.paused_total_seconds += time.monotonic() - session.paused_at_monotonic
        session.paused_at_monotonic = None
        session.is_paused = False
        return True

    def stop_session(self, session_id: str, caller: str) -> dict[str, Any] | None:
        """End the caller's session and return its summary; ``None`` if unknown or foreign."""
        session = self._sessions.get(session_id)
        if session is None or not self._session_owned_by(session_id, caller):
            return None
        session.is_active = False
        session.is_paused = False
        session.paused_at_monotonic = None
        session.summary = self._generate_session_summary(session)
        return session.summary

    def start_resonance_test(
        self,
        *,
        duration_per_freq_seconds: float,
        frequencies_to_test: list[float] | None,
        baseline_duration_seconds: float,
        user_id: str | None,
        owner: str,
    ) -> dict[str, Any]:
        """Start a resonance test owned by ``owner``: a baseline, then each rate in turn."""
        now_mono = time.monotonic()
        now_epoch = time.time()
        frequencies = list(frequencies_to_test or RESONANCE_TEST_FREQS)
        test = ResonanceTest(
            test_id=uuid.uuid4().hex[:8],
            phase=ResonanceTestPhase.BASELINE,
            test_frequencies=frequencies,
            coherence_by_frequency={freq: [] for freq in frequencies},
            start_monotonic=now_mono,
            started_at_epoch=now_epoch,
            frequency_start_monotonic=now_mono,
            duration_per_freq_seconds=duration_per_freq_seconds,
            baseline_duration_seconds=baseline_duration_seconds,
            user_id=user_id,
        )
        self._resonance_tests[test.test_id] = test
        self._test_owner[test.test_id] = owner
        return {
            "test_id": test.test_id,
            "phase": test.phase.value,
            "frequencies_to_test": test.test_frequencies,
            "duration_per_frequency_seconds": test.duration_per_freq_seconds,
            "baseline_duration_seconds": test.baseline_duration_seconds,
            "estimated_total_minutes": round(
                (
                    test.baseline_duration_seconds
                    + len(test.test_frequencies) * test.duration_per_freq_seconds
                )
                / 60.0,
                1,
            ),
        }

    def align_sweep_choice(self, test_id: str, caller: str, sequence: int | None) -> None:
        """Discard old readings before a worker reads or resumes a sweep under a new grant."""
        if self._test_owned_by(test_id, caller):
            test = self._resonance_tests[test_id]
            if test.choice_sequence != sequence:
                test.forget_readings()
                test.choice_sequence = sequence

    def get_resonance_test_state(self, test_id: str, caller: str) -> dict[str, Any] | None:
        """Return the caller's test progress and the pattern to breathe; ``None`` if not theirs."""
        test = self._resonance_tests.get(test_id)
        if test is None or not self._test_owned_by(test_id, caller):
            return None
        assert test.start_monotonic is not None
        elapsed = time.monotonic() - test.start_monotonic
        if test.phase is ResonanceTestPhase.BASELINE:
            pattern = self._frequency_to_pattern(RESONANCE_FREQ_DEFAULT)
        elif test.phase is ResonanceTestPhase.TESTING and test.current_frequency_idx < len(
            test.test_frequencies
        ):
            pattern = self._frequency_to_pattern(test.test_frequencies[test.current_frequency_idx])
        else:
            pattern = None
        current_frequency_hz = (
            test.test_frequencies[test.current_frequency_idx]
            if test.current_frequency_idx < len(test.test_frequencies)
            else None
        )
        return {
            "test_id": test_id,
            "phase": test.phase.value,
            "current_frequency_idx": test.current_frequency_idx,
            "current_frequency_hz": current_frequency_hz,
            "total_frequencies": len(test.test_frequencies),
            "elapsed_seconds": round(elapsed, 3),
            "current_pattern": pattern,
            "results_so_far": {
                str(freq): round(_mean(scores), 3) if scores else 0.0
                for freq, scores in test.coherence_by_frequency.items()
            },
            "optimal_frequency": test.optimal_frequency,
        }

    def update_resonance_test_hrv(
        self,
        test_id: str,
        rr_intervals: list[float],
        caller: str,
        store: BreathResonanceStore | None = None,
        *,
        remember: bool,
    ) -> dict[str, Any]:
        """Score one batch of heart-beat intervals and advance the sweep.

        ``remember`` says whether a completed sweep's optimum may be kept for the
        test's user: it is derived from heart beats, so the caller decides it from
        the account's biometric and personalisation choices.
        """
        test = self._resonance_tests.get(test_id)
        if (
            test is None
            or not self._test_owned_by(test_id, caller)
            or test.phase is ResonanceTestPhase.COMPLETE
        ):
            return {"error": "Test not found or complete"}

        chunk = valid_rr_chunk(rr_intervals)
        if chunk is None:
            return {"error": INVALID_RR_ERROR}
        # Each phase and each tested frequency is scored only from the beats received
        # while it is current: the window restarts whenever the test moves on.
        extend_rr_window(test.rr_window, chunk)
        coherence = _scored(test.rr_window)
        now = time.monotonic()
        assert test.frequency_start_monotonic is not None

        if test.phase is ResonanceTestPhase.BASELINE:
            if self._resonance_interval_complete(
                now - test.frequency_start_monotonic,
                test.baseline_duration_seconds,
            ):
                test.phase = ResonanceTestPhase.TESTING
                test.frequency_start_monotonic = now
                test.current_frequency_idx = 0
                test.rr_window.clear()
        elif test.phase is ResonanceTestPhase.TESTING:
            current_freq = test.test_frequencies[test.current_frequency_idx]
            if coherence is not None:
                test.coherence_by_frequency[current_freq].append(coherence)
            if self._resonance_interval_complete(
                now - test.frequency_start_monotonic,
                test.duration_per_freq_seconds,
            ):
                test.current_frequency_idx += 1
                test.frequency_start_monotonic = now
                test.rr_window.clear()
                if test.current_frequency_idx >= len(test.test_frequencies):
                    test.phase = ResonanceTestPhase.ANALYSIS
                    test.optimal_frequency = self._analyse_resonance_results(test)
                    # A sweep that measured nothing leaves the stored frequency alone,
                    # and so does one whose account withholds the needed choices.
                    if remember:
                        self.remember_sweep_rate(test_id, caller, store)
                    test.phase = ResonanceTestPhase.COMPLETE

        return {
            "phase": test.phase.value,
            "current_coherence": coherence or 0.0,
            "current_frequency_idx": test.current_frequency_idx,
            "optimal_frequency": test.optimal_frequency,
        }

    def remember_sweep_rate(
        self, test_id: str, caller: str, store: BreathResonanceStore | None
    ) -> None:
        """Save a measured optimum only for an owned sweep with an explicit storage target."""
        test = self._resonance_tests.get(test_id)
        if (
            test is not None
            and self._test_owned_by(test_id, caller)
            and test.user_id
            and test.optimal_frequency is not None
        ):
            self.set_user_resonance_frequency(
                test.user_id, test.optimal_frequency, store, "measured_hrv_sweep"
            )

    def fully_measured_optimum(self, test_id: str, caller: str) -> float | None:
        """Return the optimum of a completed sweep in which every tested rate was measured.

        A sweep that measured only some rates still stores its optimum as before, but
        it is not a measured resonance sweep for the calibration passport.

        Parameters
        ----------
        test_id : str
            Resonance test identifier.
        caller : str
            Authenticated account; another account's test answers ``None``.

        Returns
        -------
        float | None
            The optimal rate in hertz, or ``None`` when the test is unknown, foreign,
            incomplete, or left any tested rate without a measured coherence.
        """
        test = self._resonance_tests.get(test_id)
        if (
            test is None
            or not self._test_owned_by(test_id, caller)
            or test.phase != ResonanceTestPhase.COMPLETE
            or test.optimal_frequency is None
        ):
            return None
        for frequency in test.test_frequencies:
            scores = test.coherence_by_frequency.get(frequency, [])
            if not scores or _mean(scores) <= 0.0:
                return None
        return test.optimal_frequency

    def _resonance_interval_complete(self, elapsed: float, duration_seconds: float) -> bool:
        if duration_seconds <= 0.05:
            return True
        return elapsed >= duration_seconds

    def _ensure_resonance_loaded(
        self, user_id: str | None, store: BreathResonanceStore | None
    ) -> None:
        """Refresh durable settings so a different worker's withdrawal evicts stale rates."""
        if store is None or not user_id:
            return
        stored = store.get(user_id)
        if stored is None:
            self._user_resonance_frequencies.pop(user_id, None)
        else:
            self._user_resonance_frequencies[user_id] = stored

    def get_user_resonance_frequency(
        self, user_id: str, store: BreathResonanceStore | None = None
    ) -> float:
        """Return the user's stored resonance frequency in Hz, or the 0.1 Hz default."""
        self._ensure_resonance_loaded(user_id, store)
        return self._user_resonance_frequencies.get(user_id, RESONANCE_FREQ_DEFAULT)

    def set_user_resonance_frequency(
        self,
        user_id: str,
        frequency: float,
        store: BreathResonanceStore | None = None,
        source: ResonanceSource = "user_entered",
    ) -> None:
        """Keep ``frequency`` (clamped to the tested range) as the user's resonance frequency.

        Parameters
        ----------
        user_id : str
            Account the frequency belongs to.
        frequency : float
            Resonance frequency in hertz.
        store : BreathResonanceStore | None
            Durable store; ``None`` keeps it in this process only.
        source : ResonanceSource
            ``user_entered`` for an explicit setting, ``measured_hrv_sweep`` for a sweep's optimum.
        """
        clamped = max(RESONANCE_FREQ_MIN, min(RESONANCE_FREQ_MAX, frequency))
        self._user_resonance_frequencies[user_id] = clamped
        if store is not None:
            store.set(user_id, clamped, source)

    def forget_session_readings(self, user_id: str) -> int:
        """Clear the owner's heart readings and count affected sessions and resonance tests.

        A finished session's summary then reports what a session without heart data reports.
        The sessions, their pattern and timing stay.
        """
        changed = 0
        for test_id, owner in self._test_owner.copy().items():
            if owner == user_id and (test := self._resonance_tests.get(test_id)) is not None:
                changed += int(test.forget_readings())
        for session_id, owner in self._session_owner.copy().items():
            session = self._sessions.get(session_id)
            if owner != user_id or session is None:
                continue
            if not (session.rr_window or session.coherence_scores or session.hrv_sample_count):
                continue
            session.rr_window.clear()
            session.coherence_scores.clear()
            session.hrv_sample_count = 0
            if session.summary is not None:
                session.summary.update(
                    coherence_average=0.0,
                    coherence_max=0.0,
                    coherence_level=self._get_coherence_level(0.0),
                    hrv_samples_collected=0,
                )
            changed += 1
        return changed

    def forget_measured_resonance(self, user_id: str, store: BreathResonanceStore) -> bool:
        """Drop a sweep-derived resonance frequency from the store and the process cache.

        The cache does not know where its value came from, so it is always cleared and
        reloads a remaining user-entered value from the store on next use.
        """
        self._user_resonance_frequencies.pop(user_id, None)
        return store.forget_measured(user_id)

    def recommend_pattern(
        self,
        goal: str,
        user_id: str | None = None,
        store: BreathResonanceStore | None = None,
    ) -> dict[str, Any]:
        """Recommend a built-in pattern by the goal's keywords, retimed to the user's resonance.

        A goal no cited pattern is matched to (energy or vagal tone, for example) gets the
        default ``coherence`` pattern, and the reason says it is the default.
        """
        self._ensure_resonance_loaded(user_id, store)
        goal_lower = goal.lower()
        if any(word in goal_lower for word in ("sleep", "night", "rest")):
            pattern_id = "relaxation"
        elif any(word in goal_lower for word in ("stress", "anxiety", "calm", "panic")):
            pattern_id = "physiological_sigh"
        elif any(word in goal_lower for word in ("focus", "concentrate", "work")):
            pattern_id = "box"
        else:
            pattern_id = "coherence"
        pattern = dict(BREATH_PATTERNS[pattern_id])
        if user_id and user_id in self._user_resonance_frequencies:
            pattern = self._adjust_pattern_to_frequency(
                pattern,
                self._user_resonance_frequencies[user_id],
            )
        return {
            "recommended_pattern": pattern,
            "reason": (
                f"Recommended '{pattern['name']}' for goal: {goal}"
                if pattern_id != "coherence"
                else f"No pattern is matched to the goal '{goal}'; recommended the default "
                f"'{pattern['name']}'"
            ),
            "user_resonance_applied": bool(user_id and user_id in self._user_resonance_frequencies),
        }

    def _create_custom_pattern(
        self, inhale: float, hold_in: float, exhale: float, hold_out: float
    ) -> dict[str, Any]:
        cycle_duration = inhale + hold_in + exhale + hold_out
        frequency_hz = 1.0 / cycle_duration if cycle_duration else RESONANCE_FREQ_DEFAULT
        breaths_per_min = 60.0 / cycle_duration if cycle_duration else 6.0
        return {
            "id": "custom",
            "name": "Custom Pattern",
            "description": f"{inhale:.1f}-{hold_in:.1f}-{exhale:.1f}-{hold_out:.1f} breathing",
            "inhale": inhale,
            "hold_in": hold_in,
            "exhale": exhale,
            "hold_out": hold_out,
            "frequency_hz": round(frequency_hz, 3),
            "breaths_per_min": round(breaths_per_min, 3),
            "benefits": ["Personalised rhythm"],
            "recommended_for": ["custom"],
        }

    def _adjust_pattern_to_frequency(
        self, pattern: dict[str, Any], target_frequency: float
    ) -> dict[str, Any]:
        current_freq = float(pattern.get("frequency_hz", RESONANCE_FREQ_DEFAULT))
        if current_freq <= 0:
            return pattern
        ratio = current_freq / target_frequency
        adjusted = dict(pattern)
        for key in ("inhale", "hold_in", "inhale2", "exhale", "hold_out"):
            if key in adjusted:
                adjusted[key] = round(float(adjusted[key]) * ratio, 3)
        adjusted["frequency_hz"] = round(target_frequency, 3)
        adjusted["breaths_per_min"] = round(target_frequency * 60.0, 3)
        return adjusted

    def _active_elapsed(self, session: BreathSession) -> float:
        current = session.paused_at_monotonic if session.is_paused else time.monotonic()
        assert current is not None
        return current - session.start_monotonic - session.paused_total_seconds

    _PHASE_NAMES = [
        BreathPhase.INHALE.value,
        BreathPhase.HOLD_IN.value,
        BreathPhase.EXHALE.value,
        BreathPhase.HOLD_OUT.value,
    ]

    def _calculate_phase(self, pattern: dict[str, Any], elapsed: float) -> dict[str, Any]:
        if _HAS_RUST and not pattern.get("has_double_inhale"):
            durations = [
                float(pattern.get("inhale", 0.0)),
                float(pattern.get("hold_in", 0.0)),
                float(pattern.get("exhale", 0.0)),
                float(pattern.get("hold_out", 0.0)),
            ]
            idx, progress, cycles = _rust_cycle_phase(durations, elapsed)
            dur = durations[idx] if idx < len(durations) else 0.0
            return {
                "phase": self._PHASE_NAMES[idx] if idx < 4 else "exhale",
                "progress": round(progress, 3),
                "duration": round(dur, 3),
                "cycle_count": int(cycles),
            }
        candidates: list[tuple[str, float]] = [
            (BreathPhase.INHALE.value, float(pattern.get("inhale", 0.0))),
            (
                BreathPhase.INHALE2.value,
                float(pattern.get("inhale2", pattern.get("inhale", 0.0))),
            )
            if pattern.get("has_double_inhale")
            else (BreathPhase.HOLD_IN.value, float(pattern.get("hold_in", 0.0))),
            (BreathPhase.EXHALE.value, float(pattern.get("exhale", 0.0))),
            (BreathPhase.HOLD_OUT.value, float(pattern.get("hold_out", 0.0))),
        ]
        phases = [(phase, duration) for phase, duration in candidates if duration > 0.0]
        cycle_duration = 0.0
        for _, duration in phases:
            cycle_duration += duration
        if not phases or cycle_duration < 1e-12:
            return {
                "phase": BreathPhase.INHALE.value,
                "progress": 0.0,
                "duration": 0.0,
                "cycle_count": 0,
            }

        cycle_position = elapsed % cycle_duration
        session_cycles = int(elapsed / cycle_duration)

        accumulated = 0.0
        for phase, duration in phases[:-1]:
            if cycle_position < accumulated + duration:
                progress = (cycle_position - accumulated) / duration
                return {
                    "phase": phase,
                    "progress": round(progress, 3),
                    "duration": round(duration, 3),
                    "cycle_count": session_cycles,
                }
            accumulated += duration
        final_phase, final_duration = phases[-1]
        final_progress = min(1.0, max(0.0, (cycle_position - accumulated) / final_duration))
        return {
            "phase": final_phase,
            "progress": round(final_progress, 3),
            "duration": round(final_duration, 3),
            "cycle_count": session_cycles,
        }

    def _get_coherence_level(self, coherence: float) -> str:
        if coherence >= COHERENCE_EXCELLENT:
            return "excellent"
        if coherence >= COHERENCE_HIGH:
            return "high"
        if coherence >= COHERENCE_MEDIUM:
            return "medium"
        if coherence >= COHERENCE_LOW:
            return "low"
        return "minimal"

    def _generate_session_summary(self, session: BreathSession) -> dict[str, Any]:
        elapsed = self._active_elapsed(session)
        phase_info = self._calculate_phase(session.pattern, elapsed)
        session.cycle_count = phase_info["cycle_count"]
        avg_coherence = round(_mean(session.coherence_scores), 3)
        max_coherence = round(max(session.coherence_scores), 3) if session.coherence_scores else 0.0
        return {
            "session_id": session.session_id,
            "pattern": session.pattern["name"],
            "duration_seconds": round(elapsed, 3),
            "cycle_count": session.cycle_count,
            "coherence_average": avg_coherence,
            "coherence_max": max_coherence,
            "coherence_level": self._get_coherence_level(avg_coherence),
            "hrv_samples_collected": session.hrv_sample_count,
            "breaths_per_min_target": session.pattern["breaths_per_min"],
        }

    def _frequency_to_pattern(self, frequency_hz: float) -> dict[str, Any]:
        cycle_duration = 1.0 / frequency_hz if frequency_hz > 0 else 10.0
        half_cycle = cycle_duration / 2.0
        return {
            "frequency_hz": round(frequency_hz, 3),
            "breaths_per_min": round(frequency_hz * 60.0, 3),
            "inhale": round(half_cycle, 3),
            "exhale": round(half_cycle, 3),
            "hold_in": 0.0,
            "hold_out": 0.0,
        }

    def _analyse_resonance_results(self, test: ResonanceTest) -> float | None:
        """Return the frequency with the highest measured mean coherence.

        Return ``None`` when no frequency produced a measurement.
        """
        averages = {
            frequency: _mean(scores)
            for frequency, scores in test.coherence_by_frequency.items()
            if scores
        }
        measured = {frequency: mean for frequency, mean in averages.items() if mean > 0.0}
        if not measured:
            return None
        return float(max(measured, key=lambda freq: measured[freq]))

    def _iso(self, epoch_seconds: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch_seconds))


_service: BreathPacerCompatibilityService | None = None


def get_breath_pacer_compat_service() -> BreathPacerCompatibilityService:
    """Return the process-wide breath pacer service, created on first use."""
    global _service
    if _service is None:
        _service = BreathPacerCompatibilityService()
    return _service


def forget_heart_derived_resonance(user_id: str, db: Session) -> int:
    """Drop a resonance rate the sweep derived from heart beats for ``user_id``; 1 when one went."""
    from fluctara.protocols.breath_persistence import BreathResonanceStore

    return int(
        get_breath_pacer_compat_service().forget_measured_resonance(
            user_id, BreathResonanceStore(db)
        )
    )


def forget_session_hrv(user_id: str, db: Session) -> int:
    """Clear the owner's pacer and sweep readings and count changed records.

    The sessions live in process memory, so ``db`` is not needed, and the service is not
    created when it was never used.
    """
    del db
    if _service is None:
        return 0
    from fluctara.privacy.score_retention import score_write

    with score_write(user_id, False):
        return _service.forget_session_readings(user_id)
