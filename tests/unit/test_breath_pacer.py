# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Breath Pacer
"""Tests for the HRV resonance breath pacer.

Covers the six built-in breathing patterns, phase timing within a cycle,
spectral HRV coherence scoring over a rolling RR window, the resonance
frequency sweep (Lehrer et al. 2000), per-user resonance clamping, the full
session lifecycle, the Rust/Python coherence parity, and the hot-path timing
budget for ``get_phase`` (polled at UI tick rate).
"""

from __future__ import annotations

import math
import time
from collections import deque
from typing import Any

import pytest

from fluctara.protocols import breath_pacer, breath_patterns
from fluctara.protocols.breath_pacer import (
    INVALID_RR_ERROR,
    RESONANCE_TEST_FREQS,
    RR_WINDOW_MAX_BEATS,
    BreathPacer,
    BreathPhase,
    BreathSession,
    ResonanceTest,
    _compute_coherence,
    extend_rr_window,
    valid_rr_chunk,
    window_coherence,
)
from tests.unit._perf_budget import perf_budget
from tests.unit._rr_series import rhythm as _rhythm


class TestBreathPacer:
    def setup_method(self) -> Any:
        self.engine = BreathPacer()

    def test_get_patterns_returns_copy(self) -> None:
        p = self.engine.get_patterns()
        assert set(p) == set(breath_patterns.PATTERNS)
        # Patterns without a source for their timing are not served.
        assert "energizing" not in p
        assert "vagal_toning" not in p
        p["fake"] = {}
        assert "fake" not in self.engine.get_patterns()

    def test_every_served_pattern_names_its_source(self) -> None:
        for pattern_id, served in self.engine.get_patterns().items():
            cited = breath_patterns.PATTERNS[pattern_id]
            assert served["phases"] == tuple((p.kind.value, p.seconds) for p in cited.phases)
            assert served["citation"] == cited.citation
            assert served["timing_source"] == cited.timing_source.value

    def test_cyclic_sighing_inhales_twice_then_exhales_longest(self) -> None:
        session = self.engine.create_session("physiological_sigh")
        seen = []
        for offset in (0.5, 2.0, 4.0, 8.5):
            session.start_time = time.monotonic() - offset
            seen.append(self.engine.get_phase(session.session_id)["phase"])
        assert seen == ["inhale", "inhale_top_up", "exhale", "exhale"]
        longest = max(session.phases, key=lambda phase: phase[1])
        assert longest[0] == "exhale"

    def test_create_session_known_pattern(self) -> None:
        session = self.engine.create_session("coherence", duration_min=5)
        assert isinstance(session, BreathSession)
        assert session.pattern_id == "coherence"
        assert session.duration_s == 300.0
        assert session.is_active is True
        assert session.cycle_count == 0

    def test_create_session_unknown_pattern_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown pattern"):
            self.engine.create_session("nonexistent")

    def test_create_session_with_user_resonance(self) -> None:
        self.engine.set_user_resonance("user1", 0.1)
        session = self.engine.create_session("coherence", user_id="user1")
        assert session.is_active is True

    def test_create_session_user_resonance_scaling(self) -> None:
        self.engine.set_user_resonance("u2", 0.05)
        session = self.engine.create_session("box", user_id="u2")
        # One cycle lasts one 0.05 Hz period, and box breathing keeps its equal phases.
        assert sum(seconds for _, seconds in session.phases) == pytest.approx(20.0)
        assert [seconds for _, seconds in session.phases] == pytest.approx([5.0] * 4)

    def test_get_phase_nonexistent_session(self) -> None:
        result = self.engine.get_phase("no-such-id")
        assert result["phase"] == "idle"
        assert result["progress"] == 0.0

    def test_get_phase_inactive_session(self) -> None:
        session = self.engine.create_session("coherence")
        session.is_active = False
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "idle"

    def test_get_phase_completed_session(self) -> None:
        session = self.engine.create_session("coherence", duration_min=0.001)
        session.start_time = time.monotonic() - 10
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "complete"
        assert result["progress"] == 1.0
        assert session.is_active is False

    def test_get_phase_inhale(self) -> None:
        session = self.engine.create_session("coherence")
        session.start_time = time.monotonic() - 1.0
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "inhale"
        assert 0 < result["progress"] < 1
        assert "cycle" in result

    def test_get_phase_exhale(self) -> None:
        session = self.engine.create_session("coherence")
        session.start_time = time.monotonic() - 6.0
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "exhale"

    def test_get_phase_hold_in(self) -> None:
        session = self.engine.create_session("box")
        session.start_time = time.monotonic() - 5.0
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "hold_in"

    def test_get_phase_hold_out(self) -> None:
        session = self.engine.create_session("box")
        session.start_time = time.monotonic() - 13.0
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "hold_out"

    def test_add_hrv_nonexistent_session(self) -> None:
        assert self.engine.add_hrv("no-such-id", [800, 810]) == 0.0

    def test_add_hrv_insufficient_intervals(self) -> None:
        session = self.engine.create_session("coherence")
        assert self.engine.add_hrv(session.session_id, [800]) == 0.0

    def test_add_hrv_short_window_scores_nothing_yet(self) -> None:
        """Under 25 s of beats there is nothing to measure: 0 back, no score recorded."""
        session = self.engine.create_session("coherence")
        assert self.engine.add_hrv(session.session_id, [800.0, 810.0, 805.0, 815.0]) == 0.0
        assert session.coherence_scores == []

    def test_add_hrv_valid(self) -> None:
        session = self.engine.create_session("coherence")
        score = self.engine.add_hrv(session.session_id, _rhythm(60, 0.1, 50.0))
        assert 0.6 < score <= 1
        assert session.coherence_scores == [score]

    def test_add_hrv_streams_beat_by_beat(self) -> None:
        """One beat per call accumulates into the window; scoring starts at 25 s."""
        session = self.engine.create_session("coherence")
        scores = [self.engine.add_hrv(session.session_id, [rr]) for rr in _rhythm(90, 0.1, 50.0)]
        first = next(i for i, score in enumerate(scores) if score > 0.0)
        assert 24 <= first <= 27
        assert len(session.coherence_scores) == len(scores) - first
        assert scores[-1] > 0.6

    @pytest.mark.parametrize("bad", [[800.0, math.nan], [800.0, -1.0], ["800", 810.0], "800"])
    def test_add_hrv_refuses_a_malformed_chunk(self, bad: Any) -> None:
        session = self.engine.create_session("coherence")
        self.engine.add_hrv(session.session_id, _rhythm(20, 0.1, 50.0))
        window = list(self.engine._session_rr[session.session_id])
        assert self.engine.add_hrv(session.session_id, bad) == 0.0
        assert list(self.engine._session_rr[session.session_id]) == window
        assert session.coherence_scores == []

    def test_stop_session_drops_the_window(self) -> None:
        session = self.engine.create_session("coherence")
        self.engine.add_hrv(session.session_id, _rhythm(60, 0.1, 50.0))
        self.engine.stop_session(session.session_id)
        assert session.session_id not in self.engine._session_rr

    def test_stop_session_nonexistent(self) -> None:
        result = self.engine.stop_session("no-id")
        assert result == {"error": "not found"}

    def test_stop_session_no_scores(self) -> None:
        session = self.engine.create_session("coherence")
        result = self.engine.stop_session(session.session_id)
        assert result["session_id"] == session.session_id
        assert result["pattern"] == "coherence"
        assert result["coherence_avg"] == 0
        assert result["coherence_peak"] == 0
        assert result["level"] == "low"
        assert session.is_active is False

    def test_stop_session_with_scores_level_low(self) -> None:
        session = self.engine.create_session("coherence")
        session.coherence_scores = [0.2, 0.3]
        result = self.engine.stop_session(session.session_id)
        assert result["level"] == "low"

    def test_stop_session_with_scores_level_medium(self) -> None:
        session = self.engine.create_session("coherence")
        session.coherence_scores = [0.5, 0.6]
        result = self.engine.stop_session(session.session_id)
        assert result["level"] == "medium"

    def test_stop_session_with_scores_level_high(self) -> None:
        session = self.engine.create_session("coherence")
        session.coherence_scores = [0.7, 0.75]
        result = self.engine.stop_session(session.session_id)
        assert result["level"] == "high"

    def test_stop_session_with_scores_level_excellent(self) -> None:
        session = self.engine.create_session("coherence")
        session.coherence_scores = [0.9, 0.95]
        result = self.engine.stop_session(session.session_id)
        assert result["level"] == "excellent"

    def test_start_resonance_test(self) -> None:
        test = self.engine.start_resonance_test()
        assert isinstance(test, ResonanceTest)
        assert test.frequencies == RESONANCE_TEST_FREQS
        assert test.current_idx == 0
        assert not test.is_complete
        for f in test.frequencies:
            assert f in test.coherence_by_freq

    def test_add_resonance_hrv_no_test(self) -> None:
        result = self.engine.add_resonance_hrv("no-id", [800, 810])
        assert result == {"error": "no active test"}

    def test_add_resonance_hrv_complete_test(self) -> None:
        test = self.engine.start_resonance_test()
        test.is_complete = True
        result = self.engine.add_resonance_hrv(test.test_id, [800, 810])
        assert result == {"error": "no active test"}

    def test_add_resonance_hrv_valid(self) -> None:
        test = self.engine.start_resonance_test()
        rr = [800.0, 810.0, 805.0]
        result = self.engine.add_resonance_hrv(test.test_id, rr)
        assert "frequency" in result
        assert "coherence" in result
        assert "samples" in result
        assert result["frequency"] == test.frequencies[0]
        assert result["coherence"] == 0.0
        assert result["samples"] == 0

    def test_add_resonance_hrv_measures_a_long_window(self) -> None:
        test = self.engine.start_resonance_test()
        result = self.engine.add_resonance_hrv(test.test_id, _rhythm(60, 0.1, 50.0))
        assert result["coherence"] > 0.6
        assert result["samples"] == 1

    def test_add_resonance_hrv_refuses_a_malformed_chunk(self) -> None:
        test = self.engine.start_resonance_test()
        result = self.engine.add_resonance_hrv(test.test_id, [800.0, math.inf])
        assert result == {"error": INVALID_RR_ERROR}

    def test_advance_restarts_the_window(self) -> None:
        """Beats paced at one frequency never score the next one."""
        test = self.engine.start_resonance_test()
        self.engine.add_resonance_hrv(test.test_id, _rhythm(20, 0.1, 50.0))
        self.engine.advance_resonance_test(test.test_id)
        result = self.engine.add_resonance_hrv(test.test_id, _rhythm(20, 0.1, 50.0))
        assert result["coherence"] == 0.0
        assert result["samples"] == 0

    def test_advance_resonance_test_no_test(self) -> None:
        result = self.engine.advance_resonance_test("no-id")
        assert result == {"error": "no active test"}

    def test_advance_resonance_test_next(self) -> None:
        test = self.engine.start_resonance_test()
        result = self.engine.advance_resonance_test(test.test_id)
        assert result["complete"] is False
        assert result["next_frequency"] == test.frequencies[1]

    def test_advance_resonance_test_to_complete(self) -> None:
        test = self.engine.start_resonance_test()
        for _ in range(len(test.frequencies)):
            self.engine.add_resonance_hrv(test.test_id, [800, 810, 820])
            result = self.engine.advance_resonance_test(test.test_id)
        assert result["complete"] is True
        assert "optimal_frequency" in result
        assert "averages" in result
        assert test.is_complete is True

    def test_unmeasured_sweep_reports_no_optimum(self) -> None:
        """Short windows measure nothing, so no frequency can be called optimal."""
        test = self.engine.start_resonance_test()
        result: dict[str, Any] = {}
        for _ in range(len(test.frequencies)):
            self.engine.add_resonance_hrv(test.test_id, [800, 810, 820])
            result = self.engine.advance_resonance_test(test.test_id)
        assert result["complete"] is True
        assert result["optimal_frequency"] is None
        assert test.optimal_frequency is None

    def test_advance_resonance_test_already_complete(self) -> None:
        test = self.engine.start_resonance_test()
        test.is_complete = True
        result = self.engine.advance_resonance_test(test.test_id)
        assert result == {"error": "no active test"}

    def test_set_user_resonance_clamps(self) -> None:
        self.engine.set_user_resonance("u1", 0.01)
        assert self.engine.get_user_resonance("u1") == 0.04
        self.engine.set_user_resonance("u1", 0.5)
        assert self.engine.get_user_resonance("u1") == 0.15

    def test_get_user_resonance_default(self) -> None:
        assert self.engine.get_user_resonance("unknown") == 0.1

    def test_breath_phase_enum(self) -> None:
        assert BreathPhase.IDLE.value == "idle"
        assert BreathPhase.INHALE.value == "inhale"
        assert BreathPhase.HOLD_IN.value == "hold_in"
        assert BreathPhase.EXHALE.value == "exhale"
        assert BreathPhase.HOLD_OUT.value == "hold_out"


