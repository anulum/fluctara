# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebAuthn passkey API
"""Passkey-first signup, discoverable/conditional sign-in, recovery, and MDS3 policy."""

from __future__ import annotations

import binascii
import hashlib
import hmac
import json
import logging
import sqlite3
import uuid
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
from webauthn.registration.verify_registration_response import VerifiedRegistration

from fluctara.api.v1.auth import (
    _REFRESH_PATH,
    MFA_COOKIE,
    _account_recovery_flow,
    _audit,
    _audit_event,
    _audit_in_tx,
    _audit_login_success,
    _clear_session_cookies,
    _dispatch_committed_security_notice,
    _extract_user_id,
    _guard,
    _issue_session,
    _issue_session_with_login_alert,
    _mfa,
    _mfa_challenge_user,
    _refresh_store,
    _security_notification_flow,
    _user_dict,
    _verification_flow,
    _verify_reauth_password,
)
from fluctara.config import (
    is_production,
    load_config,
    webauthn_allowed_aaguids,
    webauthn_allowed_origins,
    webauthn_default_tenant_profile,
    webauthn_mds3_hmac_key,
    webauthn_mds3_min_no,
    webauthn_mds3_policy_path,
    webauthn_mds3_policy_sha256,
    webauthn_mds3_public_key_pem,
    webauthn_mds3_required_tenants,
    webauthn_rp_id,
    webauthn_rp_name,
)
from fluctara.middleware.rate_limiter import resolve_client_network
from fluctara.platform.auth_tx import enqueue_security_notice_in_tx
from fluctara.platform.email_identity import normalise_email
from fluctara.platform.models import User
from fluctara.platform.passkey_aaguid import PasskeyAttestationPolicyError
from fluctara.platform.passkey_cbor import refuse_shared_values
from fluctara.platform.passkey_mds3 import (
    MDS3AuthenticatorEntry,
    MDS3PolicyEvaluation,
    PasskeyAttestationChainError,
    evaluate_mds3_attestation,
    extract_attestation_x5c,
    load_mds3_entries,
    mds3_required_for_profile,
)
from fluctara.platform.passkey_records import PasskeyCredential
from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.store import UserStore
from fluctara.platform.user_store_provider import get_passkey_store, get_user_store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class PasskeySignupOptionsRequest(BaseModel):
    """Account details for passwordless passkey-only account creation."""

    email: str = Field(..., min_length=3, max_length=320)
    display_name: str = Field(..., min_length=1, max_length=128)


class PasskeySignupVerifyRequest(BaseModel):
    """Browser attestation completing passkey-only account signup."""

    ceremony_token: str = Field(..., min_length=16, max_length=256)
    credential: dict[str, Any]
    label: str = Field(default="Passkey", min_length=1, max_length=64)


class PasskeyRegistrationVerifyRequest(BaseModel):
    """Browser registration response plus its server-issued ceremony token."""

    ceremony_token: str = Field(..., min_length=16, max_length=256)
    credential: dict[str, Any]
    label: str = Field(default="Passkey", min_length=1, max_length=64)


class PasskeyRegistrationOptionsRequest(BaseModel):
    """Fresh possession proof via password or an existing account passkey."""

    password: str | None = Field(default=None, min_length=8, max_length=1024)
    reauth_ceremony_token: str | None = Field(default=None, min_length=16, max_length=256)
    reauth_credential: dict[str, Any] | None = None


class PasskeyAuthenticationOptionsRequest(BaseModel):
    """Optional account hint for discoverable or account-bound sign-in."""

    email: str | None = Field(default=None, min_length=3, max_length=320)


class PasskeyAuthenticationVerifyRequest(BaseModel):
    """Browser assertion plus its server-issued ceremony token."""

    ceremony_token: str = Field(..., min_length=16, max_length=256)
    credential: dict[str, Any]


class PasskeyRecoveryRequest(BaseModel):
    """Non-enumerating request for a verified-email passkey recovery link."""

    email: str = Field(..., min_length=3, max_length=320)


class PasskeyRecoveryOptionsRequest(BaseModel):
    """Verified-email recovery proof presented to start replacement enrolment."""

    email: str = Field(..., min_length=3, max_length=320)
    token: str = Field(..., min_length=16, max_length=256)


