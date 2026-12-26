# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics Compat Routes Tests
"""Integration tests for the nine /api/v3/cymatics/* compat routes."""

from __future__ import annotations

import base64
import struct
import zlib

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Authenticate the integration client against the application."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestStatus:
    """Check the advertised rendering capabilities."""

    def test_status_shape(self, client: TestClient) -> None:
        """Report the available catalogues without a PIL dependency."""
        body = client.get("/api/v3/cymatics/status").json()
        assert body["status"] == "operational"
        assert body["pil_available"] is False
        assert "chladni" in body["supported_media"]
        assert "scpn" in body["supported_colors"]
        assert body["preset_count"] >= 1


class TestGenerate:
    """Exercise the JSON and PNG generation routes."""

    def test_generate_default(self, client: TestClient) -> None:
        """Return a classic plate study with frequency metadata by default."""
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
        """Use the plate when the submitted medium is unknown."""
        r = client.post(
            "/api/v3/cymatics/generate",
            json={"frequency_hz": 432.0, "medium": "telepathy"},
        )
        assert r.status_code == 200
        assert r.json()["medium"] == "chladni"

    def test_generate_invalid_color_falls_back(self, client: TestClient) -> None:
        """Use classic greyscale for an unrecognised palette."""
        r = client.post(
            "/api/v3/cymatics/generate",
            json={"frequency_hz": 432.0, "color_scheme": "neon"},
        )
        assert r.status_code == 200
        assert r.json()["color_scheme"] == "classic"

    def test_generate_frequency_too_low(self, client: TestClient) -> None:
        """Reject a drive below half a hertz."""
        r = client.post("/api/v3/cymatics/generate", json={"frequency_hz": 0.1})
        assert r.status_code == 422

    def test_generate_frequency_too_high(self, client: TestClient) -> None:
        """Reject a drive above twenty kilohertz."""
        r = client.post("/api/v3/cymatics/generate", json={"frequency_hz": 30000})
        assert r.status_code == 422

    def test_generate_invalid_resolution(self, client: TestClient) -> None:
        """Enforce the minimum raster size."""
        r = client.post(
            "/api/v3/cymatics/generate",
            json={"frequency_hz": 432.0, "resolution": 32},
        )
        assert r.status_code == 422

    def test_generate_image_endpoint(self, client: TestClient) -> None:
        """Send binary PNG data with the declared media type."""
        r = client.get(
            "/api/v3/cymatics/generate/image",
            params={"frequency_hz": 528.0},
        )
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/png"
        assert r.content.startswith(b"\x89PNG")

    def test_generate_image_invalid_medium_fallback(self, client: TestClient) -> None:
        """Accept an unknown query medium using the default."""
        r = client.get(
            "/api/v3/cymatics/generate/image",
            params={"frequency_hz": 432.0, "medium": "alien"},
        )
        assert r.status_code == 200

    def test_generate_image_invalid_color_fallback(self, client: TestClient) -> None:
        """Accept an unknown query palette using the default."""
        r = client.get(
            "/api/v3/cymatics/generate/image",
            params={"frequency_hz": 432.0, "color_scheme": "rainbow"},
        )
        assert r.status_code == 200

    def test_generate_image_freq_too_low(self, client: TestClient) -> None:
        """Apply the lower frequency bound to binary requests."""
        r = client.get("/api/v3/cymatics/generate/image", params={"frequency_hz": 0.1})
        assert r.status_code == 422


