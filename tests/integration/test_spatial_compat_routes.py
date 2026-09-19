# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Spatial Compat Routes Tests
"""Integration tests for the 7 spatial standalone-compat routes (Batch B)."""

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


class TestSpatialCompat:
    def test_status_carries_the_catalogue_and_no_scene_count(self, client: TestClient) -> None:
        """A caller learns what the catalogue offers, not how many scenes everyone holds."""
        r = client.get("/api/v3/spatial/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert "geometry_types" in body
        assert "palettes" in body
        assert "scene_count" not in body

    def test_geometry_types(self, client: TestClient) -> None:
        r = client.get("/api/v3/spatial/geometry/types")
        assert r.status_code == 200
        types = r.json()["types"]
        assert "flower_of_life" in types
        assert "metatron_cube" in types

    def test_palettes(self, client: TestClient) -> None:
        r = client.get("/api/v3/spatial/palettes")
        assert r.status_code == 200
        palettes = r.json()["palettes"]
        assert any(p["name"] == "ethereal" for p in palettes)

    def test_geometry_generate(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/spatial/geometry/generate",
            json={"geometry_type": "torus", "resolution": 32, "scale": 1.5},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["geometry_type"] == "torus"
        assert body["vertex_count"] == 32 * 32

    def test_geometry_generate_invalid(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/spatial/geometry/generate",
            json={"geometry_type": "BOGUS", "resolution": 32, "scale": 1.0},
        )
        assert r.status_code == 400

    def test_scene_lifecycle(self, client: TestClient) -> None:
        # create
        r = client.post(
            "/api/v3/spatial/scene/create",
            json={
                "scene_type": "immersive",
                "frequency": 10.0,
                "geometry": "flower_of_life",
                "color_palette": "ethereal",
                "intensity": 0.7,
            },
        )
        assert r.status_code == 200
        scene = r.json()
        scene_id = scene["scene_id"]
        # get
        r2 = client.get(f"/api/v3/spatial/scene/{scene_id}")
        assert r2.status_code == 200
        assert r2.json()["scene_id"] == scene_id
        # animate
        r3 = client.post(
            f"/api/v3/spatial/scene/{scene_id}/animate",
            json={"delta_time": 0.05},
        )
        assert r3.status_code == 200
        assert r3.json()["frame"] == 1
        assert r3.json()["elapsed_seconds"] == 0.05

    def test_scene_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/spatial/scene/nonexistent")
        assert r.status_code == 404

    def test_scene_create_invalid_geometry(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/spatial/scene/create",
            json={
                "scene_type": "immersive",
                "frequency": 10.0,
                "geometry": "BOGUS",
                "color_palette": "ethereal",
                "intensity": 0.7,
            },
        )
        assert r.status_code == 400

    def test_scene_create_invalid_palette(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/spatial/scene/create",
            json={
                "scene_type": "immersive",
                "frequency": 10.0,
                "geometry": "flower_of_life",
                "color_palette": "BOGUS_PALETTE",
                "intensity": 0.7,
            },
        )
        assert r.status_code == 400

    def test_animate_unknown_scene(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/spatial/scene/nonexistent/animate",
            json={"delta_time": 0.05},
        )
        assert r.status_code == 404
