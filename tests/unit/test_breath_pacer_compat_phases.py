# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath pacer phases on both implementations
"""The breath pacer reports the phase a breathing pattern is in, on both implementations.

A session is created through the public service and read at chosen moments of a
manual clock. Box breathing passes through all four phases, coherence breathing
skips its empty holds, and the physiological sigh takes two inhales. Every test runs
on the Python phase calculation and, when the engine is installed, on the compiled
one, and the two are compared over every catalogue pattern.
"""

from __future__ import annotations

import math
import time
from typing import Any

import pytest
from sqlalchemy.orm import Session

from fluctara.protocols import breath_pacer_compat as pacer
from fluctara.protocols.breath_pacer_compat import BREATH_PATTERNS, BreathPacerCompatibilityService
from fluctara.protocols.breath_persistence import BreathResonanceStore, ResonanceSource
from tests.unit._module_copy import fresh_copy

IMPLEMENTATIONS = ["python", *(["native"] if pacer._HAS_RUST else [])]


class _Clock:
    """Manual monotonic and wall clock standing in for the pacer module's ``time``."""

    strftime = staticmethod(time.strftime)
    gmtime = staticmethod(time.gmtime)

    def __init__(self) -> None:
        self.now = 1_000.0

    def monotonic(self) -> float:
        """Return the manual monotonic time."""
        return self.now

    def time(self) -> float:
        """Return the manual wall time."""
        return 1_795_000_000.0 + self.now


