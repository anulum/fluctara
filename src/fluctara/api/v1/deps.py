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
