# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Accessibility Substitution Selection
"""Validate, select, and explain reviewed accessibility substitutions."""

from __future__ import annotations

from datetime import datetime

from fluctara.contracts.protocol_package import ProtocolCompilationResult

from .constraint_contracts import ConstraintCandidate
from .substitution_atlas import (
    SubstitutionAtlasError,
    resolve_accessibility_substitution_recipe,
)
from .substitution_contracts import (
    AccessibilitySubstitutionAtlas,
    AccessibilitySubstitutionRecipe,
    SubstitutionDecision,
)


class SubstitutionBindingError(ValueError):
    """A candidate cannot truthfully bind the requested reviewed recipe."""


_COMPATIBLE_PREFERENCES: dict[str, frozenset[str]] = {
    "visual": frozenset({"visual"}),
    "tactile": frozenset({"tactile"}),
    "text": frozenset({"text"}),
    "audio": frozenset({"audio"}),
    "bone_conduction": frozenset({"bone_conduction", "audio"}),
    "monaural": frozenset({"monaural", "audio"}),
    "gentle": frozenset({"gentle", "audio", "monaural"}),
}


def _preference_permits(preference: object, recipe_preference: str) -> bool:
    if not isinstance(preference, str):
        return False
    allowed = _COMPATIBLE_PREFERENCES.get(preference)
    return allowed is not None and recipe_preference in allowed


_BINDING_MESSAGES = {
    "substitution_source_mismatch": "substitution recipe does not cover every replaced modality",
    "substitution_target_mismatch": "substitution recipe does not cover every target modality",
    "substitution_non_stimulatory_live_target": (
        "non-stimulatory substitution recipe cannot bind a live target modality"
    ),
    "substitution_target_tag_missing": "substitution candidate is missing a required target tag",
    "substitution_policy_mismatch": (
        "substitution recipe safety policy does not match the package"
    ),
}


def _live_modalities(candidate: ConstraintCandidate) -> set[str]:
    return {
        channel.modality_id
        for channel in candidate.package.ir_template.channels
        if channel.delivery_mode.value == "live_output"
    }


def _binding_reason_codes(
    candidate: ConstraintCandidate,
    recipes: tuple[AccessibilitySubstitutionRecipe, ...],
) -> list[str]:
    reasons: list[str] = []
    source_modalities = set(candidate.substitution_for)
    target_modalities = _live_modalities(candidate)
    target_tags = set(candidate.sensory_tags)
    recipe_sources = {item for recipe in recipes for item in recipe.source_modality_ids}
    recipe_targets = {item for recipe in recipes for item in recipe.target_modality_ids}
    required_tags = {item for recipe in recipes for item in recipe.required_target_tags}
    if not source_modalities <= recipe_sources:
        reasons.append("substitution_source_mismatch")
    if recipe_targets:
        if not target_modalities or not target_modalities <= recipe_targets:
            reasons.append("substitution_target_mismatch")
    elif target_modalities:
        reasons.append("substitution_non_stimulatory_live_target")
    if not required_tags <= target_tags:
        reasons.append("substitution_target_tag_missing")
    policy_digests = {
        reference.policy_digest.removeprefix("sha256:")
        for reference in candidate.package.ir_template.policy_refs
    }
    if any(recipe.safety_policy_sha256 not in policy_digests for recipe in recipes):
        reasons.append("substitution_policy_mismatch")
    return reasons


def select_substitution_recipes(
    atlas: AccessibilitySubstitutionAtlas,
    candidate: ConstraintCandidate,
    preference: object,
    at: datetime,
    contraindication_refs: tuple[str, ...],
) -> tuple[tuple[AccessibilitySubstitutionRecipe, ...], list[str]]:
    """Resolve one candidate's recipes and return deterministic rejection codes."""

    if not candidate.substitution_for:
        return (), []
    if preference in {None, "none"}:
        return (), ["substitution_not_requested"]
    recipes: list[AccessibilitySubstitutionRecipe] = []
    reasons: list[str] = []
    for recipe_id in candidate.substitution_recipe_ids:
        try:
            recipe = resolve_accessibility_substitution_recipe(atlas, recipe_id, at)
        except SubstitutionAtlasError as exc:
            reasons.append(exc.code)
            continue
        recipes.append(recipe)
    if reasons:
        return (), reasons
    selected = tuple(recipes)
    if any(
        not _preference_permits(preference, recipe.requested_preference.value)
        for recipe in selected
    ):
        reasons.append("substitution_preference_mismatch")
    reasons.extend(_binding_reason_codes(candidate, selected))
    contraindications = set(contraindication_refs)
    if any(contraindications & set(recipe.contraindication_refs) for recipe in selected):
        reasons.append("substitution_contraindication_conflict")
    return selected, reasons


def validate_candidate_substitution_binding(
    atlas: AccessibilitySubstitutionAtlas,
    candidate: ConstraintCandidate,
    at: datetime,
) -> None:
    """Fail registration unless every recipe is current and package-bound."""

    if not candidate.substitution_recipe_ids:
        return
    try:
        recipes = tuple(
            resolve_accessibility_substitution_recipe(atlas, recipe_id, at)
            for recipe_id in candidate.substitution_recipe_ids
        )
    except SubstitutionAtlasError as exc:
        raise SubstitutionBindingError(str(exc)) from None
    reasons = _binding_reason_codes(candidate, recipes)
    if reasons:
        reason = reasons[0]
        raise SubstitutionBindingError(_BINDING_MESSAGES[reason])


def build_substitution_decisions(
    atlas: AccessibilitySubstitutionAtlas,
    candidate: ConstraintCandidate,
    compilation: ProtocolCompilationResult,
    recipes: tuple[AccessibilitySubstitutionRecipe, ...],
) -> tuple[SubstitutionDecision, ...]:
    """Build complete non-equivalence disclosures for selected recipes."""

    target_modalities = tuple(
        sorted(
            {
                channel.modality_id
                for channel in compilation.ir.channels
                if channel.delivery_mode.value == "live_output"
            }
        )
    )
    return tuple(
        SubstitutionDecision(
            recipe_id=recipe.recipe_id,
            recipe_version=recipe.version,
            atlas_id=atlas.atlas_id,
            atlas_version=atlas.version,
            source_modality_ids=tuple(candidate.substitution_for),
            target_modality_ids=target_modalities,
            requested_preference=recipe.requested_preference,
            evidence_label=recipe.evidence_label,
            uncertainty=recipe.uncertainty,
            sensory_load=recipe.sensory_load,
            required_setup_ids=recipe.required_setup_ids,
            source_refs=recipe.source_refs,
            goal_preservation=recipe.goal_preservation,
            user_explanation=recipe.user_explanation,
        )
        for recipe in recipes
    )


__all__ = [
    "SubstitutionBindingError",
    "build_substitution_decisions",
    "select_substitution_recipes",
    "validate_candidate_substitution_binding",
]