class TestPresets:
    """Exercise catalogue lookup and preset rendering."""

    def test_list_presets(self, client: TestClient) -> None:
        """List the metadata needed to select a preset."""
        body = client.get("/api/v3/cymatics/presets").json()
        assert body["total"] >= 5
        assert {"brainwave", "solfeggio", "chakra", "special"} <= set(body["categories"])
        assert all(
            {"name", "frequency_hz", "color_scheme", "category"} <= set(p.keys())
            for p in body["presets"]
        )

    def test_get_preset(self, client: TestClient) -> None:
        """Resolve the golden 528 Hz study and its mode estimates."""
        body = client.get("/api/v3/cymatics/presets/solfeggio_528").json()
        assert body["name"] == "solfeggio_528"
        assert body["frequency_hz"] == 528.0
        assert "pattern_info" in body

    def test_get_preset_not_found(self, client: TestClient) -> None:
        """Report a missing preset by name."""
        r = client.get("/api/v3/cymatics/presets/nope")
        assert r.status_code == 404

    def test_preset_image(self, client: TestClient) -> None:
        """Return the Schumann preset as a binary image."""
        r = client.get("/api/v3/cymatics/presets/schumann/image")
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/png"

    def test_preset_image_not_found(self, client: TestClient) -> None:
        """Reject image requests for absent presets."""
        r = client.get("/api/v3/cymatics/presets/nope/image")
        assert r.status_code == 404

    def test_preset_image_invalid_medium_fallback(self, client: TestClient) -> None:
        """Preserve preset lookup when the medium is unknown."""
        r = client.get(
            "/api/v3/cymatics/presets/schumann/image",
            params={"medium": "alien"},
        )
        assert r.status_code == 200


class TestFrequencyInfo:
    """Check band labels and path validation."""

    def test_freq_info_alpha(self, client: TestClient) -> None:
        """Expose positive mode indices at ten hertz."""
        body = client.get("/api/v3/cymatics/frequency/10.0").json()
        assert body["frequency_hz"] == 10.0
        assert body["brainwave_band"] == "alpha"
        assert "chladni_modes" in body
        assert body["chladni_modes"]["m"] >= 1
        assert body["chladni_modes"]["n"] >= 1

    def test_freq_info_delta(self, client: TestClient) -> None:
        """Classify two hertz as delta."""
        body = client.get("/api/v3/cymatics/frequency/2.0").json()
        assert body["brainwave_band"] == "delta"

    def test_freq_info_theta(self, client: TestClient) -> None:
        """Classify six hertz as theta."""
        body = client.get("/api/v3/cymatics/frequency/6.0").json()
        assert body["brainwave_band"] == "theta"

    def test_freq_info_beta(self, client: TestClient) -> None:
        """Classify twenty hertz as beta."""
        body = client.get("/api/v3/cymatics/frequency/20.0").json()
        assert body["brainwave_band"] == "beta"

    def test_freq_info_gamma(self, client: TestClient) -> None:
        """Classify forty hertz as gamma."""
        body = client.get("/api/v3/cymatics/frequency/40.0").json()
        assert body["brainwave_band"] == "gamma"

    def test_freq_info_audible(self, client: TestClient) -> None:
        """Label concert A as audible."""
        body = client.get("/api/v3/cymatics/frequency/440.0").json()
        assert body["brainwave_band"] == "audible"

    def test_freq_info_too_low(self, client: TestClient) -> None:
        """Keep the legacy error code below the supported interval."""
        r = client.get("/api/v3/cymatics/frequency/0.1")
        assert r.status_code == 400

    def test_freq_info_too_high(self, client: TestClient) -> None:
        """Keep the legacy error code above the supported interval."""
        r = client.get("/api/v3/cymatics/frequency/30000")
        assert r.status_code == 400


class TestCatalogues:
    """Check the choices available to standalone clients."""

    def test_list_media(self, client: TestClient) -> None:
        """Include all five rendering media."""
        body = client.get("/api/v3/cymatics/media").json()
        ids = {m["id"] for m in body["media_types"]}
        assert {"chladni", "water", "membrane", "sand", "3d"} <= ids

    def test_list_colors(self, client: TestClient) -> None:
        """Include all six palette identifiers."""
        body = client.get("/api/v3/cymatics/colors").json()
        ids = {c["id"] for c in body["color_schemes"]}
        assert {"classic", "water", "golden", "thermal", "chakra", "scpn"} <= ids


