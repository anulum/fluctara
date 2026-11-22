# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body Atlas REST route tests
"""Real HTTP coverage of chakras, meridians, acupoints, active meridian and SCPN mapping."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return an authenticated TestClient for body atlas routes."""
    http = TestClient(create_app())
    http.headers["Authorization"] = f"Bearer {create_token('atlas_test_user', _AUTH_SECRET)}"
    return http


def test_atlas_chakras_meridians_and_acupoints_routes(client: TestClient) -> None:
    """Listing, lookup and unknown-ID 404 refusals work across chakras, meridians and acupoints."""
    chakras_resp = client.get("/api/v1/atlas/chakras")
    assert chakras_resp.status_code == 200
    chakras = chakras_resp.json()["chakras"]
    assert chakras
    first_chakra_id = chakras[0]["id"]
    assert client.get(f"/api/v1/atlas/chakras/{first_chakra_id}").status_code == 200
    assert client.get("/api/v1/atlas/chakras/unknown-chakra").status_code == 404

    meridians_resp = client.get("/api/v1/atlas/meridians")
    assert meridians_resp.status_code == 200
    meridians = meridians_resp.json()["meridians"]
    assert meridians
    first_meridian_id = meridians[0]["id"]
    assert client.get(f"/api/v1/atlas/meridians/{first_meridian_id}").status_code == 200
    assert client.get("/api/v1/atlas/meridians/unknown-meridian").status_code == 404

    all_points = client.get("/api/v1/atlas/acupoints")
    assert all_points.status_code == 200
    assert all_points.json()["acupoints"]
    filtered = client.get("/api/v1/atlas/acupoints", params={"meridian": first_meridian_id})
    assert filtered.status_code == 200
    assert isinstance(filtered.json()["acupoints"], list)


def test_atlas_active_meridian_and_scpn_mapping_routes(client: TestClient) -> None:
    """Every hour of the 24-hour clock resolves a meridian; SCPN mapping returns 200 or 404."""
    seen_ids: set[str] = set()
    for hour in range(24):
        resp = client.get("/api/v1/atlas/active-meridian", params={"hour": hour})
        assert resp.status_code == 200
        body = resp.json()
        assert body.get("id") is not None
        seen_ids.add(str(body["id"]))
    assert len(seen_ids) == 12

    mapped = client.get("/api/v1/atlas/scpn-mapping/1")
    assert mapped.status_code == 200
    assert mapped.json().get("id") is not None
    assert client.get("/api/v1/atlas/scpn-mapping/999").status_code == 404