class PasskeyRecoveryVerifyRequest(BaseModel):
    """Browser attestation plus verified-email recovery proof."""

    email: str = Field(..., min_length=3, max_length=320)
    token: str = Field(..., min_length=16, max_length=256)
    ceremony_token: str = Field(..., min_length=16, max_length=256)
    credential: dict[str, Any]
    label: str = Field(default="Recovered passkey", min_length=1, max_length=64)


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


def _valid_signup_email(raw: str) -> str:
    """Normalise and validate an email address before starting signup."""
    email = normalise_email(raw)
    local, separator, domain = email.partition("@")
    if not separator or not local or "." not in domain or any(c.isspace() for c in email):
        raise HTTPException(400, "Invalid email address") from None
    return email


def _authoritative_tenant_profiles(user: User) -> frozenset[str]:
    """Resolve authoritative server-side tenant profiles (never user-editable preferences).

    Profiles come from the configured default, the account's ``tenant_profile`` and
    every ORM tenant visible to the user, with that tenant's configuration. When the
    ORM lookup fails while named tenants require MDS3 attestation, the ceremony is
    refused with ``503``: a tenant could require MDS3 through its ORM configuration,
    and registering without it would skip that policy. With no named tenant (MDS3
    required nowhere, or everywhere through ``*``) the lookup cannot change whether
    MDS3 applies, so the account and default profiles are used.
    """
    profiles: set[str] = set()
    default_profile = webauthn_default_tenant_profile()
    if default_profile:
        profiles.add(default_profile)
    if user.tenant_profile:
        profiles.add(user.tenant_profile.strip().lower())
    try:
        from fluctara.db.engine import get_session
        from fluctara.multitenant.orm_tenants import ORMTenantStore

        db = get_session()
        try:
            t_store = ORMTenantStore(db=db)
            for tenant in t_store.list_tenants_visible_to(user.id, limit=100):
                for key in ("tenant_profile", "attestation_profile", "plan", "name", "tenant_id"):
                    val = tenant.get(key)
                    if isinstance(val, str) and val.strip():
                        profiles.add(val.strip().lower())
                tid = tenant.get("tenant_id")
                if isinstance(tid, str) and tid:
                    cfg = t_store.get_tenant_config(tid)
                    if isinstance(cfg, dict):
                        raw_inner = cfg.get("config")
                        inner_cfg: dict[str, Any] = (
                            raw_inner if isinstance(raw_inner, dict) else cfg
                        )
                        for source_dict in (cfg, inner_cfg):
                            for key in ("tenant_profile", "attestation_profile"):
                                cval = source_dict.get(key)
                                if isinstance(cval, str) and cval.strip():
                                    profiles.add(cval.strip().lower())
        finally:
            db.close()
    except Exception as exc:
        required = webauthn_mds3_required_tenants()
        if required and "*" not in required:
            logger.warning(
                "Passkey ceremony refused: ORM tenant lookup failed while MDS3 tenants "
                "are required (%s)",
                type(exc).__name__,
            )
            raise HTTPException(503, "Passkey tenant attestation policy is unavailable") from None
        logger.debug("ORM tenant store unavailable for tenant profile lookup", exc_info=True)
    return frozenset(profiles)


def _mds3_enforced_for_profiles(
    profiles: frozenset[str],
    *,
    ceremony_enforced: bool = False,
) -> bool:
    """Return whether MDS3 attestation is enforced for any authoritative profile."""
    if ceremony_enforced:
        return True
    required = webauthn_mds3_required_tenants()
    if not required:
        return False
    if "*" in required:
        return True
    return any(mds3_required_for_profile(p, required) for p in profiles)


def _mds3_context(
    tenant_profiles: frozenset[str],
    *,
    ceremony_enforced: bool = False,
) -> tuple[bool, frozenset[str], dict[str, MDS3AuthenticatorEntry] | None]:
    """Load authenticated offline MDS3 policy settings for the registration context."""
    enforced = _mds3_enforced_for_profiles(tenant_profiles, ceremony_enforced=ceremony_enforced)
    allowed_aaguids = webauthn_allowed_aaguids()
    policy_path = webauthn_mds3_policy_path()
    entries: dict[str, MDS3AuthenticatorEntry] | None = None
    if policy_path is not None:
        try:
            entries = load_mds3_entries(
                policy_path,
                expected_sha256=webauthn_mds3_policy_sha256(),
                hmac_key=webauthn_mds3_hmac_key(),
                public_key_pem=webauthn_mds3_public_key_pem(),
                min_no=webauthn_mds3_min_no(),
                require_authenticated=is_production(),
            )
        except PasskeyAttestationPolicyError, OSError, RuntimeError:
            raise HTTPException(
                503, "Passkey authenticator metadata policy is unavailable"
            ) from None
    return enforced, allowed_aaguids, entries


