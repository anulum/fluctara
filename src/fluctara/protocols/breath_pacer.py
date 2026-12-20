# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath Pacer
"""Breath pacer — HRV resonance breathing patterns and frequency discovery.

The patterns come from :mod:`fluctara.protocols.breath_patterns`, where each names the
published source of its timing; a session walks a pattern's phases in order, so cyclic
sighing paces its second, topping-up inhale before the long exhale.
Resonance frequency testing: sweep 0.04–0.15 Hz, find peak HRV coherence
(Lehrer et al. 2000).
"""

from __future__ import annotations

import math
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from fluctara.protocols import breath_patterns

if TYPE_CHECKING:
    from fluctara_engine import py_compute_hrv_coherence as _rust_hrv_coherence
else:
    try:
        from fluctara_engine import py_compute_hrv_coherence as _rust_hrv_coherence
    except ImportError:
        _rust_hrv_coherence = None

_HAS_RUST = _rust_hrv_coherence is not None


#: Total-power band, resonance-peak search band and peak half width, in hertz; the grid
#: spacing; and the shortest recording (seconds) in which a 0.04 Hz rhythm completes a
#: cycle. Identical to ``fluctara-protocols/src/breath.rs``.
_TOTAL_LO_HZ = 0.0033
_TOTAL_HI_HZ = 0.4
_PEAK_LO_HZ = 0.04
_PEAK_HI_HZ = 0.26
_PEAK_HALF_WIDTH_HZ = 0.015
_GRID_STEP_HZ = 0.001
_MIN_DURATION_S = 25.0


_LOMB_DENOM_FLOOR = 1e-12


def _lomb_scargle_power(times: list[float], values: list[float], hz: float) -> float:
    """Lomb-Scargle power of a centred series sampled at ``times`` (seconds) at ``hz``."""
    if not math.isfinite(hz) or hz <= 0.0:
        return 0.0
    omega = 2.0 * math.pi * hz
    sin_sum = sum(math.sin(2.0 * omega * t) for t in times)
    cos_sum = sum(math.cos(2.0 * omega * t) for t in times)
    tau = math.atan2(sin_sum, cos_sum) / (2.0 * omega)
    y_cos = y_sin = cos_sq = sin_sq = 0.0
    for t, y in zip(times, values, strict=True):
        angle = omega * (t - tau)
        sin, cos = math.sin(angle), math.cos(angle)
        y_cos += y * cos
        y_sin += y * sin
        cos_sq += cos * cos
        sin_sq += sin * sin
    power = 0.0
    if cos_sq > _LOMB_DENOM_FLOOR:
        power += y_cos * y_cos / cos_sq
    if sin_sq > _LOMB_DENOM_FLOOR:
        power += y_sin * y_sin / sin_sq
    return 0.5 * power


def _spectral_coherence(rr_intervals_ms: list[float]) -> float:
    """Share of the 0.0033–0.4 Hz RR power within ±0.015 Hz of the 0.04–0.26 Hz peak.

    The pure-Python counterpart of ``compute_hrv_coherence`` in the compiled engine: a
    slow regular oscillation (resonance breathing) scores high, beat-to-beat
    irregularity low; recordings shorter than 25 s, series without variation and
    series with a non-finite interval give 0.
    """
    if not all(math.isfinite(rr) for rr in rr_intervals_ms):
        return 0.0
    times: list[float] = []
    elapsed = 0.0
    for rr in rr_intervals_ms:
        elapsed += rr / 1000.0
        times.append(elapsed)
    if times[-1] - times[0] < _MIN_DURATION_S:
        return 0.0
    mean = sum(rr_intervals_ms) / len(rr_intervals_ms)
    centred = [rr - mean for rr in rr_intervals_ms]
    steps = round((_TOTAL_HI_HZ - _TOTAL_LO_HZ) / _GRID_STEP_HZ)
    grid = [
        (hz, _lomb_scargle_power(times, centred, hz))
        for hz in (_TOTAL_LO_HZ + k * _GRID_STEP_HZ for k in range(steps + 1))
    ]
    total = sum(power for _, power in grid)
    if total <= 0.0 or not math.isfinite(total):
        return 0.0
    peak_hz, peak_power = _PEAK_LO_HZ, -math.inf
    for hz, power in grid:
        if _PEAK_LO_HZ <= hz <= _PEAK_HI_HZ and power > peak_power:
            peak_hz, peak_power = hz, power
    around_peak = sum(
        power for hz, power in grid if abs(hz - peak_hz) <= _PEAK_HALF_WIDTH_HZ + 1e-12
    )
    return min(1.0, max(0.0, around_peak / total))


