# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profiles Export Module Tests
"""Integration tests for the legacy plural profiles export router."""

from __future__ import annotations

from typing import Any


def test_profilesexport_default_export_route(client: Any) -> None:
    resp = client.get("/api/v1/profiles/export")
    assert resp.status_code == 200
    body = resp.json()
    assert body["format"] == "json"
    assert body["sections"] == ["preferences"]


def test_profilesexport_custom_export_route(client: Any) -> None:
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


def test_profilesexport_import_route(client: Any) -> None:
    resp = client.post(
        "/api/v1/profiles/import",
        json={
            "data": '{"preferences": {"theme": "light"}}',
            "format": "json",
            "mode": "merge",
            "existing": {"preferences": {"contrast": "high"}},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["sections_imported"] == ["preferences"]


def test_profilesexport_sections_route(client: Any) -> None:
    resp = client.get("/api/v1/profiles/sections")
    assert resp.status_code == 200
    body = resp.json()
    assert "preferences" in body["sections"]