def _attestation_preference(
    tenant_profiles: frozenset[str],
) -> AttestationConveyancePreference:
    """Request direct attestation only when authoritative tenant MDS3 policy requires it."""
    if _mds3_enforced_for_profiles(tenant_profiles):
        return AttestationConveyancePreference.DIRECT
    return AttestationConveyancePreference.NONE


def _verify_registration_with_policy(
    request: Request,
    *,
    challenge: bytes,
    credential: dict[str, Any],
    tenant_profiles: frozenset[str],
    ceremony_enforced: bool,
    user_id: str | None,
    failure_event: str,
) -> tuple[VerifiedRegistration, MDS3PolicyEvaluation]:
    """Verify a browser WebAuthn attestation and enforce per-AAGUID MDS3 trust chains."""
    enforced, allowed_aaguids, entries = _mds3_context(
        tenant_profiles, ceremony_enforced=ceremony_enforced
    )
    try:
        refuse_shared_values(credential)
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=webauthn_rp_id(),
            expected_origin=webauthn_allowed_origins(),
            require_user_verification=True,
            pem_root_certs_bytes_by_fmt=None,
        )
    except WebAuthnException:
        _audit_event(
            request,
            failure_event,
            "failure",
            user_id=user_id,
            metadata={"reason": "invalid_attestation"},
        )
        raise HTTPException(400, "Invalid passkey registration response") from None
    att_x5c = extract_attestation_x5c(verified.attestation_object)
    try:
        evaluation = evaluate_mds3_attestation(
            aaguid=verified.aaguid,
            attestation_fmt=str(verified.fmt),
            enforced=enforced,
            allowed_aaguids=allowed_aaguids,
            entries=entries,
            attestation_x5c=att_x5c,
        )
    except PasskeyAttestationChainError:
        _audit_event(
            request,
            failure_event,
            "failure",
            user_id=user_id,
            metadata={"reason": "invalid_attestation_chain"},
        )
        raise HTTPException(400, "Invalid passkey attestation certificate chain") from None
    except PasskeyAttestationPolicyError as exc:
        _audit_event(
            request,
            failure_event,
            "denied",
            user_id=user_id,
            metadata={"reason": "attestation_policy_denied"},
        )
        raise HTTPException(403, str(exc)) from None
    return verified, evaluation


def _decode_credential_id(credential: dict[str, Any]) -> bytes:
    """Extract raw credential bytes from a browser credential payload."""
    raw_id = credential.get("rawId", credential.get("id"))
    if not isinstance(raw_id, str):
        return b""
    try:
        return base64url_to_bytes(raw_id)
    except binascii.Error, UnicodeError, ValueError:
        return b""


def _verify_user_handle(
    credential: dict[str, Any],
    expected_user_id: str,
    *,
    required: bool,
) -> bool:
    """Verify assertion userHandle matches credential ownership; mandatory when discoverable."""
    response = credential.get("response")
    if not isinstance(response, dict):
        return not required
    raw_handle = response.get("userHandle")
    if raw_handle is None or (isinstance(raw_handle, str) and not raw_handle):
        return not required
    if not isinstance(raw_handle, str):
        return False
    try:
        handle_bytes = base64url_to_bytes(raw_handle)
    except binascii.Error, UnicodeError, ValueError:
        return False
    if not handle_bytes:
        return not required
    return hmac.compare_digest(handle_bytes, expected_user_id.encode("utf-8"))


def _raise_locked(
    request: Request,
    *,
    event_type: str,
    retry_after: int,
    user_id: str | None = None,
    subject: str | None = None,
) -> None:
    """Audit and raise a standard 429 account-lockout response."""
    _audit_event(
        request,
        event_type,
        "locked",
        user_id=user_id,
        subject=subject,
        metadata={"reason": "account_lockout"},
    )
    raise HTTPException(
        429,
        "Too many failed attempts; the account is temporarily locked.",
        headers={"Retry-After": str(retry_after)},
    ) from None


