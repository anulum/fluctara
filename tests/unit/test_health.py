# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Health
"""Tests for the /health endpoint (expanded with subsystem checks)."""

from __future__ import annotations

from typing import Any


def test_health_returns_ok(client: Any) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "status" in data
    assert "version" in data


def test_health_has_api_field(client: Any) -> None:
    resp = client.get("/health")
    data = resp.json()
    assert data.get("api") == "ok"


def test_health_has_database_field(client: Any) -> None:
    resp = client.get("/health")
    data = resp.json()
    assert "database" in data