class TestBreathPacerOwnerScoping:
    """The native engine is shared by every socket; an owner-scoped call must see
    only its own session/test, and a foreign or unknown id folds into the same
    empty result. A direct in-process caller (``owner=None``) stays unscoped so
    the rest of the suite is unaffected."""

    def setup_method(self) -> Any:
        self.engine = BreathPacer()

    def test_owner_scoped_session_visible_to_owner(self) -> None:
        s = self.engine.create_session("coherence", owner="alice")
        s.start_time = time.monotonic() - 1.0
        assert self.engine.get_phase(s.session_id, owner="alice")["phase"] == "inhale"

    def test_owner_scoped_session_hidden_from_foreign(self) -> None:
        s = self.engine.create_session("coherence", owner="alice")
        s.start_time = time.monotonic() - 1.0
        # A foreign owner folds into the same idle result as an unknown id.
        assert self.engine.get_phase(s.session_id, owner="mallory") == {
            "phase": "idle",
            "progress": 0.0,
        }

    def test_owner_scoped_session_visible_to_unscoped_caller(self) -> None:
        # An unscoped call (owner=None, e.g. a direct in-process caller) sees an
        # owned session — the opt-in scoping never tightens the direct API.
        s = self.engine.create_session("coherence", owner="alice")
        s.start_time = time.monotonic() - 1.0
        assert self.engine.get_phase(s.session_id)["phase"] == "inhale"

    def test_unowned_session_hidden_from_scoped_caller(self) -> None:
        # A session created without an owner is not visible to a scoped caller —
        # fail closed, so the socket never streams a session it did not create.
        s = self.engine.create_session("coherence")
        s.start_time = time.monotonic() - 1.0
        assert self.engine.get_phase(s.session_id, owner="alice")["phase"] == "idle"

    def test_add_hrv_owner_scoped(self) -> None:
        s = self.engine.create_session("coherence", owner="alice")
        rr = _rhythm(120, 0.1, 50.0)
        assert self.engine.add_hrv(s.session_id, rr, owner="alice") > 0.0
        assert self.engine.add_hrv(s.session_id, rr, owner="mallory") == 0.0

    def test_stop_session_owner_scoped(self) -> None:
        s = self.engine.create_session("coherence", owner="alice")
        assert self.engine.stop_session(s.session_id, owner="mallory") == {"error": "not found"}
        stopped = self.engine.stop_session(s.session_id, owner="alice")
        assert stopped["session_id"] == s.session_id

    def test_resonance_test_owner_scoped(self) -> None:
        test = self.engine.start_resonance_test(owner="alice")
        rr = [800.0, 810.0, 805.0]
        assert self.engine.add_resonance_hrv(test.test_id, rr, owner="mallory") == {
            "error": "no active test"
        }
        assert "frequency" in self.engine.add_resonance_hrv(test.test_id, rr, owner="alice")

    def test_advance_resonance_test_owner_scoped(self) -> None:
        test = self.engine.start_resonance_test(owner="alice")
        assert self.engine.advance_resonance_test(test.test_id, owner="mallory") == {
            "error": "no active test"
        }
        assert self.engine.advance_resonance_test(test.test_id, owner="alice")["complete"] is False


