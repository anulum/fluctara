# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account email change
"""Verified new-address journey with independent privilege holds."""

from __future__ import annotations

import hmac
import os
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from fluctara.api.v1.auth import _audit_event, _clear_session_cookies
from fluctara.api.v1.billing import _get_engine
from fluctara.mail.bootstrap import ensure_email_change_mail_contract
from fluctara.mail.models import MailQueueRequest
from fluctara.mail.provider import get_mail_service, get_mail_store
from fluctara.platform.auth import ACCESS_COOKIE, CSRF_COOKIE, get_auth_secret, verify_token
from fluctara.platform.email_identity import normalise_email
from fluctara.platform.roles import is_operator, operator_ids
from fluctara.platform.user_store_provider import get_user_store

router = APIRouter(prefix="/api/v1/auth/email/change", tags=["auth"])


class EmailChangeRequest(BaseModel):
    """New address and fresh password proof for an authenticated account."""

    new_email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1)


class EmailChangeConfirmation(BaseModel):
    """Purpose-bound proof sent only to the requested new address."""

    new_email: str = Field(..., min_length=3, max_length=254)
    token: str = Field(..., min_length=16, max_length=256)


class EmailChangeApproval(BaseModel):
    """Target account for one independent identity-authority approval."""

    target_user_id: str = Field(..., min_length=1, max_length=128)


def _authenticated_user_id(request: Request) -> str:
    """Enforce a current full session and cookie CSRF on this exempt auth path."""
    authorization = request.headers.get("Authorization", "")
    bearer = authorization[7:] if authorization.startswith("Bearer ") else ""
    token = bearer or request.cookies.get(ACCESS_COOKIE, "")
    if not token:
        raise HTTPException(401, "Not authenticated") from None
    claims = verify_token(token, get_auth_secret(), expected_type="access")
    if claims is None or claims["epoch"] != get_user_store().session_epoch(claims["user_id"]):
        raise HTTPException(401, "Invalid or expired session") from None
    if not bearer:
        header = request.headers.get("X-CSRF-Token", "")
        cookie = request.cookies.get(CSRF_COOKIE, "")
        if not cookie or not hmac.compare_digest(header, cookie):
            raise HTTPException(403, "CSRF check failed") from None
    return str(claims["user_id"])


def _valid_new_email(raw: str) -> str:
    """Reject malformed account destinations before issuing a mail proof."""
    email = normalise_email(raw)
    local, separator, domain = email.partition("@")
    if not separator or not local or "." not in domain or any(c.isspace() for c in email):
        raise HTTPException(400, "Invalid email address") from None
    return email


@router.post("/request", status_code=202)
def request_email_change(body: EmailChangeRequest, request: Request) -> dict[str, str]:
    """Queue a short-lived proof for the new address and token-free old notice."""
    user_id = _authenticated_user_id(request)
    store = get_user_store()
    from fluctara.api.v1.auth import _guard

    user = store.get_user(user_id)
    if user is None:
        _audit_event(request, "email_change_request", "denied", user_id=user_id)
        raise HTTPException(
            401,
            "Invalid account proof",
            headers={"X-Fluctara-Auth-Error": "step_up_failed"},
        ) from None
    guard = _guard()
    retry = guard.retry_after(user.email)
    if retry > 0:
        _audit_event(request, "email_change_request", "locked", user_id=user_id)
        raise HTTPException(
            429,
            "Too many failed attempts; the account is temporarily locked.",
            headers={"Retry-After": str(retry)},
        ) from None
    if store.verify_password(user.email, body.password) is None:
        locked_for = guard.record_failure(user.email)
        _audit_event(
            request,
            "email_change_request",
            "locked" if locked_for else "denied",
            user_id=user_id,
        )
        if locked_for:
            raise HTTPException(
                429,
                "Too many failed attempts; the account is temporarily locked.",
                headers={"Retry-After": str(locked_for)},
            ) from None
        raise HTTPException(
            401,
            "Invalid account proof",
            headers={"X-Fluctara-Auth-Error": "step_up_failed"},
        ) from None
    guard.record_success(user.email)
    email = _valid_new_email(body.new_email)
    issued = store.request_email_change(user_id, email)
    if issued is None:
        _audit_event(request, "email_change_request", "accepted", user_id=user_id)
        return {"status": "confirmation_if_available"}

    mail_store = get_mail_store()
    ensure_email_change_mail_contract(mail_store)
    mail_service = get_mail_service()
    base_url = os.environ.get("FLUCTARA_APP_BASE_URL", "https://app.fluctara.com").rstrip("/")
    verification_url = (
        f"{base_url}/account/email-change?"
        f"{urlencode({'email': issued.new_email, 'token': issued.token})}"
    )
    mail_service.queue_template(
        MailQueueRequest(
            template_key="account.email_change_notice",
            message_class="account",
            sender_role="no-reply",
            to_email=issued.old_email,
            user_id=user_id,
            locale="en",
            variables={
                "support_email": os.environ.get("FLUCTARA_MAIL_SUPPORT", "support@fluctara.com")
            },
            idempotency_key=f"account.email_change_notice:{issued.id}",
            metadata={
                "flow": "email_change_notice",
                "change_id": issued.id,
                "contains_marketing": False,
            },
        )
    )
    mail_service.queue_template(
        MailQueueRequest(
            template_key="account.email_change_confirmation",
            message_class="account",
            sender_role="no-reply",
            to_email=issued.new_email,
            user_id=user_id,
            locale="en",
            variables={"verification_url": verification_url},
            idempotency_key=f"account.email_change_confirmation:{issued.id}",
            metadata={"flow": "email_change", "token_id": issued.id, "contains_marketing": False},
        )
    )
    _audit_event(request, "email_change_request", "accepted", user_id=user_id)
    return {"status": "confirmation_if_available"}


