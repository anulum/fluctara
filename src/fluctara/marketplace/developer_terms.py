# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Marketplace Developer Terms
"""Marketplace developer verification and revenue-share terms.

A developer's tier decides two things that carry trust or money: the public
``verified`` mark and the revenue share. A publisher may ask for a tier, but only an
operator grants one. Every grant is recorded on the developer with the operator id,
the time, the tier it replaced and the terms it set.

A record holds ``tier``, ``verified``, ``revenue_share_pct``, ``requested_tier`` and
``tier_grants`` (oldest first). Records written before this rule carry whatever tier
was asked for; they keep it, and :func:`needs_operator_review` lists them so an
operator decides. Nothing is downgraded silently.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

BASE_TIER = "free"
"""Tier every new developer starts in, whatever it asked for."""

TIER_REVENUE_SHARE_PCT: dict[str, float] = {"free": 70.0, "verified": 80.0, "premium": 85.0}
"""Revenue share (percent to the developer) of each grantable tier."""


class UnknownDeveloperTierError(ValueError):
    """Raised for a tier that is not one of :data:`TIER_REVENUE_SHARE_PCT`."""


def require_known_tier(tier: str) -> str:
    """Return ``tier`` if it is a known tier.

    Parameters
    ----------
    tier : str
        Access level requested or granted.

    Returns
    -------
    str
        Validated name of the access tier.

    Raises
    ------
    UnknownDeveloperTierError
        If it is not.
    """
    if tier not in TIER_REVENUE_SHARE_PCT:
        allowed = ", ".join(sorted(TIER_REVENUE_SHARE_PCT))
        raise UnknownDeveloperTierError(
            f"unknown developer tier {tier!r}; expected one of {allowed}"
        )
    return tier


def requested_terms(requested_tier: str) -> dict[str, Any]:
    """Return the terms of a newly registered developer.

    The developer starts unverified at the base tier and base share; the tier it
    asked for is kept as ``requested_tier`` for an operator to decide on.

    Parameters
    ----------
    requested_tier : str
        Subscription level selected by the caller.

    Returns
    -------
    dict[str, Any]
        Terms for the requested access level.

    Notes
    -----
    ``UnknownDeveloperTierError`` — If ``requested_tier`` is not a known tier.
    """
    return {
        "tier": BASE_TIER,
        "verified": False,
        "revenue_share_pct": TIER_REVENUE_SHARE_PCT[BASE_TIER],
        "requested_tier": require_known_tier(requested_tier),
        "tier_grants": [],
    }


def grant_terms(record: dict[str, Any], tier: str, operator_id: str) -> dict[str, Any]:
    """Apply an operator's grant of ``tier`` to a developer ``record`` and audit it.

    Sets ``tier``, ``verified`` and ``revenue_share_pct`` from the granted tier and
    appends an entry with the operator id, the UTC time, the previous tier and the new
    terms to ``tier_grants``. The record is changed in place and returned.

    Parameters
    ----------
    record : dict[str, Any]
        Account record to which the grant applies.
    tier : str
        Access level requested or granted.
    operator_id : str
        Operator authorising the grant.

    Returns
    -------
    dict[str, Any]
        Terms associated with the authorised grant.

    Raises
    ------
    ValueError
        If ``operator_id`` is empty or blank.

    Notes
    -----
    ``UnknownDeveloperTierError`` — If ``tier`` is not a known tier.
    """
    require_known_tier(tier)
    if not operator_id.strip():
        raise ValueError("a tier grant needs the granting operator's id")
    verified = tier != BASE_TIER
    share = TIER_REVENUE_SHARE_PCT[tier]
    grants = list(record.get("tier_grants") or [])
    grants.append(
        {
            "tier": tier,
            "verified": verified,
            "revenue_share_pct": share,
            "previous_tier": record.get("tier", BASE_TIER),
            "granted_by": operator_id,
            "granted_at": datetime.now(UTC).isoformat(),
        }
    )
    record["tier"] = tier
    record["verified"] = verified
    record["revenue_share_pct"] = share
    record["tier_grants"] = grants
    return record


def needs_operator_review(record: dict[str, Any]) -> bool:
    """Return whether a developer's tier still awaits an operator decision.

    True for a developer that asked for more than the base tier, and for a record
    written before this rule that holds a tier above the base one, until an operator
    has granted a tier.
    """
    if record.get("tier_grants"):
        return False
    held = str(record.get("tier", BASE_TIER))
    requested = str(record.get("requested_tier", BASE_TIER))
    return held != BASE_TIER or requested != BASE_TIER