class TestBreathSessionLifecycle:
    """Exercise the create → poll phases → score HRV → stop chain end to end."""

    def test_full_coherence_session_roundtrip(self) -> None:
        engine = BreathPacer()
        session = engine.create_session("coherence", duration_min=5, user_id="lifecycle")

        # Poll the cycle at four offsets; the coherence pattern has no hold,
        # so only inhale and exhale should appear.
        observed: set[str] = set()
        for offset in (1.0, 4.0, 6.0, 9.0):
            session.start_time = time.monotonic() - offset
            observed.add(engine.get_phase(session.session_id)["phase"])
        assert observed <= {"inhale", "exhale"}
        assert {"inhale", "exhale"} & observed

        # Stream a two-minute 0.1 Hz rhythm in three chunks; each chunk extends the
        # rolling window, and every window from the first (40 s) on is scored.
        stream = _rhythm(120, 0.1, 50.0)
        for chunk in (stream[:40], stream[40:80], stream[80:]):
            engine.add_hrv(session.session_id, chunk)
        assert len(session.coherence_scores) == 3
        assert min(session.coherence_scores) > 0.6

        summary = engine.stop_session(session.session_id)
        assert summary["pattern"] == "coherence"
        assert summary["coherence_avg"] == pytest.approx(
            sum(session.coherence_scores) / 3, abs=1e-3
        )
        assert summary["coherence_peak"] == max(session.coherence_scores)
        assert session.is_active is False

    def test_resonance_sweep_selects_highest_average_frequency(self) -> None:
        engine = BreathPacer()
        test = engine.start_resonance_test()
        # Inject controlled coherence series so one band dominates the mean,
        # independent of the coherence-metric internals; the sweep must pick it.
        target = test.frequencies[3]
        for f in test.frequencies:
            test.coherence_by_freq[f] = [0.20, 0.30]
        test.coherence_by_freq[target] = [0.90, 0.95]
        result: dict[str, object] = {}
        for _ in range(len(test.frequencies)):
            result = engine.advance_resonance_test(test.test_id)
        assert result["complete"] is True
        assert result["optimal_frequency"] == target


