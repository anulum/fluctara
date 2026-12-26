# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authenticated cymatic image fidelity
"""Exercise actual image generation and PNG custody through the mounted app."""

from __future__ import annotations

import base64
import struct
import zlib
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    """Use the real authenticated application, without intercepting generation."""
    with TestClient(create_app(), raise_server_exceptions=False) as test_client:
        test_client.headers["Authorization"] = (
            f"Bearer {create_token('cymatic-image-owner', _AUTH_SECRET)}"
        )
        yield test_client


def test_chladni_image_contains_real_bounded_modal_pixels(client: TestClient) -> None:
    """A real image has declared dimensions, valid checksums and varying opaque pixels."""
    controls = {
        "schema_version": "fluctara.cymatics-image.v1",
        "study": {"kind": "chladni", "m": 2, "n": 3, "resolution": 9},
        "width": 33,
        "height": 25,
        "colour_scheme": "classic",
    }
    response = client.post("/api/v1/cymatics/images", json=controls)
    assert response.status_code == 200
    body = response.json()
    assert body["model_version"] == "fluctara.cymatics.v2"
    assert body["width"] == 33 and body["height"] == 25
    assert body["study"]["m"] == 2 and body["study"]["n"] == 3
    png = base64.b64decode(body["image_base64"], validate=True)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    offset = 8
    compressed = bytearray()
    while offset < len(png):
        length = struct.unpack("!I", png[offset : offset + 4])[0]
        kind = png[offset + 4 : offset + 8]
        payload = png[offset + 8 : offset + 8 + length]
        checksum = struct.unpack("!I", png[offset + 8 + length : offset + 12 + length])[0]
        assert zlib.crc32(kind + payload) == checksum
        if kind == b"IHDR":
            assert struct.unpack("!IIBBBBB", payload) == (33, 25, 8, 2, 0, 0, 0)
        if kind == b"IDAT":
            compressed.extend(payload)
        offset += length + 12
    pixels = zlib.decompress(compressed)
    assert len(pixels) == 25 * (1 + 33 * 3)
    rows = [pixels[i * 100 : (i + 1) * 100] for i in range(25)]
    assert all(row[0] == 0 for row in rows)
    assert len(set(b"".join(row[1:] for row in rows))) > 1
    assert rows[0][1 + 28 * 3 : 1 + 29 * 3] == bytes([255, 255, 255])
    assert rows[-1][1 + 4 * 3 : 1 + 5 * 3] == bytes([0, 0, 0])


@pytest.mark.parametrize(
    "study",
    [
        {"kind": "faraday", "resolution": 8},
        {"kind": "lissajous", "n_points": 20},
        {"kind": "oscilloscope", "frequencies": [10.0], "sample_rate": 100},
        {"kind": "spectrum", "signal": [0.0] * 8, "sample_rate": 8},
        {"kind": "scpn", "layer": 16, "resolution": 8},
    ],
)
def test_each_kind_is_mounted_and_preserves_frozen_controls(
    client: TestClient, study: dict[str, object]
) -> None:
    """Actual HTTP operations produce their own admitted kind, provenance and real pixels."""
    response = client.post(
        "/api/v1/cymatics/images",
        json={
            "schema_version": "fluctara.cymatics-image.v1",
            "study": study,
            "width": 8,
            "height": 13,
            "colour_scheme": "water",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["study"]["kind"] == study["kind"]
    assert body["qualified_visual_output"] is False
    png = base64.b64decode(body["image_base64"], validate=True)
    assert struct.unpack("!II", png[16:24]) == (8, 13)


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"study": {"kind": "chladni"}},
        {"schema_version": "wrong", "study": {"kind": "chladni"}},
        {"schema_version": "fluctara.cymatics-image.v1", "study": {"kind": "sand"}},
        {"schema_version": "fluctara.cymatics-image.v1", "study": {"kind": "spectrum"}},
        {
            "schema_version": "fluctara.cymatics-image.v1",
            "study": {"kind": "chladni"},
            "width": 1025,
        },
    ],
)
def test_http_invalid_image_controls_are_framework_422(client: TestClient, payload: object) -> None:
    """Deliberate framework validation never turns malformed image inputs into success or 500."""
    response = client.post("/api/v1/cymatics/images", json=payload)
    assert response.status_code == 422
    assert "image_base64" not in response.json()


def test_canonical_catalogue_retains_legacy_choices_with_truthful_states(
    client: TestClient,
) -> None:
    """Real mounted catalogue and old provenance agree on IDs without copying stub claims."""
    current = client.get("/api/v1/cymatics/catalogue")
    assert current.status_code == 200
    body = current.json()
    old = client.get("/api/v3/cymatics/presets").json()
    assert {item["id"]: item["frequency_hz"] for item in body["presets"]} == {
        item["name"]: item["frequency_hz"] for item in old["presets"]
    }
    assert len(body["colours"]) == 6 and len(body["media"]) == 5
    assert body["qualified_visual_output"] is False


def test_image_operation_requires_authentication() -> None:
    """No image study runs for an anonymous caller."""
    with TestClient(create_app()) as anonymous:
        assert anonymous.post("/api/v1/cymatics/images", json={}).status_code == 401
        assert anonymous.get("/api/v1/cymatics/catalogue").status_code == 401
