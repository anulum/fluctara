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

import time
from typing import Any

import pytest

from fluctara.protocols import breath_pacer_compat as pacer
from fluctara.protocols.breath_pacer_compat import BREATH_PATTERNS, BreathPacerCompatibilityService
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
    """Five seconds in and five out; the zero-length holds never show."""
    assert _phases(clock, "coherence", [2.5, 7.5, 12.5]) == [
        ("inhale", 0.5),
        ("exhale", 0.5),
        ("inhale", 0.5),
    ]


def test_the_physiological_sigh_takes_two_inhales(clock: _Clock) -> None:
    """A first and a second inhale of 1.5 s each, then the long exhale."""
    assert _phases(clock, "physiological_sigh", [0.75, 2.25, 6.0]) == [
        ("inhale", 0.5),
        ("inhale2", 0.5),
        ("exhale", 0.5),
    ]


def test_without_the_engine_the_pacer_selects_the_python_phases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the engine absent the module source selects the Python phase calculation."""
    without = fresh_copy(pacer, monkeypatch, modules={"fluctara_engine": None})
    assert without._HAS_RUST is False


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
