# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Retired compatibility API regression tests
"""Retired implementations cannot expose routes or mint legacy identities/keys."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.legacy_api_policy import (
    COMPATIBILITY_FAMILY_POLICIES,
    RETIRED_COMPATIBILITY_FAMILIES,
)
from fluctara.api.v1.registry import ROUTERS
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_MANIFEST = json.loads(
    (Path(__file__).parents[1] / "fixtures/retired_compatibility_routes.json").read_text()
)
_OPERATIONS = [
    (method, route["path"])
    for family in _MANIFEST["families"]
    for route in family["routes"]
    for method in route["methods"]
]


@pytest.fixture(scope="module")
def retired_client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FLUCTARA_DB_PATH", str(tmp_path_factory.mktemp("retirement") / "app.db"))
        with TestClient(create_app()) as client:
            client.headers["Authorization"] = (
                f"Bearer {create_token('retirement-check', _AUTH_SECRET)}"
            )
            yield client


@pytest.mark.parametrize("method,path", _OPERATIONS)
def test_retired_operation_is_not_served(
    retired_client: TestClient, method: str, path: str
) -> None:
    concrete = re.sub(r"\{[^}]+\}", "retired-test-id", path)
    response = retired_client.request(method, concrete, json={})
    assert response.status_code == 404, (method, path, response.text)
    assert response.json() == {"detail": "Not Found"}


def test_retired_routes_are_not_advertised_and_live_routes_remain(
    retired_client: TestClient,
) -> None:
    response = retired_client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    for _, path in _OPERATIONS:
        assert path not in paths
    for path in [
        "/api/v1/auth/login",
        "/api/v1/membership/tiers",
        "/api/v1/membership/listening",
        "/api/v1/billing/tier",
        "/api/v1/stream/tokens",
        "/api/v1/stream/activate",
    ]:
        assert path in paths
    assert retired_client.get("/api/v1/membership/tiers").status_code == 200


def test_retirement_custody_and_exclusion_from_installable_code() -> None:
    active = {p.selector for p in COMPATIBILITY_FAMILY_POLICIES}
    registered = {(r._module, r._attr) for r in ROUTERS}
    retired = {r.contract.selector: r for r in RETIRED_COMPATIBILITY_FAMILIES}
    assert len(retired) == len(_MANIFEST["families"]) == 7
    assert len(_OPERATIONS) == 58
    assert not active.intersection(retired)
    assert not registered.intersection(retired)
    for family in _MANIFEST["families"]:
        record = retired[(family["module"], family["router"])]
        assert record.archive_commit == family.get("archive_commit", _MANIFEST["archive_commit"])
        assert record.retired_on.isoformat() == family.get("retired_on", _MANIFEST["retired_on"])
        assert record.decision_owner == "Miroslav Šotek"
        lines = sorted(
            f"{','.join(route['methods'])} {route['path']}" for route in family["routes"]
        )
        assert len(lines) == record.contract.route_count
        assert (
            hashlib.sha256("\n".join(lines).encode()).hexdigest()
            == record.contract.route_contract_sha256
        )
        assert importlib.util.find_spec(family["module"]) is None
