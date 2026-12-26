# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Membership
"""Membership tiers, their limits and the features each plan adds.

Four tiers: FREE → PREMIUM (CHF 9.99/mo) → PRO (CHF 19.99/mo) → ENTERPRISE (by agreement).
:data:`PLAN_FEATURES` holds exactly what the published table of plans names, so a plan
cannot promise a feature that does not exist.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum
from types import MappingProxyType
from typing import Any


class Tier(IntEnum):
    """Membership tiers, ordered: a higher tier includes every lower one."""

    FREE = 0
    PREMIUM = 1
    PRO = 2
    ENTERPRISE = 3


@dataclass(frozen=True)
class TierLimits:
    """Declared commercial limits, independent of runtime safety and capacity.

    ``None`` means no commercial cap, not an exemption from safety checks.
    ``history_days`` describes the visible history window, not data deletion.
    The Enterprise duration is the longest start the listening admission takes; the plan
    itself is agreed case by case and :func:`get_tier_info` lists no figure for it.
    """

    sessions_per_week: int | None
    max_duration_min: int
    device_integrations: int | None
    history_days: int | None
    api_requests_per_hour: int


LIMITS: dict[Tier, TierLimits] = {
    Tier.FREE: TierLimits(3, 20, 0, 7, 60),
    Tier.PREMIUM: TierLimits(None, 60, 3, 90, 200),
    Tier.PRO: TierLimits(None, 120, None, None, 500),
    Tier.ENTERPRISE: TierLimits(None, 999, None, None, 2000),
}

#: Where the terms of a plan without a listed price are agreed.
AGREEMENT_CONTACT = "protoscience@anulum.li"

#: ISO 4217 currency of the membership catalogue; amounts are major units.
PRICING_CURRENCY = "chf"

PRICING: dict[Tier, tuple[float, float]] = {
    Tier.FREE: (0, 0),
    Tier.PREMIUM: (9.99, 99.99),
    Tier.PRO: (19.99, 199.99),
    Tier.ENTERPRISE: (0, 0),
}


@dataclass(frozen=True)
class PlanFeature:
    """One item of the published table of plans.

    Attributes
    ----------
    title : str
        Name a person reads, at the start of a sentence.
    minimum : Tier
        Lowest plan that includes the item.
    """

    title: str
    minimum: Tier


#: Every item the published table of plans names, by its stable identifier. An idea without
#: working code does not belong here: the table is a promise to people who pay for it.
PLAN_FEATURES: Mapping[str, PlanFeature] = MappingProxyType(
    {
        "tab:frequencies": PlanFeature("Core frequency control", Tier.FREE),
        "tab:modulation": PlanFeature("Modulation control", Tier.FREE),
        "tab:safety": PlanFeature("Safety control", Tier.FREE),
        "tab:evs": PlanFeature("Lab EVS control", Tier.FREE),
        "device_integration": PlanFeature("Device integration", Tier.PREMIUM),
        "tab:analytics": PlanFeature("Analytics", Tier.PREMIUM),
        "tab:biofeedback": PlanFeature("Biofeedback", Tier.PREMIUM),
        "tab:cymatics": PlanFeature("Cymatics", Tier.PREMIUM),
        "scpn_live_bridge": PlanFeature("The SCPN workspace", Tier.PRO),
        "tab:ssgf": PlanFeature("The SSGF workspace", Tier.PRO),
        "research_export": PlanFeature("Research export", Tier.PRO),
    }
)

#: Feature identifier → lowest plan, read from :data:`PLAN_FEATURES`.
FEATURE_GATES: dict[str, Tier] = {key: item.minimum for key, item in PLAN_FEATURES.items()}

# API path prefix → minimum tier (longest-prefix match)
API_GATES: dict[str, Tier] = {
    "/api/v1": Tier.FREE,
    "/api/v2": Tier.FREE,
    "/api/v3/evs": Tier.FREE,
    "/api/v3/onboarding": Tier.FREE,
    "/api/v3/coach": Tier.PREMIUM,
    "/api/v3/community": Tier.PREMIUM,
    "/api/v3/analytics": Tier.PREMIUM,
    "/api/v3/cymatics": Tier.PREMIUM,
    "/api/v3/scpn": Tier.PRO,
    "/api/v3/ssgf": Tier.PRO,
    "/api/v3/clinical": Tier.PRO,
    "/api/v3/webxr": Tier.PRO,
    "/api/v3/research": Tier.PRO,
    "/api/v3/voice": Tier.PRO,
    "/api/v3/ai-voice": Tier.PRO,
    "/api/v3/sdk": Tier.ENTERPRISE,
    "/api/v3/enterprise": Tier.ENTERPRISE,
}


def can_access(user_tier: Tier, required: Tier) -> bool:
    """Whether ``user_tier`` reaches ``required``."""
    return user_tier >= required


def check_feature(user_tier: Tier, feature_id: str) -> bool:
    """Whether the tier may use the feature; a feature without a gate is open to all."""
    required = FEATURE_GATES.get(feature_id)
    if required is None:
        return True
    return user_tier >= required


def check_api_path(user_tier: Tier, path: str) -> bool:
    """Longest-prefix match against API gates."""
    best_match = ""
    best_tier = Tier.FREE
    for prefix, tier in API_GATES.items():
        if path.startswith(prefix) and len(prefix) > len(best_match):
            best_match = prefix
            best_tier = tier
    return user_tier >= best_tier


def get_limits(tier: Tier) -> TierLimits:
    """Return the declared limits of one tier without measuring consumption.

    Parameters
    ----------
    tier : Tier
        Canonical membership tier.

    Returns
    -------
    TierLimits
        Immutable caps; None denotes unlimited commercial allowance.
    """
    return LIMITS[tier]


def get_public_limits(tier: Tier) -> dict[str, int | None]:
    """Return the limits a plan is offered with, which Enterprise has none of.

    Parameters
    ----------
    tier : Tier
        Canonical membership tier.

    Returns
    -------
    dict[str, int | None]
        Sessions a week, minutes a session, device integrations and days of visible
        history; None denotes no commercial cap.
    """
    limits = LIMITS[tier]
    return {
        "sessions_per_week": limits.sessions_per_week,
        "max_duration_min": None if tier is Tier.ENTERPRISE else limits.max_duration_min,
        "device_integrations": limits.device_integrations,
        "history_days": limits.history_days,
    }


def get_frontend_gates() -> dict[str, str]:
    """Return each gated feature's required tier as a lower-case name."""
    return {fid: tier.name.lower() for fid, tier in FEATURE_GATES.items()}


def get_tier_info() -> list[dict[str, Any]]:
    """Return declared plan prices and limits, not measured usage.

    Returns
    -------
    list[dict[str, Any]]
        Ordered tiers with monthly/yearly major-unit prices, ISO 4217 currency,
        declared limits and the features each tier adds to the one below it. None
        denotes no commercial cap. A tier with ``contact`` has no listed price or
        limits: they are agreed at that address. Catalogue presence does not enable
        checkout.
    """
    return [
        {
            "tier": t.name.lower(),
            "level": t.value,
            "monthly": PRICING[t][0],
            "yearly": PRICING[t][1],
            "currency": PRICING_CURRENCY,
            "limits": get_public_limits(t),
            "features": [
                {"feature": key, "title": item.title}
                for key, item in PLAN_FEATURES.items()
                if item.minimum == t
            ],
            "contact": AGREEMENT_CONTACT if t is Tier.ENTERPRISE else None,
        }
        for t in Tier
    ]


def parse_tier(value: str) -> Tier:
    """Return the tier named by ``value`` (any case); anything else is ``FREE``."""
    try:
        return Tier[value.upper()]
    except KeyError, AttributeError:
        return Tier.FREE