def _verify_reauthentication_proof(
    request: Request,
    *,
    user_id: str,
    expected_security_epoch: int,
    ceremony_token: str,
    credential: dict[str, Any],
    event_type: str = "passkey_registration_failed",
) -> None:
    """Verify a fresh passkey assertion proving possession of an existing account."""
    ceremony = _passkeys().consume_challenge(ceremony_token, "reauthentication")
    if (
        ceremony is None
        or ceremony.user_id != user_id
        or ceremony.security_epoch != expected_security_epoch
    ):
        _audit_event(
            request,
            event_type,
            "denied",
            user_id=user_id,
            metadata={"reason": "reauthentication_failed"},
        )
        raise HTTPException(401, "Passkey reauthentication failed") from None
    stored = _passkeys().get_credential(_decode_credential_id(credential))
    if stored is None or stored.user_id != user_id:
        _audit_event(
            request,
            event_type,
            "denied",
            user_id=user_id,
            metadata={"reason": "reauthentication_failed"},
        )
        raise HTTPException(401, "Passkey reauthentication failed") from None
    try:
        refuse_shared_values(credential)
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=ceremony.challenge,
            expected_rp_id=webauthn_rp_id(),
            expected_origin=webauthn_allowed_origins(),
            credential_public_key=stored.public_key,
            credential_current_sign_count=stored.sign_count,
            require_user_verification=True,
        )
    except WebAuthnException:
        _audit_event(
            request,
            event_type,
            "denied",
            user_id=user_id,
            metadata={"reason": "reauthentication_failed"},
        )
        raise HTTPException(401, "Passkey reauthentication failed") from None
    if not _passkeys().mark_authenticated(
        stored.credential_id,
        expected_sign_count=stored.sign_count,
        new_sign_count=verified.new_sign_count,
        backed_up=verified.credential_backed_up,
    ):
        raise HTTPException(409, "Passkey state changed; retry reauthentication") from None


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
                "aaguid": item.aaguid,
                "attestation_verified": item.attestation_verified,
            }
            for item in _passkeys().list_credentials(user_id)
        ]
    }


