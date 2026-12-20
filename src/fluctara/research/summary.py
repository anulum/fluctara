# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research metric summary
"""Descriptive summary of one study metric, shared by the in-memory suite and the ORM store."""

from __future__ import annotations

from collections.abc import Sequence
from statistics import fmean, stdev
from typing import Any


def summarise_metric(values: Sequence[float], participants: int) -> dict[str, Any]:
    """Summarise one metric's recorded values.

    Parameters
    ----------
    values : Sequence[float]
        Every recorded value of the metric in the study; at least one.
    participants : int
        The number of distinct participants those values belong to.

    Returns
    -------
    dict[str, Any]
        ``count``, ``participants``, ``mean``, the sample standard deviation ``std`` (``None`` for a
        single value, where it is undefined), ``min`` and ``max``; the floats rounded to 4 places.

    Notes
    -----
    ``statistics.StatisticsError`` — If ``values`` is empty (a metric with no value
    has no summary).
    """
    return {
        "count": len(values),
        "participants": participants,
        "mean": round(fmean(values), 4),
        "std": round(stdev(values), 4) if len(values) > 1 else None,
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }
