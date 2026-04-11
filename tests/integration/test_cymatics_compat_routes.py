# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics Compat Routes Tests
"""Integration tests for the 10 /api/v3/cymatics/* compat routes."""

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


class TestStatus:
    def test_status_shape(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/status").json()
        assert body["status"] == "operational"
        assert body["pil_available"] is False
        assert "chladni" in body["supported_media"]
        assert "scpn" in body["supported_colors"]
        assert body["preset_count"] >= 1


class TestGenerate:
    def test_generate_default(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/cymatics/generate",
            json={"frequency_hz": 432.0},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        assert body["frequency_hz"] == 432.0
        assert body["medium"] == "chladni"
        assert body["color_scheme"] == "classic"
        assert body["image_format"] == "png"
        assert body["image_base64"]
        assert "pattern_info" in body

    def test_generate_invalid_medium_falls_back(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/cymatics/generate",
            json={"frequency_hz": 432.0, "medium": "telepathy"},
        )
        assert r.status_code == 200
        assert r.json()["medium"] == "chladni"

    def test_generate_invalid_color_falls_back(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/cymatics/generate",
            json={"frequency_hz": 432.0, "color_scheme": "neon"},
        )
        assert r.status_code == 200
        assert r.json()["color_scheme"] == "classic"

    def test_generate_frequency_too_low(self, client: TestClient) -> None:
        r = client.post("/api/v3/cymatics/generate", json={"frequency_hz": 0.1})
        assert r.status_code == 422

    def test_generate_frequency_too_high(self, client: TestClient) -> None:
        r = client.post("/api/v3/cymatics/generate", json={"frequency_hz": 30000})
        assert r.status_code == 422

    def test_generate_invalid_resolution(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/cymatics/generate",
            json={"frequency_hz": 432.0, "resolution": 32},
        )
        assert r.status_code == 422

    def test_generate_image_endpoint(self, client: TestClient) -> None:
        r = client.get(
            "/api/v3/cymatics/generate/image",
            params={"frequency_hz": 528.0},
        )
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/png"
        assert r.content.startswith(b"\x89PNG")

    def test_generate_image_invalid_medium_fallback(self, client: TestClient) -> None:
        r = client.get(
            "/api/v3/cymatics/generate/image",
            params={"frequency_hz": 432.0, "medium": "alien"},
        )
        assert r.status_code == 200

    def test_generate_image_invalid_color_fallback(self, client: TestClient) -> None:
        r = client.get(
            "/api/v3/cymatics/generate/image",
            params={"frequency_hz": 432.0, "color_scheme": "rainbow"},
        )
        assert r.status_code == 200

    def test_generate_image_freq_too_low(self, client: TestClient) -> None:
        r = client.get("/api/v3/cymatics/generate/image", params={"frequency_hz": 0.1})
        assert r.status_code == 422


class TestPresets:
    def test_list_presets(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/presets").json()
        assert body["total"] >= 5
        assert {"brainwave", "solfeggio", "chakra", "special"} <= set(body["categories"])
        assert all(
            {"name", "frequency_hz", "color_scheme", "category"} <= set(p.keys())
            for p in body["presets"]
        )

    def test_get_preset(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/presets/solfeggio_528").json()
        assert body["name"] == "solfeggio_528"
        assert body["frequency_hz"] == 528.0
        assert "pattern_info" in body

    def test_get_preset_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/cymatics/presets/nope")
        assert r.status_code == 404

    def test_preset_image(self, client: TestClient) -> None:
        r = client.get("/api/v3/cymatics/presets/schumann/image")
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/png"

    def test_preset_image_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/cymatics/presets/nope/image")
        assert r.status_code == 404

    def test_preset_image_invalid_medium_fallback(self, client: TestClient) -> None:
        r = client.get(
            "/api/v3/cymatics/presets/schumann/image",
            params={"medium": "alien"},
        )
        assert r.status_code == 200


class TestFrequencyInfo:
    def test_freq_info_alpha(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/frequency/10.0").json()
        assert body["frequency_hz"] == 10.0
        assert body["brainwave_band"] == "alpha"
        assert "chladni_modes" in body
        assert body["chladni_modes"]["m"] >= 1
        assert body["chladni_modes"]["n"] >= 1

    def test_freq_info_delta(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/frequency/2.0").json()
        assert body["brainwave_band"] == "delta"

    def test_freq_info_theta(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/frequency/6.0").json()
        assert body["brainwave_band"] == "theta"

    def test_freq_info_beta(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/frequency/20.0").json()
        assert body["brainwave_band"] == "beta"

    def test_freq_info_gamma(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/frequency/40.0").json()
        assert body["brainwave_band"] == "gamma"

    def test_freq_info_audible(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/frequency/440.0").json()
        assert body["brainwave_band"] == "audible"

    def test_freq_info_too_low(self, client: TestClient) -> None:
        r = client.get("/api/v3/cymatics/frequency/0.1")
        assert r.status_code == 400

    def test_freq_info_too_high(self, client: TestClient) -> None:
        r = client.get("/api/v3/cymatics/frequency/30000")
        assert r.status_code == 400


class TestCatalogues:
    def test_list_media(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/media").json()
        ids = {m["id"] for m in body["media_types"]}
        assert {"chladni", "water", "membrane", "sand", "3d"} <= ids

    def test_list_colors(self, client: TestClient) -> None:
        body = client.get("/api/v3/cymatics/colors").json()
        ids = {c["id"] for c in body["color_schemes"]}
        assert {"classic", "water", "golden", "thermal", "chakra", "scpn"} <= ids