def _compute_coherence(rr_intervals_ms: list[float]) -> float:
    """Spectral HRV coherence of RR intervals (0–1); delegates to Rust when available."""
    if _HAS_RUST:
        result: Any = _rust_hrv_coherence(rr_intervals_ms)
        return float(result[2]) if result is not None else 0.0
    if len(rr_intervals_ms) < 2:
        return 0.0
    return _spectral_coherence(rr_intervals_ms)


#: Seconds of the most recent beats over which live coherence is scored. A 64 s window
#: resolves 1/64 ≈ 0.016 Hz, about the width of the ±0.015 Hz peak window.
RR_WINDOW_SECONDS = 64.0
#: Most beats a window keeps (64 s at 240 bpm): bounds memory and the cost of each
#: update whatever intervals a client sends.
RR_WINDOW_MAX_BEATS = 256
#: Refusal for a chunk holding anything but finite positive milliseconds.
INVALID_RR_ERROR = "RR intervals must be finite positive milliseconds"


def valid_rr_chunk(values: object) -> list[float] | None:
    """Return the client's validated RR intervals in milliseconds.

    Return ``None`` unless all entries are finite positive numbers.

    A refused chunk never enters a window, so one malformed value cannot void the next
    minute of scores or break the window's time axis.
    """
    if not isinstance(values, list):
        return None
    chunk: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        try:
            rr = float(value)
        except OverflowError:
            return None
        if not (math.isfinite(rr) and rr > 0.0):
            return None
        chunk.append(rr)
    return chunk


def extend_rr_window(window: deque[float], chunk: list[float]) -> None:
    """Append ``chunk`` and drop the oldest beats the last ``RR_WINDOW_SECONDS`` do not need."""
    window.extend(chunk)
    span_ms = sum(window)
    while len(window) > RR_WINDOW_MAX_BEATS or (
        len(window) > 1 and span_ms - window[0] >= RR_WINDOW_SECONDS * 1000.0
    ):
        span_ms -= window.popleft()


def window_coherence(window: deque[float]) -> float | None:
    """Spectral coherence of a window, or ``None`` while its beats span under 25 s.

    ``None`` means "not yet measurable", which callers keep apart from a measured 0, so
    the first half-minute of a stream does not drag a session's average down.
    """
    if len(window) < 2 or sum(window) - window[0] < _MIN_DURATION_S * 1000.0:
        return None
    return _compute_coherence(list(window))


class BreathPhase(StrEnum):
    """The phase of a breath cycle a session is in."""

    IDLE = "idle"
    INHALE = "inhale"
    INHALE_TOP_UP = "inhale_top_up"
    HOLD_IN = "hold_in"
    EXHALE = "exhale"
    HOLD_OUT = "hold_out"


COHERENCE_THRESHOLDS = {"excellent": 0.85, "high": 0.70, "medium": 0.50, "low": 0.30}

Phases = tuple[tuple[str, float], ...]


def _served(pattern: breath_patterns.CitedBreathPattern) -> dict[str, Any]:
    """Project a catalogue pattern into this pacer's listing."""
    return {
        "phases": tuple((phase.kind.value, phase.seconds) for phase in pattern.phases),
        "freq_hz": round(pattern.frequency_hz, 4),
        "desc": pattern.name,
        "citation": pattern.citation,
        "timing_source": pattern.timing_source.value,
        "source_protocol": pattern.source_protocol,
    }


#: Every pattern of the cited catalogue: ordered ``(phase, seconds)`` pairs, rate, name
#: and source. A pattern without a source supporting its timing is not served.
PATTERNS: dict[str, dict[str, Any]] = {
    pattern_id: _served(pattern) for pattern_id, pattern in breath_patterns.PATTERNS.items()
}

RESONANCE_TEST_FREQS = [0.05, 0.067, 0.083, 0.1, 0.117, 0.133]  # Hz


@dataclass
class BreathSession:
    """A paced-breathing session: pattern, ordered phases in seconds, clock, cycles and scores."""

    session_id: str
    pattern_id: str
    phases: Phases
    start_time: float
    duration_s: float
    cycle_count: int = 0
    coherence_scores: list[float] = field(default_factory=list)
    is_active: bool = True
    choice_sequence: int | None = None


@dataclass
class ResonanceTest:
    """A resonance sweep: the rates tested, coherence per rate, the step and the optimum."""

    test_id: str
    frequencies: list[float]
    current_idx: int = 0
    coherence_by_freq: dict[float, list[float]] = field(default_factory=dict)
    optimal_frequency: float | None = None
    is_complete: bool = False
    choice_sequence: int | None = None


