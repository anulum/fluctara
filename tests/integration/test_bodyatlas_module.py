# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body Atlas Module Tests
"""End-to-end contract for the legacy body-atlas surface at ``/api/v1/body-atlas``.

Real end-to-end tests against the app (no mocks); every value is pinned from the
real :class:`BodyAtlasEngine` (the chakra system, the twelve-meridian TCM clock,
the acupuncture-point catalogue, and the SCPN-layer→chakra mapping). Covered: the
chakra list + by-id lookup (success + 404), the meridian list + by-id lookup
(success + 404), the acupoint catalogue with the meridian filter, the
hour→active-meridian read (including the midnight wrap), the SCPN-layer mapping
(success + unknown-layer 404), and the anonymous auth contract.

Honest ceiling: ``active_meridian`` line 65 (``return {"meridian": None}``) is
unreachable through the API — the twelve meridians tile all 24 hours of the TCM
organ clock, so ``active_meridian_for_hour`` always resolves a meridian and the
``None`` guard (type-correct against its ``dict | None`` return) never fires.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient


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


def test_bodyatlas_meridian_lookup_route(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/meridians/lung")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == "lung"
    assert body["name"] == "Lung"
    assert body["abbreviation"] == "LU"
    assert body["peak_hour_start"] == 3
    assert body["peak_hour_end"] == 5


def test_bodyatlas_invalid_meridian_returns_404(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/meridians/nonexistent")
    assert resp.status_code == 404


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


def test_bodyatlas_active_meridian_wraps_midnight(client: Any) -> None:
    # Hour 0 falls in the gallbladder window (23→1), exercising the wrap-around
    # branch of the organ clock.
    resp = client.get("/api/v1/body-atlas/active-meridian?hour=0")
    assert resp.status_code == 200
    assert resp.json()["id"] == "gallbladder"


def test_bodyatlas_scpn_mapping_route(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/scpn-mapping/1")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == "root"


def test_bodyatlas_scpn_mapping_unknown_layer_returns_404(client: Any) -> None:
    resp = client.get("/api/v1/body-atlas/scpn-mapping/999")
    assert resp.status_code == 404


def test_bodyatlas_routes_require_a_token(app: Any) -> None:
    anon = TestClient(app)
    assert anon.get("/api/v1/body-atlas/chakras").status_code == 401
    assert anon.get("/api/v1/body-atlas/meridians/lung").status_code == 401
