# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body Atlas Module Tests
"""Integration tests for the legacy body-atlas compatibility router."""

from __future__ import annotations

from typing import Any


def test_bodyatlas_chakras_route(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/chakras")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body["chakras"], list)
    assert any(ch["id"] == "heart" for ch in body["chakras"])


def test_bodyatlas_chakra_lookup_route(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/chakras/heart")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == "heart"
    assert body["colour"] == "#00FF00"


def test_bodyatlas_invalid_chakra_returns_404(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/chakras/nonexistent")
    assert resp.status_code == 404


def test_bodyatlas_meridians_route(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/meridians")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body["meridians"], list)
    assert any(m["id"] == "lung" for m in body["meridians"])


def test_bodyatlas_acupoints_route(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/acupoints?meridian=LI")
    assert resp.status_code == 200
    body = resp.json()
    assert body["acupoints"]
    assert all(point["meridian"] == "LI" for point in body["acupoints"])


def test_bodyatlas_active_meridian_route(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/active-meridian?hour=12")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == "heart"


def test_bodyatlas_scpn_mapping_route(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/scpn-mapping/1")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == "root"