def _decode(png: bytes, size: int) -> tuple[bytes, bytes]:
    """Verify lossless indexed PNG framing and recover the palette and pixel indices."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    offset = 8
    chunks = {}
    for kind in (b"IHDR", b"PLTE", b"IDAT", b"IEND"):
        length, tag = struct.unpack_from(">I4s", png, offset)
        assert tag == kind
        end = offset + 8 + length
        payload = png[offset + 8 : end]
        assert struct.unpack_from(">I", png, end)[0] == zlib.crc32(kind + payload)
        chunks[kind] = payload
        offset = end + 4
    assert offset == len(png)
    assert chunks[b"IHDR"] == struct.pack(">IIBBBBB", size, size, 8, 3, 0, 0, 0)
    assert len(chunks[b"PLTE"]) == 768
    rows = zlib.decompress(chunks[b"IDAT"])
    assert len(rows) == size * (size + 1)
    assert rows[:: size + 1] == bytes(size)
    assert len(set(rows)) > 16
    return chunks[b"PLTE"], rows


def test_rendered_studies(client: TestClient) -> None:
    """Compare decoded preset, raw and JSON output for the same study."""
    params: dict[str, float | str] = {
        "frequency_hz": 7.83,
        "resolution": 129,
        "color_scheme": "water",
        "medium": "membrane",
    }
    url = "/api/v3/cymatics"
    preset = client.get(
        url + "/presets/schumann/image", params={"resolution": 129, "medium": "membrane"}
    )
    direct = client.get(url + "/generate/image", params=params)
    body = client.post(url + "/generate", json=params).json()
    assert preset.content == direct.content == base64.b64decode(body["image_base64"], validate=True)
    palette, rows = _decode(direct.content, 129)
    assert palette[:3] == bytes([3, 15, 40])
    assert palette[-3:] == bytes([95, 235, 255])
    assert rows[1] == rows[129] == rows[-1] == 0


def test_medium_and_frequency(client: TestClient) -> None:
    """Distinguish five fields and verify that frequency changes each raster."""
    url = "/api/v3/cymatics/generate/image"
    fields = set()
    for medium in ("chladni", "water", "membrane", "sand", "3d"):
        for frequency in (0.5, 20000):
            png = client.get(
                url, params={"medium": medium, "resolution": 64, "frequency_hz": frequency}
            ).content
            palette, rows = _decode(png, 64)
            assert palette == bytes(v for v in range(256) for _ in range(3))
            fields.add(rows)
    assert len(fields) == 10


def test_palette_changes_only_colour(client: TestClient) -> None:
    """Preserve spatial samples across six distinct palettes and fallback."""
    url = "/api/v3/cymatics/generate/image"
    palettes = set()
    grids = set()
    for colour in ("classic", "golden", "water", "chakra", "scpn", "thermal", "unknown"):
        params = {"color_scheme": colour, "resolution": 96, "frequency_hz": 432}
        palette, rows = _decode(client.get(url, params=params).content, 96)
        palettes.add(palette)
        grids.add(rows)
    assert len(palettes) == 6
    assert len(grids) == 1


def test_maximum_raster(client: TestClient) -> None:
    """Produce all 2048 scanlines at the largest advertised resolution."""
    image = client.get("/api/v3/cymatics/generate/image?frequency_hz=440&resolution=2048")
    _decode(image.content, 2048)


def test_nan_path(client: TestClient) -> None:
    """Reject a non-finite path before computing mode numbers."""
    assert client.get("/api/v3/cymatics/frequency/nan").status_code == 400


def test_plate_nodes(client: TestClient) -> None:
    """Resolve the central nodal cross of the fundamental mode on an odd grid."""
    png = client.get("/api/v3/cymatics/generate/image?frequency_hz=0.5&resolution=385")
    _, rows = _decode(png.content, 385)
    assert rows[1] == rows[-1] == 0
    assert rows[193::386] == bytes([255]) * 385
    assert rows[192 * 386 + 1 : 193 * 386] == bytes([255]) * 385
