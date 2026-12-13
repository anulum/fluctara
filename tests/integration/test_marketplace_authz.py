# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Marketplace Authz
"""Ownership enforcement on the /api/v1/marketplace developer & plugin routes.

Regression cover for the broken-access-control defects where any signed-in user
could publish a plugin under another developer's identity, ship versions of a
plugin they do not own, and read any developer's revenue — and where the public
catalogue leaked each developer's account id and earnings.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from tests.marketplace_support import marketplace_database


def _client(app: FastAPI, user_id: str) -> TestClient:
    """Create an authenticated HTTP client for a single marketplace account."""
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, get_auth_secret())}"
    return c


@pytest.fixture
def app_clients(app: FastAPI, tmp_path: Path) -> Iterator[dict[str, TestClient]]:
    """Use one full application with fresh accounts and a separate database per case."""
    with marketplace_database(app, tmp_path):
        clients = {"owner": _client(app, "owner-user"), "attacker": _client(app, "attacker-user")}
        try:
            yield clients
        finally:
            for client in clients.values():
                client.close()


def _register_developer(client: TestClient, display_name: str = "Owner Dev") -> str:
    """Register the caller and return the assigned developer ID."""
    r = client.post(
        "/api/v1/marketplace/developers",
        json={"user_id": "ignored", "display_name": display_name},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["developer_id"])


def _publish(client: TestClient, developer_id: str, name: str = "Owned Plugin") -> str:
    """Publish under an existing developer profile and return the plugin ID."""
    r = client.post(
        "/api/v1/marketplace/plugins",
        json={"developer_id": developer_id, "name": name, "description": "d"},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["plugin_id"])


class TestDeveloperIdentityBinding:
    """Check the account attributed to a new developer profile."""

    def test_register_binds_to_the_authenticated_caller(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        """Use the signed-in account even when the request names another user."""
        r = app_clients["owner"].post(
            "/api/v1/marketplace/developers",
            json={"user_id": "someone-else", "display_name": "Dev"},
        )
        assert r.status_code == 200
        # The owner sees their own account id on their own creation response.
        assert r.json()["user_id"] == "owner-user"


class TestPublishSpoofingIsBlocked:
    """Check which account may publish under a developer profile."""

    def test_attacker_cannot_publish_under_owners_developer(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        """Reject publication by another account using the owner's public developer ID."""
        did = _register_developer(app_clients["owner"])
        r = app_clients["attacker"].post(
            "/api/v1/marketplace/plugins",
            json={"developer_id": did, "name": "Trojan", "description": "d"},
        )
        assert r.status_code == 403

    def test_owner_can_publish_under_their_own_developer(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        """Return the owner's developer ID on successful publication."""
        did = _register_developer(app_clients["owner"])
        r = app_clients["owner"].post(
            "/api/v1/marketplace/plugins",
            json={"developer_id": did, "name": "Legit", "description": "d"},
        )
        assert r.status_code == 200
        assert r.json()["developer_id"] == did


class TestVersionOwnership:
    """Check release permissions and missing plugin handling."""

    def test_attacker_cannot_ship_a_version_of_a_foreign_plugin(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        """Refuse releases submitted by another account."""
        did = _register_developer(app_clients["owner"])
        pid = _publish(app_clients["owner"], did)
        r = app_clients["attacker"].post(
            f"/api/v1/marketplace/plugins/{pid}/versions",
            json={"version": "9.9.9", "changelog": "pwn"},
        )
        assert r.status_code == 403

    def test_owner_can_ship_a_version(self, app_clients: dict[str, TestClient]) -> None:
        """Accept a new version from the account that published the plugin."""
        did = _register_developer(app_clients["owner"])
        pid = _publish(app_clients["owner"], did)
        r = app_clients["owner"].post(
            f"/api/v1/marketplace/plugins/{pid}/versions",
            json={"version": "1.1.0", "changelog": "notes"},
        )
        assert r.status_code == 200
        assert r.json()["version"] == "1.1.0"

    def test_version_on_a_missing_plugin_is_404(self, app_clients: dict[str, TestClient]) -> None:
        """Distinguish a missing plugin from one owned by another account."""
        r = app_clients["owner"].post(
            "/api/v1/marketplace/plugins/nonexistent999/versions",
            json={"version": "1.0.0"},
        )
        assert r.status_code == 404


class TestRevenueConfidentiality:
    """Keep earnings available to the developer's own account."""

    def test_owner_reads_their_own_revenue(self, app_clients: dict[str, TestClient]) -> None:
        """Identify the developer in the owner's revenue report."""
        did = _register_developer(app_clients["owner"])
        r = app_clients["owner"].get(f"/api/v1/marketplace/developers/{did}/revenue")
        assert r.status_code == 200
        assert r.json()["developer_id"] == did

    def test_attacker_cannot_read_a_foreign_developers_revenue(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        """Refuse another account's request for a revenue report."""
        did = _register_developer(app_clients["owner"])
        r = app_clients["attacker"].get(f"/api/v1/marketplace/developers/{did}/revenue")
        assert r.status_code == 403

    def test_revenue_for_a_missing_developer_is_404(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        """Return 404 for a revenue request naming an unknown developer."""
        r = app_clients["owner"].get("/api/v1/marketplace/developers/nonexistent999/revenue")
        assert r.status_code == 404


class TestCatalogueDoesNotLeakPrivateFields:
    """Check catalogue projections for individual and listed developers."""

    def test_get_developer_omits_account_id_and_earnings(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        """Keep the profile ID public while withholding the account and earnings."""
        did = _register_developer(app_clients["owner"])
        # A different user browsing the public catalogue gets no owner id or revenue.
        body = app_clients["attacker"].get(f"/api/v1/marketplace/developers/{did}").json()
        assert body["developer_id"] == did
        assert "user_id" not in body
        assert "total_revenue" not in body

    def test_list_developers_omits_account_id_and_earnings(
        self, app_clients: dict[str, TestClient]
    ) -> None:
        """Omit account IDs and earnings from every listed profile."""
        _register_developer(app_clients["owner"])
        developers = (
            app_clients["attacker"].get("/api/v1/marketplace/developers").json()["developers"]
        )
        assert developers
        for d in developers:
            assert "user_id" not in d
            assert "total_revenue" not in d

    def test_get_developer_missing_is_404(self, app_clients: dict[str, TestClient]) -> None:
        """Report an unknown developer as missing."""
        r = app_clients["owner"].get("/api/v1/marketplace/developers/nonexistent999")
        assert r.status_code == 404
