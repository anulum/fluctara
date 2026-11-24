# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profiles Export Module Tests
"""Integration tests for the legacy plural profiles export router.

The stored-profile import, export and delete contract runs on both paths in
``tests/integration/test_profileio_routes.py``; these tests pin the plural module itself.
"""

from __future__ import annotations

from typing import Any


def test_profilesexport_default_export_route(client: Any) -> None:
    """The plural ``GET /export`` exports the caller's stored profile: empty before an import."""
    resp = client.get("/api/v1/profiles/export")
    assert resp.status_code == 200
    body = resp.json()
    assert body["format"] == "json"
    assert body["sections"] == []
    assert body["data"] == "{}"


def test_profilesexport_custom_export_route(client: Any) -> None:
    """The plural ``POST /export`` exports the requested sections of a client document."""
    resp = client.post(
        "/api/v1/profiles/export",
        json={
            "profile_data": {
                "identity": {"user_id": "u1"},
                "preferences": {"theme": "dark"},
            },
            "format": "json",
            "sections": ["identity", "preferences"],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["format"] == "json"
    assert "identity" in body["sections"]
    assert "preferences" in body["sections"]


def test_profilesexport_import_refuses_a_client_profile(client: Any) -> None:
    """The import merges into the stored profile; a client-supplied ``existing`` is 422."""
    resp = client.post(
        "/api/v1/profiles/import",
        json={"data": "{}", "existing": {"preferences": {"contrast": "high"}}},
    )
    assert resp.status_code == 422


def test_profilesexport_sections_route(client: Any) -> None:
    """The plural path lists the section catalogue."""
    resp = client.get("/api/v1/profiles/sections")
    assert resp.status_code == 200
    body = resp.json()
    assert "preferences" in body["sections"]
