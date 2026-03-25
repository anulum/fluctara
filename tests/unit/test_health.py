# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for the /health endpoint (expanded with subsystem checks)."""

from __future__ import annotations


def test_health_returns_ok(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "status" in data
    assert "version" in data


def test_health_has_api_field(client):
    resp = client.get("/health")
    data = resp.json()
    assert data.get("api") == "ok"


def test_health_has_database_field(client):
    resp = client.get("/health")
    data = resp.json()
    assert "database" in data
