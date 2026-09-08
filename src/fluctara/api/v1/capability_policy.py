# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Caller capability policy API
"""Read uncached policy decisions without accepting client-supplied membership."""

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.listening import resolve_listening_policy
from fluctara.billing.listening_policy import ListeningPolicy
from fluctara.platform.capability_policy import (
    CATALOGUE_ALIASES,
    CATALOGUE_MINIMUMS,
    OPERATION_REQUIREMENTS,
    CapabilityDecision,
    decide_capability,
)
from fluctara.platform.capability_rollout import CapabilityRollout, resolve_rollout
from fluctara.platform.membership import Tier

router = APIRouter(prefix="/capabilities", tags=["membership"])


class CapabilityProjection(BaseModel):
    """Short-lived caller decisions; operation owners remain authoritative."""

    schema_version: Literal["capability-projection.v1"] = "capability-projection.v1"
    user_id: str = Field(
        description="Authenticated subject, used to reject late account responses."
    )
    rollout: CapabilityRollout = Field(
        description="Active policy and unchanged acquired-rights baseline."
    )
    listening: ListeningPolicy = Field(description="Existing grant-aware listening rights.")
    verified_at: datetime = Field(description="UTC server observation time.")
    refresh_after: datetime = Field(
        description="Latest time to refresh this display-only projection."
    )
    catalogue_aliases: dict[str, str] = Field(
        description="Explicit legacy-to-canonical catalogue IDs."
    )
    decisions: dict[str, CapabilityDecision] = Field(
        description="Canonical IDs, never arbitrary path prefixes."
    )


@router.get("", response_model=CapabilityProjection)
def capability_projection(
    request: Request, response: Response, user_id: str = Depends(get_current_user_id)
) -> CapabilityProjection:
    """Read current caller rights and policy selection without persistent caching.

    Parameters
    ----------
    request : Request
        Server-owned caller context.
    response : Response
        Receives a no-store cache directive.
    user_id : str
        Authenticated subject.

    Returns
    -------
    CapabilityProjection
        Canonical decisions whose freshness is bounded by membership expiry,
        scheduled activation and sixty seconds, whichever arrives first.

    Raises
    ------
    HTTPException
        Status 503 for unresolved membership or invalid rollout configuration.
    """
    response.headers["Cache-Control"] = "no-store"
    now = datetime.now(UTC)
    try:
        rollout = resolve_rollout(os.environ, now)
    except ValueError as exc:
        raise HTTPException(
            503, "Capability policy is unavailable", headers={"Cache-Control": "no-store"}
        ) from exc
    try:
        listening = resolve_listening_policy(request, user_id)
    except HTTPException as exc:
        raise HTTPException(
            exc.status_code, exc.detail, headers={"Cache-Control": "no-store"}
        ) from exc
    deadline = now + timedelta(seconds=60)
    for boundary in (listening.valid_until, rollout.effective_at):
        if boundary is not None:
            instant = datetime.fromisoformat(boundary.replace("Z", "+00:00"))
            if now < instant < deadline:
                deadline = instant
    tier = Tier[listening.tier]
    return CapabilityProjection(
        user_id=user_id,
        rollout=rollout,
        listening=listening,
        verified_at=now,
        refresh_after=deadline,
        catalogue_aliases=dict(CATALOGUE_ALIASES),
        decisions={
            key: decide_capability(key, tier)
            for key in (*CATALOGUE_MINIMUMS, *OPERATION_REQUIREMENTS)
        },
    )


@router.get("/{capability}", response_model=CapabilityDecision)
def capability_decision(
    capability: str,
    request: Request,
    response: Response,
    user_id: str = Depends(get_current_user_id),
) -> CapabilityDecision:
    """Resolve one catalogue or operation decision for the authenticated caller.

    Parameters
    ----------
    capability : str
        Exact canonical ID or registered legacy alias.
    request : Request
        Server-owned caller context.
    response : Response
        Receives the no-store directive, including unavailable decisions.
    user_id : str
        Authenticated subject, never selected by a query parameter.

    Returns
    -------
    CapabilityDecision
        Policy result with independent operation requirements. Provider failure
        yields unavailable catalogue membership; unknown IDs always deny.

    Notes
    -----
    Authentication is enforced by the dependency before policy resolution.
    An unresolved membership produces an unavailable catalogue decision; the
    listening resolver currently reports provider failures as HTTP 503.
    """
    response.headers["Cache-Control"] = "no-store"
    unresolved = decide_capability(capability, None)
    if unresolved.scope == "unknown":
        return unresolved
    try:
        rollout = resolve_rollout(os.environ, datetime.now(UTC))
    except ValueError:
        return replace(unresolved, effect="unavailable", reason="policy_unavailable")
    response.headers["X-Capability-Policy"] = rollout.policy_version
    if unresolved.scope != "catalogue":
        return unresolved
    try:
        policy = resolve_listening_policy(request, user_id)
    except HTTPException:
        return unresolved
    return decide_capability(capability, Tier[policy.tier])
