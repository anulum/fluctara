# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth
"""Authentication REST endpoints.

Browser clients use httpOnly session cookies: a short-lived access token and a
rotating refresh token are set as Secure+SameSite cookies, with a readable CSRF
cookie echoed back in a header for state-changing requests. Non-browser API
clients may still send the access token in an ``Authorization: Bearer`` header;
the access token is also returned in the response body for them.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any, TypedDict

import pyotp
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator

from fluctara.mail.provider import get_mail_service, get_mail_store
from fluctara.platform.account_recovery_service import AccountRecoveryFlow
from fluctara.platform.account_time import TIME_ZONE_PREFERENCE, require_time_zone
from fluctara.platform.auth import (
    ACCESS_COOKIE,
    ACCESS_TTL_S,
    CSRF_COOKIE,
    REFRESH_COOKIE,
    REFRESH_TTL_S,
    create_token,
    get_auth_secret,
    new_csrf_token,
    new_refresh_token,
    verify_token,
)
from fluctara.platform.auth_audit_store import AuthAuditStore
from fluctara.platform.breach_check import BreachedPasswordError, ensure_password_not_breached
from fluctara.platform.email_identity import normalise_email
from fluctara.platform.email_verification_service import EmailVerificationFlow
from fluctara.platform.login_guard import LoginGuard
from fluctara.platform.mfa_attempt_guard import MFAAttemptGuard
from fluctara.platform.mfa_store import MFAStore
from fluctara.platform.models import User
from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.roles import is_operator
from fluctara.platform.security_notification_service import SecurityNotificationFlow
from fluctara.platform.store import UserStore
from fluctara.platform.user_store_provider import (
    get_auth_audit_store,
    get_email_verification_store,
    get_login_guard,
    get_mfa_attempt_guard,
    get_mfa_store,
    get_passkey_store,
    get_refresh_store,
    get_user_store,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

# The refresh cookie is scoped to the auth routes so it is never sent to (and so
# never leaks to) any other endpoint.
_REFRESH_PATH = "/api/v1/auth"

# Short-lived cookie proving the password step passed, pending the second factor.
MFA_COOKIE = "fl_mfa"
MFA_TTL_S = 300  # 5 minutes to enter the code
_TOTP_ISSUER = "Fluctara"


class _AuditRequestContext(TypedDict):
    source_ip: str | None
    user_agent: str | None
    request_id: str | None


def _new_recovery_codes(n: int = 10) -> list[str]:
    """Human-typable one-time recovery codes (e.g. 'a1b2-c3d4')."""
    return [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(n)]


def _lazy_store() -> UserStore:
    return get_user_store()


def _refresh_store() -> RefreshTokenStore:
    return get_refresh_store()


def _guard() -> LoginGuard:
    return get_login_guard()


def _mfa() -> MFAStore:
    return get_mfa_store()


def _mfa_attempts() -> MFAAttemptGuard:
    return get_mfa_attempt_guard()


def _audit() -> AuthAuditStore:
    return get_auth_audit_store()


def _passkeys() -> PasskeyStore:
    return get_passkey_store()


def _set_mfa_cookie(response: Response, user_id: str, security_epoch: int) -> None:
    """Set the short-lived challenge cookie proving the password step passed."""
    # "mfa" is a signed-token type label, not a credential.
    token = create_token(
        user_id,
        _secret(),
        ttl_s=MFA_TTL_S,
        token_type="mfa",  # nosec B106
        security_epoch=security_epoch,
    )
    response.set_cookie(
        MFA_COOKIE,
        token,
        max_age=MFA_TTL_S,
        httponly=True,
        secure=True,
        samesite="strict",
        path=_REFRESH_PATH,
    )


def _mfa_challenge_user(request: Request) -> tuple[str, int] | None:
    """The user and epoch carried by a valid, type-correct MFA challenge."""
    raw = request.cookies.get(MFA_COOKIE)
    if not raw:
        return None
    result = verify_token(raw, _secret(), expected_type="mfa")
    if result is None:
        return None
    user_id = str(result["user_id"])
    if result["epoch"] != _lazy_store().session_epoch(user_id):
        return None
    return user_id, int(result["epoch"])


def _secret() -> str:
    return get_auth_secret()


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=8)
    display_name: str = Field(..., min_length=1)


class LoginRequest(BaseModel):
    email: str
    password: str


class EmailVerificationRequest(BaseModel):
    """Request body for completing registration email verification."""

    email: str = Field(..., min_length=3)
    token: str = Field(..., min_length=16)


class ResendEmailVerificationRequest(BaseModel):
    """Request body for non-enumerating verification mail resend."""

    email: str = Field(..., min_length=3)


class PasswordResetRequest(BaseModel):
    """Request body for non-enumerating password reset mail."""

    email: str = Field(..., min_length=3)


class PasswordResetConfirmRequest(BaseModel):
    """Request body for consuming a password reset token."""

    email: str = Field(..., min_length=3)
    token: str = Field(..., min_length=16)
    password: str = Field(..., min_length=8)


class PreferencesRequest(BaseModel):
    """Account preferences to merge; ``time_zone``, when present, must be an IANA zone name.

    When ``set_if_missing`` is ``True``, keys already persisted with a non-empty
    value are left untouched atomically and the authoritative stored preferences
    are returned.
    """

    preferences: dict[str, Any]
    set_if_missing: bool = False

    @field_validator("preferences")
    @classmethod
    def _valid_time_zone(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Refuse a ``time_zone`` that is not an IANA zone name (422)."""
        if TIME_ZONE_PREFERENCE in value:
            require_time_zone(value[TIME_ZONE_PREFERENCE])
        return value


