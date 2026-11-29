# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebAuthn passkey API
"""Passkey registration, passwordless login, and password-step verification."""

from __future__ import annotations

import binascii
import json
import sqlite3
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from webauthn import (
    base64url_to_bytes,
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AttestationConveyancePreference,
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from fluctara.api.v1.auth import (
    _REFRESH_PATH,
    MFA_COOKIE,
    _audit,
    _audit_event,
    _audit_in_tx,
    _audit_login_success,
    _dispatch_committed_security_notice,
    _extract_user_id,
    _issue_session,
    _issue_session_with_login_alert,
    _mfa,
    _mfa_challenge_user,
    _refresh_store,
    _security_notification_flow,
    _user_dict,
    _verify_reauth_password,
)
from fluctara.config import webauthn_origin, webauthn_rp_id, webauthn_rp_name
from fluctara.platform.auth_tx import enqueue_security_notice_in_tx
from fluctara.platform.email_identity import normalise_email
from fluctara.platform.passkey_records import PasskeyCredential
from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.store import UserStore
from fluctara.platform.user_store_provider import get_passkey_store, get_user_store

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class PasskeyRegistrationVerifyRequest(BaseModel):
    """Browser registration response plus its server-issued ceremony token."""

    ceremony_token: str = Field(..., min_length=16, max_length=256)
    credential: dict[str, Any]
    label: str = Field(default="Passkey", min_length=1, max_length=64)


class PasskeyRegistrationOptionsRequest(BaseModel):
    """Fresh password proof required before adding a new account credential."""

    password: str = Field(..., min_length=8, max_length=1024)


class PasskeyAuthenticationOptionsRequest(BaseModel):
    """Optional account hint for a passwordless ceremony."""

    email: str | None = Field(default=None, min_length=3, max_length=320)


class PasskeyAuthenticationVerifyRequest(BaseModel):
    """Browser assertion plus its server-issued ceremony token."""

    ceremony_token: str = Field(..., min_length=16, max_length=256)
    credential: dict[str, Any]


def _users() -> UserStore:
    return get_user_store()


def _passkeys() -> PasskeyStore:
    return get_passkey_store()


def _passkey_descriptor(credential: PasskeyCredential) -> PublicKeyCredentialDescriptor:
    transports = [AuthenticatorTransport(item) for item in credential.transports]
    return PublicKeyCredentialDescriptor(id=credential.credential_id, transports=transports or None)


def _registration_transports(credential: dict[str, Any]) -> list[str]:
    response = cast(dict[str, Any], credential["response"])
    raw = response.get("transports", [])
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, str)]


@router.get("/passkeys")
def list_passkeys(request: Request) -> Any:
    """List the caller's passkeys without exposing public-key material."""
    user_id = _extract_user_id(request)
    return {
        "passkeys": [
            {
                "credential_id": bytes_to_base64url(item.credential_id),
                "label": item.label,
                "device_type": item.device_type,
                "backed_up": item.backed_up,
                "transports": list(item.transports),
                "created_at": item.created_at,
                "last_used_at": item.last_used_at,
            }
            for item in _passkeys().list_credentials(user_id)
        ]
    }


@router.post("/passkeys/registration/options")
def registration_options(req: PasskeyRegistrationOptionsRequest, request: Request) -> Any:
    """Begin an authenticated, user-verified resident-passkey registration."""
    user_id = _extract_user_id(request)
    user = _users().get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found") from None
    if user.email_verified_at is None:
        raise HTTPException(403, "Email verification required") from None
    security_epoch = _passkeys().security_epoch(user_id)
    _verify_reauth_password(request, user, req.password, event_type="passkey_registration_failed")
    try:
        token, challenge = _passkeys().begin_challenge(
            "registration",
            user_id,
            expected_security_epoch=security_epoch,
        )
    except ValueError:
        _audit_event(
            request,
            "passkey_registration_failed",
            "denied",
            user_id=user_id,
            metadata={"reason": "security_epoch_changed"},
        )
        raise HTTPException(409, "Account security state changed; reauthenticate") from None
    options = generate_registration_options(
        rp_id=webauthn_rp_id(),
        rp_name=webauthn_rp_name(),
        user_id=user.id.encode(),
        user_name=user.email,
        user_display_name=user.display_name,
        challenge=challenge,
        attestation=AttestationConveyancePreference.NONE,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            require_resident_key=True,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[
            _passkey_descriptor(item) for item in _passkeys().list_credentials(user_id)
        ],
    )
    return {"ceremony_token": token, "options": json.loads(options_to_json(options))}


