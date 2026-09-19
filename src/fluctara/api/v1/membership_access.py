# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Caller membership catalogue projection
"""Project existing catalogue eligibility without asserting runtime readiness."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.listening import resolve_listening_policy
from fluctara.billing.listening_policy import ListeningPolicy
from fluctara.platform.membership import FEATURE_GATES, Tier

router = APIRouter(prefix="/access", tags=["membership"])


class FeatureEligibility(BaseModel):
    """Catalogue eligibility; not device qualification or execution admission."""

    feature: str = Field(description="Known membership catalogue identifier.")
    minimum_tier: str = Field(description="Existing catalogue's minimum tier.")
    eligible: bool = Field(description="Whether the caller's effective tier meets the minimum.")


class MembershipAccess(BaseModel):
    """Uncached caller projection with independently resolved listening limits."""

    schema_version: Literal["membership-access.v1"] = "membership-access.v1"
    user_id: str = Field(description="Authenticated subject; never a query parameter.")
    tier: str = Field(description="Effective paid, granted or allowlisted membership.")
    listening: ListeningPolicy = Field(description="Listening caps in seconds and UTC expiry.")
    features: dict[str, FeatureEligibility] = Field(description="Known catalogue decisions only.")


@router.get("", response_model=MembershipAccess)
def membership_access(
    request: Request, response: Response, user_id: str = Depends(get_current_user_id)
) -> MembershipAccess:
    """Read the caller's effective tier and existing catalogue eligibility.

    Parameters
    ----------
    request : Request
        Application and server-owned enterprise context.
    response : Response
        Receives the no-store cache directive for account-specific data.
    user_id : str
        Subject supplied by the authentication dependency.

    Returns
    -------
    MembershipAccess
        Uncached projection; does not qualify a provider or authorize actuation.

    Raises
    ------
    HTTPException
        Status 503 when the existing entitlement resolver cannot verify rights.
    """
    response.headers["Cache-Control"] = "no-store"
    policy = resolve_listening_policy(request, user_id)
    tier = Tier[policy.tier]
    return MembershipAccess(
        user_id=user_id,
        tier=policy.tier,
        listening=policy,
        features={
            feature: FeatureEligibility(
                feature=feature, minimum_tier=minimum.name, eligible=tier >= minimum
            )
            for feature, minimum in FEATURE_GATES.items()
        },
    )


@router.get("/features/{feature}", response_model=FeatureEligibility)
def feature_eligibility(
    feature: str,
    request: Request,
    response: Response,
    user_id: str = Depends(get_current_user_id),
) -> FeatureEligibility:
    """Read one caller-derived decision, refusing unknown catalogue identifiers.

    Parameters
    ----------
    feature : str
        Exact identifier in the existing membership catalogue.
    request : Request
        Server-owned caller context.
    response : Response
        Receives the no-store directive.
    user_id : str
        Authenticated subject.

    Returns
    -------
    FeatureEligibility
        Same entry as the complete access projection.

    Raises
    ------
    HTTPException
        Status 404 for unknown identifiers, or 503 for unresolved membership.
    """
    response.headers["Cache-Control"] = "no-store"
    if feature not in FEATURE_GATES:
        raise HTTPException(404, "Unknown membership feature")
    return membership_access(request, response, user_id).features[feature]
