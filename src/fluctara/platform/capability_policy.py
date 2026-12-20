# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Current-rights capability decisions
"""Separate commercial catalogue eligibility from existing operation admission."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from fluctara.platform.membership import FEATURE_GATES, Tier

POLICY_VERSION = "current-rights.v1"

# Only aliases present in the audited catalogue participate in this migration.
CATALOGUE_ALIASES = MappingProxyType(
    {key: "catalogue." + key.replace(":", ".").replace("_", "-") for key in FEATURE_GATES}
)
CATALOGUE_MINIMUMS = MappingProxyType(
    {canonical: FEATURE_GATES[legacy] for legacy, canonical in CATALOGUE_ALIASES.items()}
)
OPERATION_REQUIREMENTS = MappingProxyType(
    {
        "listening.stream.start": ("listening-admission", "stream-qualification"),
        "listening.local.start": ("listening-admission", "local-renderer-qualification"),
        "studio.generator.render": (
            "request-validation",
            "renderer-qualification",
            "resource-quota",
        ),
        "purchase.programme.download": ("asset-specific-purchase", "download-token-validation"),
        "model.lif.workspace": ("account-authentication", "model-validation", "simulation-budget"),
        "insight.progress.overview": ("account-authentication", "recorded-progress-provenance"),
        "insight.findings.workspace": (
            "account-authentication",
            "exact-owned-evidence-source",
            "finding-revision-compare-and-set",
            "bounded-owner-reporting",
        ),
        "practice.arsis.workspace": (
            "account-authentication",
            "editorial-provenance",
            "listening-admission",
        ),
        "practice.ssgf.workspace": (
            "account-authentication",
            "compiled-geometry-availability",
            "geometry-work-budget",
        ),
        "practice.sleep.journal": (
            "account-authentication",
            "reported-record-provenance",
            "record-lifecycle-validation",
        ),
    }
)


@dataclass(frozen=True)
class CapabilityDecision:
    """One policy result; an allow never replaces required operation checks.

    Attributes
    ----------
    capability : str
        Canonical descriptive identifier, or the unrecognised requested value.
    effect : Literal['allow', 'deny', 'unavailable']
        Allow, deny or unavailable in the stated scope.
    reason : str
        Stable machine-readable explanation.
    scope : Literal['catalogue', 'operation', 'unknown']
        Catalogue eligibility or a registered operation's commercial boundary.
    minimum_tier : str | None
        Existing catalogue threshold, absent for non-catalogue decisions.
    requirements : tuple[str, ...]
        Independent checks still required at the actual operation entry point.
    """

    capability: str
    effect: Literal["allow", "deny", "unavailable"]
    reason: str
    scope: Literal["catalogue", "operation", "unknown"]
    minimum_tier: str | None = None
    requirements: tuple[str, ...] = ()


def decide_capability(capability: str, tier: Tier | None) -> CapabilityDecision:
    """Resolve only registered identifiers using server-derived membership.

    Parameters
    ----------
    capability : str
        Exact canonical ID or an explicitly registered legacy catalogue alias.
    tier : Tier | None
        Verified caller membership; None represents unresolved membership.

    Returns
    -------
    CapabilityDecision
        Unknown IDs deny. Unresolved catalogue membership is unavailable.
        Existing raw Studio access and listening admission remain with their
        current owners; purchased assets always need asset-specific evidence.
    """
    canonical = CATALOGUE_ALIASES.get(capability, capability)
    minimum = CATALOGUE_MINIMUMS.get(canonical)
    if minimum is not None:
        if tier is None:
            return CapabilityDecision(
                canonical, "unavailable", "membership_unavailable", "catalogue", minimum.name
            )
        eligible = tier >= minimum
        return CapabilityDecision(
            canonical,
            "allow" if eligible else "deny",
            "catalogue_eligible" if eligible else "membership_required",
            "catalogue",
            minimum.name,
        )
    requirements = OPERATION_REQUIREMENTS.get(canonical)
    if requirements is None:
        return CapabilityDecision(canonical, "deny", "unknown_capability", "unknown")
    if canonical == "purchase.programme.download":
        return CapabilityDecision(
            canonical,
            "unavailable",
            "asset_context_required",
            "operation",
            requirements=requirements,
        )
    return CapabilityDecision(
        canonical, "allow", "existing_operation_policy", "operation", requirements=requirements
    )
