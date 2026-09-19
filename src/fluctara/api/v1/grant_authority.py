# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operator product-grant lifecycle
"""Preview, apply and read back account-bound lifetime product grants."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from fluctara.api.v1.auth import _audit_event
from fluctara.api.v1.billing import _get_engine
from fluctara.api.v1.deps import require_operator
from fluctara.billing.access_grants import (
    grant_from_record,
    grant_is_expired,
    load_configured_grants,
    normalise_email,
)
from fluctara.billing.grant_authority_store import (
    GrantAction,
    GrantAuthorityStore,
    GrantConflict,
)
from fluctara.platform.user_store_provider import get_user_store

router = APIRouter(prefix="/api/v1/operations/grants", tags=["operations"])


def _verified_operator(request: Request) -> str:
    """Require a live operator role backed by a verified account identity."""
    operator_id = require_operator(request)
    user = get_user_store().get_user(operator_id)
    if user is None or not user.email_verified_at:
        raise HTTPException(403, "Verified operator identity required")
    return operator_id


OperatorId = Annotated[str, Depends(_verified_operator)]


class GrantIntent(BaseModel):
    """A bounded lifetime grant change for one verified account."""

    target_user_id: str = Field(min_length=1, max_length=128)
    action: Literal["apply", "revoke"]
    tier: Literal["PREMIUM", "PRO", "ENTERPRISE"] | None = None
    reason: str = Field(min_length=3, max_length=200)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        """Keep durable operator rationale printable and non-empty."""
        cleaned = value.strip()
        if len(cleaned) < 3 or any(ord(char) < 32 or ord(char) == 127 for char in cleaned):
            raise ValueError("Reason must contain printable text")
        return cleaned


class GrantApplication(GrantIntent):
    """A preview-bound action with a caller-selected idempotency key."""

    preview_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{16,128}$")


def _store() -> GrantAuthorityStore:
    """Bind operator mutations to the same billing database as entitlement reads."""
    return GrantAuthorityStore(_get_engine()._store)


def _snapshot(intent: GrantIntent, operator_id: str) -> tuple[str, str, dict[str, str | None]]:
    """Return a fingerprint and current verified identity without exposing email."""
    if intent.target_user_id == operator_id:
        raise HTTPException(403, "An operator cannot change their own grant")
    if intent.action == "apply" and intent.tier is None:
        raise HTTPException(422, "Applying a grant requires a tier")
    if intent.action == "revoke" and intent.tier is not None:
        raise HTTPException(422, "Revoking a grant must not specify a tier")
    users = get_user_store()
    user = users.get_user(intent.target_user_id)
    if (
        user is None
        or not user.email_verified_at
        or users.has_grant_suspension(intent.target_user_id)
    ):
        raise HTTPException(409, "Target account is not currently verified for grant changes")
    email = normalise_email(user.email)
    if email is None:
        raise HTTPException(409, "Target account has no canonical email")
    configured = load_configured_grants().get(email)
    if intent.action == "revoke" and configured is not None:
        raise HTTPException(409, "Remove the configured grant source before revocation")
    if (
        intent.action == "apply"
        and configured is not None
        and (
            configured.tier != intent.tier
            or configured.reason != intent.reason
            or configured.expires_at is not None
        )
    ):
        raise HTTPException(409, "Configured grant terms conflict with the requested grant")
    grant_store = _store()
    if intent.action == "apply" and grant_store.is_retired(email):
        raise HTTPException(409, "Address was retired by an identity transfer")
    current = grant_store.read_grant(email)
    revocation = grant_store.read_revocation(email)
    if current is not None and current["bound_user_id"] not in (None, user.id):
        raise HTTPException(409, "Grant is bound to a different account")
    if (
        intent.action == "apply"
        and current is not None
        and (
            current["tier"] != intent.tier
            or current["reason"] != intent.reason
            or current["expires_at"] is not None
        )
    ):
        raise HTTPException(409, "Existing grant terms differ")
    state = {
        "target_user_id": user.id,
        "email": email,
        "email_verified_at": user.email_verified_at,
        "security_epoch": str(users.session_epoch(user.id)),
        "action": intent.action,
        "tier": intent.tier,
        "reason": intent.reason,
        "configured_tier": configured.tier if configured else None,
        "configured_reason": configured.reason if configured else None,
        "current_tier": str(current["tier"]) if current else None,
        "current_reason": str(current["reason"]) if current else None,
        "current_created_at": str(current["created_at"]) if current else None,
        "current_binding": str(current["bound_user_id"]) if current else None,
        "revocation_operation": str(revocation["operation_id"]) if revocation else None,
    }
    fingerprint = hashlib.sha256(
        json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return fingerprint, email, state


def _result(receipt: dict[str, object], *, replayed: bool) -> dict[str, object]:
    """Project the durable receipt with current account-bound entitlement truth."""
    user_id = str(receipt["target_user_id"])
    user = get_user_store().get_user(user_id)
    email = str(receipt["email"])
    current = _store().read_grant(email)
    try:
        parsed_grant = grant_from_record(current) if current is not None else None
    except ValueError:
        parsed_grant = None
    bound = current is not None and current["bound_user_id"] == user_id
    active = (
        bound
        and parsed_grant is not None
        and not grant_is_expired(parsed_grant.expires_at)
        and user is not None
        and user.email_verified_at is not None
        and normalise_email(user.email) == email
        and not get_user_store().has_grant_suspension(user_id)
    )
    return {
        "operation_id": receipt["operation_id"],
        "action": receipt["action"],
        "target_user_id": user_id,
        "email_sha256": hashlib.sha256(email.encode()).hexdigest(),
        "tier": receipt["tier"] if receipt["action"] == "apply" else None,
        "current_tier": parsed_grant.tier if active and parsed_grant is not None else None,
        "created_at": receipt["created_at"],
        "replayed": replayed,
        "grant_active": bool(active),
    }


@router.post("/preview")
def preview_grant(intent: GrantIntent, operator_id: OperatorId) -> dict[str, object]:
    """Preview a verified account's grant mutation without changing rights."""
    fingerprint, email, state = _snapshot(intent, operator_id)
    return {
        "target_user_id": intent.target_user_id,
        "action": intent.action,
        "tier": intent.tier,
        "email_sha256": hashlib.sha256(email.encode()).hexdigest(),
        "current_tier": state["current_tier"],
        "preview_sha256": fingerprint,
    }