def _user_dict(user: Any) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "created_at": user.created_at,
        "email_verified_at": user.email_verified_at,
        "preferences": user.preferences,
    }


def _set_session_cookies(response: Response, access: str, refresh: str, csrf: str) -> None:
    response.set_cookie(
        ACCESS_COOKIE,
        access,
        max_age=ACCESS_TTL_S,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        max_age=REFRESH_TTL_S,
        httponly=True,
        secure=True,
        samesite="strict",
        path=_REFRESH_PATH,
    )
    # Readable by JS so the SPA can echo it in the X-CSRF-Token header.
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=REFRESH_TTL_S,
        httponly=False,
        secure=True,
        samesite="strict",
        path="/",
    )


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path=_REFRESH_PATH)
    response.delete_cookie(CSRF_COOKIE, path="/")


def _issue_session(response: Response, user_id: str, security_epoch: int) -> dict[str, Any]:
    """Mint an access + rotating refresh token for a user, set the cookies, and
    return the body (access token + csrf) for non-cookie clients."""
    # "access" is a signed-token type label, not a credential.
    access = create_token(
        user_id,
        _secret(),
        ttl_s=ACCESS_TTL_S,
        token_type="access",  # nosec B106
        security_epoch=security_epoch,
    )
    refresh = new_refresh_token()
    csrf = new_csrf_token()
    _refresh_store().issue(user_id, refresh, security_epoch=security_epoch)
    _set_session_cookies(response, access, refresh, csrf)
    return {"token": access, "csrf": csrf}


def _verification_flow() -> EmailVerificationFlow:
    """Build the process-wide email verification flow from provider stores."""
    return EmailVerificationFlow(
        user_store=_lazy_store(),
        token_store=get_email_verification_store(),
        mail_store=get_mail_store(),
        mail_service=get_mail_service(),
    )


def _account_recovery_flow() -> AccountRecoveryFlow:
    """Build the process-wide account recovery flow from provider stores."""
    return AccountRecoveryFlow(
        user_store=_lazy_store(),
        token_store=get_email_verification_store(),
        mail_store=get_mail_store(),
        mail_service=get_mail_service(),
    )


def _security_notification_flow() -> SecurityNotificationFlow:
    """Build the process-wide security notification flow from provider stores."""
    return SecurityNotificationFlow(
        mail_store=get_mail_store(),
        mail_service=get_mail_service(),
    )


def _security_event_id() -> str:
    return uuid.uuid4().hex


def _audit_request_context(request: Request) -> _AuditRequestContext:
    """Return bounded request correlation inputs for pseudonymous audit storage."""
    request_id = str(getattr(request.state, "request_id", "") or "")
    if len(request_id) > 128:
        request_id = hashlib.sha256(request_id.encode("utf-8")).hexdigest()
    return {
        "source_ip": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
        "request_id": request_id or None,
    }


def _audit_event(
    request: Request,
    event_type: str,
    outcome: str,
    *,
    user_id: str | None = None,
    subject: str | None = None,
    metadata: dict[str, bool | int | str] | None = None,
) -> None:
    """Persist one event without retaining raw account or source identity."""
    _audit().append(
        event_type,
        outcome,
        user_id=user_id,
        subject=subject,
        metadata=metadata,
        **_audit_request_context(request),
    )


