# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Partners Compat Authorisation Tests
"""Authentication + ownership tests for /api/v4/partners/*.

The partner-management surface issues API keys and stores per-partner tier,
webhook, usage and rate-limit state. Ported from the single-user CCW
standalone, its whole surface answered any caller with no bearer token, and
even an authenticated caller could act on ANY partner by id (rotate its API
key, change its tier, read its usage). These tests pin both closures: an
anonymous client is 401 on every route, and one authenticated caller cannot
touch another caller's partner (a foreign id is an indistinguishable 404).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.partnerscompat as partners_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _reset_state() -> None:
    partners_module._partners.clear()


@pytest.fixture
def anon() -> TestClient:
    # An explicitly token-less client — the routes-suite ``client`` fixture
    # injects a bearer token, so it would never exercise the 401 path.
    return TestClient(create_app())


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


# (method, path) for every partners route. POST/PATCH bodies are sent empty:
# the identity gate refuses before any body validation runs.
ROUTES = [
    ("post", "/api/v4/partners"),
    ("get", "/api/v4/partners/prt_x"),
    ("patch", "/api/v4/partners/prt_x/tier?tier=growth"),
    ("post", "/api/v4/partners/prt_x/regenerate-key"),
    ("post", "/api/v4/partners/prt_x/webhooks"),
    ("get", "/api/v4/partners/prt_x/webhooks/history"),
    ("get", "/api/v4/partners/prt_x/usage"),
    ("get", "/api/v4/partners/prt_x/rate-limit"),
]


class TestPartnersRequireIdentity:
    @pytest.mark.parametrize(("method", "path"), ROUTES)
    def test_anonymous_is_401(self, anon: TestClient, method: str, path: str) -> None:
        kwargs: dict[str, Any] = {"json": {}} if method in ("post", "patch") else {}
        assert anon.request(method.upper(), path, **kwargs).status_code == 401


class TestPartnersOwnerScope:
    """A partner is only reachable by the caller that registered it."""

    def _register(self, client: TestClient) -> str:
        r = client.post(
            "/api/v4/partners",
            json={"name": "Alice", "email": "a@x.example", "company": "Acme"},
        )
        assert r.status_code == 200
        pid: str = r.json()["partner_id"]
        return pid

    def test_foreign_caller_cannot_read_or_mutate(self) -> None:
        alice = _as("alice")
        mallory = _as("mallory")
        pid = self._register(alice)
        original_key = partners_module._partners[pid]["api_key"]

        # Every foreign access is an indistinguishable 404 — no existence oracle.
        assert mallory.get(f"/api/v4/partners/{pid}").status_code == 404
        assert (
            mallory.patch(f"/api/v4/partners/{pid}/tier", params={"tier": "growth"}).status_code
            == 404
        )
        assert mallory.post(f"/api/v4/partners/{pid}/regenerate-key").status_code == 404
        assert (
            mallory.post(
                f"/api/v4/partners/{pid}/webhooks",
                json={"url": "https://evil.example", "events": []},
            ).status_code
            == 404
        )
        assert mallory.get(f"/api/v4/partners/{pid}/webhooks/history").status_code == 404
        assert mallory.get(f"/api/v4/partners/{pid}/usage").status_code == 404
        assert mallory.get(f"/api/v4/partners/{pid}/rate-limit").status_code == 404

        # The victim's key and tier are untouched, and the owner still has access.
        assert partners_module._partners[pid]["api_key"] == original_key
        assert alice.get(f"/api/v4/partners/{pid}").status_code == 200

    def test_owner_field_is_never_serialised(self) -> None:
        alice = _as("alice")
        pid = self._register(alice)
        body = alice.get(f"/api/v4/partners/{pid}").json()
        assert "owner" not in body
        usage = alice.get(f"/api/v4/partners/{pid}/usage").json()
        assert "owner" not in usage