@router.post("/passkeys/registration/verify", status_code=201)
def registration_verify(req: PasskeyRegistrationVerifyRequest, request: Request) -> Any:
    """Verify and persist a browser-created passkey for the authenticated user."""
    user_id = _extract_user_id(request)
    ceremony = _passkeys().consume_challenge(req.ceremony_token, "registration")
    if ceremony is None or ceremony.user_id != user_id:
        raise HTTPException(400, "Invalid or expired passkey ceremony") from None
    user = _users().get_user(user_id)
    if user is None or user.email_verified_at is None:
        raise HTTPException(403, "Account is not eligible for passkey registration") from None
    try:
        verified = verify_registration_response(
            credential=req.credential,
            expected_challenge=ceremony.challenge,
            expected_rp_id=webauthn_rp_id(),
            expected_origin=webauthn_origin(),
            require_user_verification=True,
        )
        _passkeys().add_credential(
            credential_id=verified.credential_id,
            user_id=user_id,
            public_key=verified.credential_public_key,
            sign_count=verified.sign_count,
            device_type=verified.credential_device_type.value,
            backed_up=verified.credential_backed_up,
            transports=_registration_transports(req.credential),
            label=req.label,
        )
    except WebAuthnException:
        _audit_event(
            request,
            "passkey_registration_failed",
            "failure",
            user_id=user_id,
            metadata={"reason": "invalid_attestation"},
        )
        raise HTTPException(400, "Invalid passkey registration response") from None
    except (sqlite3.IntegrityError, ValueError):
        raise HTTPException(409, "Passkey is already registered or invalid") from None
    _audit_event(request, "passkey_registered", "success", user_id=user_id)
    return {"registered": True, "credential_id": bytes_to_base64url(verified.credential_id)}


