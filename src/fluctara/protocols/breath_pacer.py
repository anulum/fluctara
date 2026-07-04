# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath Pacer
"""Breath pacer — HRV resonance breathing patterns and frequency discovery.

Coherence breathing at 0.1 Hz (6 bpm) — HeartMath Institute standard.
Resonance frequency testing: sweep 0.04–0.15 Hz, find peak HRV coherence
(Lehrer et al. 2000).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

try:
    from fluctara_engine import py_compute_hrv_coherence as _rust_hrv_coherence

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


def _compute_coherence(rr_intervals_ms: list[float]) -> float:
    """Compute coherence from RR intervals. Delegates to Rust when available."""
    if _HAS_RUST:
        result: Any = _rust_hrv_coherence(rr_intervals_ms)
        return float(result[2]) if result is not None else 0.0
    n = len(rr_intervals_ms)
    if n < 2:
        return 0.0
    diffs = [abs(rr_intervals_ms[i + 1] - rr_intervals_ms[i]) for i in range(n - 1)]
    rmssd = (sum(d**2 for d in diffs) / len(diffs)) ** 0.5
    mean_rr = sum(rr_intervals_ms) / n
    sdnn = (sum((r - mean_rr) ** 2 for r in rr_intervals_ms) / n) ** 0.5
    return float(min(1.0, rmssd / (sdnn + 1e-6)))


class BreathPhase(StrEnum):
    IDLE = "idle"
    INHALE = "inhale"
    HOLD_IN = "hold_in"
    EXHALE = "exhale"
    HOLD_OUT = "hold_out"


COHERENCE_THRESHOLDS = {"excellent": 0.85, "high": 0.70, "medium": 0.50, "low": 0.30}

# (inhale_s, hold_in_s, exhale_s, hold_out_s, freq_hz, description)
PATTERNS: dict[str, dict[str, Any]] = {
    "coherence": {"timings": (5.0, 0, 5.0, 0), "freq_hz": 0.1, "desc": "HeartMath 6 bpm coherence"},
    "box": {"timings": (4.0, 4.0, 4.0, 4.0), "freq_hz": 0.0625, "desc": "Navy SEAL box breathing"},
    "relaxation_478": {
        "timings": (4.0, 7.0, 8.0, 0),
        "freq_hz": 0.053,
        "desc": "Dr. Weil 4-7-8 for sleep",
    },
    "energizing": {
        "timings": (2.0, 0, 4.0, 0),
        "freq_hz": 0.167,
        "desc": "10 bpm morning activation",
    },
    "physiological_sigh": {
        "timings": (1.5, 0, 1.5, 6.0),
        "freq_hz": 0.111,
        "desc": "Huberman double-inhale rapid calm",
    },
    "vagal_toning": {
        "timings": (4.0, 2.0, 6.0, 2.0),
        "freq_hz": 0.071,
        "desc": "Extended exhale for vagal dominance",
    },
}

RESONANCE_TEST_FREQS = [0.05, 0.067, 0.083, 0.1, 0.117, 0.133]  # Hz


@dataclass
class BreathSession:
    session_id: str
    pattern_id: str
    timings: tuple[float, float, float, float]
    start_time: float
    duration_s: float
    cycle_count: int = 0
    coherence_scores: list[float] = field(default_factory=list)
    is_active: bool = True


@dataclass
class ResonanceTest:
    test_id: str
    frequencies: list[float]
    current_idx: int = 0
    coherence_by_freq: dict[float, list[float]] = field(default_factory=dict)
    optimal_frequency: float | None = None
    is_complete: bool = False


class BreathPacerEngine:
    """HRV resonance breathing sessions and frequency sweeps.

    A single engine instance is shared across every connection to the native
    breath-pacer WebSocket, and a session carries live HRV coherence — a
    biometric signal — under an opaque id. To keep one caller from reading,
    tampering with or stopping another's session by guessing or replaying that
    id, every by-id method takes an opt-in ``owner``: when supplied (the socket
    always passes the authenticated user), the session or test is visible only
    to the account that created it, and a foreign or unknown id folds into the
    same "not found" result. ``owner`` defaults to ``None`` so a direct
    in-process caller (the unit tests) stays unscoped.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, BreathSession] = {}
        self._tests: dict[str, ResonanceTest] = {}
        self._user_resonance: dict[str, float] = {}
        self._session_owner: dict[str, str] = {}
        self._test_owner: dict[str, str] = {}

    def _session_visible_to(self, session_id: str, owner: str | None) -> bool:
        """An owner-scoped call sees a session only if it recorded the same
        owner; an unscoped call (``owner is None``) sees every session."""
        if owner is None:
            return True
        return self._session_owner.get(session_id) == owner

    def _test_visible_to(self, test_id: str, owner: str | None) -> bool:
        """Resonance-test counterpart of :meth:`_session_visible_to`."""
        if owner is None:
            return True
        return self._test_owner.get(test_id) == owner

    def get_patterns(self) -> dict[str, dict[str, Any]]:
        return dict(PATTERNS)

    def create_session(
        self,
        pattern_id: str,
        duration_min: float = 10,
        user_id: str | None = None,
        owner: str | None = None,
    ) -> BreathSession:
        pattern = PATTERNS.get(pattern_id)
        if not pattern:
            raise ValueError(f"Unknown pattern: {pattern_id}")
        timings = pattern["timings"]
        if user_id and user_id in self._user_resonance:
            freq = self._user_resonance[user_id]
            cycle = 1.0 / freq
            ratio = timings[0] + timings[2]
            if ratio > 0:
                scale = cycle / (ratio + timings[1] + timings[3])
                timings = tuple(t * scale for t in timings)
        session = BreathSession(
            session_id=uuid.uuid4().hex[:12],
            pattern_id=pattern_id,
            timings=timings,
            start_time=time.monotonic(),
            duration_s=duration_min * 60,
        )
        self._sessions[session.session_id] = session
        if owner is not None:
            self._session_owner[session.session_id] = owner
        return session

    def get_phase(self, session_id: str, owner: str | None = None) -> dict[str, Any]:
        """Current breath phase and progress within phase."""
        s = self._sessions.get(session_id)
        if not s or not s.is_active or not self._session_visible_to(session_id, owner):
            return {"phase": "idle", "progress": 0.0}
        elapsed = time.monotonic() - s.start_time
        if elapsed >= s.duration_s:
            s.is_active = False
            return {"phase": "complete", "progress": 1.0}
        inh, hi, exh, ho = s.timings
        cycle = inh + hi + exh + ho
        pos = elapsed % cycle
        s.cycle_count = int(elapsed / cycle)
        if pos < inh:
            return {"phase": "inhale", "progress": pos / inh, "cycle": s.cycle_count}
        pos -= inh
        if hi > 0 and pos < hi:
            return {"phase": "hold_in", "progress": pos / hi, "cycle": s.cycle_count}
        pos -= hi
        if pos < exh:
            return {"phase": "exhale", "progress": pos / exh, "cycle": s.cycle_count}
        pos -= exh
        return {"phase": "hold_out", "progress": pos / max(ho, 0.01), "cycle": s.cycle_count}

    def add_hrv(
        self, session_id: str, rr_intervals_ms: list[float], owner: str | None = None
    ) -> float:
        """Add RR intervals, return coherence score (0–1).

        Delegates RMSSD/SDNN computation to Rust when available.
        """
        s = self._sessions.get(session_id)
        if not s or len(rr_intervals_ms) < 2 or not self._session_visible_to(session_id, owner):
            return 0.0
        coherence = _compute_coherence(rr_intervals_ms)
        s.coherence_scores.append(round(coherence, 3))
        return round(coherence, 3)

    def stop_session(self, session_id: str, owner: str | None = None) -> dict[str, Any]:
        s = self._sessions.get(session_id)
        if not s or not self._session_visible_to(session_id, owner):
            return {"error": "not found"}
        s.is_active = False
        elapsed = time.monotonic() - s.start_time
        avg_c = sum(s.coherence_scores) / len(s.coherence_scores) if s.coherence_scores else 0
        peak_c = max(s.coherence_scores) if s.coherence_scores else 0
        level = (
            "excellent"
            if avg_c >= 0.85
            else "high"
            if avg_c >= 0.7
            else "medium"
            if avg_c >= 0.5
            else "low"
        )
        return {
            "session_id": s.session_id,
            "pattern": s.pattern_id,
            "duration_s": round(elapsed, 1),
            "cycles": s.cycle_count,
            "coherence_avg": round(avg_c, 3),
            "coherence_peak": round(peak_c, 3),
            "level": level,
        }

    def start_resonance_test(
        self, duration_per_freq_s: float = 120, owner: str | None = None
    ) -> ResonanceTest:
        test = ResonanceTest(
            test_id=uuid.uuid4().hex[:12],
            frequencies=list(RESONANCE_TEST_FREQS),
        )
        for f in test.frequencies:
            test.coherence_by_freq[f] = []
        self._tests[test.test_id] = test
        if owner is not None:
            self._test_owner[test.test_id] = owner
        return test

    def add_resonance_hrv(
        self, test_id: str, rr_intervals_ms: list[float], owner: str | None = None
    ) -> dict[str, Any]:
        """Add HRV data during resonance frequency test.

        Delegates coherence computation to Rust when available.
        """
        test = self._tests.get(test_id)
        if not test or test.is_complete or not self._test_visible_to(test_id, owner):
            return {"error": "no active test"}
        freq = test.frequencies[test.current_idx]
        coherence = _compute_coherence(rr_intervals_ms)
        test.coherence_by_freq[freq].append(round(coherence, 3))
        return {
            "frequency": freq,
            "coherence": round(coherence, 3),
            "samples": len(test.coherence_by_freq[freq]),
        }

    def advance_resonance_test(self, test_id: str, owner: str | None = None) -> dict[str, Any]:
        test = self._tests.get(test_id)
        if not test or test.is_complete or not self._test_visible_to(test_id, owner):
            return {"error": "no active test"}
        test.current_idx += 1
        if test.current_idx >= len(test.frequencies):
            test.is_complete = True
            averages = {f: sum(c) / max(len(c), 1) for f, c in test.coherence_by_freq.items()}
            test.optimal_frequency = max(averages, key=lambda f: averages[f]) if averages else 0.1
            return {
                "complete": True,
                "optimal_frequency": test.optimal_frequency,
                "averages": {str(f): round(v, 3) for f, v in averages.items()},
            }
        return {"complete": False, "next_frequency": test.frequencies[test.current_idx]}

    def set_user_resonance(self, user_id: str, freq: float) -> None:
        self._user_resonance[user_id] = max(0.04, min(0.15, freq))

    def get_user_resonance(self, user_id: str) -> float:
        return self._user_resonance.get(user_id, 0.1)