@router.post("/passkeys/signup/options")
def signup_options(req: PasskeySignupOptionsRequest) -> Any:
    """Begin passwordless account creation with a resident passkey."""
    email = _valid_signup_email(req.email)
    display_name = req.display_name.strip()
    if not display_name:
        raise HTTPException(400, "Display name is required") from None
    tenant_profile = webauthn_default_tenant_profile()
    if not _users().is_email_available(email):
        raise HTTPException(409, "Email already registered") from None
    prospective_user_id = uuid.uuid4().hex[:16]
    signup_profiles = frozenset({tenant_profile}) if tenant_profile is not None else frozenset()
    mds3_enforced = _mds3_enforced_for_profiles(signup_profiles)
    token, challenge = _passkeys().begin_challenge(
        "signup",
        prospective_user_id,
        metadata={
            "email": email,
            "display_name": display_name,
            "tenant_profile": tenant_profile,
            "mds3_enforced": mds3_enforced,
        },
    )
    options = generate_registration_options(
        rp_id=webauthn_rp_id(),
        rp_name=webauthn_rp_name(),
        user_id=prospective_user_id.encode(),
        user_name=email,
        user_display_name=display_name,
        challenge=challenge,
        attestation=_attestation_preference(signup_profiles),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            require_resident_key=True,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    return {"ceremony_token": token, "options": json.loads(options_to_json(options))}


@router.post("/passkeys/signup/verify", status_code=201)
def signup_verify(
    req: PasskeySignupVerifyRequest,
    request: Request,
    response: Response,
) -> Any:
    """Verify a signup passkey, create the passwordless account, and queue verification mail."""
    ceremony = _passkeys().consume_challenge(req.ceremony_token, "signup")
    if ceremony is None or ceremony.user_id is None:
        raise HTTPException(400, "Invalid or expired passkey ceremony") from None
    email = ceremony.metadata.get("email")
    display_name = ceremony.metadata.get("display_name")
    raw_tenant = ceremony.metadata.get("tenant_profile")
    tenant_profile = raw_tenant if isinstance(raw_tenant, str) else None
    if not isinstance(email, str) or not isinstance(display_name, str):
        raise HTTPException(400, "Invalid or expired passkey ceremony") from None

    current_default = webauthn_default_tenant_profile()
    signup_profiles = frozenset(
        p for p in (tenant_profile, current_default) if isinstance(p, str) and p
    )
    effective_profile = current_default or tenant_profile
    verified, evaluation = _verify_registration_with_policy(
        request,
        challenge=ceremony.challenge,
        credential=req.credential,
        tenant_profiles=signup_profiles,
        ceremony_enforced=bool(ceremony.metadata.get("mds3_enforced", False)),
        user_id=ceremony.user_id,
        failure_event="passkey_signup_failed",
    )
    try:
        result = _verification_flow().register_passkey_user(
            user_id=ceremony.user_id,
            email=email,
            display_name=display_name,
            tenant_profile=effective_profile,
        )
    except ValueError:
        raise HTTPException(409, "Email already registered") from None
    try:
        _passkeys().add_credential(
            credential_id=verified.credential_id,
            user_id=result.user.id,
            public_key=verified.credential_public_key,
            sign_count=verified.sign_count,
            device_type=verified.credential_device_type.value,
            backed_up=verified.credential_backed_up,
            transports=_registration_transports(req.credential),
            label=req.label,
            aaguid=evaluation.aaguid,
            attestation_fmt=str(verified.fmt),
            attestation_verified=evaluation.verified,
        )
    except sqlite3.IntegrityError, ValueError:
        _users().delete_user(result.user.id)
        raise HTTPException(409, "Passkey is already registered or invalid") from None
    _clear_session_cookies(response)
    _audit_event(
        request,
        "passkey_signup_succeeded",
        "success",
        user_id=result.user.id,
        subject=result.user.email,
        metadata={"attestation_verified": evaluation.verified},
    )
    return {
        "verification_required": True,
        "registered": True,
        "credential_id": bytes_to_base64url(verified.credential_id),
        "user": _user_dict(result.user),
    }


@router.post("/passkeys/reauthentication/options")
def reauthentication_options(request: Request) -> Any:
    """Begin fresh passkey possession proof before adding another account credential."""
    user_id = _extract_user_id(request)
    user = _users().get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found") from None
    if user.email_verified_at is None:
        raise HTTPException(403, "Email verification required") from None
    existing = _passkeys().list_credentials(user_id)
    if not existing:
        raise HTTPException(400, "No registered passkeys available for reauthentication") from None
    security_epoch = _passkeys().security_epoch(user_id)
    token, challenge = _passkeys().begin_challenge(
        "reauthentication",
        user_id,
        expected_security_epoch=security_epoch,
    )
    options = generate_authentication_options(
        rp_id=webauthn_rp_id(),
        challenge=challenge,
        allow_credentials=[_passkey_descriptor(item) for item in existing],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return {"ceremony_token": token, "options": json.loads(options_to_json(options))}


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

    if req.password is not None:
        _verify_reauth_password(
            request, user, req.password, event_type="passkey_registration_failed"
        )
    elif req.reauth_ceremony_token is not None and req.reauth_credential is not None:
        _verify_reauthentication_proof(
            request,
            user_id=user_id,
            expected_security_epoch=security_epoch,
            ceremony_token=req.reauth_ceremony_token,
            credential=req.reauth_credential,
        )
    else:
        raise HTTPException(
            400, "Fresh password or passkey reauthentication proof is required"
        ) from None

    auth_profiles = _authoritative_tenant_profiles(user)
    mds3_enforced = _mds3_enforced_for_profiles(auth_profiles)
    try:
        token, challenge = _passkeys().begin_challenge(
            "registration",
            user_id,
            expected_security_epoch=security_epoch,
            metadata={"mds3_enforced": mds3_enforced, "tenant_profiles": sorted(auth_profiles)},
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
        attestation=_attestation_preference(auth_profiles),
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
    verified, evaluation = _verify_registration_with_policy(
        request,
        challenge=ceremony.challenge,
        credential=req.credential,
        tenant_profiles=_authoritative_tenant_profiles(user),
        ceremony_enforced=bool(ceremony.metadata.get("mds3_enforced", False)),
        user_id=user_id,
        failure_event="passkey_registration_failed",
    )
    try:
        _passkeys().add_credential(
            credential_id=verified.credential_id,
            user_id=user_id,
            public_key=verified.credential_public_key,
            sign_count=verified.sign_count,
            device_type=verified.credential_device_type.value,
            backed_up=verified.credential_backed_up,
            transports=_registration_transports(req.credential),
            label=req.label,
            aaguid=evaluation.aaguid,
            attestation_fmt=str(verified.fmt),
            attestation_verified=evaluation.verified,
        )
    except sqlite3.IntegrityError, ValueError:
        raise HTTPException(409, "Passkey is already registered or invalid") from None
    _audit_event(
        request,
        "passkey_registered",
        "success",
        user_id=user_id,
        metadata={"attestation_verified": evaluation.verified},
    )
    return {"registered": True, "credential_id": bytes_to_base64url(verified.credential_id)}


@router.post("/passkeys/authentication/options")
def authentication_options(req: PasskeyAuthenticationOptionsRequest, request: Request) -> Any:
    """Begin discoverable, conditional-mediation, or password-step authentication."""
    challenge_identity = _mfa_challenge_user(request)
    user_id = challenge_identity[0] if challenge_identity is not None else None
    metadata: dict[str, Any]
    if user_id is not None:
        metadata = {"discoverable": False}
    elif req.email is not None:
        email = normalise_email(req.email)
        retry = _guard().retry_after(email)
        if retry > 0:
            _raise_locked(
                request,
                event_type="passkey_authentication_failed",
                retry_after=retry,
                subject=email,
            )
        candidate = _users().get_by_email(email)
        if candidate is not None and candidate.email_verified_at is not None:
            user_id = candidate.id
        metadata = {"discoverable": False, "hint_email": email}
    else:
        metadata = {"discoverable": True}
    token, challenge = _passkeys().begin_challenge(
        "authentication",
        user_id,
        metadata=metadata,
        client_key=resolve_client_network(request, load_config().trusted_proxies),
    )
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
    if ceremony is None:
        raise HTTPException(401, "Invalid passkey authentication") from None
    discoverable = bool(ceremony.metadata.get("discoverable", False))
    raw_hint = ceremony.metadata.get("hint_email")
    hint_email = raw_hint if isinstance(raw_hint, str) else None
    if ceremony.user_id is None and not discoverable:
        if hint_email is not None:
            locked_for = _guard().record_failure(hint_email)
            if locked_for > 0:
                _raise_locked(
                    request,
                    event_type="passkey_authentication_failed",
                    retry_after=locked_for,
                    subject=hint_email,
                )
        raise HTTPException(401, "Invalid passkey authentication") from None

    stored = _passkeys().get_credential(_decode_credential_id(req.credential))
    if stored is None or (ceremony.user_id is not None and stored.user_id != ceremony.user_id):
        if hint_email is not None:
            locked_for = _guard().record_failure(hint_email)
            if locked_for > 0:
                _raise_locked(
                    request,
                    event_type="passkey_authentication_failed",
                    retry_after=locked_for,
                    subject=hint_email,
                )
        raise HTTPException(401, "Invalid passkey authentication") from None
    if not _verify_user_handle(req.credential, stored.user_id, required=discoverable):
        raise HTTPException(401, "Invalid passkey authentication") from None

    precheck_user = _users().get_user(stored.user_id)
    if precheck_user is None or precheck_user.email_verified_at is None:
        raise HTTPException(401, "Invalid passkey authentication") from None
    guard = _guard()
    retry = guard.retry_after(precheck_user.email)
    if retry > 0:
        _raise_locked(
            request,
            event_type="passkey_authentication_failed",
            retry_after=retry,
            user_id=precheck_user.id,
            subject=precheck_user.email,
        )

    try:
        refuse_shared_values(req.credential)
        verified = verify_authentication_response(
            credential=req.credential,
            expected_challenge=ceremony.challenge,
            expected_rp_id=webauthn_rp_id(),
            expected_origin=webauthn_allowed_origins(),
            credential_public_key=stored.public_key,
            credential_current_sign_count=stored.sign_count,
            require_user_verification=True,
        )
    except WebAuthnException:
        locked_for = guard.record_failure(precheck_user.email)
        if locked_for > 0:
            _raise_locked(
                request,
                event_type="passkey_authentication_failed",
                retry_after=locked_for,
                user_id=stored.user_id,
                subject=precheck_user.email,
            )
        _audit_event(
            request,
            "passkey_authentication_failed",
            "failure",
            user_id=stored.user_id,
            subject=precheck_user.email,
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
    guard.record_success(user.email)
    response.delete_cookie(MFA_COOKIE, path=_REFRESH_PATH)
    _audit_event(request, "passkey_authenticated", "success", user_id=user.id)
    _audit_login_success(request, user, mfa_satisfied=True)
    return {
        **_issue_session_with_login_alert(
            response, user, mfa_satisfied=True, security_epoch=snapshot[1]
        ),
        "user": _user_dict(user),
    }


@router.post("/passkeys/recovery/request", status_code=202)
def request_passkey_recovery(req: PasskeyRecoveryRequest, request: Request) -> Any:
    """Queue a verified-email passkey recovery link without revealing account existence."""
    _account_recovery_flow().request_passkey_recovery(email=req.email)
    _audit_event(
        request,
        "passkey_recovery_requested",
        "accepted",
        subject=normalise_email(req.email),
    )
    return {"status": "recovery_if_needed"}


@router.post("/passkeys/recovery/options")
def recovery_options(req: PasskeyRecoveryOptionsRequest, request: Request) -> Any:
    """Begin replacement passkey registration after proving verified-email recovery link."""
    email = normalise_email(req.email)
    guard = _guard()
    retry = guard.retry_after(email)
    if retry > 0:
        _raise_locked(
            request,
            event_type="passkey_recovery_failed",
            retry_after=retry,
            subject=email,
        )
    user = _account_recovery_flow().verify_passkey_recovery_token(email=email, raw_token=req.token)
    if user is None:
        locked_for = guard.record_failure(email)
        if locked_for > 0:
            _raise_locked(
                request,
                event_type="passkey_recovery_failed",
                retry_after=locked_for,
                subject=email,
            )
        _audit_event(
            request,
            "passkey_recovery_failed",
            "failure",
            subject=email,
            metadata={"reason": "invalid_or_expired"},
        )
        raise HTTPException(400, "Invalid or expired passkey recovery token") from None

    security_epoch = _passkeys().security_epoch(user.id)
    token_hash = hashlib.sha256(req.token.encode("utf-8")).hexdigest()
    auth_profiles = _authoritative_tenant_profiles(user)
    mds3_enforced = _mds3_enforced_for_profiles(auth_profiles)
    ceremony_token, challenge = _passkeys().begin_challenge(
        "recovery",
        user.id,
        expected_security_epoch=security_epoch,
        metadata={
            "recovery_token_hash": token_hash,
            "mds3_enforced": mds3_enforced,
            "tenant_profiles": sorted(auth_profiles),
        },
    )
    options = generate_registration_options(
        rp_id=webauthn_rp_id(),
        rp_name=webauthn_rp_name(),
        user_id=user.id.encode(),
        user_name=user.email,
        user_display_name=user.display_name,
        challenge=challenge,
        attestation=_attestation_preference(auth_profiles),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            require_resident_key=True,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[
            _passkey_descriptor(item) for item in _passkeys().list_credentials(user.id)
        ],
    )
    return {"ceremony_token": ceremony_token, "options": json.loads(options_to_json(options))}


@router.post("/passkeys/recovery/verify")
def recovery_verify(
    req: PasskeyRecoveryVerifyRequest,
    request: Request,
    response: Response,
) -> Any:
    """Consume a passkey recovery token, register a replacement passkey, and rotate sessions."""
    email = normalise_email(req.email)
    guard = _guard()
    retry = guard.retry_after(email)
    if retry > 0:
        _raise_locked(
            request,
            event_type="passkey_recovery_failed",
            retry_after=retry,
            subject=email,
        )
    ceremony = _passkeys().consume_challenge(req.ceremony_token, "recovery")
    if ceremony is None or ceremony.user_id is None:
        raise HTTPException(400, "Invalid or expired passkey ceremony") from None
    expected_hash = ceremony.metadata.get("recovery_token_hash")
    presented_hash = hashlib.sha256(req.token.encode("utf-8")).hexdigest()
    if not isinstance(expected_hash, str) or not hmac.compare_digest(expected_hash, presented_hash):
        raise HTTPException(400, "Invalid or expired passkey recovery token") from None

    user = _users().get_user(ceremony.user_id)
    if user is None or user.email_verified_at is None or user.email != email:
        raise HTTPException(400, "Invalid or expired passkey recovery token") from None

    verified, evaluation = _verify_registration_with_policy(
        request,
        challenge=ceremony.challenge,
        credential=req.credential,
        tenant_profiles=_authoritative_tenant_profiles(user),
        ceremony_enforced=bool(ceremony.metadata.get("mds3_enforced", False)),
        user_id=user.id,
        failure_event="passkey_recovery_failed",
    )
    recovery_flow = _account_recovery_flow()
    try:
        confirmed = recovery_flow.complete_passkey_recovery_atomically(
            email=email,
            raw_token=req.token,
            credential_id=verified.credential_id,
            public_key=verified.credential_public_key,
            sign_count=verified.sign_count,
            device_type=verified.credential_device_type.value,
            backed_up=verified.credential_backed_up,
            transports=_registration_transports(req.credential),
            label=req.label,
            aaguid=evaluation.aaguid,
            attestation_fmt=str(verified.fmt),
            attestation_verified=evaluation.verified,
        )
    except sqlite3.IntegrityError, ValueError:
        raise HTTPException(409, "Passkey is already registered or invalid") from None
    if confirmed is None:
        _audit_event(
            request,
            "passkey_recovery_failed",
            "failure",
            user_id=user.id,
            subject=email,
            metadata={"reason": "invalid_or_expired"},
        )
        raise HTTPException(400, "Invalid or expired passkey recovery token") from None

    handoff_pending = False
    try:
        recovery_flow.drain_passkey_recovery_handoffs(
            refresh_store=_refresh_store(),
            security_notifications=_security_notification_flow(),
            user_id=confirmed.user.id,
            raise_on_error=True,
        )
    except Exception as exc:
        handoff_pending = True
        logger.warning(
            "Passkey recovery post-commit handoff deferred for user_id=%s (%s)",
            confirmed.user.id,
            type(exc).__name__,
        )
    _clear_session_cookies(response)
    guard.record_success(confirmed.user.email)
    _audit_event(
        request,
        "passkey_recovery_succeeded",
        "success",
        user_id=confirmed.user.id,
        subject=confirmed.user.email,
        metadata={
            "attestation_verified": evaluation.verified,
            "handoff_pending": handoff_pending,
        },
    )
    return {
        "recovered": True,
        "credential_id": bytes_to_base64url(verified.credential_id),
    }


class PasskeyDeleteRequest(BaseModel):
    """Fresh password or passkey reauthentication proof required before deleting a passkey."""

    password: str | None = Field(default=None, min_length=1, max_length=256)
    reauth_ceremony_token: str | None = Field(default=None, min_length=16, max_length=256)
    reauth_credential: dict[str, Any] | None = None


@router.delete("/passkeys/{credential_id}")
def delete_passkey(
    credential_id: str,
    req: PasskeyDeleteRequest,
    request: Request,
    response: Response,
) -> Any:
    """Remove one credential after fresh reauthentication, rotating epoch and sending notice."""
    user_id = _extract_user_id(request)
    user = _users().get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found") from None
    if req.reauth_ceremony_token is not None and req.reauth_credential is not None:
        _verify_reauthentication_proof(
            request,
            user_id=user_id,
            expected_security_epoch=_passkeys().security_epoch(user_id),
            ceremony_token=req.reauth_ceremony_token,
            credential=req.reauth_credential,
            event_type="passkey_delete_failed",
        )
    elif req.password is not None:
        _verify_reauth_password(request, user, req.password, event_type="passkey_delete_failed")
    else:
        raise HTTPException(
            422,
            "Provide current password or passkey reauthentication proof to delete a passkey",
        ) from None
    try:
        raw_id = base64url_to_bytes(credential_id)
    except binascii.Error, UnicodeError, ValueError:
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

    keep_minimum = 0 if _users().has_password(user_id) else 1
    try:
        deleted, committed_epoch = _passkeys().delete_credential_and_revoke(
            user_id,
            raw_id,
            keep_minimum=keep_minimum,
            in_tx_hook=_commit_passkey_delete,
        )
    except ValueError:
        _audit_event(
            request,
            "passkey_delete_denied",
            "denied",
            user_id=user_id,
            metadata={"reason": "last_passkey_on_passwordless_account"},
        )
        raise HTTPException(
            409,
            "Cannot remove the last passkey on a passwordless account; add another passkey first",
        ) from None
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


def drain_pending_passkey_recovery_handoffs(*, user_id: str | None = None) -> int:
    """Drain durable passkey recovery handoffs (refresh revocation and security alerts).

    Safe to call during application startup and background polling: individual
    transient mail or store errors are logged and left pending for the next pass
    without aborting remaining accounts or crashing startup.
    """
    try:
        return _account_recovery_flow().drain_passkey_recovery_handoffs(
            refresh_store=_refresh_store(),
            security_notifications=_security_notification_flow(),
            user_id=user_id,
            raise_on_error=False,
        )
    except Exception as exc:
        logger.warning("Passkey recovery handoff drain pass deferred (%s)", type(exc).__name__)
        return 0
