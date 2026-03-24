# License: GNU AGPL v3 | Commercial licensing available
"""Personalization: frequency mapping from user profile, dosha, chronotype, IAF, safety."""

from fluctara.personalization.engine import PersonalizationEngine
from fluctara.personalization.research_params import EVIDENCE_PRESETS, ResearchParams

__all__ = ["EVIDENCE_PRESETS", "PersonalizationEngine", "ResearchParams"]
