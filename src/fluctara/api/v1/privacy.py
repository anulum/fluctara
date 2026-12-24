# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy
"""Owner-scoped consent, processing and cross-store data-subject rights API."""

from __future__ import annotations

import threading
import uuid
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from fluctara.api.v1.deps import get_current_user_id
from fluctara.config import rights_db_path
from fluctara.db.deps import Session, get_db
from fluctara.db.models import Profile
from fluctara.privacy.adapters import build_default_adapters
from fluctara.privacy.admissions import choice_admissions
from fluctara.privacy.cleanup_recovery import ERASED_PURPOSES, CleanupUnavailable, consent_change
from fluctara.privacy.consent_cleanup import CleanupFailed, run_cleanup
from fluctara.privacy.orm_store import ORMPrivacyStore
from fluctara.privacy.registry import (
    PURPOSES,
    RETENTION_PROFILES,
    ProcessingAction,
    generate_privacy_copy,
    notice_version_for,
    registry_projection,
)
from fluctara.privacy.rights import (
    ArtifactRehydrationError,
    ProcessingDecision,
    ProcessingGate,
    RightsCoordinator,
    RightsJobStore,
    RightsOperation,
)
from fluctara.privacy.score_retention import score_write
from fluctara.privacy.suite import AnonymizationLevel

router = APIRouter(prefix="/api/v1/privacy", tags=["privacy"])

_store_lock = threading.Lock()
_rights_store: RightsJobStore | None = None
_rights_store_path: str | None = None


def get_rights_store() -> RightsJobStore:
    """Return the process authority, rotating only when test/config path changes."""
    global _rights_store, _rights_store_path
    path = rights_db_path()
    with _store_lock:
        if _rights_store is None or _rights_store_path != path:
            if _rights_store is not None:
                _rights_store.close()
            _rights_store = RightsJobStore(path)
            _rights_store_path = path
        return _rights_store


def reset_rights_store() -> None:
    """Close the lazy authority; intended for isolated app/test lifecycles."""
    global _rights_store, _rights_store_path
    with _store_lock:
        if _rights_store is not None:
            _rights_store.close()
        _rights_store = None
        _rights_store_path = None


def _legacy_engine(db: Session = Depends(get_db)) -> ORMPrivacyStore:
    return ORMPrivacyStore(db=db)


def get_rights_coordinator(
    db: Session = Depends(get_db),
    store: RightsJobStore = Depends(get_rights_store),
) -> RightsCoordinator:
    """Build the complete current rights coordinator for one database session."""
    return RightsCoordinator(store, build_default_adapters(db, store))


class ConsentRequest(BaseModel):
    purpose: str
    granted: bool
    notice_version: str | None = None
    policy_region: Literal["unknown", "ch", "eea", "uk", "us-ca", "other"] = "unknown"
    source: Literal["user.explicit_choice", "browser.gpc"] = "user.explicit_choice"
    duration_days: int = Field(365, ge=1, le=365)


class RestrictionRequest(BaseModel):
    """Request body for creating or clearing a processing restriction."""

    purpose: str = "*"
    kind: Literal["restriction", "objection"]
    active: bool = True


class ProcessingCheckRequest(BaseModel):
    """Request body for evaluating whether processing is currently permitted."""

    purpose: str
    notice_version: str | None = None
    action: ProcessingAction


class RightsJobRequest(BaseModel):
    """Request body for starting a privacy-rights operation."""

    operation: RightsOperation
    idempotency_key: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    )


class ProfileRectificationRequest(BaseModel):
    """Request body for rectifying stored profile fields."""

    idempotency_key: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    )
    birth_date: str | None = Field(None, max_length=10)
    birth_time: str | None = Field(None, max_length=8)
    birth_lat: float | None = Field(None, ge=-90, le=90)
    birth_lon: float | None = Field(None, ge=-180, le=180)
    iaf_hz: float | None = Field(None, ge=4, le=20)
    chronotype: str | None = Field(None, max_length=32)
    dosha: str | None = Field(None, max_length=32)
    experience_level: str | None = Field(None, max_length=32)
    sound_sensitivity: float | None = Field(None, ge=0, le=1)
    has_epilepsy: bool | None = None
    has_pacemaker: bool | None = None
    has_heart_condition: bool | None = None
    is_pregnant: bool | None = None
    has_psychiatric_condition: bool | None = None


class AnonymizeRequest(BaseModel):
    record: dict[str, Any]
    level: str = "pseudonymized"


