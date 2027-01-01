# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Listening entitlement resolution
"""Resolve listening rights from subscriptions and independent operator grants."""

from __future__ import annotations

import re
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

# Check the wire fields before fromisoformat can carry 24:00 or an offset of
# 60 minutes into the next hour or day. The parser still validates the calendar.
_TRIAL_END = re.compile(
    r"\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?"
    r"(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)",
    re.ASCII,
)


@dataclass(frozen=True)
class ListeningPolicy:
    """An account's listening limits and the latest expiry of an offline lease."""

    tier: str
    max_duration_s: int
    sessions_per_week: int | None
    offline_allowed: bool
    valid_until: str | None


def _running_until(record: dict[str, Any], end: str, now: datetime) -> str | None:
    """Return when a plan with this period end stops, or ``None`` when it has stopped."""
    try:
        expiry = datetime.fromisoformat(end.replace("Z", "+00:00"))
        if expiry.tzinfo is None:
            raise ValueError("Unzoned expiry")
    except (ValueError, AttributeError) as exc:
        raise BillingProviderError("Membership expiry is unavailable") from exc
    if expiry > now:
        return end
    # Only a paid renewal can be waiting for the next period. A trial ends on time.
    if record["status"] != "active" or record.get("renews") is not True:
        return None
    expiry += RENEWAL_GRACE
    return expiry.isoformat() if expiry > now else None


def _active(record: dict[str, Any] | None, now: datetime) -> tuple[Tier, str | None]:
    if not record or record.get("status") not in {"active", "trialing", "canceled", "cancelled"}:
        return Tier.FREE, None
    end = record.get("current_period_end")
    if record["status"] == "trialing" and (
        not isinstance(end, str) or _TRIAL_END.fullmatch(end) is None
    ):
        raise BillingProviderError("Membership expiry is unavailable")
    if end:
        end = _running_until(record, end, now)
        if end is None:
            return Tier.FREE, None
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
    """Resolve subscription and grant rights without treating provider errors as Free.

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
