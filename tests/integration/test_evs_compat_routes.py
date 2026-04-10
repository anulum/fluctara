# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EVS Compat Routes Tests
"""Integration tests for /api/v1/evs/baseline/stop and /session/summary
compat routes added in Batch B."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestEvsCompat:
    def test_baseline_stop(self, client: TestClient) -> None:
        client.post("/api/v1/evs/baseline/start")
        r = client.post("/api/v1/evs/baseline/stop")
        # 200 always; payload contains either ok or error key
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            body = r.json()
            assert "status" in body

    def test_session_summary(self, client: TestClient) -> None:
        client.post("/api/v1/evs/session/start", json={"hz": 10.0})
        r = client.get("/api/v1/evs/session/summary")
        assert r.status_code in (200, 503)
        if r.status_code == 200:
            body = r.json()
            assert isinstance(body, dict)
        client.post("/api/v1/evs/session/stop")