def _require_purpose(purpose: str) -> str:
    if purpose not in PURPOSES:
        raise HTTPException(422, "Unknown purpose identifier")
    return purpose


def _decide(
    user_id: str, purpose: str, action: ProcessingAction, store: RightsJobStore
) -> tuple[ProcessingDecision, str | None]:
    """Return the decision on one purpose and the reason of its refusal, if any.

    The request is entered in the admission register first and stays there until it ends,
    so a later withdrawal erases only after it. While such an erasure runs, an allowed
    decision is refused with the reason ``choice_changed``.
    """
    admitted = choice_admissions.admit(user_id, purpose)
    decision = ProcessingGate(store).check(
        user_id,
        purpose,
        notice_version_for(purpose),
        action,
        requested_subject_id=user_id,
    )
    if not decision.allowed:
        return decision, decision.reason
    return decision, None if admitted else "choice_changed"


def require_processing_allowed(
    user_id: str,
    purpose: str,
    action: ProcessingAction,
    store: RightsJobStore,
) -> None:
    """Reject an optional personal-data action unless CTX-RIGHTS allows it."""
    decision, refusal = _decide(user_id, purpose, action, store)
    if refusal is not None:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "privacy_choice_required",
                "purpose": purpose,
                "reason": refusal,
                "registry_version": decision.registry_version,
                "notice_version": notice_version_for(purpose),
            },
        )


def require_biometric_choice(user_id: str) -> None:
    """Refuse to receive biometric values unless ``PUR-BIOMETRIC`` allows collection.

    ``PUR-BIOMETRIC`` is an explicit grant in the purpose registry, so every route that takes
    heart, brain or other body readings calls this first; the refusal is the shared 403
    ``privacy_choice_required`` answer carrying the gate's coded reason (for example
    ``missing_grant``, ``withdrawn``, ``expired``, ``restricted``, or ``objected``).
    """
    require_processing_allowed(
        user_id, "PUR-BIOMETRIC", ProcessingAction.COLLECT, get_rights_store()
    )


def biometric_choice_refusal_reason(user_id: str) -> str | None:
    """Return the ``ProcessingGate`` denial reason for ``PUR-BIOMETRIC``, or ``None`` when allowed.

    Parameters
    ----------
    user_id : str
        Authenticated account identifier requesting biometric collection.

    Returns
    -------
    str | None
        ``None`` when ``PUR-BIOMETRIC`` allows ``ProcessingAction.COLLECT``; otherwise the
        coded denial reason from :class:`~fluctara.privacy.rights.ProcessingGate` (for example
        ``"missing_grant"``, ``"withdrawn"``, ``"expired"``, ``"restricted"``, or ``"objected"``),
        or ``"choice_changed"`` while the erasure of an earlier withdrawal still runs.
    """
    return _decide(user_id, "PUR-BIOMETRIC", ProcessingAction.COLLECT, get_rights_store())[1]


def biometric_choice_given(user_id: str) -> bool:
    """Say whether ``PUR-BIOMETRIC`` allows collecting ``user_id``'s biometric values.

    The same decision as :func:`require_biometric_choice`, as a yes or no for callers that
    have no request to refuse, such as a signed provider webhook deciding whether it may keep
    the readings it delivered for an account.
    """
    return biometric_choice_refusal_reason(user_id) is None


def device_choice_refusal_reason(user_id: str) -> str | None:
    """Return the ``ProcessingGate`` denial reason for ``PUR-DEVICE``, or ``None`` when allowed.

    Parameters
    ----------
    user_id : str
        Authenticated account identifier requesting physical-device collection.

    Returns
    -------
    str | None
        ``None`` when ``PUR-DEVICE`` allows ``ProcessingAction.COLLECT``; otherwise the
        coded denial reason from :class:`~fluctara.privacy.rights.ProcessingGate` (for example
        ``"missing_grant"``, ``"withdrawn"``, ``"expired"``, ``"restricted"``, or ``"objected"``),
        or ``"choice_changed"`` while the erasure of an earlier withdrawal still runs.
    """
    return _decide(user_id, "PUR-DEVICE", ProcessingAction.COLLECT, get_rights_store())[1]


def device_choice_given(user_id: str) -> bool:
    """Say whether ``PUR-DEVICE`` allows connecting physical hardware for ``user_id``.

    Parameters
    ----------
    user_id : str
        Authenticated account identifier requesting physical-device collection.

    Returns
    -------
    bool
        ``True`` when ``PUR-DEVICE`` is actively granted and unrestricted for
        ``ProcessingAction.COLLECT``.
    """
    return device_choice_refusal_reason(user_id) is None