def _audit_login_success(request: Request, user: User, *, mfa_satisfied: bool) -> None:
    """Persist a successful login and atomic first-seen-client detection."""
    _audit().record_login_success(
        user_id=user.id,
        subject=user.email,
        mfa_satisfied=mfa_satisfied,
        **_audit_request_context(request),
    )


def _raise_mfa_locked(request: Request, user_id: str, action: str, retry_after: int) -> None:
    _audit_event(
        request,
        f"mfa_{action}_failed",
        "locked",
        user_id=user_id,
        metadata={"reason": "attempt_limit"},
    )
    raise HTTPException(
        429,
        "Too many failed MFA attempts; the action is temporarily locked.",
        headers={"Retry-After": str(retry_after)},
    ) from None


def _check_mfa_attempt_gate(request: Request, user_id: str, action: str) -> MFAAttemptGuard:
    guard = _mfa_attempts()
    retry = guard.retry_after(user_id, action)
    if retry > 0:
        _raise_mfa_locked(request, user_id, action, retry)
    return guard


def _record_bad_mfa_code(
    request: Request,
    guard: MFAAttemptGuard,
    user_id: str,
    action: str,
) -> None:
    retry = guard.record_failure(user_id, action)
    if retry > 0:
        _raise_mfa_locked(request, user_id, action, retry)
    _audit_event(
        request,
        f"mfa_{action}_failed",
        "failure",
        user_id=user_id,
        metadata={"reason": "invalid_factor"},
    )
    raise HTTPException(401, "Invalid code") from None


def _issue_session_with_login_alert(
    response: Response,
    user: User,
    *,
    mfa_satisfied: bool,
    security_epoch: int,
) -> dict[str, Any]:
    session = _issue_session(response, user.id, security_epoch)
    _security_notification_flow().queue_login_alert(
        user=user,
        event_id=_security_event_id(),
        mfa_satisfied=mfa_satisfied,
    )
    return session


@router.post("/register", status_code=201)
def register(req: RegisterRequest, response: Response) -> Any:
    """Create an unverified account and queue registration confirmation mail."""
    try:
        ensure_password_not_breached(req.password)
    except BreachedPasswordError:
        raise HTTPException(400, "Choose a password not found in known breach data") from None
    try:
        result = _verification_flow().register_user(
            email=req.email,
            display_name=req.display_name,
            password=req.password,
        )
    except ValueError:
        raise HTTPException(409, "Email already registered") from None
    _clear_session_cookies(response)
    return {"verification_required": True, "user": _user_dict(result.user)}


@router.post("/login")
def login(req: LoginRequest, request: Request, response: Response) -> Any:
    """Authenticate a verified account and issue a session."""
    # Key the lockout guard and the user lookup off the same canonical email so
    # a case variant cannot open a separate lockout bucket or dodge the account.
    email = normalise_email(req.email)
    guard = _guard()
    retry = guard.retry_after(email)
    if retry > 0:
        _audit_event(
            request,
            "login_failed",
            "locked",
            subject=email,
            metadata={"reason": "account_lockout"},
        )
        raise HTTPException(
            429,
            "Too many failed attempts; the account is temporarily locked.",
            headers={"Retry-After": str(retry)},
        ) from None
    store = _lazy_store()
    user = store.verify_password(email, req.password)
    if user is None:
        locked_for = guard.record_failure(email)
        _audit_event(
            request,
            "login_failed",
            "locked" if locked_for else "failure",
            subject=email,
            metadata={"reason": "invalid_credentials"},
        )
        if locked_for:
            raise HTTPException(
                429,
                "Too many failed attempts; the account is temporarily locked.",
                headers={"Retry-After": str(locked_for)},
            ) from None
        raise HTTPException(401, "Invalid credentials") from None
    guard.record_success(email)
    if user.email_verified_at is None:
        _audit_event(
            request,
            "login_failed",
            "denied",
            user_id=user.id,
            subject=email,
            metadata={"reason": "email_unverified"},
        )
        _clear_session_cookies(response)
        raise HTTPException(
            403,
            {
                "code": "email_verification_required",
                "message": "Email verification required",
            },
        ) from None
    snapshot = store.session_identity_snapshot(user.id)
    if snapshot is None or snapshot[0] != email:
        raise HTTPException(401, "Account identity changed during login") from None
    security_epoch = snapshot[1]
    # If the account has a second factor, the password alone does not grant a
    # session — issue a short-lived challenge and require the TOTP step.
    if _mfa().is_enabled(user.id) or _passkeys().has_credentials(user.id):
        _audit_event(
            request,
            "login_mfa_challenged",
            "challenge",
            user_id=user.id,
            subject=email,
        )
        _set_mfa_cookie(response, user.id, security_epoch)
        return {"mfa_required": True}
    _audit_login_success(request, user, mfa_satisfied=False)
    return {
        **_issue_session_with_login_alert(
            response, user, mfa_satisfied=False, security_epoch=security_epoch
        ),
        "user": _user_dict(user),
    }


