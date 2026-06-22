# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocols Compat Routes Tests
"""Integration tests for the 11 /api/v2/protocols/* standalone-compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.protocolscompat as protocols_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    protocols_module._sessions.clear()


class TestProtocolCatalogue:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/status")
        body = r.json()
        assert body["status"] == "operational"
        assert body["total_protocols"] >= 9

    def test_list_all(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/list")
        assert r.json()["total"] >= 9

    def test_popular_default(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/popular")
        protocols = r.json()["protocols"]
        # Sorted by popularity descending
        populations = [p["popularity"] for p in protocols]
        assert populations == sorted(populations, reverse=True)

    def test_popular_with_limit(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/popular?limit=3")
        assert len(r.json()["protocols"]) == 3

    def test_by_category(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/category/relaxation")
        body = r.json()
        assert body["category"] == "relaxation"
        assert all(p["category"] == "relaxation" for p in body["protocols"])

    def test_by_category_case_insensitive(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/category/FOCUS")
        assert r.status_code == 200

    def test_by_category_invalid(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/category/BOGUS")
        assert r.status_code == 400

    def test_search(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/search?q=alpha")
        results = r.json()["results"]
        assert len(results) >= 1

    def test_search_too_short(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/search?q=a")
        assert r.status_code == 422

    def test_search_in_description(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/search?q=entrainment")
        assert r.status_code == 200

    def test_search_no_results(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/search?q=quantum_bliss_42")
        assert r.json()["results"] == []

    def test_categories(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/categories")
        body = r.json()
        ids = {c["id"] for c in body["categories"]}
        assert {"relaxation", "focus", "sleep", "meditation"}.issubset(ids)
        # Every category has a count
        for c in body["categories"]:
            assert c["count"] >= 0

    def test_get_by_id(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/alpha_relax")
        assert r.status_code == 200
        assert r.json()["protocol_id"] == "alpha_relax"

    def test_get_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/nonexistent")
        assert r.status_code == 404


class TestSessionLifecycle:
    def test_start_session(self, client: TestClient) -> None:
        r = client.post("/api/v2/protocols/session/start/alpha_relax")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "active"
        assert body["current_phase_index"] == 0

    def test_start_unknown_protocol(self, client: TestClient) -> None:
        r = client.post("/api/v2/protocols/session/start/BOGUS")
        assert r.status_code == 404

    def test_start_with_user_id(self, client: TestClient) -> None:
        r = client.post("/api/v2/protocols/session/start/alpha_relax?user_id=alice")
        assert r.json()["user_id"] == "test_user"

    def test_get_session(self, client: TestClient) -> None:
        start = client.post("/api/v2/protocols/session/start/alpha_relax")
        sid = start.json()["session_id"]
        r = client.get(f"/api/v2/protocols/session/{sid}")
        assert r.json()["session_id"] == sid

    def test_get_session_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v2/protocols/session/nonexistent")
        assert r.status_code == 404

    def test_advance_phases(self, client: TestClient) -> None:
        start = client.post("/api/v2/protocols/session/start/alpha_relax")
        sid = start.json()["session_id"]
        # alpha_relax has 3 phases
        r1 = client.post(f"/api/v2/protocols/session/{sid}/next")
        assert r1.json()["current_phase_index"] == 1
        r2 = client.post(f"/api/v2/protocols/session/{sid}/next")
        assert r2.json()["current_phase_index"] == 2
        # Third advance completes the session
        r3 = client.post(f"/api/v2/protocols/session/{sid}/next")
        assert r3.json()["status"] == "completed"
        assert r3.json()["current_phase"] is None

    def test_advance_unknown_session(self, client: TestClient) -> None:
        r = client.post("/api/v2/protocols/session/nonexistent/next")
        assert r.status_code == 404

    def test_stop_session(self, client: TestClient) -> None:
        start = client.post("/api/v2/protocols/session/start/alpha_relax")
        sid = start.json()["session_id"]
        r = client.post(f"/api/v2/protocols/session/{sid}/stop")
        assert r.json()["status"] == "stopped"

    def test_stop_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v2/protocols/session/nonexistent/stop")
        assert r.status_code == 404
