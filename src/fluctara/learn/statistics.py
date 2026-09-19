# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Statistics
"""Entries on correlation, Granger causality and lag, and a plain reading of a correlation.

:func:`read_correlation` replaces the compilation's generator, which described a negative
correlation as both signals falling together, gave ``r = 0`` a negative direction, counted
``|r| = 0.7`` as moderate although its own table called it strong, and ignored the sign of a lag.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from fluctara.learn.entries import Entry, Evidence, Section, Topic
from fluctara.learn.sources import CCW_COMPILATION, COHEN_1988, GRANGER_1969

MODERATE_CORRELATION = 0.3
STRONG_CORRELATION = 0.7

CORRELATION = Entry(
    topic=Topic.STATISTICS,
    key="correlation",
    name="Correlation",
    symbol="r",
    summary="Correlation measures how closely two variables move together. Pearson's "
    "coefficient r runs from −1 (one rises exactly as the other falls) through 0 (no linear "
    "relationship) to +1 (both rise together exactly).",
    summary_evidence=Evidence.MATHEMATICS,
    keywords=("Pearson", "Association", "Strength", "Direction"),
    sections=(
        Section(
            "Reading the strength",
            Evidence.MATHEMATICS,
            "A common rule of thumb calls |r| below 0.3 weak, from 0.3 up to 0.7 moderate, and "
            "0.7 or more strong; the readings in FLUCTARA use it. Cohen's conventions for the "
            "behavioural sciences are lower: 0.1 small, 0.3 medium, 0.5 large. Either way, "
            "the label says nothing about whether the correlation is reliable, which depends "
            "on the number of observations.",
            sources=(COHEN_1988,),
        ),
        Section(
            "Correlation is not causation",
            Evidence.MATHEMATICS,
            "Two things moving together does not show that one causes the other: both may "
            "respond to a third factor, the relationship may be coincidence, or one may be "
            "computed from the other.",
        ),
        Section(
            "Example",
            Evidence.MATHEMATICS,
            "Heart rate variability and HRV coherence scores often correlate strongly and "
            "positively, partly because coherence is calculated from the same heartbeat "
            "intervals.",
            sources=(CCW_COMPILATION,),
        ),
    ),
    related=("statistics:causation", "statistics:lag"),
    corrections=(
        "The strength bands now state which ends are inclusive, and Cohen's conventions are "
        "given beside the rule of thumb.",
        "The HRV and coherence example notes that coherence is computed from HRV.",
    ),
)

CAUSATION = Entry(
    topic=Topic.STATISTICS,
    key="causation",
    name="Causation (Granger Causality)",
    symbol="X → Y",
    summary="Causation means one thing brings about another. Granger causality is a weaker, "
    "testable idea: a time series X Granger-causes Y when the past of X improves predictions "
    "of Y beyond what the past of Y alone provides.",
    summary_evidence=Evidence.MATHEMATICS,
    keywords=("Prediction", "Time series", "Granger"),
    sections=(
        Section(
            "What it shows",
            Evidence.MATHEMATICS,
            "When A Granger-causes B, knowing A helps predict B better than B's own history. "
            "That is a predictive relationship, not proof of causation: a common driver that "
            "reaches A first can produce the same result.",
            sources=(GRANGER_1969,),
        ),
        Section(
            "Example",
            Evidence.MATHEMATICS,
            "If changes in breathing rate predict later changes in heart rate, breathing rate "
            "Granger-causes heart rate.",
            sources=(CCW_COMPILATION,),
        ),
    ),
    related=("statistics:correlation", "statistics:lag"),
)

LAG = Entry(
    topic=Topic.STATISTICS,
    key="lag",
    name="Time Lag",
    symbol="Δt",
    summary="A time lag is the delay between a change in one signal and the matching change "
    "in another. The lag at which two signals correlate most shows which tends to move first.",
    summary_evidence=Evidence.MATHEMATICS,
    keywords=("Delay", "Lead", "Cross-correlation"),
    sections=(
        Section(
            "Reading the sign",
            Evidence.MATHEMATICS,
            "The sign of a lag depends on which signal is shifted, so it must be read with its "
            "convention. In FLUCTARA's readings a positive lag means the first signal leads "
            "and a negative lag means the second leads; a lag of zero means the changes "
            "coincide at the resolution of the data. A lead is consistent with, but does not "
            "prove, one signal driving the other.",
        ),
        Section(
            "Example",
            Evidence.MATHEMATICS,
            "A 30-second lag between a change in breathing rate and the HRV response means "
            "HRV follows breathing changes by about 30 seconds.",
            sources=(CCW_COMPILATION,),
        ),
    ),
    related=("statistics:correlation", "statistics:causation"),
    corrections=(
        "“Negative lag suggests the effect precedes the cause” is replaced by the sign "
        "convention the readings use.",
    ),
)

STATISTICS_ENTRIES: tuple[Entry, ...] = (CORRELATION, CAUSATION, LAG)


class Strength(StrEnum):
    """Strength label of a correlation coefficient."""

    NONE = "none"
    WEAK = "weak"
    MODERATE = "moderate"
    STRONG = "strong"


class Direction(StrEnum):
    """Sign of a correlation coefficient."""

    NONE = "none"
    POSITIVE = "positive"
    NEGATIVE = "negative"


@dataclass(frozen=True, slots=True)
class CorrelationReading:
    """A correlation described in words, with the entries that explain the terms."""

    strength: Strength
    direction: Direction
    text: str
    lag_text: str
    related: tuple[str, ...]


def strength_of(coefficient: float) -> Strength:
    """Strength label: none at exactly 0, weak below 0.3, moderate below 0.7, else strong."""
    size = abs(coefficient)
    if size == 0.0:
        return Strength.NONE
    if size < MODERATE_CORRELATION:
        return Strength.WEAK
    if size < STRONG_CORRELATION:
        return Strength.MODERATE
    return Strength.STRONG


def read_correlation(
    signal_a: str, signal_b: str, coefficient: float, lag: float = 0.0, unit: str = "seconds"
) -> CorrelationReading:
    """Describe a correlation between two signals, ``signal_a`` leading by ``lag`` ``unit``.

    Raises ``ValueError`` for a coefficient outside [−1, 1] or a non-finite coefficient or lag.
    """
    if not math.isfinite(coefficient) or not -1.0 <= coefficient <= 1.0:
        raise ValueError("coefficient must be a finite number between -1 and 1")
    if not math.isfinite(lag):
        raise ValueError("lag must be finite")
    strength = strength_of(coefficient)
    if coefficient > 0.0:
        direction = Direction.POSITIVE
        body = f"When {signal_a} rises, {signal_b} tends to rise too, and when it falls, to fall."
    elif coefficient < 0.0:
        direction = Direction.NEGATIVE
        body = f"When {signal_a} rises, {signal_b} tends to fall, and when it falls, to rise."
    else:
        direction = Direction.NONE
        body = f"{signal_a} and {signal_b} show no linear relationship."
    label = "no" if strength is Strength.NONE else f"a {strength.value} {direction.value}"
    text = (
        f"{signal_a} and {signal_b} show {label} correlation (r = {coefficient:.2f}). {body} "
        "Correlation shows association, not causation: both may respond to a third factor, "
        "or the relationship may be coincidence."
    )
    if lag > 0.0:
        lag_text = (
            f"Changes in {signal_a} come first; {signal_b} follows about {lag:g} {unit} later."
        )
    elif lag < 0.0:
        lag_text = (
            f"Changes in {signal_b} come first; {signal_a} follows about {-lag:g} {unit} later."
        )
    else:
        lag_text = "The changes coincide, with no measurable delay."
    related = ("statistics:correlation", "statistics:lag") if lag else ("statistics:correlation",)
    return CorrelationReading(strength, direction, text, lag_text, related)
