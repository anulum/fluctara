# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Service integration HTTP contracts
"""Real HTTP and SQLite acceptance for tenant-bound service identity."""

from __future__ import annotations

import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from fluctara.api.v1 import integration_contracts
from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.orm.integration_identity import IntegrationServiceKeyRecord
from fluctara.platform import service_keys
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

ROOT = "/api/v1/integration-contracts"


@pytest.fixture
def contract_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, Path]]:
    """Mount the production router against an isolated durable SQLite file."""
    database = tmp_path / "integration.sqlite"
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(database))
    init_db(sqlite_url_for_path(database))
    monkeypatch.setattr(service_keys, "time", types.SimpleNamespace(time=lambda: 1_789_828_800.0))
    with TestClient(create_app()) as client:
        yield client, database


def _account(client: TestClient, user_id: str) -> TestClient:
    """Use the real signed account token on a fresh HTTP client."""
    account = TestClient(client.app)
    account.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return account


def _tenant(owner: TestClient) -> str:
    """Create a tenant through its ordinary authenticated HTTP route."""
    response = owner.post(
        "/api/v1/tenants/", json={"name": "Service fixture", "slug": "service-fixture"}
    )
    assert response.status_code == 200, response.text
    return str(response.json()["tenant_id"])


def _issue(
    owner: TestClient, tenant_id: str, *, rate: int = 3, scopes: list[str] | None = None
) -> dict[str, Any]:
    """Issue through the account-managed service-key endpoint."""
    response = owner.post(
        f"{ROOT}/tenants/{tenant_id}/keys",
        json={
            "label": "consumer fixture",
            "rate_limit_per_minute": rate,
            "scopes": [service_keys.CONTRACT_READ_SCOPE] if scopes is None else scopes,
        },
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def _resolve(
    client: TestClient,
    key: str,
    tenant_id: str,
    versions: list[str],
    capability: str = service_keys.CONTRACT_READ_SCOPE,
) -> Any:
    """Cross the exact service-only HTTP boundary with a presented key."""
    return client.post(
        f"{ROOT}/resolve",
        headers={"Authorization": f"ServiceKey {key}"},
        json={
            "tenant_id": tenant_id,
            "consumer_versions": versions,
            "required_capability": capability,
        },
    )


def test_two_consumer_versions_negotiate_and_key_survives_restart(
    contract_app: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two provider fixtures and two consumers negotiate across the HTTP boundary."""
    client, database = contract_app
    owner = _account(client, "service-owner")
    tenant_id = _tenant(owner)
    issued = _issue(owner, tenant_id, rate=4)
    raw = str(issued["service_key"])
    assert raw.startswith("fls1.")
    assert issued["rate_limit_per_minute"] == 4
    assert issued["tenant_id"] == tenant_id
    assert issued["service_key"] not in owner.get(f"{ROOT}/tenants/{tenant_id}/keys").text
    assert raw.encode() not in database.read_bytes()

    monkeypatch.setattr(integration_contracts, "_PROVIDER_VERSIONS", ("1",))
    old = _resolve(client, raw, tenant_id, ["1"])
    assert old.json()["provider_versions"] == ["1"]
    monkeypatch.setattr(integration_contracts, "_PROVIDER_VERSIONS", ("1", "2"))
    old_against_new = _resolve(client, raw, tenant_id, ["1"])
    new = _resolve(client, raw, tenant_id, ["1", "2"])
    assert old.status_code == 200 and old_against_new.status_code == 200
    assert new.status_code == 200
    assert old.json()["schema"] == "fluctara.integration-contract.v1"
    assert old_against_new.json()["schema"] == "fluctara.integration-contract.v1"
    assert new.json()["schema"] == "fluctara.integration-contract.v2"
    assert old.json()["operations"] == ["POST /api/v1/integration-contracts/resolve"]
    assert new.json()["external_connector_state"] == "unavailable"
    assert new.json()["qualification"] == "not_clinically_qualified"
    assert new.json()["data_ownership"] == "tenant_scoped_contract_metadata_only"

    init_db(sqlite_url_for_path(database))
    with TestClient(create_app()) as restarted:
        retained = _resolve(restarted, raw, tenant_id, ["2"])
    assert retained.status_code == 200
    assert retained.json()["service_key_id"] == issued["key_id"]


def test_owner_and_tenant_boundaries_and_missing_scope(
    contract_app: tuple[TestClient, Path],
) -> None:
    """No account may issue or enumerate another tenant's service identity."""
    client, _ = contract_app
    owner = _account(client, "tenant-owner")
    stranger = _account(client, "other-account")
    tenant_id = _tenant(owner)
    other_tenant = _tenant(stranger)
    assert (
        stranger.post(f"{ROOT}/tenants/{tenant_id}/keys", json={"label": "wrong"}).status_code
        == 404
    )
    foreign_keys = stranger.get(f"{ROOT}/tenants/{tenant_id}/keys")
    assert (foreign_keys.status_code, foreign_keys.json()) == (404, {"detail": "Tenant not found"})
    assert (
        client.post(f"{ROOT}/tenants/{tenant_id}/keys", json={"label": "no account"}).status_code
        == 401
    )

    issued = _issue(owner, tenant_id)
    crossed = _resolve(client, str(issued["service_key"]), other_tenant, ["1"])
    assert (crossed.status_code, crossed.json()) == (404, {"detail": "Tenant not found"})
    empty = _issue(owner, tenant_id, scopes=[])
    unscoped = _resolve(client, str(empty["service_key"]), tenant_id, ["1"])
    assert (unscoped.status_code, unscoped.json()) == (
        403,
        {"detail": "Service capability not granted"},
    )
    assert (
        client.post(
            f"{ROOT}/resolve", json={"tenant_id": tenant_id, "consumer_versions": ["1"]}
        ).status_code
        == 401
    )
    forged = _resolve(client, str(issued["service_key"]) + "x", tenant_id, ["1"])
    assert (forged.status_code, forged.json()) == (401, {"detail": "Invalid service credential"})


def test_unavailable_incompatible_rate_and_revoked_results(
    contract_app: tuple[TestClient, Path],
) -> None:
    """Explicit refusal states come from one durable credential authority."""
    client, _ = contract_app
    owner = _account(client, "quota-owner")
    tenant_id = _tenant(owner)
    issued = _issue(owner, tenant_id, rate=3)
    raw = str(issued["service_key"])
    unavailable = _resolve(client, raw, tenant_id, ["2"], "connector.external")
    incompatible = _resolve(client, raw, tenant_id, ["99"])
    assert unavailable.status_code == 200
    assert unavailable.json()["state"] == "unavailable"
    assert unavailable.json()["operations"] == []
    assert incompatible.status_code == 406
    assert _resolve(client, raw, tenant_id, ["1"]).status_code == 200
    assert _resolve(client, raw, tenant_id, ["1"]).status_code == 429

    revoked = owner.post(f"{ROOT}/tenants/{tenant_id}/keys/{issued['key_id']}/revoke")
    assert revoked.status_code == 200
    assert revoked.json()["revoked_at"] is not None
    assert "service_key" not in revoked.json()
    assert (
        owner.post(f"{ROOT}/tenants/{tenant_id}/keys/{issued['key_id']}/revoke").status_code == 200
    )
    assert _resolve(client, raw, tenant_id, ["1"]).status_code == 401
    with get_session() as db:
        row = db.scalar(
            select(IntegrationServiceKeyRecord).where(
                IntegrationServiceKeyRecord.key_id == issued["key_id"]
            )
        )
        assert row is not None
        assert row.window_count == 3
        assert row.revoked_at is not None


def test_owner_can_page_and_revoke_older_keys(
    contract_app: tuple[TestClient, Path],
) -> None:
    """Metadata pagination must not strand valid old credentials."""
    client, _ = contract_app
    owner = _account(client, "paging-owner")
    stranger = _account(client, "paging-stranger")
    tenant_id = _tenant(owner)
    other_tenant = _tenant(stranger)
    older = _issue(owner, tenant_id)
    newer = _issue(owner, tenant_id)
    foreign = _issue(stranger, other_tenant)
    first = owner.get(f"{ROOT}/tenants/{tenant_id}/keys", params={"limit": 1})
    assert first.status_code == 200
    assert [key["key_id"] for key in first.json()["keys"]] == [newer["key_id"]]
    cursor = first.json()["next_cursor"]
    assert cursor == newer["key_id"]
    second = owner.get(f"{ROOT}/tenants/{tenant_id}/keys", params={"limit": 1, "before": cursor})
    assert [key["key_id"] for key in second.json()["keys"]] == [older["key_id"]]
    assert second.json()["next_cursor"] is None
    assert (
        owner.get(
            f"{ROOT}/tenants/{tenant_id}/keys", params={"before": foreign["key_id"]}
        ).status_code
        == 400
    )
    assert (
        owner.post(f"{ROOT}/tenants/{tenant_id}/keys/{older['key_id']}/revoke").status_code == 200
    )
    assert _resolve(client, str(older["service_key"]), tenant_id, ["1"]).status_code == 401


def test_management_refusals_and_exact_secret_matching(
    contract_app: tuple[TestClient, Path],
) -> None:
    """Management refusals and secret mismatches never expose key metadata."""
    client, _ = contract_app
    owner = _account(client, "refusal-owner")
    stranger = _account(client, "refusal-stranger")
    tenant_id = _tenant(owner)
    issued = _issue(owner, tenant_id)
    key_id = str(issued["key_id"])
    raw = str(issued["service_key"])
    key_route = f"{ROOT}/tenants/{tenant_id}/keys"

    unsupported = owner.post(
        key_route, json={"label": "unknown scope", "scopes": ["connector.write"]}
    )
    assert (unsupported.status_code, unsupported.json()) == (
        422,
        {"detail": "Unsupported service-key scope"},
    )
    foreign_revoke = stranger.post(f"{key_route}/{key_id}/revoke")
    assert (foreign_revoke.status_code, foreign_revoke.json()) == (
        404,
        {"detail": "Tenant not found"},
    )
    unknown_key = owner.post(f"{key_route}/{'0' * 32}/revoke")
    assert (unknown_key.status_code, unknown_key.json()) == (
        404,
        {"detail": "Service key not found"},
    )
    bad_cursor = owner.get(key_route, params={"before": "0" * 32})
    assert (bad_cursor.status_code, bad_cursor.json()) == (
        400,
        {"detail": "Invalid service-key cursor"},
    )
    assert owner.get(key_route, params={"limit": 101}).status_code == 422
    assert (
        _resolve(client, raw[:-1] + ("A" if raw[-1] != "A" else "B"), tenant_id, ["1"]).status_code
        == 401
    )
    assert (
        _resolve(client, f"fls1.{'0' * 32}.{raw.rsplit('.', 1)[1]}", tenant_id, ["1"]).status_code
        == 401
    )


def test_minute_window_resets_after_a_rate_refusal(
    contract_app: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The persisted allowance opens again in the next real time window."""
    client, _ = contract_app
    owner = _account(client, "window-owner")
    tenant_id = _tenant(owner)
    issued = _issue(owner, tenant_id, rate=1)
    raw = str(issued["service_key"])
    assert _resolve(client, raw, tenant_id, ["1"]).status_code == 200
    assert _resolve(client, raw, tenant_id, ["1"]).status_code == 429
    monkeypatch.setattr(service_keys, "time", types.SimpleNamespace(time=lambda: 1_789_828_860.0))
    assert _resolve(client, raw, tenant_id, ["1"]).status_code == 200
    with get_session() as db:
        record = db.get(IntegrationServiceKeyRecord, str(issued["key_id"]))
        assert record is not None
        assert record.window_count == 1