_ALTERNATION = [800.0 if i % 2 == 0 else 900.0 for i in range(120)]


class TestRRWindow:
    """Validation and trimming of the rolling RR window that live coherence is scored on."""

    def test_valid_chunk_accepts_positive_numbers(self) -> None:
        assert valid_rr_chunk([800, 812.5]) == [800.0, 812.5]
        assert valid_rr_chunk([]) == []

    @pytest.mark.parametrize(
        "bad",
        [
            "800",
            None,
            {"rr": 800},
            [800, True],
            [800, "810"],
            [800, None],
            [800, 0],
            [800, -5.0],
            [800, math.nan],
            [800, math.inf],
            [800, 10**400],
        ],
    )
    def test_valid_chunk_refuses_anything_else(self, bad: object) -> None:
        assert valid_rr_chunk(bad) is None

    def test_window_keeps_the_last_sixty_four_seconds(self) -> None:
        window: deque[float] = deque()
        extend_rr_window(window, [1000.0] * 100)
        # The shortest suffix whose intervals still add up to 64 s.
        assert len(window) == 64
        extend_rr_window(window, [500.0] * 10)
        assert sum(window) - window[0] < 64_000.0 <= sum(window)

    def test_window_caps_the_beat_count(self) -> None:
        window: deque[float] = deque()
        extend_rr_window(window, [1.0] * 10_000)
        assert len(window) == RR_WINDOW_MAX_BEATS

    def test_window_coherence_waits_for_twenty_five_seconds(self) -> None:
        assert window_coherence(deque([1000.0])) is None
        assert window_coherence(deque(_rhythm(20, 0.1, 50.0))) is None
        scored = window_coherence(deque(_rhythm(60, 0.1, 50.0)))
        assert scored is not None and scored > 0.6