def _consent_expiry(duration_days: int) -> str:
    return (datetime.now(UTC) + timedelta(days=duration_days)).isoformat()


def run_owned_job(
    user_id: str,
    job_id: str,
    coordinator: RightsCoordinator,
) -> Any:
    """Execute or replay an authenticated rights job with stable HTTP errors."""
    job = coordinator.store.get_job(user_id, job_id)
    if job is None:
        raise HTTPException(404, "Rights job not found")
    if job["operation"] in {RightsOperation.ACCESS, RightsOperation.PORTABILITY}:
        from fluctara.privacy.cleanup_reads import unavailable

        if unavailable(user_id, ERASED_PURPOSES):
            raise CleanupUnavailable()
    try:
        outcome = coordinator.run_job(user_id, job_id)
    except ArtifactRehydrationError as exc:
        raise HTTPException(409, "Completed export no longer matches its original digest") from exc
    if outcome is None:
        raise HTTPException(409, "Rights job is already running")
    return {"receipt": outcome.receipt, "artifacts": outcome.artifacts}


@router.get("/registry")
async def rights_registry() -> Any:
    """Return the supported privacy-rights operations and their execution contracts."""
    return registry_projection()


@router.get("/privacy-copy")
async def privacy_copy() -> Any:
    """Return the public privacy notice and current policy identifiers."""
    return generate_privacy_copy()


def _cleanup_choice(purpose: str, user_id: str, db: Session, store: RightsJobStore) -> None:
    """Retry the applicable cleanup even when an earlier request recorded the denial.

    Requests that the choice had already admitted are waited for, and what they have stored
    meanwhile is erased as well.
    """
    if purpose not in ERASED_PURPOSES:
        return

    def cognitive() -> int:
        """Erase assessments under the cognitive choice."""
        from fluctara.clinical.cognitive_results import forget_cognitive_results

        return forget_cognitive_results(user_id, db)

    def rest() -> int:
        """Stop physical devices connected through the HTTP API."""
        from fluctara.api.v1.devices import disconnect_physical_devices

        return disconnect_physical_devices(user_id)

    def socket() -> int:
        """Stop physical devices connected through sockets."""
        from fluctara.ws.devices import disconnect_physical_devices

        return disconnect_physical_devices(user_id)

    def clean() -> dict[str, int]:
        """Run every erasure of the purpose once."""
        if purpose == "PUR-BIOMETRIC":
            from fluctara.privacy.biometric_retention import forget_biometric_data

            return forget_biometric_data(user_id, db)
        if purpose == "PUR-COGNITIVE":
            return run_cleanup([("cognitive_results", cognitive)], db)
        return run_cleanup([("devices.http", rest), ("devices.websocket", socket)], db)

    try:
        choice_admissions.erase(user_id, purpose, clean)
        store.finish_cleanup(user_id, purpose)
    except CleanupFailed:
        raise CleanupUnavailable() from None


@router.post("/consent")
def record_consent(
    req: ConsentRequest,
    user_id: str = Depends(get_current_user_id),
    store: RightsJobStore = Depends(get_rights_store),
    db: Session = Depends(get_db),
) -> Any:
    """Record one authenticated consent decision; refusing biometric or cognitive data erases it."""
    purpose = _require_purpose(req.purpose)
    definition = PURPOSES[purpose]
    notice_version = definition.notice_version if req.notice_version is None else req.notice_version
    if notice_version != definition.notice_version:
        raise HTTPException(409, "Consent notice version is stale")
    if not definition.optional:
        raise HTTPException(422, "This purpose is not governed by an optional consent choice")
    if req.source == "browser.gpc":
        if req.granted:
            raise HTTPException(422, "Global Privacy Control cannot grant a purpose")
        if purpose not in {"PUR-ANALYTICS", "PUR-TELEMETRY"}:
            raise HTTPException(
                422,
                "Global Privacy Control applies only to analytics or telemetry",
            )
    retention = RETENTION_PROFILES[definition.retention_profile]
    if req.granted and not retention.approved:
        raise HTTPException(409, "Purpose is unavailable until its retention profile is approved")
    with consent_change(store, user_id, purpose):
        if (
            req.granted
            and purpose in ERASED_PURPOSES
            and purpose in store.pending_purposes(user_id)
        ):
            _cleanup_choice(purpose, user_id, db, store)
        store.record_grant(
            user_id,
            purpose,
            notice_version,
            granted=req.granted,
            erase_on_denial=purpose in ERASED_PURPOSES,
            decision_code=("deny.gpc" if req.source == "browser.gpc" else "user.choice"),
            policy_region=req.policy_region,
            decision_source=req.source,
            expires_at=_consent_expiry(req.duration_days),
        )
        if not req.granted:
            _cleanup_choice(purpose, user_id, db, store)
        return next(
            choice for choice in store.latest_grants(user_id) if choice["purpose_id"] == purpose
        )


