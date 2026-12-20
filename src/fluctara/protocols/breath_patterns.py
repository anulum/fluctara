# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath Patterns
"""Breathing patterns, each with the published source of its timing.

This is the one catalogue both breath pacers serve
(:mod:`fluctara.protocols.breath_pacer` and
:mod:`fluctara.protocols.breath_pacer_compat`). Each pattern is an ordered list of
phases, so a double inhale is two inhale phases rather than an inhale followed by a
hold. Each pattern names its source and says whether that source gives the seconds or
only the order and relative lengths of the phases (then the seconds are the app's
default pace).

A pattern is admitted only with a source that supports its timing. Constructing one
that breaks its own source's constraint (for cyclic sighing, an exhale that is not
the longest phase) raises :class:`ValueError`.

Sources
-------
- Coherence (6 per minute, equal inhale and exhale): Lehrer & Gevirtz (2014),
  *Frontiers in Psychology* 5:756, for resonance breathing near 0.1 Hz; Lin, Tai &
  Fan (2014), *International Journal of Psychophysiology* 91(3):206–211, for an equal
  inhale-to-exhale ratio.
- Box breathing and cyclic sighing: Balban et al. (2023), *Cell Reports Medicine*
  4(1):100895. Box breathing has equal inhale, hold, exhale and hold, e.g. 4 s each.
  Cyclic sighing is a slow inhale, a second inhale that tops the lungs up, then a slow,
  full exhale, self-paced for five minutes; the paper gives no seconds.
- 4-7-8: Vierra, Boonla & Prasertsri (2022), *Physiological Reports* 10(13):e15389 —
  inhale for a count of 4, hold for 7 s, exhale for a count of 8 (a technique the
  paper attributes to A. Weil).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum


class PhaseKind(StrEnum):
    """What the breath does during one phase."""

    INHALE = "inhale"
    INHALE_TOP_UP = "inhale_top_up"
    HOLD_IN = "hold_in"
    EXHALE = "exhale"
    HOLD_OUT = "hold_out"


class TimingSource(StrEnum):
    """Whether the cited source gives the seconds or only the shape of the cycle."""

    SPECIFIED = "specified"
    SELF_PACED = "self_paced"


@dataclass(frozen=True)
class BreathPhase:
    """One phase of a breath cycle and its length in seconds."""

    kind: PhaseKind
    seconds: float


@dataclass(frozen=True)
class CitedBreathPattern:
    """A breathing pattern, its phases in order, and the source of its timing.

    Attributes
    ----------
    pattern_id : str
        Stable identifier.
    name : str
        Display name.
    phases : tuple[BreathPhase, ...]
        The cycle in order; every phase lasts a positive, finite number of seconds.
    citation : str
        The published source of the pattern.
    timing_source : TimingSource
        :attr:`TimingSource.SPECIFIED` when the source gives the seconds;
        :attr:`TimingSource.SELF_PACED` when it gives only the order and the relative
        lengths, and the seconds are the app's default pace.
    source_protocol : str
        What the source specifies, in plain words.
    exhale_longest : bool
        The source requires the exhale to be the longest phase (cyclic sighing).
    equal_phases : bool
        The source requires every phase to last as long as the others (box breathing).

    Raises
    ------
    ValueError
        If the pattern has no phases, a phase is not positive and finite, or a constraint the
        source sets is broken.
    """

    pattern_id: str
    name: str
    phases: tuple[BreathPhase, ...]
    citation: str
    timing_source: TimingSource
    source_protocol: str
    exhale_longest: bool = False
    equal_phases: bool = False

    def __post_init__(self) -> None:
        """Refuse a pattern that its own source does not support."""
        if not self.phases:
            raise ValueError(f"{self.pattern_id}: a pattern needs at least one phase")
        if any(not (math.isfinite(phase.seconds) and phase.seconds > 0) for phase in self.phases):
            raise ValueError(f"{self.pattern_id}: every phase must last a positive, finite time")
        if self.exhale_longest:
            exhale = self.seconds(PhaseKind.EXHALE)
            others = [p.seconds for p in self.phases if p.kind is not PhaseKind.EXHALE]
            if not exhale > max(others, default=0.0):
                raise ValueError(f"{self.pattern_id}: the exhale must be the longest phase")
        if self.equal_phases and len({phase.seconds for phase in self.phases}) != 1:
            raise ValueError(f"{self.pattern_id}: every phase must last the same time")

    def seconds(self, kind: PhaseKind) -> float:
        """Total seconds the cycle spends in phases of ``kind``."""
        return sum(phase.seconds for phase in self.phases if phase.kind is kind)

    @property
    def cycle_seconds(self) -> float:
        """Length of one full cycle in seconds."""
        return sum(phase.seconds for phase in self.phases)

    @property
    def breaths_per_minute(self) -> float:
        """Cycles per minute."""
        return 60.0 / self.cycle_seconds

    @property
    def frequency_hz(self) -> float:
        """Cycles per second."""
        return 1.0 / self.cycle_seconds


_BALBAN_2023 = (
    "Balban MY, Neri E, Kogon MM, et al. Brief structured respiration practices enhance "
    "mood and reduce physiological arousal. Cell Reports Medicine 2023;4(1):100895."
)

PATTERNS: dict[str, CitedBreathPattern] = {
    pattern.pattern_id: pattern
    for pattern in (
        CitedBreathPattern(
            pattern_id="coherence",
            name="Heart Coherence",
            phases=(
                BreathPhase(PhaseKind.INHALE, 5.0),
                BreathPhase(PhaseKind.EXHALE, 5.0),
            ),
            citation=(
                "Lehrer PM, Gevirtz R. Heart rate variability biofeedback: how and why does "
                "it work? Frontiers in Psychology 2014;5:756. Lin IM, Tai LY, Fan SY. "
                "Breathing at a rate of 5.5 breaths per minute with equal inhalation-to-"
                "exhalation ratio increases heart rate variability. International Journal "
                "of Psychophysiology 2014;91(3):206-211."
            ),
            timing_source=TimingSource.SPECIFIED,
            source_protocol=(
                "Resonance breathing near 0.1 Hz (six breaths per minute) with inhale and "
                "exhale of equal length."
            ),
        ),
        CitedBreathPattern(
            pattern_id="box",
            name="Box Breathing",
            phases=(
                BreathPhase(PhaseKind.INHALE, 4.0),
                BreathPhase(PhaseKind.HOLD_IN, 4.0),
                BreathPhase(PhaseKind.EXHALE, 4.0),
                BreathPhase(PhaseKind.HOLD_OUT, 4.0),
            ),
            citation=_BALBAN_2023,
            timing_source=TimingSource.SPECIFIED,
            source_protocol=(
                "Inhale, hold, exhale and hold of equal length for five minutes, for "
                "example 4 s each."
            ),
            equal_phases=True,
        ),
        CitedBreathPattern(
            pattern_id="relaxation_478",
            name="4-7-8 Relaxation",
            phases=(
                BreathPhase(PhaseKind.INHALE, 4.0),
                BreathPhase(PhaseKind.HOLD_IN, 7.0),
                BreathPhase(PhaseKind.EXHALE, 8.0),
            ),
            citation=(
                "Vierra J, Boonla O, Prasertsri P. Effects of sleep deprivation and 4-7-8 "
                "breathing control on heart rate variability, blood pressure, blood glucose, "
                "and endothelial function in healthy young adults. Physiological Reports "
                "2022;10(13):e15389."
            ),
            timing_source=TimingSource.SPECIFIED,
            source_protocol=(
                "Inhale through the nose for a count of 4, hold for 7 s, exhale through the "
                "mouth for a count of 8."
            ),
        ),
        CitedBreathPattern(
            pattern_id="physiological_sigh",
            name="Cyclic Sighing",
            phases=(
                BreathPhase(PhaseKind.INHALE, 1.5),
                BreathPhase(PhaseKind.INHALE_TOP_UP, 1.5),
                BreathPhase(PhaseKind.EXHALE, 6.0),
            ),
            citation=_BALBAN_2023,
            timing_source=TimingSource.SELF_PACED,
            source_protocol=(
                "Inhale slowly, inhale once more to fill the lungs, then exhale slowly and "
                "fully; self-paced for five minutes. The seconds are this app's default pace."
            ),
            exhale_longest=True,
        ),
    )
}


__all__ = [
    "PATTERNS",
    "BreathPhase",
    "CitedBreathPattern",
    "PhaseKind",
    "TimingSource",
]
