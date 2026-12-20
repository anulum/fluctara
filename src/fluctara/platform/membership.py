# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Membership
"""Membership tiers and feature gating.

Four tiers: FREE → PREMIUM (CHF 9.99/mo) → PRO (CHF 19.99/mo) → ENTERPRISE (custom).
Feature gates control tab access, API paths, and capabilities.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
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
    """

    sessions_per_week: int | None
    max_duration_min: int
    device_integrations: int | None
    history_days: int | None
    expert_mode: bool
    api_requests_per_hour: int


LIMITS: dict[Tier, TierLimits] = {
    Tier.FREE: TierLimits(3, 20, 0, 7, False, 60),
    Tier.PREMIUM: TierLimits(None, 60, 3, 90, True, 200),
    Tier.PRO: TierLimits(None, 120, None, None, True, 500),
    Tier.ENTERPRISE: TierLimits(999, 999, 999, 9999, True, 2000),
}

#: ISO 4217 currency of the membership catalogue; amounts are major units.
PRICING_CURRENCY = "chf"

PRICING: dict[Tier, tuple[float, float]] = {
    Tier.FREE: (0, 0),
    Tier.PREMIUM: (9.99, 99.99),
    Tier.PRO: (19.99, 199.99),
    Tier.ENTERPRISE: (0, 0),
}

# Feature → minimum tier required
FEATURE_GATES: dict[str, Tier] = {
    # Free tabs
    "tab:frequencies": Tier.FREE,
    "tab:modulation": Tier.FREE,
    "tab:safety": Tier.FREE,
    "tab:profile": Tier.FREE,
    "tab:evs": Tier.FREE,
    "tab:account": Tier.FREE,
    # Premium tabs
    "tab:brain-health": Tier.PREMIUM,
    "tab:ai-coach": Tier.PREMIUM,
    "tab:layers": Tier.PREMIUM,
    "tab:biofeedback": Tier.PREMIUM,
    "tab:analytics": Tier.PREMIUM,
    "tab:workflows": Tier.PREMIUM,
    # Pro tabs
    "tab:clinical": Tier.PRO,
    "tab:developer": Tier.PRO,
    "tab:webxr": Tier.PRO,
    # Features
    "expert_mode": Tier.PREMIUM,
    "device_integration": Tier.PREMIUM,
    "evs_streaming": Tier.PREMIUM,
    "evs_export": Tier.PRO,
    "clinical_protocols": Tier.PRO,
    "scpn_live_bridge": Tier.PRO,
    "voice_commands": Tier.PRO,
    "research_export": Tier.PRO,
    "white_label_sdk": Tier.ENTERPRISE,
    "hipaa_compliance": Tier.ENTERPRISE,
    "multi_tenant": Tier.ENTERPRISE,
}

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


def get_frontend_gates() -> dict[str, str]:
    """Return each gated feature's required tier as a lower-case name."""
    return {fid: tier.name.lower() for fid, tier in FEATURE_GATES.items()}


def get_tier_info() -> list[dict[str, Any]]:
    """Return declared plan prices and limits, not measured usage.

    Returns
    -------
    list[dict[str, Any]]
        Ordered tiers with monthly/yearly major-unit prices, ISO 4217 currency
        and declared limits, where None denotes no commercial cap. Catalogue
        presence does not enable checkout or demonstrate runtime enforcement.
    """
    return [
        {
            "tier": t.name.lower(),
            "level": t.value,
            "monthly": PRICING[t][0],
            "yearly": PRICING[t][1],
            "currency": PRICING_CURRENCY,
            "limits": {
                "sessions_per_week": LIMITS[t].sessions_per_week,
                "max_duration_min": LIMITS[t].max_duration_min,
                "device_integrations": LIMITS[t].device_integrations,
                "history_days": LIMITS[t].history_days,
                "expert_mode": LIMITS[t].expert_mode,
            },
        }
        for t in Tier
    ]


def parse_tier(value: str) -> Tier:
    """Return the tier named by ``value`` (any case); anything else is ``FREE``."""
    try:
        return Tier[value.upper()]
    except KeyError, AttributeError:
        return Tier.FREE
