# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Listening entitlement resolution
"""Resolve listening rights from payment and independent operator grants."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from fluctara.billing.subscriptions import BillingProviderError
from fluctara.platform.membership import Tier, get_limits

if TYPE_CHECKING:
    from fluctara.billing.subscriptions import SubscriptionBilling

#: A membership that renews keeps its plan so long after the end of the paid period, because
#: the provider names the next period only when it has charged for it.
RENEWAL_GRACE = timedelta(hours=1)


@dataclass(frozen=True)
class ListeningPolicy:
    """An account's current listening caps and paid offline validity boundary."""

    tier: str
    max_duration_s: int
    sessions_per_week: int | None
    offline_allowed: bool
    valid_until: str | None


def _active(record: dict[str, Any] | None, now: datetime) -> tuple[Tier, str | None]:
    if not record or record.get("status") not in {"active", "canceled", "cancelled"}:
        return Tier.FREE, None
    end = record.get("current_period_end")
    if end:
        try:
            expiry = datetime.fromisoformat(end.replace("Z", "+00:00"))
            if expiry.tzinfo is None:
                raise ValueError("Unzoned expiry")
        except (ValueError, AttributeError) as exc:
            raise BillingProviderError("Membership expiry is unavailable") from exc
        if expiry <= now:
            expiry += RENEWAL_GRACE
            if record.get("renews") is not True or expiry <= now:
                return Tier.FREE, None
            end = expiry.isoformat()
    elif record.get("source") != "granted_access":
        raise BillingProviderError("Membership period is unavailable")
    try:
        return Tier[str(record["tier"]).upper()], end or None
    except KeyError as exc:
        raise BillingProviderError("Membership needs an explicit legacy-plan mapping") from exc


def listening_policy(
    billing: SubscriptionBilling,
    user_id: str,
    *,
    enterprise_allowlisted: bool = False,
    now: datetime | None = None,
) -> ListeningPolicy:
    """Resolve effective paid/granted rights without treating provider errors as Free.

    Parameters
    ----------
    billing : SubscriptionBilling
        Configured payment and grant service.
    user_id : str
        Authenticated account identifier.
    enterprise_allowlisted : bool
        Existing server-owned enterprise allowlist decision, not client input.
    now : datetime | None
        Timezone-aware evaluation time; defaults to current UTC.

    Returns
    -------
    ListeningPolicy
        Highest unexpired entitlement and its verified offline boundary.

    Raises
    ------
    BillingProviderError
        Provider or ambiguous membership data prevents safe resolution.
    """
    current = now or datetime.now(UTC)
    if enterprise_allowlisted:
        tier, expiry = Tier.ENTERPRISE, None
    else:
        grant_tier, grant_end = _active(billing.get_access_grant(user_id), current)
        try:
            paid_tier, paid_end = _active(billing.get_subscription(user_id), current)
        except BillingProviderError:
            if grant_tier == Tier.FREE:
                raise
            paid_tier, paid_end = Tier.FREE, None
        if grant_tier >= paid_tier:
            tier, expiry = grant_tier, grant_end
        else:
            tier, expiry = paid_tier, paid_end
    limits = get_limits(tier)
    return ListeningPolicy(
        tier.name, limits.max_duration_min * 60, limits.sessions_per_week, tier != Tier.FREE, expiry
    )
