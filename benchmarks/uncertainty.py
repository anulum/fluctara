# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Uncertainty of repeated benchmark timings
"""State the uncertainty of a mean timing as the GUM asks for a Type A evaluation."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence

from scipy.special import stdtrit

COVERAGE_PROBABILITY = 0.95


def mean_uncertainty(samples: Sequence[float]) -> dict[str, float | int | None]:
    """Evaluate the mean of repeated timings and its expanded uncertainty.

    The standard uncertainty is the experimental standard deviation of the mean, and the
    coverage factor is the Student t quantile for one degree of freedom less than the number
    of samples (JCGM 100:2008, 4.2 and G.3). It describes how far repetition on the same host
    scatters. It covers neither differences between hosts nor a load that shifts every sample,
    and it assumes that the samples do not depend on each other.

    Parameters
    ----------
    samples : Sequence[float]
        Observed timings in one unit.

    Returns
    -------
    dict[str, float | int | None]
        Sample count, mean, standard uncertainty, coverage factor, coverage probability and
        expanded uncertainty in the unit of the samples. One sample shows no scatter, so its
        uncertainties and coverage factor are ``None``.

    Raises
    ------
    ValueError
        If there is no sample.
    """
    count = len(samples)
    if not count:
        raise ValueError("at least one sample is required")
    standard = factor = expanded = None
    if count > 1:
        standard = statistics.stdev(samples) / math.sqrt(count)
        factor = float(stdtrit(count - 1, (1 + COVERAGE_PROBABILITY) / 2))
        expanded = factor * standard
    return {
        "count": count,
        "mean": statistics.fmean(samples),
        "standard_uncertainty": standard,
        "coverage_factor": factor,
        "coverage_probability": COVERAGE_PROBABILITY,
        "expanded_uncertainty": expanded,
    }
