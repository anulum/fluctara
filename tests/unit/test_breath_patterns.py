# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Breath Patterns
"""The cited breathing-pattern catalogue admits only patterns its sources support.

Every served pattern names a source and says whether the source gives the seconds. A
pattern that breaks its source's constraint cannot be built: cyclic sighing must end in
its longest phase, the exhale (the previous table held the long phase as an empty-lung
hold), and box breathing must keep equal phases.
"""

from __future__ import annotations

import math

import pytest

from fluctara.protocols.breath_patterns import (
    PATTERNS,
    BreathPhase,
    CitedBreathPattern,
    PhaseKind,
    TimingSource,
)


def _sigh(*phases: tuple[PhaseKind, float]) -> CitedBreathPattern:
    return CitedBreathPattern(
        pattern_id="physiological_sigh",
        name="Cyclic Sighing",
        phases=tuple(BreathPhase(kind, seconds) for kind, seconds in phases),
        citation="Balban et al. 2023",
        timing_source=TimingSource.SELF_PACED,
        source_protocol="Two inhales, then a slow, full exhale.",
        exhale_longest=True,
    )


def test_the_catalogue_serves_exactly_the_cited_patterns() -> None:
    assert set(PATTERNS) == {"coherence", "box", "relaxation_478", "physiological_sigh"}
    for pattern in PATTERNS.values():
        assert pattern.citation
        assert pattern.source_protocol
        assert isinstance(pattern.timing_source, TimingSource)


def test_cyclic_sighing_is_two_inhales_then_the_longest_phase_an_exhale() -> None:
    sigh = PATTERNS["physiological_sigh"]
    assert [phase.kind for phase in sigh.phases] == [
        PhaseKind.INHALE,
        PhaseKind.INHALE_TOP_UP,
        PhaseKind.EXHALE,
    ]
    assert max(sigh.phases, key=lambda phase: phase.seconds).kind is PhaseKind.EXHALE
    # Balban et al. give the order and the slow exhale, not the seconds.
    assert sigh.timing_source is TimingSource.SELF_PACED


def test_the_previous_sigh_tuple_is_refused() -> None:
    # (inhale 1.5, hold 0, exhale 1.5, hold 6.0): six seconds on an empty-lung hold.
    with pytest.raises(ValueError, match="exhale must be the longest phase"):
        _sigh((PhaseKind.INHALE, 1.5), (PhaseKind.EXHALE, 1.5), (PhaseKind.HOLD_OUT, 6.0))


def test_box_breathing_keeps_equal_phases_and_refuses_unequal_ones() -> None:
    box = PATTERNS["box"]
    assert {phase.seconds for phase in box.phases} == {4.0}
    with pytest.raises(ValueError, match="same time"):
        CitedBreathPattern(
            pattern_id="box",
            name="Box Breathing",
            phases=(BreathPhase(PhaseKind.INHALE, 4.0), BreathPhase(PhaseKind.EXHALE, 5.0)),
            citation="Balban et al. 2023",
            timing_source=TimingSource.SPECIFIED,
            source_protocol="Equal phases.",
            equal_phases=True,
        )


@pytest.mark.parametrize(
    "phases",
    [
        (),
        ((PhaseKind.INHALE, 0.0), (PhaseKind.EXHALE, 6.0)),
        ((PhaseKind.INHALE, math.inf), (PhaseKind.EXHALE, 6.0)),
        ((PhaseKind.INHALE, 4.0), (PhaseKind.EXHALE, math.nan)),
    ],
    ids=["no phases", "a zero-length phase", "an endless phase", "an undefined phase"],
)
def test_a_pattern_needs_positive_phases(phases: tuple[tuple[PhaseKind, float], ...]) -> None:
    with pytest.raises(ValueError, match="phase"):
        CitedBreathPattern(
            pattern_id="broken",
            name="Broken",
            phases=tuple(BreathPhase(kind, seconds) for kind, seconds in phases),
            citation="none",
            timing_source=TimingSource.SPECIFIED,
            source_protocol="none",
        )


def test_rates_follow_the_cycle() -> None:
    assert PATTERNS["coherence"].breaths_per_minute == pytest.approx(6.0)
    assert PATTERNS["coherence"].frequency_hz == pytest.approx(0.1)
    assert PATTERNS["relaxation_478"].cycle_seconds == pytest.approx(19.0)
    assert PATTERNS["physiological_sigh"].seconds(PhaseKind.INHALE_TOP_UP) == pytest.approx(1.5)