@router.post("/apply")
def apply_grant(
    intent: GrantApplication, request: Request, operator_id: OperatorId
) -> dict[str, object]:
    """Apply an unchanged preview once; replay the same durable operation safely."""
    prior = _store().read_action(intent.operation_id)
    if prior is not None:
        if (
            prior["action"] != intent.action
            or prior["target_user_id"] != intent.target_user_id
            or prior["tier"] != (intent.tier or "FREE")
            or prior["reason"] != intent.reason
            or prior["operator_user_id"] != operator_id
            or prior["preview_sha256"] != intent.preview_sha256
        ):
            raise HTTPException(409, "Operation ID is already bound to another action")
        return _result(prior, replayed=True)
    fingerprint, email, _ = _snapshot(intent, operator_id)
    if fingerprint != intent.preview_sha256:
        raise HTTPException(409, "Grant preview is stale")
    action = GrantAction(
        operation_id=intent.operation_id,
        action=intent.action,
        target_user_id=intent.target_user_id,
        email=email,
        tier=intent.tier or "FREE",
        reason=intent.reason,
        operator_user_id=operator_id,
        preview_sha256=intent.preview_sha256,
    )
    try:
        receipt, replayed = _store().apply(action)
    except GrantConflict as exc:
        raise HTTPException(409, str(exc)) from None
    _audit_event(
        request,
        "product_grant_applied" if intent.action == "apply" else "product_grant_revoked",
        "success",
        user_id=intent.target_user_id,
        metadata={"operation_id": intent.operation_id, "replayed": replayed},
    )
    result = _result(receipt, replayed=replayed)
    if intent.action == "apply" and (
        not result["grant_active"] or result["current_tier"] != intent.tier
    ):
        raise HTTPException(409, "Grant committed but readback differs; inspect receipt")
    if intent.action == "revoke" and result["grant_active"]:
        raise HTTPException(409, "Revocation committed but grant remains; inspect receipt")
    return result


@router.get("/actions/{operation_id}")
def read_grant_action(operation_id: str, operator_id: OperatorId) -> dict[str, object]:
    """Read an operator action and current rights without revealing an email."""
    del operator_id
    if len(operation_id) < 16 or len(operation_id) > 128:
        raise HTTPException(404, "Grant action not found")
    receipt = _store().read_action(operation_id)
    if receipt is None:
        raise HTTPException(404, "Grant action not found")
    return _result(receipt, replayed=True)
