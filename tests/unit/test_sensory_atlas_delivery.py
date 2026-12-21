# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public anatomy delivery checks
"""Exercise anonymous, read-only atlas delivery through the application middleware."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara import sensory_atlas
from fluctara.server import create_app

_CLIENT = TestClient(create_app())
_BASE = "/api/v1/catalogue/anatomy"


@pytest.mark.parametrize(
    "name", ["thorax", "body", "head", "peripheral", "limbs", "nerves", "female", "male"]
)
def test_public_anatomy_data(name: str) -> None:
    """Public responses must preserve the source geometry, layer order and attribution."""
    response = _CLIENT.get(f"{_BASE}/{name}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert "set-cookie" not in response.headers
    metadata, geometry = response.content.split(b"\n", 1)
    manifest = json.loads(metadata)
    license_id = "CC-BY-SA-4.0" if name == "nerves" else "CC-BY-4.0"
    # Embedded asset metadata, separate from this module’s licence.
    # REUSE-IgnoreStart
    assert f"SPDX-License-Identifier: {license_id}" in manifest["credit"]
    # REUSE-IgnoreEnd
    source = (
        Path(__file__).resolve().parents[2] / "docs/site/js" / f"sensory-{name}-data.js"
    ).read_text(encoding="utf8")
    assert manifest["layers"] == json.loads(source.split("export const layers = ")[1].split(";")[0])
    assert geometry == base64.b64decode(source.split("export const packed = '")[1].split("'")[0])
    assert len(response.content) < 1_500_000


def test_anatomy_names_and_methods_are_closed() -> None:
    """Only known specimens are accepted and an anonymous write never succeeds."""
    assert _CLIENT.get(f"{_BASE}/unknown").status_code == 422
    assert _CLIENT.post(f"{_BASE}/male").status_code in {401, 403, 405}


@pytest.mark.parametrize("damage", ["missing", "truncated", "no_geometry", "credit", "geometry"])
def test_anatomy_recovery(damage: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Bad packs fail independently and recover on the first request after repair."""
    filename = "sensory-male-data.js"
    source = Path(__file__).resolve().parents[2] / "docs/site/js"
    original = (source / filename).read_bytes()
    target = tmp_path / filename
    if damage == "truncated":
        target.write_bytes(b"truncated")
    elif damage == "no_geometry":
        target.write_bytes(b"export const layers = [];")
    elif damage == "credit":
        target.write_bytes(b"// altered attribution\n" + original)
    elif damage == "geometry":
        target.write_bytes(original.replace(b"'H4sI", b"'I4sI", 1))
    other = "sensory-head-data.js"
    (tmp_path / other).write_bytes((source / other).read_bytes())
    monkeypatch.setattr(sensory_atlas, "_ASSETS", tmp_path)
    sensory_atlas.reference_pack.cache_clear()
    try:
        response = _CLIENT.get(f"{_BASE}/male")
        assert response.status_code == 503
        assert response.headers["cache-control"] == "no-store"
        assert str(tmp_path) not in response.text
        assert "altered attribution" not in response.text
        assert _CLIENT.get(f"{_BASE}/head").status_code == 200
        target.write_bytes(original)
        repaired = _CLIENT.get(f"{_BASE}/male")
        assert repaired.status_code == 200
        assert repaired.headers["cache-control"] == "public, max-age=86400"
        assert _CLIENT.get(f"{_BASE}/male").content == repaired.content
    finally:
        sensory_atlas.reference_pack.cache_clear()