@router.post("/email/verify")
def verify_email(req: EmailVerificationRequest) -> Any:
    """Consume a registration verification token and unlock normal login."""
    if not _verification_flow().verify(email=req.email, raw_token=req.token):
        raise HTTPException(400, "Invalid or expired verification token") from None
    return {"email_verified": True}


@router.post("/email/resend-verification", status_code=202)
def resend_verification_email(req: ResendEmailVerificationRequest) -> Any:
    """Queue verification mail when needed without revealing account existence."""
    _verification_flow().resend(email=req.email)
    return {"status": "verification_if_needed"}


@router.post("/password-reset/request", status_code=202)
def request_password_reset(req: PasswordResetRequest, request: Request) -> Any:
    """Queue password reset mail when safe without revealing account existence."""
    _account_recovery_flow().request_password_reset(email=req.email)
    _audit_event(
        request,
        "password_reset_requested",
        "accepted",
        subject=normalise_email(req.email),
    )
    return {"status": "reset_if_needed"}


@router.post("/password-reset/confirm")
def confirm_password_reset(
    req: PasswordResetConfirmRequest,
    request: Request,
    response: Response,
) -> Any:
    """Consume a password reset token, rotate the password, and clear sessions."""
    try:
        ensure_password_not_breached(req.password)
    except BreachedPasswordError:
        raise HTTPException(400, "Choose a password not found in known breach data") from None
    result = _account_recovery_flow().confirm_password_reset(
        email=req.email,
        raw_token=req.token,
        new_password=req.password,
    )
    if result is None:
        _audit_event(
            request,
            "password_reset_failed",
            "failure",
            subject=normalise_email(req.email),
            metadata={"reason": "invalid_or_expired"},
        )
        raise HTTPException(400, "Invalid or expired password reset token") from None
    _refresh_store().revoke_user(result.user.id)
    _security_notification_flow().queue_password_changed(
        user=result.user,
        event_id=result.token_id,
        reason="password_reset",
    )
    _clear_session_cookies(response)
    _audit_event(
        request,
        "password_reset_succeeded",
        "success",
        user_id=result.user.id,
        subject=result.user.email,
    )
    # Response field name, not a secret.
    return {"password_reset": True}  # nosec B105


@router.post("/refresh")
def refresh(request: Request, response: Response) -> Any:
    """Rotate the refresh cookie and issue a fresh access token. Reuse of an
    already-rotated token revokes the whole family (theft response → 401)."""
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise HTTPException(401, "No refresh token") from None
    rotated = new_refresh_token()
    rotated_identity = _refresh_store().rotate_with_epoch(raw, rotated)
    if rotated_identity is None:
        _clear_session_cookies(response)
        raise HTTPException(401, "Invalid or reused refresh token") from None
    user_id, security_epoch = rotated_identity
    # "access" is a signed-token type label, not a credential.
    access = create_token(
        user_id,
        _secret(),
        ttl_s=ACCESS_TTL_S,
        token_type="access",  # nosec B106
        security_epoch=security_epoch,
    )
    csrf = new_csrf_token()
    _set_session_cookies(response, access, rotated, csrf)
    return {"token": access, "csrf": csrf}


@router.post("/logout")
def logout(request: Request, response: Response) -> Any:
    """Revoke this session's refresh token and clear the cookies."""
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        _refresh_store().revoke(raw)
    _clear_session_cookies(response)
    return {"status": "logged_out"}


@router.post("/logout-all")
def logout_all(request: Request, response: Response) -> Any:
    """Revoke every refresh token for the caller (log out all devices)."""
    user_id = _extract_user_id(request)
    _refresh_store().revoke_user(user_id)
    _clear_session_cookies(response)
    return {"status": "logged_out_all"}


