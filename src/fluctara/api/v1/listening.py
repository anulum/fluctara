# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Listening admission API
"""Account-scoped listening policy, weekly usage, local-plan admission and offline leases.

``POST /offline-lease`` signs a lease that lets a paid account start a local plan while the
device is offline (see :mod:`fluctara.billing.offline_lease`); ``GET /offline-keys`` lists the
public keys a client pins to verify it. Refusals are fixed sentences.
"""

from __future__ import annotations

from datetime import UTC, datetime
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.billing import _get_engine
from fluctara.api.v1.deps import get_current_user_id
from fluctara.billing.listening_policy import ListeningPolicy, listening_policy
from fluctara.billing.listening_store import (
    ListeningAdmission,
    ListeningDenied,
    ListeningStore,
    ListeningUsage,
)
from fluctara.billing.offline_lease import (
    OfflineLeasePeriodEnded,
    OfflineLeaseUnavailable,
    issue_offline_lease,
    load_offline_lease_keyring,
    public_lease_keys,
)
from fluctara.billing.subscriptions import BillingProviderError
from fluctara.config import billing_db_path
from fluctara.contracts.offline_lease import OfflineLeaseKeys, SignedOfflineListeningLease
from fluctara.platform.membership import Tier

router = APIRouter(prefix="/listening", tags=["listening"])
_store_lock = Lock()

OFFLINE_LEASE_NOT_INCLUDED = "Current membership plan does not include offline session leases."
"""Refusal for a membership without offline listening."""
OFFLINE_LEASE_PERIOD_ENDED = "The membership period ends before an offline lease could start."
"""Refusal when the paid period is already over."""
OFFLINE_LEASE_UNAVAILABLE = "Offline lease signing is currently unavailable."
"""Refusal when no valid signing key is configured."""


class ListeningStatus(BaseModel):
    """Verified policy and free-start consumption, not HTTP request usage."""

    policy: ListeningPolicy
    usage: ListeningUsage


class AdmissionRequest(BaseModel):
    """One local-plan start intent; the server derives its membership limits."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    intent_id: str = Field(min_length=1, max_length=128)
    source_key: str = Field(pattern=r"^plan:[a-zA-Z0-9._-]+$", max_length=256)
    duration_s: float = Field(gt=0)


def get_listening_store(request: Request) -> ListeningStore:
    """Return the app-owned ledger using the existing billing database path."""
    with _store_lock:
        store: ListeningStore | None = getattr(request.app.state, "listening_store", None)
        if store is None:
            store = ListeningStore(billing_db_path())
            request.app.state.listening_store = store
        return store


def resolve_listening_policy(request: Request, user_id: str) -> ListeningPolicy:
    """Resolve caller rights; return service-unavailable instead of guessing Free."""
    try:
        return listening_policy(
            _get_engine(),
            user_id,
            enterprise_allowlisted=getattr(request.state, "tier", None) == "enterprise",
        )
    except BillingProviderError as exc:
        raise HTTPException(
            503, "Membership could not be verified; retry without starting audio"
        ) from exc


@router.get("", response_model=ListeningStatus)
def listening_status(
    request: Request, user_id: str = Depends(get_current_user_id)
) -> ListeningStatus:
    """Read the authenticated account's current policy and UTC-week allowance."""
    policy = resolve_listening_policy(request, user_id)
    usage = get_listening_store(request).usage(user_id, Tier[policy.tier], datetime.now(UTC))
    return ListeningStatus(policy=policy, usage=usage)


@router.post("/admissions", response_model=ListeningAdmission)
def admit_local_plan(
    body: AdmissionRequest,
    request: Request,
    user_id: str = Depends(get_current_user_id),
) -> ListeningAdmission:
    """Reserve one local start atomically before the client starts its audio engine."""
    policy = resolve_listening_policy(request, user_id)
    try:
        return get_listening_store(request).admit(
            user_id,
            body.intent_id,
            body.source_key,
            body.duration_s,
            Tier[policy.tier],
            datetime.now(UTC),
        )
    except ListeningDenied as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/admissions/{admission_id}/started")
def confirm_start(
    admission_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, bool]:
    """Confirm local output without a new quota check or another consumed start."""
    if not get_listening_store(request).start(admission_id, user_id):
        raise HTTPException(404, "Listening admission not found")
    return {"started": True}


@router.post("/admissions/{admission_id}/cancel")
def cancel_preparation(
    admission_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, bool]:
    """Refund only an unstarted preparation; started audio cannot release its slot."""
    return {"cancelled": get_listening_store(request).cancel(admission_id, user_id)}


@router.get("/offline-keys", response_model=OfflineLeaseKeys)
def offline_lease_keys() -> OfflineLeaseKeys:
    """List the public keys a client pins to verify offline leases."""
    try:
        return public_lease_keys(load_offline_lease_keyring())
    except OfflineLeaseUnavailable:
        raise HTTPException(503, OFFLINE_LEASE_UNAVAILABLE) from None


@router.post("/offline-lease", response_model=SignedOfflineListeningLease)
def offline_lease(
    request: Request,
    user_id: str = Depends(get_current_user_id),
) -> SignedOfflineListeningLease:
    """Sign an offline listening lease for the caller's paid membership."""
    policy = resolve_listening_policy(request, user_id)
    if not policy.offline_allowed:
        raise HTTPException(403, OFFLINE_LEASE_NOT_INCLUDED)
    try:
        return issue_offline_lease(policy, user_id, load_offline_lease_keyring())
    except OfflineLeasePeriodEnded:
        raise HTTPException(409, OFFLINE_LEASE_PERIOD_ENDED) from None
    except OfflineLeaseUnavailable:
        raise HTTPException(503, OFFLINE_LEASE_UNAVAILABLE) from None
