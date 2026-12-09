# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Accessibility Substitution Atlas
"""Load and resolve the server-held accessibility substitution atlas."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from importlib.resources import files
from pathlib import Path

from .substitution_contracts import (
    AccessibilitySubstitutionAtlas,
    AccessibilitySubstitutionRecipe,
    RecipeLifecycle,
    ReviewState,
)


class SubstitutionAtlasError(ValueError):
    """The requested recipe is absent, unapproved, or outside its review window."""

    def __init__(self, code: str, detail: str) -> None:
        """Carry the machine-readable ``code`` and the human-readable ``detail``."""
        super().__init__(detail)
        self.code = code


def _load_packaged_atlas(filename: str) -> AccessibilitySubstitutionAtlas:
    """Read, validate, and authenticate one packaged substitution atlas JSON file."""

    resource = files("fluctara.personalization").joinpath(filename)
    try:
        payload = resource.read_text(encoding="utf-8")
    except FileNotFoundError:
        payload = (Path(__file__).with_name(resource.name)).read_text(encoding="utf-8")
    return AccessibilitySubstitutionAtlas.model_validate_json(payload)


@lru_cache(maxsize=1)
def load_accessibility_substitution_atlas() -> AccessibilitySubstitutionAtlas:
    """Load and authenticate the packaged v1 substitution atlas snapshot."""

    return _load_packaged_atlas("substitution_atlas_v1.json")


@lru_cache(maxsize=1)
def load_accessibility_substitution_atlas_v2() -> AccessibilitySubstitutionAtlas:
    """Load and authenticate the packaged v2 cross-modal substitution atlas snapshot."""

    return _load_packaged_atlas("substitution_atlas_v2.json")


def resolve_accessibility_substitution_recipe(
    atlas: AccessibilitySubstitutionAtlas,
    recipe_id: str,
    at: datetime,
) -> AccessibilitySubstitutionRecipe:
    """Resolve one active recipe under current atlas and recipe moderation."""

    if at.tzinfo is None or at.utcoffset() is None:
        raise SubstitutionAtlasError("substitution_time_invalid", "resolution time lacks an offset")
    instant = at.astimezone(UTC)
    if atlas.review.state is not ReviewState.APPROVED:
        raise SubstitutionAtlasError(
            "substitution_atlas_unapproved",
            "the substitution atlas is not approved for compilation",
        )
    if not atlas.review.reviewed_at <= instant < atlas.review.expires_at:
        raise SubstitutionAtlasError(
            "substitution_atlas_review_stale",
            "the substitution atlas review is not current",
        )
    recipe = next((item for item in atlas.recipes if item.recipe_id == recipe_id), None)
    if recipe is None:
        raise SubstitutionAtlasError(
            "substitution_recipe_unknown",
            "the candidate references an unknown substitution recipe",
        )
    if (
        recipe.lifecycle is not RecipeLifecycle.ACTIVE
        or recipe.review.state is not ReviewState.APPROVED
    ):
        raise SubstitutionAtlasError(
            "substitution_recipe_unapproved",
            "the substitution recipe is not active and approved",
        )
    if not recipe.review.reviewed_at <= instant < recipe.review.expires_at:
        raise SubstitutionAtlasError(
            "substitution_recipe_review_stale",
            "the substitution recipe review is not current",
        )
    return recipe


__all__ = [
    "SubstitutionAtlasError",
    "load_accessibility_substitution_atlas",
    "load_accessibility_substitution_atlas_v2",
    "resolve_accessibility_substitution_recipe",
]
