# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Enterprise Compat Routes Tests
"""Integration test for the gap-fill /api/v3/enterprise/status route."""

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


class TestEnterpriseStatus:
    def test_status_shape(self, client: TestClient) -> None:
        r = client.get("/api/v3/enterprise/status")
        assert r.status_code == 200
        body = r.json()
        assert body["phase"] == 25
        assert body["name"] == "Enterprise & Telehealth"
        assert body["status"] == "active"
        assert body["organizations"] == 0
        assert body["providers"] == 0
        features = body["features"]
        assert "hipaa_compliance" in features
        assert "ehr_integration" in features
        assert "telehealth" in features
        assert "provider_dashboard" in features
        assert len(features) == 4

    def test_status_idempotent(self, client: TestClient) -> None:
        a = client.get("/api/v3/enterprise/status").json()
        b = client.get("/api/v3/enterprise/status").json()
        assert a == b