@router.post("/confirm")
def confirm_email_change_route(
    body: EmailChangeConfirmation, request: Request, response: Response
) -> dict[str, bool]:
    """Consume the new-address proof and suspend old grants and operator role."""
    user_id = _authenticated_user_id(request)
    result = get_user_store().confirm_email_change(
        user_id, _valid_new_email(body.new_email), body.token
    )
    if result is None:
        _audit_event(request, "email_change_confirm", "denied", user_id=user_id)
        raise HTTPException(400, "Invalid or expired email-change proof") from None
    _clear_session_cookies(response)
    _audit_event(request, "email_change_confirm", "success", user_id=user_id)
    return {"email_changed": True, "grant_suspended": True, "operator_suspended": True}


def _approver_and_transition(request: Request, target_user_id: str) -> tuple[str, str]:
    """Resolve a distinct active operator and the target's committed change id."""
    approver = _authenticated_user_id(request)
    approver_user = get_user_store().get_user(approver)
    if (
        approver == target_user_id
        or not is_operator(approver)
        or approver_user is None
        or not approver_user.email_verified_at
    ):
        raise HTTPException(403, "Independent operator approval required") from None
    transition = get_user_store().pending_email_change(target_user_id)
    if transition is None:
        raise HTTPException(409, "No confirmed identity change awaiting approval") from None
    return approver, transition.id


@router.post("/approve-role")
def approve_operator_role(body: EmailChangeApproval, request: Request) -> dict[str, bool]:
    """Reinstate a configured role only after a distinct operator checks identity."""
    approver, change_id = _approver_and_transition(request, body.target_user_id)
    configured = body.target_user_id in operator_ids()
    if not get_user_store().approve_email_change_authority(
        user_id=body.target_user_id,
        approver_user_id=approver,
        change_id=change_id,
        authority="operator",
    ):
        raise HTTPException(409, "Operator-role approval could not be applied") from None
    _audit_event(request, "email_change_operator_approved", "success", user_id=body.target_user_id)
    return {"operator_approved": True, "operator_reinstated": configured}


@router.post("/approve-grant")
def approve_product_grant(body: EmailChangeApproval, request: Request) -> dict[str, bool]:
    """Transfer any old grant, then independently release the grant hold."""
    approver, change_id = _approver_and_transition(request, body.target_user_id)
    users = get_user_store()
    transition = users.pending_email_change(body.target_user_id)
    if transition is None or transition.id != change_id:
        raise HTTPException(409, "Identity transition changed") from None
    approved, transferred = _get_engine().approve_access_grant_transition(
        transition.old_email,
        transition.new_email,
        transition.id,
        user_id=body.target_user_id,
    )
    if not approved:
        raise HTTPException(409, "Old grant source must be retired before transfer") from None
    if not users.approve_email_change_authority(
        user_id=body.target_user_id,
        approver_user_id=approver,
        change_id=change_id,
        authority="grant",
    ):
        raise HTTPException(409, "Product-grant approval could not be applied") from None
    _audit_event(request, "email_change_grant_approved", "success", user_id=body.target_user_id)
    return {"grant_approved": True, "grant_transferred": transferred}


@router.post("/approve-grant-revoke")
def approve_product_grant_revocation(
    body: EmailChangeApproval, request: Request
) -> dict[str, bool]:
    """Retire an old-address grant and release its hold without transferring it."""
    approver, change_id = _approver_and_transition(request, body.target_user_id)
    users = get_user_store()
    transition = users.pending_email_change(body.target_user_id)
    if transition is None or transition.id != change_id:
        raise HTTPException(409, "Identity transition changed") from None
    if not _get_engine().revoke_access_grant_transition(
        transition.old_email,
        transition.new_email,
        transition.id,
        body.target_user_id,
        approver,
    ):
        raise HTTPException(
            409, "Old grant source or new-address grant requires resolution"
        ) from None
    if not users.approve_email_change_authority(
        user_id=body.target_user_id,
        approver_user_id=approver,
        change_id=change_id,
        authority="grant",
    ):
        raise HTTPException(409, "Product-grant revocation approval could not be applied") from None
    _audit_event(request, "email_change_grant_revoked", "success", user_id=body.target_user_id)
    return {"grant_approved": True, "grant_revoked": True}
