# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Init
"""Wellness values, trends, fixed-weight scores, recommendations and insights per account."""

from __future__ import annotations

from fluctara.wellnessai.suite import (
    PersonalizedRecommendation,
    PredictionResult,
    PredictionType,
    RecommendationType,
    RiskAssessment,
    RiskLevel,
    WellnessAI,
    WellnessDataPoint,
)

__all__ = [
    "WellnessAI",
    "PredictionType",
    "RiskLevel",
    "RecommendationType",
    "WellnessDataPoint",
    "PredictionResult",
    "RiskAssessment",
    "PersonalizedRecommendation",
]