_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _extract_user_id(request: Request) -> str:
    """Resolve the caller's full session on routes the auth middleware exempts.

    Uses the middleware's order and CSRF rule: the Bearer header first, then the
    httpOnly access cookie; a cookie-authenticated mutating request must echo the
    readable CSRF cookie in ``X-CSRF-Token`` (refresh and logout do not call this).
    """
    uid: str | None = getattr(request.state, "user_id", None)
    if uid is not None:
        return uid
    authorization = request.headers.get("Authorization", "")
    bearer = authorization[7:] if authorization.startswith("Bearer ") else ""
    token = bearer or request.cookies.get(ACCESS_COOKIE, "")
    if not token:
        raise HTTPException(401, "Not authenticated") from None
    # A full ``access`` session only — never an ``mfa`` password-step challenge.
    result = verify_token(token, _secret(), expected_type="access")
    if result is None or result["epoch"] != _lazy_store().session_epoch(result["user_id"]):
        raise HTTPException(401, "Invalid or expired token") from None
    if not bearer and request.method in _MUTATING_METHODS:
        header_csrf = request.headers.get("X-CSRF-Token", "")
        cookie_csrf = request.cookies.get(CSRF_COOKIE, "")
        if not cookie_csrf or not hmac.compare_digest(header_csrf, cookie_csrf):
            raise HTTPException(403, "CSRF check failed") from None
    uid_val: str = result["user_id"]
    return uid_val


@router.get("/me")
def get_me(request: Request) -> Any:
    user_id = _extract_user_id(request)
    store = _lazy_store()
    user = store.get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found") from None
    return _user_dict(user)


@router.patch("/preferences")
def update_preferences(req: PreferencesRequest, request: Request) -> Any:
    """Atomically merge account preferences, preserving unrelated keys."""
    user_id = _extract_user_id(request)
    store = _lazy_store()
    user = store.update_preferences(
        user_id,
        req.preferences,
        set_if_missing=req.set_if_missing,
    )
    if user is None:
        raise HTTPException(404, "User not found") from None
    return {"preferences": user.preferences}


# ── TOTP multi-factor authentication ─────────────────────────────


class MFACodeRequest(BaseModel):
    code: str = Field(..., min_length=4, max_length=20)


@router.get("/mfa/status")
def mfa_status(request: Request) -> Any:
    """Whether the caller has TOTP enabled."""
    return {"enabled": _mfa().is_enabled(_extract_user_id(request))}


@router.post("/mfa/enroll")
def mfa_enroll(request: Request) -> Any:
    """Begin TOTP enrollment: generate a secret and the otpauth provisioning URI
    (the client renders the QR). Not active until confirmed with a valid code."""
    user_id = _extract_user_id(request)
    store = _lazy_store()
    user = store.get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found") from None
    secret = pyotp.random_base32()
    _audit_event(request, "mfa_enrollment_started", "success", user_id=user_id)
    _mfa().start_enrollment(user_id, secret)
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=_TOTP_ISSUER)
    return {"secret": secret, "provisioning_uri": uri}


@router.post("/mfa/enable")
def mfa_enable(req: MFACodeRequest, request: Request) -> Any:
    """Confirm enrollment with a TOTP code; returns one-time recovery codes (shown
    once). After this, login requires the second factor."""
    user_id = _extract_user_id(request)
    store = _lazy_store()
    user = store.get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found") from None
    pending = _mfa().pending_secret(user_id)
    if pending is None:
        _audit_event(
            request,
            "mfa_enable_failed",
            "denied",
            user_id=user_id,
            metadata={"reason": "no_pending_enrollment"},
        )
        raise HTTPException(400, "No enrollment in progress") from None
    attempt_guard = _check_mfa_attempt_gate(request, user_id, "enable")
    if not _accept_totp(user_id, pending, req.code):
        _record_bad_mfa_code(request, attempt_guard, user_id, "enable")
    recovery = _new_recovery_codes()
    _audit_event(request, "mfa_enabled", "success", user_id=user_id)
    _security_notification_flow().queue_mfa_enabled(
        user=user,
        event_id=_security_event_id(),
    )
    _mfa().confirm_enrollment(user_id, recovery)
    attempt_guard.record_success(user_id, "enable")
    return {"enabled": True, "recovery_codes": recovery}


