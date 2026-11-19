# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Package Route Tests
"""Authenticated production-route tests for pure compile and migration APIs."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

FIXTURE = Path("tests/fixtures/protocol_package_v1_examples.json")
API = "/api/v1/protocol-packages"


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _client(authenticated: bool = True) -> TestClient:
    client = TestClient(create_app())
    if authenticated:
        token = create_token("protocol-package-owner", _AUTH_SECRET)
        client.headers["Authorization"] = f"Bearer {token}"
    return client


def _compile_request(examples: dict[str, Any]) -> dict[str, Any]:
    return {
        **deepcopy(examples["request"]),
        "package": deepcopy(examples["package_v1"]),
        "capability": deepcopy(examples["capability"]),
        "qualification": deepcopy(examples["qualification"]),
    }


def test_compile_route_is_authenticated_and_reproducible(
    examples: dict[str, Any],
) -> None:
    request = _compile_request(examples)
    assert _client(False).post(f"{API}/compile", json=request).status_code == 401
    client = _client()
    first = client.post(f"{API}/compile", json=request)
    second = client.post(f"{API}/compile", json=request)
    assert first.status_code == 200
    assert first.json() == second.json()
    assert first.json()["ir"]["channels"][0]["segments"][0]["target"]["value"] == 0.03


def test_invalid_compile_returns_no_ir(examples: dict[str, Any]) -> None:
    request = _compile_request(examples)
    request["proposals"][0]["value"] = 0.5
    response = _client().post(f"{API}/compile", json=request)
    assert (response.status_code, response.json()) == (
        422,
        {"detail": "proposal exceeds declared adaptation bounds"},
    )


def test_migration_and_rollback_routes_round_trip(examples: dict[str, Any]) -> None:
    client = _client()
    migrated = client.post(
        f"{API}/migrate/v0-to-v1",
        json=examples["legacy_v0"],
    )
    assert migrated.status_code == 200
    assert migrated.json() == examples["package_v1"]
    rolled_back = client.post(
        f"{API}/rollback/v1-to-v0",
        json=migrated.json(),
    )
    assert rolled_back.status_code == 200
    assert rolled_back.json() == examples["legacy_v0"]


def test_compile_route_refuses_photoparoxysmal_visual_flash_band(examples: dict[str, Any]) -> None:
    """The HTTP compile route rejects 20 Hz visual IR with an authored 422 refusal."""
    client = _client()
    pkg_v0 = deepcopy(examples["legacy_v0"])
    pkg_v0["ir_template"]["channels"][0]["modality_id"] = "visual_display"
    pkg_v0["ir_template"]["channels"][0]["limits"][0]["quantity_id"] = "luminance"
    pkg_v0["ir_template"]["channels"][0]["limits"][0]["unit_ucum"] = "cd/m2"
    pkg_v0["ir_template"]["channels"][0]["limits"][0]["maximum"] = 100.0
    pkg_v0["ir_template"]["channels"][0]["segments"] = [
        {
            "segment_id": f"seg-{idx}",
            "offset_ns": idx * 25_000_000,
            "duration_ns": 25_000_000,
            "quantity_id": "luminance",
            "target": {"value": 45.0 if idx % 2 == 0 else 0.2, "unit_ucum": "cd/m2"},
        }
        for idx in range(20)
    ]
    pkg_v0["ir_template"]["timing"]["duration_ns"] = 500_000_000
    pkg_v0["compiler"]["max_segments"] = 32
    pkg_v0["allowed_adaptations"] = []
    migrated = client.post(f"{API}/migrate/v0-to-v1", json=pkg_v0)
    assert migrated.status_code == 200

    request = _compile_request(examples)
    request["package"] = migrated.json()
    request["capability"]["channels"][0]["modality_id"] = "visual_display"
    request["proposals"] = []
    response = client.post(f"{API}/compile", json=request)
    assert response.status_code == 422
    assert "photoparoxysmal provocation band" in response.json()["detail"]
