# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth
"""WebSocket authentication.

Prefers the httpOnly access cookie (sent automatically on the same-origin upgrade
handshake — no token in the URL, which can leak via logs/referrers); falls back to
the ``?token=`` query parameter for non-browser clients.
"""

from __future__ import annotations

from typing import cast

from fastapi import WebSocket, status

from fluctara.platform.auth import ACCESS_COOKIE, get_auth_secret, verify_token
from fluctara.platform.user_store_provider import get_user_store


def _ws_secret() -> str:
    return get_auth_secret()


async def authenticate_ws(ws: WebSocket) -> str | None:
    """Authenticate a WebSocket via the access cookie or ``?token=``.

    Accepts the connection if valid, closes with a policy violation if not.
    """
    token = ws.cookies.get(ACCESS_COOKIE) or ws.query_params.get("token", "").strip()
    secret = _ws_secret()

    if not token or not secret:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return None

    # Only a full ``access`` session may open a socket — reject an ``mfa``
    # password-step challenge or any other typed token.
    result = verify_token(token, secret, expected_type="access")
    if result is None or result["epoch"] != get_user_store().session_epoch(result["user_id"]):
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return None

    ws.state.user_id = result["user_id"]
    ws.state.security_epoch = result["epoch"]
    await ws.accept()
    return cast(str, result["user_id"])