@router.get("/consent")
async def get_consents(
    user_id: str = Depends(get_current_user_id),
    store: RightsJobStore = Depends(get_rights_store),
) -> Any:
    """List the authenticated subject's current consent records."""
    return store.latest_grants(user_id)


@router.post("/consent/withdraw/{purpose}")
def withdraw_consent(
    purpose: str,
    user_id: str = Depends(get_current_user_id),
    store: RightsJobStore = Depends(get_rights_store),
    db: Session = Depends(get_db),
) -> Any:
    """Withdraw one authenticated consent record.

    Repeat requests retry cleanup. Only a new withdrawal returns ``withdrawn=true``.

    Withdrawing ``PUR-BIOMETRIC`` also runs every forgetter declared in
    :mod:`fluctara.privacy.biometric_retention` (passport measured anchors, a heart-derived
    resonance rate, fNIRS sessions and trainings, the optimiser's Q-table and monitoring
    samples), as ``RET-BIOMETRIC`` requires. Withdrawing ``PUR-COGNITIVE`` deletes the stored
    cognitive assessment results (``RET-COGNITIVE``).
    """
    purpose = _require_purpose(purpose)
    with consent_change(store, user_id, purpose):
        current = {choice["purpose_id"]: choice for choice in store.latest_grants(user_id)}
        withdrawn = bool(current.get(purpose, {}).get("granted"))
        if withdrawn:
            current_choice = current[purpose]
            store.record_grant(
                user_id,
                purpose,
                notice_version_for(purpose),
                granted=False,
                erase_on_denial=purpose in ERASED_PURPOSES,
                decision_code="user.withdrawal",
                policy_region=str(current_choice["policy_region"]),
                decision_source="user.withdrawal",
                expires_at=_consent_expiry(365),
            )
        elif purpose in ERASED_PURPOSES:
            store.repeat_cleanup(user_id, purpose)
        _cleanup_choice(purpose, user_id, db, store)
        return {"withdrawn": withdrawn}


@router.post("/restrictions")
async def set_restriction(
    req: RestrictionRequest,
    user_id: str = Depends(get_current_user_id),
    store: RightsJobStore = Depends(get_rights_store),
) -> Any:
    """Create or clear a processing restriction for the authenticated subject."""
    if req.purpose != "*":
        _require_purpose(req.purpose)
    restriction_id = store.set_restriction(
        user_id,
        req.purpose,
        req.kind,
        active=req.active,
        decision_code="user.rights_request",
    )
    return {"restriction_id": restriction_id, "active": req.active}


@router.post("/processing/check")
async def check_processing(
    req: ProcessingCheckRequest,
    user_id: str = Depends(get_current_user_id),
    store: RightsJobStore = Depends(get_rights_store),
) -> Any:
    """Evaluate whether the requested processing purpose is allowed."""
    return asdict(
        ProcessingGate(store).check(
            user_id,
            req.purpose,
            notice_version_for(req.purpose) if req.notice_version is None else req.notice_version,
            req.action,
            requested_subject_id=user_id,
        )
    )


@router.post("/rights/jobs")
def create_rights_job(
    req: RightsJobRequest,
    user_id: str = Depends(get_current_user_id),
    coordinator: RightsCoordinator = Depends(get_rights_coordinator),
) -> Any:
    """Create a durable privacy-rights job for the authenticated subject."""
    if req.operation not in {
        RightsOperation.ACCESS,
        RightsOperation.PORTABILITY,
        RightsOperation.ERASURE,
    }:
        raise HTTPException(
            422,
            "Use the dedicated consent, restriction, or rectification endpoint; "
            "operator rights operations are not public",
        )
    job = coordinator.create_job(user_id, req.operation, req.idempotency_key)
    return job


