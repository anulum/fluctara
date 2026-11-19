# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Erased-account Sessions
"""After erasure an account's access token no longer opens HTTP routes or sockets.

A missing account row reads as epoch 0, the epoch every token of a new account
carries, so before the erasure tombstone the last access token kept working for its
remaining 15 minutes.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.platform.erasure_tombstones import record_erasure
from fluctara.platform.user_store_provider import get_user_store
from fluctara.server import _AUTH_SECRET, create_app

_APP = create_app()


def _erased_account_token() -> tuple[str, TestClient]:
    user = get_user_store().create_user("erased-session@fluctara.test", "Erased", "supersecret1")
    token = create_token(user.id, _AUTH_SECRET)
    client = TestClient(_APP)
    client.headers["Authorization"] = f"Bearer {token}"
    assert client.get("/api/v1/sessions/").status_code == 200
    assert get_user_store().delete_user(user.id)
    return token, client


def test_an_erased_accounts_token_is_refused_on_http() -> None:
    """An erased account's token is refused on http."""
    _token, client = _erased_account_token()
    response = client.get("/api/v1/sessions/")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or expired token"}


def test_an_erased_accounts_token_cannot_open_a_socket() -> None:
    """An erased account's token cannot open a socket."""
    token, _client = _erased_account_token()
    with (
        pytest.raises(WebSocketDisconnect),
        TestClient(_APP).websocket_connect(f"/ws/evs?token={token}") as ws,
    ):
        # An accepted socket answers any message; a refused one never gets this far.
        ws.send_json({"action": "status"})
        ws.receive_json()


def test_a_token_for_an_id_without_an_account_still_works() -> None:
    """Ids that never had a row keep epoch 0 (callers and tests mint such tokens)."""
    client = TestClient(_APP)
    client.headers["Authorization"] = f"Bearer {create_token('phantom-user', _AUTH_SECRET)}"
    assert client.get("/api/v1/sessions/").status_code == 200


def test_a_token_stale_before_erasure_cannot_reach_the_erasure_route() -> None:
    """Only a token current at erasure may replay it; an older one stays refused."""
    store = get_user_store()
    user = store.create_user("stale-erasure@fluctara.test", "Stale", "supersecret1")
    stale = create_token(user.id, _AUTH_SECRET, security_epoch=0)
    conn = store._get_conn()
    conn.execute("DELETE FROM users WHERE id = ?", (user.id,))
    record_erasure(conn, user.id, 3)
    conn.commit()
    client = TestClient(_APP)
    client.headers["Authorization"] = f"Bearer {stale}"
    response = client.delete("/api/v1/privacy/data?idempotency_key=stale-replay")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or expired token"}