def _totp_clock() -> datetime:
    """Return the time TOTP codes are checked against (the current UTC time)."""
    return datetime.now(UTC)


def _accept_totp(user_id: str, secret: str, code: str) -> bool:
    """Accept a TOTP code for one time step, never twice.

    The code may match the current step or one step either side (the window the
    endpoints always allowed); the matched step must be later than every step already
    accepted for the account, so a seen code cannot be replayed inside the window.
    """
    totp = pyotp.TOTP(secret)
    current = totp.timecode(_totp_clock())
    for step in (current - 1, current, current + 1):
        if hmac.compare_digest(totp.generate_otp(step), code):
            return _mfa().accept_totp_step(user_id, step)
    return False


@router.post("/mfa/verify")
def mfa_verify(req: MFACodeRequest, request: Request, response: Response) -> Any:
    """Second login step: exchange the MFA challenge cookie + a TOTP (or recovery)
    code for a real session."""
    challenge = _mfa_challenge_user(request)
    if challenge is None:
        _audit_event(
            request,
            "mfa_verify_failed",
            "denied",
            metadata={"reason": "missing_or_expired_challenge"},
        )
        raise HTTPException(401, "No or expired MFA challenge") from None
    user_id, security_epoch = challenge
    attempt_guard = _check_mfa_attempt_gate(request, user_id, "verify")
    secret = _mfa().active_secret(user_id)
    ok = secret is not None and _accept_totp(user_id, secret, req.code)
    if not ok:
        ok = _mfa().consume_recovery(user_id, req.code)
    if not ok:
        _record_bad_mfa_code(request, attempt_guard, user_id, "verify")
    attempt_guard.record_success(user_id, "verify")
    response.delete_cookie(MFA_COOKIE, path=_REFRESH_PATH)
    store = _lazy_store()
    user = store.get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found") from None
    _audit_event(request, "mfa_verified", "success", user_id=user_id)
    _audit_login_success(request, user, mfa_satisfied=True)
    return {
        **_issue_session_with_login_alert(
            response, user, mfa_satisfied=True, security_epoch=security_epoch
        ),
        "user": _user_dict(user),
    }


@router.post("/mfa/disable")
def mfa_disable(req: MFACodeRequest, request: Request) -> Any:
    """Turn TOTP off (requires a current code to prove possession)."""
    user_id = _extract_user_id(request)
    store = _lazy_store()
    user = store.get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found") from None
    secret = _mfa().active_secret(user_id)
    if secret is None:
        _audit_event(
            request,
            "mfa_disable_failed",
            "denied",
            user_id=user_id,
            metadata={"reason": "mfa_not_enabled"},
        )
        raise HTTPException(400, "MFA is not enabled") from None
    attempt_guard = _check_mfa_attempt_gate(request, user_id, "disable")
    if not _accept_totp(user_id, secret, req.code):
        _record_bad_mfa_code(request, attempt_guard, user_id, "disable")
    _audit_event(request, "mfa_disabled", "success", user_id=user_id)
    _security_notification_flow().queue_mfa_disabled(
        user=user,
        event_id=_security_event_id(),
    )
    _mfa().disable(user_id)
    attempt_guard.record_success(user_id, "disable")
    return {"enabled": False}


@router.get("/audit/events")
def get_auth_audit_events(
    request: Request,
    user_id: str | None = None,
    event_type: str | None = None,
    before_sequence: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=200),
) -> dict[str, Any]:
    """Query verified authentication events as an explicitly configured operator."""
    operator_id = _extract_user_id(request)
    if not is_operator(operator_id):
        raise HTTPException(403, "Operator role required") from None
    store = _audit()
    integrity = store.verify_integrity()
    if not integrity.valid:
        return {
            "events": [],
            "integrity": {
                "valid": False,
                "verified_events": integrity.verified_events,
                "first_invalid_sequence": integrity.first_invalid_sequence,
                "head_sequence": integrity.head_sequence,
                "head_event_mac": integrity.head_event_mac,
            },
        }
    try:
        events = store.list_events(
            user_id=user_id,
            event_type=event_type,
            before_sequence=before_sequence,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return {
        "events": [event.to_dict() for event in events],
        "integrity": {
            "valid": True,
            "verified_events": integrity.verified_events,
            "first_invalid_sequence": None,
            "head_sequence": integrity.head_sequence,
            "head_event_mac": integrity.head_event_mac,
        },
    }
