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
the ``?token=`` query parameter for non-browser clients. A handshake that carries an
``Origin`` header (every browser sends one) must come from an origin the app admits
for CORS, so a page elsewhere cannot open an authenticated socket (cross-site
WebSocket hijacking); SameSite=Strict cookies already block the cookie path, and
this also covers a token the page has obtained.
"""

from __future__ import annotations

from typing import cast

import anyio
from fastapi import WebSocket, status

from fluctara.api.v1.plan_access import plan_frame
from fluctara.config import load_config
from fluctara.platform.auth import ACCESS_COOKIE, get_auth_secret, verify_token
from fluctara.platform.user_store_provider import get_user_store


def biometric_choice_required_frame(reason: str = "missing_grant") -> dict[str, str]:
    """Build the ``PUR-BIOMETRIC`` socket refusal frame with its gate reason.

    Parameters
    ----------
    reason : str
        Coded denial reason from :class:`~fluctara.privacy.rights.ProcessingGate`
        (for example ``"missing_grant"``, ``"withdrawn"``, ``"expired"``,
        ``"restricted"``, or ``"objected"``).
        Defaults to ``"missing_grant"``.

    Returns
    -------
    dict[str, str]
        Fresh WebSocket error frame matching REST ``403 privacy_choice_required``.
    """
    return {
        "type": "error",
        "code": "privacy_choice_required",
        "purpose": "PUR-BIOMETRIC",
        "reason": reason,
    }


def device_choice_required_frame(reason: str = "missing_grant") -> dict[str, str]:
    """Build the ``PUR-DEVICE`` socket refusal frame with its gate reason.

    Parameters
    ----------
    reason : str
        Coded denial reason from :class:`~fluctara.privacy.rights.ProcessingGate`
        (for example ``"missing_grant"``, ``"withdrawn"``, ``"expired"``,
        ``"restricted"``, or ``"objected"``).
        Defaults to ``"missing_grant"``.

    Returns
    -------
    dict[str, str]
        Fresh WebSocket error frame matching REST ``403 privacy_choice_required``.
    """
    return {
        "type": "error",
        "code": "privacy_choice_required",
        "purpose": "PUR-DEVICE",
        "reason": reason,
    }


BIOMETRIC_CHOICE_REQUIRED: dict[str, str] = biometric_choice_required_frame()
"""Default ``PUR-BIOMETRIC`` refusal frame when no grant has been recorded."""

DEVICE_CHOICE_REQUIRED: dict[str, str] = device_choice_required_frame()
"""Default ``PUR-DEVICE`` refusal frame when no grant has been recorded."""


def _ws_secret() -> str:
    """Read the same signing secret used to authenticate HTTP tokens."""
    return get_auth_secret()


def _origin_allowed(ws: WebSocket) -> bool:
    """Whether the handshake's ``Origin``, if any, is one the app admits.

    The list is the app's CORS origins (``app.state.websocket_origins``, set by
    ``create_app``), or the configured CORS origins for an app built another way.
    """
    origin = ws.headers.get("origin")
    if origin is None:
        return True
    allowed = getattr(ws.app.state, "websocket_origins", None)
    if allowed is None:
        allowed = load_config().cors_origins
    return origin in allowed


async def authenticate_ws(ws: WebSocket) -> str | None:
    """Authenticate a WebSocket via the access cookie or ``?token=``.

    Accepts the connection if valid, closes with a policy violation if not —
    including a browser handshake from an origin the app does not admit.
    """
    token = ws.cookies.get(ACCESS_COOKIE) or ws.query_params.get("token", "").strip()
    secret = _ws_secret()

    if not token or not secret or not _origin_allowed(ws):
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return None

    # Only a full ``access`` session may open a socket — reject an ``mfa``
    # password-step challenge or any other typed token.
    result = verify_token(token, secret, expected_type="access")
    if result is None:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return None
    current_epoch = await anyio.to_thread.run_sync(
        lambda uid: get_user_store().session_epoch(uid), result["user_id"]
    )
    if result["epoch"] != current_epoch:
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return None

    from fluctara.privacy.cleanup_reads import unavailable

    purposes: frozenset[str] = getattr(ws.state, "cleanup_purposes", frozenset())
    if bool(purposes) and await anyio.to_thread.run_sync(unavailable, result["user_id"], purposes):
        await ws.close(code=status.WS_1013_TRY_AGAIN_LATER, reason="consent_cleanup_pending")
        return None

    ws.state.user_id = result["user_id"]
    ws.state.security_epoch = result["epoch"]
    ws.state.token_exp = float(result["exp"])
    await ws.accept()
    return cast(str, result["user_id"])


async def authenticate_paid_ws(ws: WebSocket) -> str | None:
    """Authenticate the socket of a paid feature and check the plan of its account.

    Parameters
    ----------
    ws : WebSocket
        Socket whose route is in :data:`fluctara.platform.paid_routes.PAID_ROUTES`.

    Returns
    -------
    str | None
        Account of the socket, or None after the socket was closed. An account without the
        plan first receives a ``membership_required`` frame naming the feature. When the
        plan is unknown, the frame is ``membership_unavailable`` and the code 1013.
    """
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return None
    refusal = await plan_frame(ws, user_id)
    if refusal is None:
        return user_id
    await ws.send_json(refusal)
    unknown = refusal["code"] == "membership_unavailable"
    await ws.close(
        code=status.WS_1013_TRY_AGAIN_LATER if unknown else status.WS_1008_POLICY_VIOLATION,
        reason=refusal["code"],
    )
    return None
