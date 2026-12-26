# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Plan check of the paid features
"""Refuse a paid feature to an account whose plan does not include it.

:func:`require_plan` runs before every HTTP route and looks the route up in
:data:`fluctara.platform.paid_routes.PAID_ROUTES`. The sockets ask :func:`plan_frame`
after they have authenticated. Both read the tier from the same resolution as listening
admission: a paid period, an operator grant or the Enterprise allowlist.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection, Request

from fluctara.api.v1.billing import _get_engine
from fluctara.api.v1.commerce_unavailable import MEMBERSHIP_UNAVAILABLE, unavailable
from fluctara.api.v1.deps import get_current_user_id
from fluctara.billing.listening_policy import listening_policy
from fluctara.billing.subscriptions import BillingProviderError
from fluctara.middleware.auth import enterprise_allowlisted
from fluctara.platform.membership import PLAN_FEATURES, Tier, get_limits
from fluctara.platform.paid_routes import paid_feature


def account_tier(user_id: str) -> Tier:
    """Return the tier an account has now.

    Parameters
    ----------
    user_id : str
        Authenticated account.

    Returns
    -------
    Tier
        Highest tier of the paid period, the grant and the Enterprise allowlist.

    Raises
    ------
    HTTPException
        Status 503 when the payment provider cannot say; an unknown answer is not Free.
    """
    try:
        policy = listening_policy(
            _get_engine(), user_id, enterprise_allowlisted=enterprise_allowlisted(user_id)
        )
    except BillingProviderError as exc:
        raise unavailable(MEMBERSHIP_UNAVAILABLE, exc, surface="plan check") from exc
    return Tier[policy.tier]


def plan_refusal(feature: str, tier: Tier) -> dict[str, str] | None:
    """Describe why a tier may not use a feature, or return None when it may.

    Parameters
    ----------
    feature : str
        Identifier in :data:`~fluctara.platform.membership.PLAN_FEATURES`.
    tier : Tier
        Tier of the caller.

    Returns
    -------
    dict[str, str] | None
        Stable code, feature, lowest plan and a sentence for the person.
    """
    item = PLAN_FEATURES[feature]
    if tier >= item.minimum:
        return None
    return {
        "code": "membership_required",
        "feature": feature,
        "minimum_tier": item.minimum.name,
        "message": (
            f"{item.title} is part of the {item.minimum.name.title()} plan. "
            "What you have stored stays yours to read, export and delete."
        ),
    }


async def require_plan(connection: HTTPConnection) -> None:
    """Answer 402 before a paid route runs for an account without the plan.

    Parameters
    ----------
    connection : HTTPConnection
        Routed request or socket. A socket passes: it is refused with a readable frame
        after it has authenticated (:func:`plan_frame`).

    Raises
    ------
    HTTPException
        Status 402 with the feature and its lowest plan, or 503 when the tier is unknown.
    """
    if connection.scope["type"] != "http":
        return
    feature = paid_feature(connection.scope["method"], connection.scope["path"])
    if feature is None:
        return
    user_id = get_current_user_id(Request(connection.scope))
    refusal = plan_refusal(feature, await run_in_threadpool(account_tier, user_id))
    if refusal is not None:
        raise HTTPException(402, detail=refusal, headers={"Cache-Control": "no-store"})


def visible_since(user_id: Annotated[str, Depends(get_current_user_id)]) -> datetime | None:
    """Return the start of the history that the plan of an account shows.

    The window hides older entries of a list. It never deletes them, and exports, single
    entries and deletion ignore it. When the plan cannot be confirmed the list is complete:
    an outage at the payment provider does not take a person's own entries away.

    Parameters
    ----------
    user_id : str
        Authenticated account.

    Returns
    -------
    datetime | None
        Aware UTC moment, or None when everything is shown.
    """
    try:
        days = get_limits(account_tier(user_id)).history_days
    except HTTPException:
        return None
    return None if days is None else datetime.now(UTC) - timedelta(days=days)


def within_window(entries: list[dict[str, Any]], since: datetime | None) -> list[dict[str, Any]]:
    """Leave out the entries of a list that started before the window of the plan.

    Parameters
    ----------
    entries : list[dict[str, Any]]
        Records with an ISO time under ``started_at``.
    since : datetime | None
        Start of the window from :func:`visible_since`.

    Returns
    -------
    list[dict[str, Any]]
        The same records in the same order. One without a readable time stays.
    """

    def shown(entry: dict[str, Any]) -> bool:
        """Compare one record with the start of the window."""
        try:
            return since is None or datetime.fromisoformat(entry["started_at"]) >= since
        except KeyError, TypeError, ValueError:
            return True

    return [entry for entry in entries if shown(entry)]


def refusal_frame(decide: Callable[[], dict[str, str] | None]) -> dict[str, str] | None:
    """Turn a decision about a plan into the error frame of a socket.

    Parameters
    ----------
    decide : Callable[[], dict[str, str] | None]
        Reads the plan and returns a refusal like :func:`plan_refusal`.

    Returns
    -------
    dict[str, str] | None
        Frame with the reason, ``membership_unavailable`` when the plan cannot be
        confirmed, or None when nothing is refused.
    """
    try:
        refusal = decide()
    except HTTPException:
        return {"type": "error", "code": "membership_unavailable", "msg": MEMBERSHIP_UNAVAILABLE}
    if refusal is None:
        return None
    message = refusal.pop("message")
    return {"type": "error", **refusal, "msg": message}


async def plan_frame(socket: HTTPConnection, user_id: str) -> dict[str, str] | None:
    """Return the error frame that refuses a paid socket, or None when it may go on.

    Parameters
    ----------
    socket : HTTPConnection
        Routed socket, whose route is in the table of paid routes.
    user_id : str
        Account that authenticated the socket.

    Returns
    -------
    dict[str, str] | None
        ``membership_required`` with the feature and its lowest plan, or
        ``membership_unavailable`` when the tier is unknown.
    """
    feature = paid_feature("WS", socket.scope["path"])
    if feature is None:
        return None
    return await run_in_threadpool(
        refusal_frame, lambda: plan_refusal(feature, account_tier(user_id))
    )
