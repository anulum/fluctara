# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Feature Availability Status Compat Routes Tests
"""Integration tests for the /api/v3 feature-availability status alias compat
routes (``featurestatuscompat``).

Relocated from the dissolved test_batch_a_compat_routes.py bucket, which was the
sole cover of the global-status, phases-36-40, phase6a-d and phase13 aliases.
"""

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


class TestFeatureStatusAliases:
    def test_global_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/status")
        assert r.status_code == 200
        assert r.json()["available"] is True

    def test_phases_36_40(self, client: TestClient) -> None:
        r = client.get("/api/v3/phases-36-40/status")
        assert r.status_code == 200
        body = r.json()
        for phase in (
            "phase_36_clinical_protocols",
            "phase_37_ai_voice",
            "phase_38_immersive",
            "phase_39_advanced_sleep",
            "phase_40_clinical_expansion",
        ):
            assert phase in body
            assert body[phase]["available"] is True

    def test_phase6_aliases(self, client: TestClient) -> None:
        for sub in ("phase6a", "phase6b", "phase6c", "phase6d"):
            r = client.get(f"/api/v3/{sub}/status")
            assert r.status_code == 200
            assert r.json()["available"] is True

    def test_phase13_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/phase13/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert "Garmin" in body["features"]