@router.post("/passkeys/authentication/options")
def authentication_options(req: PasskeyAuthenticationOptionsRequest, request: Request) -> Any:
    """Begin non-enumerating passwordless or password-step authentication."""
    challenge_identity = _mfa_challenge_user(request)
    user_id = challenge_identity[0] if challenge_identity is not None else None
    if user_id is None and req.email is not None:
        candidate = _users().get_by_email(normalise_email(req.email))
        if candidate is not None and candidate.email_verified_at is not None:
            user_id = candidate.id
    token, challenge = _passkeys().begin_challenge("authentication", user_id)
    options = generate_authentication_options(
        rp_id=webauthn_rp_id(),
        challenge=challenge,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return {"ceremony_token": token, "options": json.loads(options_to_json(options))}


@router.post("/passkeys/authentication/verify")
def authentication_verify(
    req: PasskeyAuthenticationVerifyRequest,
    request: Request,
    response: Response,
) -> Any:
    """Verify an authenticator assertion and issue the normal session."""
    ceremony = _passkeys().consume_challenge(req.ceremony_token, "authentication")
    if ceremony is None or ceremony.user_id is None:
        raise HTTPException(401, "Invalid passkey authentication") from None
    raw_id = req.credential.get("rawId", req.credential.get("id"))
    try:
        credential_id = base64url_to_bytes(raw_id) if isinstance(raw_id, str) else b""
    except (binascii.Error, UnicodeError, ValueError):
        credential_id = b""
    stored = _passkeys().get_credential(credential_id)
    if stored is None or stored.user_id != ceremony.user_id:
        raise HTTPException(401, "Invalid passkey authentication") from None
    try:
        verified = verify_authentication_response(
            credential=req.credential,
            expected_challenge=ceremony.challenge,
            expected_rp_id=webauthn_rp_id(),
            expected_origin=webauthn_origin(),
            credential_public_key=stored.public_key,
            credential_current_sign_count=stored.sign_count,
            require_user_verification=True,
        )
    except WebAuthnException:
        _audit_event(
            request,
            "passkey_authentication_failed",
            "failure",
            user_id=stored.user_id,
            metadata={"reason": "invalid_assertion"},
        )
        raise HTTPException(401, "Invalid passkey authentication") from None
    if not _passkeys().mark_authenticated(
        stored.credential_id,
        expected_sign_count=stored.sign_count,
        new_sign_count=verified.new_sign_count,
        backed_up=verified.credential_backed_up,
    ):
        raise HTTPException(409, "Passkey state changed; retry authentication") from None
    user = _users().get_user(stored.user_id)
    if user is None or user.email_verified_at is None:
        raise HTTPException(401, "Invalid passkey authentication") from None
    snapshot = _users().session_identity_snapshot(user.id)
    if snapshot is None or snapshot[0] != user.email:
        raise HTTPException(401, "Account identity changed during authentication") from None
    challenge = _mfa_challenge_user(request)
    if challenge is not None and challenge[2] is not None:
        _mfa().consume_mfa_challenge(challenge[2], challenge[0], challenge[3])
    response.delete_cookie(MFA_COOKIE, path=_REFRESH_PATH)
    _audit_event(request, "passkey_authenticated", "success", user_id=user.id)
    _audit_login_success(request, user, mfa_satisfied=True)
    return {
        **_issue_session_with_login_alert(
            response, user, mfa_satisfied=True, security_epoch=snapshot[1]
        ),
        "user": _user_dict(user),
    }


class PasskeyDeleteRequest(BaseModel):
    """Password reauthentication proof required before deleting a passkey."""

    password: str = Field(..., min_length=1, max_length=256)


@router.delete("/passkeys/{credential_id}")
def delete_passkey(
    credential_id: str,
    req: PasskeyDeleteRequest,
    request: Request,
    response: Response,
) -> Any:
    """Remove one credential after password reauthentication, rotating epoch and sending notice."""
    user_id = _extract_user_id(request)
    user = _users().get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found") from None
    _verify_reauth_password(request, user, req.password, event_type="passkey_delete_failed")
    try:
        raw_id = base64url_to_bytes(credential_id)
    except (binascii.Error, UnicodeError, ValueError):
        raise HTTPException(404, "Passkey not found") from None
    stored = _passkeys().get_credential(raw_id)
    if stored is None or stored.user_id != user_id:
        raise HTTPException(404, "Passkey not found") from None
    _audit()
    _refresh_store()
    notice_holder: dict[str, str] = {}

    def _commit_passkey_delete(conn: sqlite3.Connection, epoch: int | None) -> None:
        resolved_epoch = 0 if epoch is None else epoch
        event_id = f"passkey-deleted:{user_id}:{resolved_epoch}"
        notice_holder["event_id"] = event_id
        _audit_in_tx(conn, request, "passkey_deleted", "success", user_id=user_id)
        enqueue_security_notice_in_tx(
            conn,
            event_id=event_id,
            user_id=user_id,
            event_type="passkey_removed",
        )

    deleted, committed_epoch = _passkeys().delete_credential_and_revoke(
        user_id,
        raw_id,
        in_tx_hook=_commit_passkey_delete,
    )
    if not deleted:
        raise HTTPException(404, "Passkey not found") from None
    new_epoch = (
        _users().bump_security_epoch(user_id) if committed_epoch is None else committed_epoch
    )
    session = _issue_session(response, user_id, new_epoch)
    notice_id = notice_holder.get("event_id", f"passkey-deleted:{user_id}:{new_epoch}")
    delivered, notice_state = _dispatch_committed_security_notice(
        _passkeys()._conn(),
        event_id=notice_id,
        enqueue=lambda: _security_notification_flow().queue_passkey_removed(
            user=user,
            event_id=notice_id,
        ),
        action="passkey_delete",
        user_id=user_id,
    )
    return {
        "deleted": True,
        "notification_queued": delivered,
        "security_notice_status": notice_state,
        **session,
    }