@router.get("/rights/jobs/{job_id}")
async def get_rights_job(
    job_id: str,
    user_id: str = Depends(get_current_user_id),
    store: RightsJobStore = Depends(get_rights_store),
) -> Any:
    """Return one privacy-rights job owned by the authenticated subject."""
    job = store.get_job(user_id, job_id)
    if job is None:
        raise HTTPException(404, "Rights job not found")
    return job


@router.post("/rights/jobs/{job_id}/run")
def run_rights_job(
    job_id: str,
    user_id: str = Depends(get_current_user_id),
    coordinator: RightsCoordinator = Depends(get_rights_coordinator),
) -> Any:
    """Execute one pending privacy-rights job."""
    return run_owned_job(user_id, job_id, coordinator)


@router.get("/rights/jobs/{job_id}/receipt")
async def get_rights_receipt(
    job_id: str,
    user_id: str = Depends(get_current_user_id),
    store: RightsJobStore = Depends(get_rights_store),
) -> Any:
    """Return the immutable receipt for a completed privacy-rights job."""
    receipt = store.receipt(user_id, job_id)
    if receipt is None:
        raise HTTPException(404, "Rights receipt not found")
    return receipt


@router.get("/export")
def export_data(
    idempotency_key: str | None = Query(
        None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    ),
    user_id: str = Depends(get_current_user_id),
    coordinator: RightsCoordinator = Depends(get_rights_coordinator),
) -> Any:
    """Create and execute a subject data-export job."""
    job = coordinator.create_job(
        user_id,
        RightsOperation.ACCESS,
        idempotency_key or f"access-{uuid.uuid4().hex}",
    )
    return {"job": job, **run_owned_job(user_id, job["job_id"], coordinator)}


@router.delete("/data")
def delete_data(
    idempotency_key: str = Query(
        ...,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    ),
    user_id: str = Depends(get_current_user_id),
    coordinator: RightsCoordinator = Depends(get_rights_coordinator),
) -> Any:
    """Create and execute a subject erasure job."""
    job = coordinator.create_job(user_id, RightsOperation.ERASURE, idempotency_key)
    return {"job": job, **run_owned_job(user_id, job["job_id"], coordinator)}


@router.patch("/rectification/profile")
def rectify_profile(
    req: ProfileRectificationRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
    coordinator: RightsCoordinator = Depends(get_rights_coordinator),
) -> Any:
    """Apply an authenticated profile rectification."""
    values = req.model_dump(exclude={"idempotency_key"}, exclude_unset=True)
    if not values:
        raise HTTPException(422, "At least one rectifiable profile field is required")
    non_nullable = {
        "has_epilepsy",
        "has_pacemaker",
        "has_heart_condition",
        "is_pregnant",
        "has_psychiatric_condition",
    }
    if any(values.get(field_name) is None for field_name in non_nullable & values.keys()):
        raise HTTPException(422, "Safety flags cannot be null")
    with score_write(user_id, values.get("iaf_hz") is not None):
        profile = db.scalar(select(Profile).where(Profile.user_id == user_id))
        if profile is None:
            raise HTTPException(404, "Profile not found")
        job = coordinator.create_job(
            user_id,
            RightsOperation.RECTIFICATION,
            req.idempotency_key,
        )
        before = {field_name: getattr(profile, field_name) for field_name in values}
        try:
            coordinator.store.record_rectification_evidence(
                user_id,
                job["job_id"],
                before,
                values,
            )
        except ValueError as exc:
            raise HTTPException(409, "Idempotency key is bound to another rectification") from exc
        for field_name, value in values.items():
            setattr(profile, field_name, value)
        try:
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {
            "job": job,
            "rectified_fields": sorted(values),
            **run_owned_job(user_id, job["job_id"], coordinator),
        }


@router.post("/anonymize")
def anonymize(
    req: AnonymizeRequest,
    eng: ORMPrivacyStore = Depends(_legacy_engine),
) -> Any:
    """Create and execute a subject anonymization job."""
    level = AnonymizationLevel(req.level)
    return eng.anonymize_record(req.record, level)


@router.get("/audit")
def audit_log(
    limit: int = Query(100, ge=1, le=1000),
    user_id: str = Depends(get_current_user_id),
    eng: ORMPrivacyStore = Depends(_legacy_engine),
) -> Any:
    """Return the authenticated subject's privacy audit history."""
    return [asdict(a) for a in eng.get_audit_log(user_id, limit)]


__all__ = [
    "get_rights_store",
    "get_rights_coordinator",
    "require_processing_allowed",
    "reset_rights_store",
    "router",
    "run_owned_job",
]
