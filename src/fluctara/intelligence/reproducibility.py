# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Reproducibility coefficient — response consistency across sessions.

How consistently does a user respond to the same protocol?
Uses Intraclass Correlation Coefficient ICC(1,1) as proxy.

ICC(1,1) = (MSB - MSW) / (MSB + (k-1)×MSW)

where MSB = between-subject variance, MSW = within-subject variance.
For single user across sessions, this becomes coefficient of variation
inverted to a 0–1 scale.

High reproducibility (>0.8) = reliable responder.
Low (<0.4) = protocol needs rotation or user is non-responsive.
"""

from __future__ import annotations

import math


def compute_reproducibility(evs_scores: list[float]) -> float:
    """Compute reproducibility coefficient from repeated EVS scores.

    Returns value in [0, 1] where 1 = perfectly reproducible.
    Requires at least 3 scores.
    """
    if len(evs_scores) < 3:
        return 0.0

    mean = sum(evs_scores) / len(evs_scores)
    if mean < 1e-10:
        return 0.0

    variance = sum((s - mean) ** 2 for s in evs_scores) / (len(evs_scores) - 1)
    cv = math.sqrt(variance) / mean  # coefficient of variation

    # Invert CV to reproducibility: CV=0 → R=1, CV=1 → R=0
    return max(0.0, min(1.0, 1.0 - cv))


def classify_reproducibility(r: float) -> str:
    """Classify reproducibility level."""
    if r >= 0.8:
        return "excellent"
    if r >= 0.6:
        return "good"
    if r >= 0.4:
        return "moderate"
    if r >= 0.2:
        return "poor"
    return "unreliable"


def should_rotate_protocol(scores: list[float], threshold: float = 0.4) -> bool:
    """Recommend protocol rotation if reproducibility is below threshold."""
    return compute_reproducibility(scores) < threshold
