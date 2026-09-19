# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API Dependencies
"""Shared FastAPI dependencies for auth-scoped endpoints."""

from __future__ import annotations

from fastapi import HTTPException, Request


def get_current_user_id(request: Request) -> str:
    """Extract authenticated user_id from request state.

    The AuthMiddleware sets request.state.user_id from the verified JWT.
    Endpoints that operate on user data MUST use this instead of accepting
    user_id from URL path or request body.
    """
    uid: str | None = getattr(request.state, "user_id", None)
    if uid is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return uid


def require_operator(request: Request) -> str:
    """Require the authenticated caller to hold the operator role.

    Function-level authorisation (BFLA control) for operator-shaped routes —
    monitoring telemetry and tenant-global operator configuration — that
    expose or mutate deployment-operator state rather than per-user resources.
    Authentication alone is insufficient: the caller must be on the operator
    allowlist (``FLUCTARA_OPERATOR_USERS``), which the AuthMiddleware resolves
    into ``request.state.is_operator``. Returns the operator's user_id, or
    raises ``401`` when unauthenticated and ``403`` when authenticated but not
    an operator.
    """
    uid = get_current_user_id(request)
    if not getattr(request.state, "is_operator", False):
        raise HTTPException(status_code=403, detail="Operator role required")
    return uid


def require_same_account(claimed: str | None, caller: str) -> str:
    """Return ``caller``; a client-named account must be the caller's own.

    Legacy wire formats carry a ``user_id`` in the path, query or body. Behind the
    authentication middleware the token is authoritative: a request that names another
    account is refused with 403 whether or not that account exists, and a request that
    names none acts on the caller.
    """
    if claimed is not None and claimed != caller:
        raise HTTPException(status_code=403, detail="Forbidden")
    return caller