class TestCoherenceComputation:
    """Spectral coherence: Rust delegation and the pure-Python fallback agree."""

    @pytest.mark.skipif(not breath_pacer._HAS_RUST, reason="requires the Rust extension")
    def test_rust_path_active_and_bounded(self) -> None:
        assert breath_pacer._HAS_RUST is True
        score = _compute_coherence([700.0, 750.0, 800.0, 850.0, 900.0])
        assert 0.0 <= score <= 1.0

    def test_python_fallback_ranks_resonance_over_irregularity(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A 0.1 Hz rhythm scores high; beat-to-beat alternation (formerly 1.0) scores low."""
        monkeypatch.setattr(breath_pacer, "_HAS_RUST", False)
        assert _compute_coherence(_rhythm(120, 0.1, 50.0)) > 0.6
        assert _compute_coherence(_ALTERNATION) < 0.2

    def test_python_fallback_too_few_intervals(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(breath_pacer, "_HAS_RUST", False)
        assert _compute_coherence([800.0]) == 0.0

    def test_python_fallback_needs_a_long_enough_recording(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Under 25 s a 0.04 Hz rhythm cannot complete a cycle, so there is no coherence."""
        monkeypatch.setattr(breath_pacer, "_HAS_RUST", False)
        assert _compute_coherence(_rhythm(20, 0.1, 50.0)) == 0.0
        assert _compute_coherence([1000.0] * 60) == 0.0
        assert _compute_coherence([800.0]) == 0.0

    @pytest.mark.parametrize("bad", [math.nan, math.inf, 1e200])
    def test_python_fallback_non_finite_or_overflowing_intervals_have_no_coherence(
        self, monkeypatch: pytest.MonkeyPatch, bad: float
    ) -> None:
        monkeypatch.setattr(breath_pacer, "_HAS_RUST", False)
        rr = _rhythm(60, 0.1, 50.0)
        rr[30] = bad
        assert _compute_coherence(rr) == 0.0

    def test_lomb_scargle_degenerate_samples_have_no_power(self) -> None:
        """No samples, or one at the origin, leave a zero denominator that is skipped."""
        assert breath_pacer._lomb_scargle_power([], [], 0.1) == 0.0
        assert breath_pacer._lomb_scargle_power([0.0], [3.0], 0.1) == pytest.approx(4.5)

    def test_lomb_scargle_guards_nyquist_cancellation_and_invalid_hz(self) -> None:
        """Near-zero sin_sq at exact Nyquist and non-positive/non-finite Hz do not blow up."""
        n = 64
        times = [float(k) for k in range(n)]
        values = [(1.0 if k % 2 == 0 else -1.0) * (k - (n - 1) / 2.0) for k in range(n)]
        assert breath_pacer._lomb_scargle_power(times, values, 0.5) < 1e-6
        for bad_hz in (0.0, -0.1, math.nan, math.inf):
            assert breath_pacer._lomb_scargle_power(times, values, bad_hz) == 0.0

    @pytest.mark.skipif(not breath_pacer._HAS_RUST, reason="requires the Rust extension")
    def test_rust_and_python_agree(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The compiled and pure-Python implementations give the same ratio."""
        series = [_rhythm(120, 0.1, 50.0), _ALTERNATION, _rhythm(180, 0.06, 30.0)]
        compiled = [_compute_coherence(rr) for rr in series]
        monkeypatch.setattr(breath_pacer, "_HAS_RUST", False)
        python = [_compute_coherence(rr) for rr in series]
        assert python == pytest.approx(compiled, abs=1e-12)

    def test_both_paths_finite_on_flat_signal(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rust = _compute_coherence([800.0, 800.0, 800.0])
        monkeypatch.setattr(breath_pacer, "_HAS_RUST", False)
        py = _compute_coherence([800.0, 800.0, 800.0])
        assert math.isfinite(rust) and math.isfinite(py)
        assert 0.0 <= rust <= 1.0
        assert 0.0 <= py <= 1.0


class TestBreathPacerPerformance:
    """get_phase is polled per UI frame; keep it well under a frame budget."""

    def test_get_phase_hot_path_budget(self) -> None:
        engine = BreathPacer()
        session = engine.create_session("coherence", duration_min=30)
        session.start_time = time.monotonic() - 3.0
        start = time.perf_counter()
        for _ in range(20_000):
            engine.get_phase(session.session_id)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(1.5), f"get_phase too slow: {elapsed:.3f}s for 20k polls"
