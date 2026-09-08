# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Membership
"""REST endpoints for membership tiers and feature gating."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from fluctara.api.v1.capability_policy import router as capability_router
from fluctara.api.v1.listening import router as listening_router
from fluctara.api.v1.membership_access import router as access_router
from fluctara.platform.membership import (
    Tier,
    check_api_path,
    check_feature,
    get_frontend_gates,
    get_limits,
    get_tier_info,
)

router = APIRouter(prefix="/api/v1/membership", tags=["membership"])
router.include_router(listening_router)
router.include_router(access_router)
router.include_router(capability_router)


@router.get("/tiers")
def list_tiers() -> Any:
    return {"tiers": get_tier_info()}


@router.get("/limits/{tier_name}")
def tier_limits(tier_name: str) -> Any:
    try:
        tier = Tier[tier_name.upper()]
    except KeyError:
        return {"error": f"Unknown tier: {tier_name}"}
    limits = get_limits(tier)
    return {
        "tier": tier_name,
        "sessions_per_week": limits.sessions_per_week,
        "max_duration_min": limits.max_duration_min,
        "device_integrations": limits.device_integrations,
        "history_days": limits.history_days,
        "expert_mode": limits.expert_mode,
    }


@router.get("/check/feature/{feature}")
def check_feature_access(feature: str, tier: str = "FREE") -> Any:
    try:
        t = Tier[tier.upper()]
    except KeyError:
        return {"allowed": False, "reason": f"Unknown tier: {tier}"}
    return {"feature": feature, "tier": tier, "allowed": check_feature(t, feature)}


@router.get("/check/path")
def check_path_access(path: str, tier: str = "FREE") -> Any:
    try:
        t = Tier[tier.upper()]
    except KeyError:
        return {"allowed": False, "reason": f"Unknown tier: {tier}"}
    return {"path": path, "tier": tier, "allowed": check_api_path(t, path)}


@router.get("/gates")
def frontend_gates() -> Any:
    return {"gates": get_frontend_gates()}
