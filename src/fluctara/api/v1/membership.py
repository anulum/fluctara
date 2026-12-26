# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Membership
"""REST endpoints for membership tiers and feature gating."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from fluctara.api.v1.capability_policy import router as capability_router
from fluctara.api.v1.listening import router as listening_router
from fluctara.api.v1.membership_access import router as access_router
from fluctara.platform.membership import (
    Tier,
    check_feature,
    get_frontend_gates,
    get_public_limits,
    get_tier_info,
)
from fluctara.platform.paid_routes import check_api_path

router = APIRouter(prefix="/api/v1/membership", tags=["membership"])
router.include_router(listening_router)
router.include_router(access_router)
router.include_router(capability_router)


class PlanLimits(BaseModel):
    """Public plan caps. Null means no commercial cap, and for Enterprise none is listed."""

    model_config = ConfigDict(strict=True, extra="forbid")
    sessions_per_week: int | None
    max_duration_min: int | None
    device_integrations: int | None
    history_days: int | None


class IncludedFeature(BaseModel):
    """One item a plan adds to the plan below it."""

    feature: str
    title: str


class CataloguePlan(BaseModel):
    """A named tier with prices in major currency units and declared allowances.

    ``contact`` is set for a plan whose price and limits are agreed at that address.
    """

    tier: str
    level: int
    monthly: int | float
    yearly: int | float
    currency: str
    limits: PlanLimits
    features: list[IncludedFeature]
    contact: str | None


class PlanCatalogue(BaseModel):
    """Plans in ascending order of access level."""

    tiers: list[CataloguePlan]


class NamedLimits(PlanLimits):
    """Limits for a recognised plan with the caller's original tier spelling."""

    tier: str


class UnknownPlan(BaseModel):
    """Legacy lookup error returned with HTTP 200 for an unknown plan."""

    error: str


class UnknownTierDecision(BaseModel):
    """An unknown tier cannot match even an otherwise open catalogue entry."""

    allowed: Literal[False]
    reason: str


class FeatureGateMap(BaseModel):
    """Feature identifiers indexed by their published spelling."""

    gates: dict[str, str]


class FeatureDecision(BaseModel):
    """Catalogue comparison for a specific feature and supplied tier."""

    feature: str
    tier: str
    allowed: bool


class PathDecision(BaseModel):
    """Catalogue comparison for a decoded path and supplied tier."""

    path: str
    tier: str
    allowed: bool


@router.get("/tiers")
def list_tiers() -> PlanCatalogue:
    """List public plan prices and limits independently of current consumption."""
    return PlanCatalogue.model_validate({"tiers": get_tier_info()})


@router.get("/limits/{tier_name}")
def tier_limits(tier_name: str) -> NamedLimits | UnknownPlan:
    """Look up public caps by case-insensitive tier name, preserving the input spelling."""
    try:
        tier = Tier[tier_name.upper()]
    except KeyError:
        return UnknownPlan(error=f"Unknown tier: {tier_name}")
    return NamedLimits.model_validate({"tier": tier_name, **get_public_limits(tier)})


@router.get("/check/feature/{feature}")
def check_feature_access(feature: str, tier: str = "FREE") -> FeatureDecision | UnknownTierDecision:
    """Compare a supplied tier with a feature gate. Unlisted features are open."""
    try:
        t = Tier[tier.upper()]
    except KeyError:
        return UnknownTierDecision(allowed=False, reason=f"Unknown tier: {tier}")
    return FeatureDecision(feature=feature, tier=tier, allowed=check_feature(t, feature))


@router.get("/check/path")
def check_path_access(
    path: Annotated[
        str,
        Query(
            pattern=r"^/([^/\\%?#\s\x00-\x1f\x7f]+/)*[^/\\%?#\s\x00-\x1f\x7f]*$",
            description="Decoded absolute path without dot segments, query or fragment.",
        ),
    ],
    tier: str = "FREE",
    method: Annotated[
        Literal["GET", "POST", "PUT", "PATCH", "DELETE", "WS"] | None,
        Query(description="Method to compare. Omit it to ask for every method of the path."),
    ] = None,
) -> PathDecision | UnknownTierDecision:
    """Compare a path with the paid routes. Use /access for the signed-in account."""
    if {".", ".."}.intersection(path.split("/")):
        raise HTTPException(status_code=422, detail="Path contains a dot segment")
    try:
        t = Tier[tier.upper()]
    except KeyError:
        return UnknownTierDecision(allowed=False, reason=f"Unknown tier: {tier}")
    return PathDecision(path=path, tier=tier, allowed=check_api_path(t, path, method))


@router.get("/gates")
def frontend_gates() -> FeatureGateMap:
    """Map each listed feature identifier to its minimum lower-case tier."""
    return FeatureGateMap(gates=get_frontend_gates())
