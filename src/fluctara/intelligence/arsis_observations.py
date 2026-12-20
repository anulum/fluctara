# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS score observations
"""Keep subjective ratings separate from supplied session EVS rewards."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum

_rust_weighted_mean: Callable[[Sequence[float], Sequence[float]], float] | None
try:
    from fluctara_engine import py_weighted_effectiveness_mean
except ImportError:
    _rust_weighted_mean = None
else:
    _rust_weighted_mean = py_weighted_effectiveness_mean


class ScoreSource(StrEnum):
    """The recording path of a score, without asserting device validation.

    Attributes
    ----------
    USER_RATING
        Subjective caller rating; value user_rating.
        Type: str.
    SESSION_EVS
        Supplied completion EVS reward with session reference; value session_evs.
        Type: str.
    """

    USER_RATING = "user_rating"
    SESSION_EVS = "session_evs"


@dataclass(frozen=True)
class ScoreObservation:
    """A bounded score with recording time and optional originating session.

    SESSION_EVS identifies a supplied session EVS divided by 100. Neither source
    establishes physiological change, treatment efficacy or causality.

    Attributes
    ----------
    key : str
        Canonical goal or retained protocol key for the source-specific score series.
    score : float
        Finite score on 0–1; meaning follows the recording source.
    source : ScoreSource
        USER_RATING or supplied SESSION_EVS recording path.
    recorded_at : str
        Recording timestamp text, generated in UTC ISO 8601 by the service; this constructor
        does not validate timestamp syntax.
    source_ref : str | None
        Original supplied session identifier, required for SESSION_EVS.

    Raises
    ------
    ValueError
        Source is unknown, score is nonfinite/outside 0–1, or SESSION_EVS lacks a reference.
    """

    key: str
    score: float
    source: ScoreSource
    recorded_at: str
    source_ref: str | None = None

    def __post_init__(self) -> None:
        """Refuse unclassified, nonfinite or unlinked session-score observations."""
        object.__setattr__(self, "source", ScoreSource(self.source))
        if not math.isfinite(self.score) or not 0.0 <= self.score <= 1.0:
            raise ValueError("Score must be finite and between 0 and 1")
        if self.source == ScoreSource.SESSION_EVS and not self.source_ref:
            raise ValueError("Session EVS observations require a session reference")


def mean_score(scores: list[float]) -> float | None:
    """Return the arithmetic mean of supplied scores, or unknown for no scores.

    The optional native kernel receives equal weights. It implements the same
    arithmetic calculation; this aggregate is not an effectiveness predictor.

    Parameters
    ----------
    scores : list[float]
        Finite supplied scores on 0–1 from one selected source; provenance filtering belongs
        to the caller.

    Returns
    -------
    float | None
        Arithmetic equal-weight mean; None for an empty series. Optional Rust execution
        preserves this aggregate contract, not causal efficacy.
    """
    if not scores:
        return None
    if _rust_weighted_mean is not None:
        return float(_rust_weighted_mean(scores, [1.0] * len(scores)))
    return sum(scores) / len(scores)
