# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Marketplace Developer Tier Routes
"""Developer tiers over HTTP: requested by publishers, granted only by operators.

Drives both marketplace surfaces through the real application with bearer tokens:
``/api/v1/marketplace`` (the persistent store, on a database file of its own) and
``/api/v3/marketplace`` (the compat surface). A publisher's tier request leaves the
account unverified at the base share; only an operator on ``FLUCTARA_OPERATOR_USERS``
can grant a tier, the grant is audited with the operator id, and the public profile
never shows who granted it.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

import fluctara.api.v1.marketplacecompat as mp_module
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app

OPERATOR = "market-operator"


def _client(app: FastAPI, user_id: str | None) -> TestClient:
    """A test client for ``user_id``, or an anonymous one for ``None``."""
    c = TestClient(app)
    if user_id is not None:
        c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    """One application on its own database file, with one configured operator."""
    monkeypatch.setenv(OPERATOR_ENV, OPERATOR)
    for state in (
        mp_module._developers,
        mp_module._plugins,
        mp_module._slug_index,
        mp_module._installs,
        mp_module._reviews,
        mp_module._collections,
    ):
        state.clear()
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "app.db"), connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _db() -> Iterator[Session]:
        """Yield one session per request on this test's database file."""
        with sessions() as db:
            yield db

    application = create_app()
    application.dependency_overrides[get_db] = _db
    try:
        yield application
    finally:
        mp_module._developers.clear()
        engine.dispose()


class TestPersistentRoutes:
    """The rule over /api/v1/marketplace."""

    base = "/api/v1/marketplace/developers"

    def _register(self, app: FastAPI, tier: str = "premium") -> str:
        """Register a developer asking for ``tier``; check the base terms; return its id."""
        r = _client(app, "publisher").post(self.base, json={"display_name": "Pub", "tier": tier})
        assert r.status_code == 200, r.text
        body = r.json()
        assert (body["tier"], body["verified"], body["revenue_share_pct"]) == ("free", False, 70.0)
        assert body["requested_tier"] == tier
        return str(body["developer_id"])

    def test_a_publisher_asking_for_premium_gets_unverified_and_the_base_share(
        self, app: FastAPI
    ) -> None:
        """A publisher asking for premium is unverified at the base share everywhere it is shown."""
        did = self._register(app)
        public = _client(app, "viewer").get(f"{self.base}/{did}")
        assert public.status_code == 200
        assert (public.json()["tier"], public.json()["verified"]) == ("free", False)
        revenue = _client(app, "publisher").get(f"{self.base}/{did}/revenue").json()
        assert (revenue["tier"], revenue["revenue_share_pct"]) == ("free", 70.0)

    def test_an_unknown_requested_tier_is_refused(self, app: FastAPI) -> None:
        """Registration with an unknown tier is refused with 422."""
        r = _client(app, "publisher").post(self.base, json={"display_name": "P", "tier": "pro"})
        assert r.status_code == 422
        assert "unknown developer tier" in r.json()["detail"]

    def test_an_operator_grant_changes_both_and_is_audited(self, app: FastAPI) -> None:
        """An operator grant changes the mark and the share, is audited and hidden publicly."""
        did = self._register(app)
        operator = _client(app, OPERATOR)
        pending = operator.get(f"{self.base}/review")
        assert pending.status_code == 200
        assert [d["developer_id"] for d in pending.json()["developers"]] == [did]

        r = operator.post(f"{self.base}/{did}/tier", json={"tier": "premium"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert (body["tier"], body["verified"], body["revenue_share_pct"]) == (
            "premium",
            True,
            85.0,
        )
        (entry,) = body["tier_grants"]
        assert (entry["granted_by"], entry["previous_tier"]) == (OPERATOR, "free")
        assert operator.get(f"{self.base}/review").json()["developers"] == []

        # The public profile shows the granted terms but not who granted them.
        public = _client(app, "viewer").get(f"{self.base}/{did}").json()
        assert (public["tier"], public["verified"], public["revenue_share_pct"]) == (
            "premium",
            True,
            85.0,
        )
        assert "tier_grants" not in public
        listed = _client(app, "viewer").get(self.base).json()["developers"]
        assert all("tier_grants" not in d for d in listed)

    def test_a_non_operator_grant_is_refused(self, app: FastAPI) -> None:
        """Grants and the review list refuse non-operators and anonymous callers."""
        did = self._register(app)
        for caller in ("publisher", "someone-else"):
            r = _client(app, caller).post(f"{self.base}/{did}/tier", json={"tier": "premium"})
            assert r.status_code == 403
            assert _client(app, caller).get(f"{self.base}/review").status_code == 403
        assert (
            _client(app, None).post(f"{self.base}/{did}/tier", json={"tier": "premium"}).status_code
            == 401
        )
        stored = _client(app, "viewer").get(f"{self.base}/{did}").json()
        assert (stored["tier"], stored["verified"], stored["revenue_share_pct"]) == (
            "free",
            False,
            70.0,
        )

    def test_an_operator_grant_to_an_unknown_developer_or_tier(self, app: FastAPI) -> None:
        """A grant to an unknown developer is 404; an unknown tier is 422."""
        operator = _client(app, OPERATOR)
        assert (
            operator.post(f"{self.base}/missing/tier", json={"tier": "premium"}).status_code == 404
        )
        did = self._register(app)
        r = operator.post(f"{self.base}/{did}/tier", json={"tier": "platinum"})
        assert r.status_code == 422
        assert "unknown developer tier" in r.json()["detail"]


class TestCompatRoutes:
    """The rule over the locked /api/v3/marketplace compat surface."""

    base = "/api/v3/marketplace/developers"

    def _register(self, app: FastAPI, tier: str = "premium") -> str:
        """Register a developer asking for ``tier``; check the base terms; return its id."""
        r = _client(app, "publisher").post(self.base, json={"display_name": "Pub", "tier": tier})
        assert r.status_code == 200, r.text
        body = r.json()
        assert (body["tier"], body["verified"], body["revenue_share_pct"]) == ("free", False, 70.0)
        assert (body["requested_tier"], body["tier_grants"]) == (tier, [])
        return str(body["id"])

    def test_a_publisher_asking_for_premium_gets_unverified_and_the_base_share(
        self, app: FastAPI
    ) -> None:
        """A publisher asking for premium is unverified at the base share everywhere it is shown."""
        did = self._register(app)
        public = _client(app, "viewer").get(f"{self.base}/{did}").json()
        assert (public["tier"], public["verified"], public["revenue_share_pct"]) == (
            "free",
            False,
            70.0,
        )
        assert "tier_grants" not in public
        stats = _client(app, "viewer").get(f"{self.base}/{did}/stats").json()
        assert (stats["tier"], stats["revenue_share_pct"]) == ("free", 70.0)

    def test_the_compat_surface_offers_no_way_to_grant_a_tier(self, app: FastAPI) -> None:
        """The compat surface has no grant route, for operators or publishers."""
        did = self._register(app)
        for caller in (OPERATOR, "publisher"):
            r = _client(app, caller).post(f"{self.base}/{did}/tier", json={"tier": "premium"})
            assert r.status_code in (404, 405)
        public = _client(app, "viewer").get(f"{self.base}/{did}").json()
        assert (public["tier"], public["verified"]) == ("free", False)