class BreathPacer:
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
        """Start with no sessions, tests or stored resonance rates."""
        self._sessions: dict[str, BreathSession] = {}
        self._tests: dict[str, ResonanceTest] = {}
        self._user_resonance: dict[str, float] = {}
        self._session_owner: dict[str, str] = {}
        self._test_owner: dict[str, str] = {}
        # Rolling RR windows: one per session, one per resonance-test frequency step.
        self._session_rr: dict[str, deque[float]] = {}
        self._test_rr: dict[str, deque[float]] = {}

    def _session_visible_to(self, session_id: str, owner: str | None) -> bool:
        """Check whether the session is visible to this caller.

        An unscoped caller (``owner is None``) can see every session. Otherwise the
        recorded owner must match.
        """
        if owner is None:
            return True
        return self._session_owner.get(session_id) == owner

    def _test_visible_to(self, test_id: str, owner: str | None) -> bool:
        """Resonance-test counterpart of :meth:`_session_visible_to`."""
        if owner is None:
            return True
        return self._test_owner.get(test_id) == owner

    def get_patterns(self) -> dict[str, dict[str, Any]]:
        """Return a copy of the built-in patterns."""
        return dict(PATTERNS)

    def create_session(
        self,
        pattern_id: str,
        duration_min: float = 10,
        user_id: str | None = None,
        owner: str | None = None,
    ) -> BreathSession:
        """Start a session of a built-in pattern, retimed to ``user_id``'s resonance when stored.

        Retiming scales every phase by one factor, so the cycle lasts one period of the
        stored resonance rate and the pattern keeps its proportions.

        Raises ``ValueError`` for an unknown pattern.
        """
        pattern = PATTERNS.get(pattern_id)
        if not pattern:
            raise ValueError(f"Unknown pattern: {pattern_id}")
        phases: Phases = pattern["phases"]
        if user_id and user_id in self._user_resonance:
            scale = (1.0 / self._user_resonance[user_id]) / sum(s for _, s in phases)
            phases = tuple((kind, seconds * scale) for kind, seconds in phases)
        session = BreathSession(
            session_id=uuid.uuid4().hex[:12],
            pattern_id=pattern_id,
            phases=phases,
            start_time=time.monotonic(),
            duration_s=duration_min * 60,
        )
        self._sessions[session.session_id] = session
        if owner is not None:
            self._session_owner[session.session_id] = owner
        return session

    def get_phase(self, session_id: str, owner: str | None = None) -> dict[str, Any]:
        """Return current breath phase and progress within phase."""
        s = self._sessions.get(session_id)
        if not s or not s.is_active or not self._session_visible_to(session_id, owner):
            return {"phase": "idle", "progress": 0.0}
        elapsed = time.monotonic() - s.start_time
        if elapsed >= s.duration_s:
            s.is_active = False
            return {"phase": "complete", "progress": 1.0}
        cycle = sum(seconds for _, seconds in s.phases)
        pos = elapsed % cycle
        s.cycle_count = int(elapsed / cycle)
        *leading, (last_kind, last_seconds) = s.phases
        for kind, seconds in leading:
            if pos < seconds:
                return {"phase": kind, "progress": pos / seconds, "cycle": s.cycle_count}
            pos -= seconds
        # The last phase takes the rest of the cycle, rounding included.
        return {
            "phase": last_kind,
            "progress": min(1.0, pos / last_seconds),
            "cycle": s.cycle_count,
        }

    def add_hrv(
        self, session_id: str, rr_intervals_ms: list[float], owner: str | None = None
    ) -> float:
        """Add RR intervals to the session's rolling window; return its coherence (0–1).

        Coherence is scored over the last ``RR_WINDOW_SECONDS`` of beats received, so a
        client may stream chunks of any size. While the window spans under 25 s, or when
        the chunk holds anything but finite positive milliseconds, the result is 0 and no
        score is recorded.
        """
        s = self._sessions.get(session_id)
        chunk = valid_rr_chunk(rr_intervals_ms)
        if not s or not chunk or not self._session_visible_to(session_id, owner):
            return 0.0
        window = self._session_rr.setdefault(session_id, deque())
        extend_rr_window(window, chunk)
        coherence = window_coherence(window)
        if coherence is None:
            return 0.0
        s.coherence_scores.append(round(coherence, 3))
        return round(coherence, 3)

    def stop_session(self, session_id: str, owner: str | None = None) -> dict[str, Any]:
        """End a session and return its summary, or ``{"error": "not found"}`` if not visible."""
        s = self._sessions.get(session_id)
        if not s or not self._session_visible_to(session_id, owner):
            return {"error": "not found"}
        s.is_active = False
        self._session_rr.pop(session_id, None)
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
        """Start a sweep over the resonance test rates at the first rate.

        ``duration_per_freq_s`` is accepted but not used: the caller moves to the next rate
        with :meth:`advance_resonance_test`.
        """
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
        """Add RR intervals to the current frequency's window during a resonance test.

        Each tested frequency is scored only from beats received while it is current;
        a window spanning under 25 s reports coherence 0 and records no sample.
        """
        test = self._tests.get(test_id)
        if not test or test.is_complete or not self._test_visible_to(test_id, owner):
            return {"error": "no active test"}
        chunk = valid_rr_chunk(rr_intervals_ms)
        if chunk is None:
            return {"error": INVALID_RR_ERROR}
        freq = test.frequencies[test.current_idx]
        window = self._test_rr.setdefault(test_id, deque())
        extend_rr_window(window, chunk)
        coherence = window_coherence(window)
        if coherence is not None:
            test.coherence_by_freq.setdefault(freq, []).append(round(coherence, 3))
        return {
            "frequency": freq,
            "coherence": round(coherence or 0.0, 3),
            "samples": len(test.coherence_by_freq.get(freq, [])),
        }

    def advance_resonance_test(self, test_id: str, owner: str | None = None) -> dict[str, Any]:
        """Move to the next rate, or after the last one complete the test and pick the optimum."""
        test = self._tests.get(test_id)
        if not test or test.is_complete or not self._test_visible_to(test_id, owner):
            return {"error": "no active test"}
        test.current_idx += 1
        self._test_rr.pop(test_id, None)
        if test.current_idx >= len(test.frequencies):
            test.is_complete = True
            averages = {
                f: sum(values) / len(values) if (values := test.coherence_by_freq.get(f)) else 0.0
                for f in test.frequencies
            }
            # Only a frequency that measured some coherence can be optimal; a sweep that
            # measured none reports no optimum rather than the first frequency tried.
            measured = {f: v for f, v in averages.items() if v > 0.0}
            test.optimal_frequency = max(measured, key=lambda f: measured[f]) if measured else None
            return {
                "complete": True,
                "optimal_frequency": test.optimal_frequency,
                "averages": {str(f): round(v, 3) for f, v in averages.items()},
            }
        return {"complete": False, "next_frequency": test.frequencies[test.current_idx]}

    def erase_user(self, owner: str) -> int:
        """Remove the account's sessions, tests, attached buffers and saved resonance."""
        removed = int(self._user_resonance.pop(owner, None) is not None)
        for session_id, session_owner in self._session_owner.copy().items():
            if session_owner == owner:
                self._session_owner.pop(session_id, None)
                self._session_rr.pop(session_id, None)
                removed += int(self._sessions.pop(session_id, None) is not None)
        for test_id, test_owner in self._test_owner.copy().items():
            if test_owner == owner:
                self._test_owner.pop(test_id, None)
                self._test_rr.pop(test_id, None)
                removed += int(self._tests.pop(test_id, None) is not None)
        return removed

    def align_session_choice(self, session_id: str, owner: str, sequence: int | None) -> None:
        """Discard native session samples when the authenticated owner changes choice."""
        session = self._sessions.get(session_id)
        if (
            session
            and self._session_visible_to(session_id, owner)
            and session.choice_sequence != sequence
        ):
            session.coherence_scores.clear()
            self._session_rr.pop(session_id, None)
            session.choice_sequence = sequence

    def align_test_choice(self, test_id: str, owner: str, sequence: int | None) -> None:
        """Drop old frequency scores and the current beat window, retaining the step."""
        test = self._tests.get(test_id)
        if test and self._test_visible_to(test_id, owner) and test.choice_sequence != sequence:
            test.coherence_by_freq.clear()
            test.optimal_frequency = None
            self._test_rr.pop(test_id, None)
            test.choice_sequence = sequence

    def forget_readings(self, owner: str) -> int:
        """Drop ``owner``'s heart-beat windows, coherence and resonance results; returns how many.

        Sessions and tests stay with their timings and frequencies; what the beats produced
        (coherence scores, per-frequency coherence, an optimum, a stored resonance) goes.
        """
        forgotten = 0
        for session_id, session_owner in self._session_owner.copy().items():
            session = self._sessions.get(session_id)
            if session_owner != owner or session is None:
                continue
            had = bool(session.coherence_scores) or session_id in self._session_rr
            session.coherence_scores.clear()
            self._session_rr.pop(session_id, None)
            forgotten += int(had)
        for test_id, test_owner in self._test_owner.copy().items():
            test = self._tests.get(test_id)
            if test_owner != owner or test is None:
                continue
            had = bool(test.coherence_by_freq) or test.optimal_frequency is not None
            test.coherence_by_freq.clear()
            test.optimal_frequency = None
            self._test_rr.pop(test_id, None)
            forgotten += int(had)
        forgotten += int(self._user_resonance.pop(owner, None) is not None)
        return forgotten

    def set_user_resonance(self, user_id: str, freq: float) -> None:
        """Keep the user's resonance rate, clamped to 0.04–0.15 Hz."""
        self._user_resonance[user_id] = max(0.04, min(0.15, freq))

    def get_user_resonance(self, user_id: str) -> float:
        """Return the user's resonance rate in Hz, or 0.1 Hz when none is stored."""
        return self._user_resonance.get(user_id, 0.1)