@pytest.fixture(autouse=True, params=IMPLEMENTATIONS)
def implementation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run every test against each implementation of the phase calculation."""
    if request.param == "python":
        monkeypatch.setattr(pacer, "_HAS_RUST", False)
    return str(request.param)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    """Give the pacer module a manual clock."""
    manual = _Clock()
    monkeypatch.setattr("fluctara.protocols.breath_pacer_compat.time", manual)
    return manual


def _phases(clock: _Clock, pattern_id: str, moments: list[float]) -> list[tuple[str, float]]:
    """Return (phase, progress) of a new ``pattern_id`` session at each elapsed moment."""
    service = BreathPacerCompatibilityService()
    session = service.create_session(
        pattern_id=pattern_id,
        duration_minutes=10,
        custom_inhale=None,
        custom_hold_in=None,
        custom_exhale=None,
        custom_hold_out=None,
        user_id=None,
        owner="pacer-owner",
    )
    start = clock.now
    seen: list[tuple[str, float]] = []
    for moment in moments:
        clock.now = start + moment
        state = service.get_session_state(session["session_id"], "pacer-owner")
        assert state is not None
        seen.append((state["current_phase"], state["phase_progress"]))
    return seen


def test_box_breathing_passes_through_all_four_phases(clock: _Clock) -> None:
    """Four seconds each of inhale, hold, exhale and hold, then the next inhale."""
    assert _phases(clock, "box", [1.0, 5.0, 9.0, 13.0, 17.0]) == [
        ("inhale", 0.25),
        ("hold_in", 0.25),
        ("exhale", 0.25),
        ("hold_out", 0.25),
        ("inhale", 0.25),
    ]


def test_coherence_breathing_skips_its_empty_holds(clock: _Clock) -> None:
    """Five seconds in and five out; zero-length and ultra-slow custom cycles stay safe."""
    assert _phases(clock, "coherence", [2.5, 7.5, 12.5]) == [
        ("inhale", 0.5),
        ("exhale", 0.5),
        ("inhale", 0.5),
    ]

    service = BreathPacerCompatibilityService()
    empty = service.create_session(
        pattern_id="custom",
        duration_minutes=1,
        custom_inhale=0.0,
        custom_hold_in=0.0,
        custom_exhale=0.0,
        custom_hold_out=0.0,
        user_id=None,
        owner="pacer-owner",
    )
    clock.now += 2.0
    empty_state = service.get_session_state(empty["session_id"], "pacer-owner")
    assert empty_state is not None
    assert (
        empty_state["current_phase"],
        empty_state["phase_progress"],
        empty_state["phase_duration"],
        empty_state["cycle_count"],
    ) == ("inhale", 0.0, 0.0, 0)

    service.set_user_resonance_frequency("slow-user", 0.1)
    slow = service.create_session(
        pattern_id="custom",
        duration_minutes=1,
        custom_inhale=1500.0,
        custom_hold_in=0.0,
        custom_exhale=1500.0,
        custom_hold_out=0.0,
        user_id="slow-user",
        owner="slow-user",
    )
    assert slow["pattern"]["frequency_hz"] == 0.0
    assert (slow["pattern"]["inhale"], slow["pattern"]["exhale"]) == (1500.0, 1500.0)

    clock.now = 0.0
    boundary = service.create_session(
        pattern_id="custom",
        duration_minutes=1,
        custom_inhale=0.1,
        custom_hold_in=0.2,
        custom_exhale=0.3,
        custom_hold_out=1.901,
        user_id=None,
        owner="pacer-owner",
    )
    clock.now = 2.501
    boundary_state = service.get_session_state(boundary["session_id"], "pacer-owner")
    assert boundary_state is not None
    assert (boundary_state["current_phase"], boundary_state["phase_progress"]) == (
        "hold_out",
        1.0,
    )


def test_the_physiological_sigh_takes_two_inhales(clock: _Clock) -> None:
    """Two inhales precede the long exhale, and partially measured sweeps have no optimum."""
    assert _phases(clock, "physiological_sigh", [0.75, 2.25, 6.0]) == [
        ("inhale", 0.5),
        ("inhale2", 0.5),
        ("exhale", 0.5),
    ]

    service = BreathPacerCompatibilityService()
    sweep = service.start_resonance_test(
        duration_per_freq_seconds=10.0,
        frequencies_to_test=[0.1, 0.12],
        baseline_duration_seconds=5.0,
        user_id="sweep-user",
        owner="sweep-user",
    )
    coherent_rr = [1000.0 + 120.0 * math.sin(2.0 * math.pi * 0.1 * idx) for idx in range(40)]
    clock.now += 6.0
    service.update_resonance_test_hrv(
        sweep["test_id"], [1000.0, 1000.0, 1000.0], "sweep-user", remember=False
    )
    clock.now += 11.0
    service.update_resonance_test_hrv(sweep["test_id"], coherent_rr, "sweep-user", remember=False)
    clock.now += 11.0
    done = service.update_resonance_test_hrv(
        sweep["test_id"], [1000.0, 1000.0, 1000.0], "sweep-user", remember=False
    )
    assert done["phase"] == "complete"
    assert done["optimal_frequency"] == 0.1
    assert service.fully_measured_optimum(sweep["test_id"], "sweep-user") is None

    class _LockedResonanceStore(BreathResonanceStore):
        def set(self, user_id: str, frequency_hz: float, source: ResonanceSource) -> None:
            del user_id, frequency_hz, source
            raise RuntimeError("database is locked")

    locked_sweep = service.start_resonance_test(
        duration_per_freq_seconds=10.0,
        frequencies_to_test=[0.1],
        baseline_duration_seconds=5.0,
        user_id="locked-user",
        owner="locked-user",
    )
    clock.now += 6.0
    service.update_resonance_test_hrv(
        locked_sweep["test_id"], [1000.0, 1000.0, 1000.0], "locked-user", remember=True
    )
    clock.now += 11.0
    with pytest.raises(RuntimeError, match="database is locked"):
        service.update_resonance_test_hrv(
            locked_sweep["test_id"],
            coherent_rr,
            "locked-user",
            _LockedResonanceStore(),
            remember=True,
        )
    clock.now += 1.0
    retry = service.update_resonance_test_hrv(
        locked_sweep["test_id"], coherent_rr, "locked-user", remember=False
    )
    assert (retry["phase"], retry["optimal_frequency"]) == ("analysis", 0.1)


def test_without_the_engine_the_pacer_selects_the_python_phases(
    clock: _Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Absent engine selects Python phases and session heart-rate erasure is owner-scoped."""
    without = fresh_copy(pacer, monkeypatch, modules={"fluctara_engine": None})
    assert without._HAS_RUST is False

    monkeypatch.setattr(pacer, "_service", None)
    assert pacer.forget_session_hrv("erase-user", Session()) == 0

    svc = pacer.get_breath_pacer_compat_service()
    coherent_rr = [1000.0 + 120.0 * math.sin(2.0 * math.pi * 0.1 * idx) for idx in range(40)]
    foreign = svc.create_session(
        pattern_id="coherence",
        duration_minutes=5,
        custom_inhale=None,
        custom_hold_in=None,
        custom_exhale=None,
        custom_hold_out=None,
        user_id=None,
        owner="other-user",
    )
    svc.update_hrv(foreign["session_id"], [1000.0, 1000.0, 1000.0], "other-user")

    svc.create_session(
        pattern_id="coherence",
        duration_minutes=5,
        custom_inhale=None,
        custom_hold_in=None,
        custom_exhale=None,
        custom_hold_out=None,
        user_id=None,
        owner="erase-user",
    )
    active = svc.create_session(
        pattern_id="coherence",
        duration_minutes=5,
        custom_inhale=None,
        custom_hold_in=None,
        custom_exhale=None,
        custom_hold_out=None,
        user_id=None,
        owner="erase-user",
    )
    svc.update_hrv(active["session_id"], coherent_rr, "erase-user")

    stopped_session = svc.create_session(
        pattern_id="coherence",
        duration_minutes=5,
        custom_inhale=None,
        custom_hold_in=None,
        custom_exhale=None,
        custom_hold_out=None,
        user_id=None,
        owner="erase-user",
    )
    svc.update_hrv(stopped_session["session_id"], coherent_rr, "erase-user")
    clock.now += 5.0
    stopped = svc.stop_session(stopped_session["session_id"], "erase-user")
    assert stopped is not None
    assert stopped["coherence_average"] > 0.0
    assert stopped["hrv_samples_collected"] == 1

    assert pacer.forget_session_hrv("erase-user", Session()) == 2
    stopped_state = svc.get_session_state(stopped_session["session_id"], "erase-user")
    assert stopped_state is not None
    assert stopped_state["summary"]["coherence_average"] == 0.0
    assert stopped_state["summary"]["coherence_max"] == 0.0
    assert stopped_state["summary"]["coherence_level"] == "minimal"
    assert stopped_state["summary"]["hrv_samples_collected"] == 0
    active_state = svc.get_session_state(active["session_id"], "erase-user")
    assert active_state is not None
    assert active_state["coherence"] == 0.0
    assert svc._sessions[foreign["session_id"]].hrv_sample_count == 1
    assert pacer.forget_session_hrv("erase-user", Session()) == 0


if "native" in IMPLEMENTATIONS:

    def test_both_implementations_agree_on_every_catalogue_pattern(
        clock: _Clock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Python and the engine give the same phase and progress through two cycles."""
        moments = [step * 0.5 for step in range(1, 81)]
        single = [key for key, item in BREATH_PATTERNS.items() if not item.get("has_double_inhale")]

        def run() -> dict[str, Any]:
            return {key: _phases(clock, key, moments) for key in single}

        monkeypatch.setattr(pacer, "_HAS_RUST", True)
        native = run()
        monkeypatch.setattr(pacer, "_HAS_RUST", False)
        floor = run()
        assert floor == native
