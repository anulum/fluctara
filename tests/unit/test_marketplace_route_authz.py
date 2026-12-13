# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Marketplace Route Authz
"""Check developer profiles, earnings and release ownership through the marketplace API."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session, sessionmaker

from fluctara.api.v1.marketplace import router
from fluctara.db.models import GenericStore
from fluctara.marketplace.orm_store import ORMPluginStore
from fluctara.middleware.auth import AuthMiddleware
from fluctara.platform.auth import create_token, get_auth_secret
from tests.marketplace_support import marketplace_database

_BASE = "/api/v1/marketplace"


@pytest.fixture
def app() -> FastAPI:
    """Expose the authenticated marketplace router and its OpenAPI document."""
    application = FastAPI()
    application.add_middleware(AuthMiddleware, secret=get_auth_secret())
    application.include_router(router)
    return application


@pytest.fixture
def sessions(app: FastAPI, tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    """Keep requests and independent storage checks on the same isolated file."""
    with marketplace_database(app, tmp_path) as database:
        yield database


@pytest.fixture
def developer(sessions: sessionmaker[Session]) -> str:
    """Register a developer and record an operator decision in the persistent store."""
    with sessions() as db:
        store = ORMPluginStore(db)
        record = store.register_developer("publisher", "Studio", "verified")
        identifier = str(record["developer_id"])
        granted = store.grant_developer_tier(identifier, "verified", "operator-1")
        assert granted and granted["tier_grants"][0]["granted_by"] == "operator-1"
        return identifier


@pytest.fixture
def owner(app: FastAPI, sessions: sessionmaker[Session]) -> Iterator[TestClient]:
    """Issue requests as the account that registered the developer profile."""
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('publisher', get_auth_secret())}"
    try:
        yield client
    finally:
        client.close()


@pytest.fixture
def plugin(owner: TestClient, developer: str) -> str:
    """Publish the initial release through the owner account."""
    response = owner.post(
        f"{_BASE}/plugins",
        json={"developer_id": developer, "name": "Night Sky", "description": "Sky colours"},
    )
    return str(response.raise_for_status().json()["plugin_id"])


class TestPublicDeveloper:
    """Check the fields returned by catalogue reads against the stored profile."""

    def test_strips_the_private_account_earnings_and_grant_fields(
        self, client: TestClient, developer: str, sessions: sessionmaker[Session]
    ) -> None:
        """Compare both catalogue responses with the public subset of a granted profile."""
        with sessions() as db:
            record = ORMPluginStore(db).get_developer(developer)
        assert record is not None
        for field in ("user_id", "total_revenue", "tier_grants"):
            del record[field]
        assert client.get(f"{_BASE}/developers/{developer}").json() == record
        assert client.get(f"{_BASE}/developers").json()["developers"] == [record]

    def test_is_a_copy_that_keeps_all_public_fields(
        self, client: TestClient, developer: str, sessions: sessionmaker[Session]
    ) -> None:
        """Verify that catalogue reads leave private data intact in a fresh session."""
        with sessions() as db:
            original = ORMPluginStore(db).get_developer(developer)
        public = client.get(f"{_BASE}/developers/{developer}").raise_for_status().json()
        assert public["tier"] == "verified" and public["display_name"] == "Studio"
        with sessions() as db:
            saved = ORMPluginStore(db).get_developer(developer)
        assert saved == original and saved is not None
        assert saved["user_id"] == "publisher" and saved["tier_grants"]
        assert saved["total_revenue"] == 0


class TestOwnedDeveloper:
    """Exercise access to a developer's private revenue report."""

    def test_missing_developer_is_404(self, owner: TestClient) -> None:
        """Return a missing record for an unknown profile."""
        assert owner.get(f"{_BASE}/developers/missing/revenue").status_code == 404

    def test_unowned_developer_is_403(self, client: TestClient, developer: str) -> None:
        """Keep a listed developer's earnings private to its owner."""
        assert client.get(f"{_BASE}/developers/{developer}/revenue").status_code == 403

    def test_owner_gets_the_developer_back(self, owner: TestClient, developer: str) -> None:
        """Include the owner's developer ID and granted terms in the revenue report."""
        report = owner.get(f"{_BASE}/developers/{developer}/revenue").raise_for_status().json()
        assert report["developer_id"] == developer
        assert report["tier"] == "verified" and report["revenue_share_pct"] == 80.0


class TestOwnedPlugin:
    """Exercise version changes through the production plugin routes."""

    def test_missing_plugin_is_404(self, owner: TestClient) -> None:
        """Reject a release that references an unknown plugin."""
        response = owner.post(f"{_BASE}/plugins/missing/versions", json={"version": "2.0.0"})
        assert response.status_code == 404

    def test_orphan_plugin_whose_developer_is_gone_is_403(
        self, owner: TestClient, developer: str, plugin: str, sessions: sessionmaker[Session]
    ) -> None:
        """Remove only the profile and verify that its old plugin cannot receive releases."""
        with sessions.begin() as db:
            db.execute(
                delete(GenericStore).where(
                    GenericStore.engine == "marketplace",
                    GenericStore.entity_type == "developer",
                    GenericStore.entity_id == developer,
                )
            )
        assert owner.get(f"{_BASE}/developers/{developer}").status_code == 404
        url = f"{_BASE}/plugins/{plugin}"
        assert owner.post(f"{url}/versions", json={"version": "2.0.0"}).status_code == 403
        assert owner.get(url).json()["version"] == "1.0.0"

    def test_plugin_owned_by_another_developer_is_403(
        self, client: TestClient, plugin: str
    ) -> None:
        """Refuse another account's release and leave the initial history intact."""
        url = f"{_BASE}/plugins/{plugin}/versions"
        assert client.post(url, json={"version": "2.0.0"}).status_code == 403
        assert [release["version"] for release in client.get(url).json()] == ["1.0.0"]

    def test_owner_gets_the_plugin_back(self, owner: TestClient, plugin: str) -> None:
        """Read back a new release through both the plugin and its version history."""
        url = f"{_BASE}/plugins/{plugin}"
        result = owner.post(f"{url}/versions", json={"version": "2.0.0"}).raise_for_status().json()
        assert result["plugin_id"] == plugin
        assert owner.get(url).json()["version"] == "2.0.0"
        assert owner.get(f"{url}/versions").json()[-1] == result


def test_marketplace_openapi(client: TestClient) -> None:
    """Publish operation descriptions and distinguish catalogue and search limits."""
    schema = client.get("/openapi.json").raise_for_status().json()
    paths = schema["paths"]
    for methods in paths.values():
        for operation in methods.values():
            assert operation["description"].strip(), operation["operationId"]
    assert "20" in paths[f"{_BASE}/plugins"]["get"]["description"]
    search = paths[f"{_BASE}/search"]["get"]
    limit = {item["name"]: item["schema"] for item in search["parameters"]}["limit"]
    assert limit["default"] == 20 and limit["maximum"] == 200
