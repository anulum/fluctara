# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apollo Compat Authorisation Tests
"""Authorisation tests for /api/v1/apollo/*.

The routes once kept per-account devices and vibe sessions, and an ownership fix confined
them to their creator. Nothing is stored any more: every route refuses an anonymous
caller, and one account's attempts leave nothing another account can see.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v1/apollo"

_ROUTES = [
    ("post", "/scan", None),
    ("post", "/connect", {}),
    ("post", "/disconnect", None),
    ("get", "/vibes", None),
    ("post", "/vibe/start", {"vibe": "energy"}),
    ("post", "/vibe/stop", {"session_id": "avs_x"}),
    ("post", "/intensity", {"session_id": "avs_x", "intensity": 0.1}),
    ("get", "/session/avs_x", None),
    ("get", "/recommend?state=tired&time_of_day=night", None),
]


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    """Return an unauthenticated client."""
    return TestClient(create_app())


def _auth(uid: str) -> dict[str, str]:
    """Return bearer headers for ``uid``."""
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


@pytest.mark.parametrize(("method", "path", "body"), _ROUTES)
def test_anonymous_is_401(
    app_client: TestClient, method: str, path: str, body: dict[str, object] | None
) -> None:
    """Every route refuses an anonymous caller."""
    r = app_client.request(method.upper(), f"{_E}{path}", json=body)
    assert r.status_code == 401


def test_one_accounts_attempts_leave_nothing_for_another(app_client: TestClient) -> None:
    """Alice's refused connect and vibe leave Bob with nothing to find or remove."""
    assert app_client.post(f"{_E}/connect", json={}, headers=_auth("alice")).status_code == 501
    assert (
        app_client.post(
            f"{_E}/vibe/start", json={"vibe": "energy"}, headers=_auth("alice")
        ).status_code
        == 501
    )
    bob = app_client.post(f"{_E}/disconnect", headers=_auth("bob"))
    assert bob.json() == {"disconnected": True, "removed_count": 0}
    assert app_client.get(f"{_E}/session/avs_x", headers=_auth("bob")).status_code == 404
