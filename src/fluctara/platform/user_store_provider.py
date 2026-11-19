# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared user-store provider
"""Single process-wide :class:`UserStore` instance.

Auth credentials live in their own SQLite store (``auth.db``), deliberately
separate from the ORM database. Both the auth routes and the ORM identity
bridge must read the *same* store instance — otherwise an in-memory store used
in tests would hold users in one instance and be queried through another. This
module owns that single instance and the env-derived path resolution.
"""

from __future__ import annotations

from fluctara.config import auth_db_path, previous_auth_secrets
from fluctara.platform.auth import get_auth_secret
from fluctara.platform.auth_audit_store import AuthAuditStore, derive_auth_audit_key
from fluctara.platform.email_verification_store import EmailVerificationStore
from fluctara.platform.login_guard import LoginGuard
from fluctara.platform.mfa_attempt_guard import MFAAttemptGuard
from fluctara.platform.mfa_store import MFAStore
from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.store import UserStore

_store: UserStore | None = None
_refresh_store: RefreshTokenStore | None = None
_login_guard: LoginGuard | None = None
_mfa_attempt_guard: MFAAttemptGuard | None = None
_mfa_store: MFAStore | None = None
_email_verification_store: EmailVerificationStore | None = None
_auth_audit_store: AuthAuditStore | None = None
_passkey_store: PasskeyStore | None = None


def _resolve_db_path() -> str:
    """Configured auth database path, or ``:memory:`` in dev/test."""
    return auth_db_path()


def get_user_store() -> UserStore:
    """Return the process-wide user store, creating it on first use."""
    global _store
    if _store is None:
        _store = UserStore(db_path=_resolve_db_path())
    return _store


def get_refresh_store() -> RefreshTokenStore:
    """Return the process-wide refresh-token store (shares the auth database)."""
    global _refresh_store
    if _refresh_store is None:
        _refresh_store = RefreshTokenStore(
            db_path=_resolve_db_path(), epoch_resolver=get_user_store().session_epoch
        )
    return _refresh_store


def get_login_guard() -> LoginGuard:
    """Return the process-wide login guard (shares the auth database)."""
    global _login_guard
    if _login_guard is None:
        _login_guard = LoginGuard(db_path=_resolve_db_path())
    return _login_guard


def get_mfa_attempt_guard() -> MFAAttemptGuard:
    """Return the process-wide MFA attempt guard (shares the auth database)."""
    global _mfa_attempt_guard
    if _mfa_attempt_guard is None:
        _mfa_attempt_guard = MFAAttemptGuard(db_path=_resolve_db_path())
    return _mfa_attempt_guard


def get_mfa_store() -> MFAStore:
    """Return the process-wide MFA store (shares the auth database)."""
    global _mfa_store
    if _mfa_store is None:
        _mfa_store = MFAStore(db_path=_resolve_db_path())
        if previous_auth_secrets():
            # After a rotation, move every row to the current secret at once, so the
            # previous one can be removed without stranding accounts that stay away.
            _mfa_store.reseal_all()
    return _mfa_store


def get_email_verification_store() -> EmailVerificationStore:
    """Return the process-wide email verification store on the auth database."""
    global _email_verification_store
    if _email_verification_store is None:
        _email_verification_store = EmailVerificationStore(db_path=_resolve_db_path())
    return _email_verification_store


def get_auth_audit_store() -> AuthAuditStore:
    """Return the process-wide tamper-evident authentication audit store."""
    global _auth_audit_store
    if _auth_audit_store is None:
        _auth_audit_store = AuthAuditStore(
            db_path=_resolve_db_path(),
            integrity_key=derive_auth_audit_key(get_auth_secret()),
        )
    return _auth_audit_store


def get_passkey_store() -> PasskeyStore:
    """Return the process-wide WebAuthn credential and ceremony store."""
    global _passkey_store
    if _passkey_store is None:
        _passkey_store = PasskeyStore(db_path=_resolve_db_path())
    return _passkey_store


def reset_user_store() -> None:
    """Drop the cached stores so the next getter rebuilds them.

    Test hook only — lets a test isolate its own in-memory auth stores.
    """
    global _store, _refresh_store, _login_guard, _mfa_attempt_guard, _mfa_store
    global _email_verification_store, _auth_audit_store, _passkey_store
    _store = None
    _refresh_store = None
    _login_guard = None
    _mfa_attempt_guard = None
    _mfa_store = None
    _email_verification_store = None
    _auth_audit_store = None
    _passkey_store = None
