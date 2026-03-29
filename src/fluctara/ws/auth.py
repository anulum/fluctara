# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""WebSocket authentication — validates token from query parameter."""

from __future__ import annotations

import os

from fastapi import WebSocket, status

from fluctara.platform.auth import verify_token


def _ws_secret() -> str:
    return os.environ.get("FLUCTARA_AUTH_SECRET", "")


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
    return result["user_id"]
