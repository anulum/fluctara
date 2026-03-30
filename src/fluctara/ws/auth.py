# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth
"""WebSocket authentication — validates token from query parameter."""

from __future__ import annotations

from typing import cast

from fastapi import WebSocket, status

from fluctara.platform.auth import verify_token


def _ws_secret() -> str:
    from fluctara.server import _AUTH_SECRET

    return _AUTH_SECRET


async def authenticate_ws(ws: WebSocket) -> str | None:
    """Validate token from ?token= query param. Returns user_id or None.

    Accepts the connection if valid, closes with 4401 if not.
    """
    token = ws.query_params.get("token", "").strip()
    secret = _ws_secret()

    if not token or not secret:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return None

    result = verify_token(token, secret)
    if result is None:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return None

    await ws.accept()
    return cast(str, result["user_id"])
