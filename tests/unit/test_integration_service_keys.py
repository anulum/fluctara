# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable service-key authority tests
"""Real SQLite adapter tests for owner change and concurrent quota admission."""

from __future__ import annotations

import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from fluctara.db.engine import get_session, init_db
from fluctara.multitenant.orm_tenants import ORMTenantStore
from fluctara.platform import service_keys
from fluctara.platform.service_keys import ServiceKeyRefusal


@pytest.fixture
def tenant_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Provide a file-backed database shared across independent sessions."""
    url = f"sqlite:///{tmp_path / 'service-keys.sqlite'}"
    monkeypatch.setenv("FLUCTARA_DB_URL", url)
    init_db(url)
    monkeypatch.setattr(service_keys, "time", types.SimpleNamespace(time=lambda: 1_789_828_800.0))
    with get_session() as db:
        return str(ORMTenantStore(db).create_tenant("Integration tenant", "owner-A")["tenant_id"])


def _issue(tenant_id: str, *, limit: int = 2) -> dict[str, Any]:
    """Issue a real owner-bound key through the durable adapter."""
    with get_session() as db:
        return service_keys.issue_service_key(
            db,
            tenant_id=tenant_id,
            owner_id="owner-A",
            label="reader",
            scopes=[service_keys.CONTRACT_READ_SCOPE],
            rate_limit_per_minute=limit,
        )


def test_key_follows_current_tenant_ownership_and_revocation(tenant_db: str) -> None:
    """An owner change makes a previously issued principal unusable."""
    issued = _issue(tenant_db)
    raw = str(issued["service_key"])
    with get_session() as db:
        assert (
            service_keys.authorise_service_key(db, raw_key=raw, tenant_id=tenant_db).key_id
            == issued["key_id"]
        )
    with get_session() as db:
        assert ORMTenantStore(db).update_tenant(tenant_db, {"owner_id": "owner-B"}) is not None
    with get_session() as db, pytest.raises(ServiceKeyRefusal) as refused:
        service_keys.authorise_service_key(db, raw_key=raw, tenant_id=tenant_db)
    assert refused.value.status_code == 401
    with get_session() as db, pytest.raises(ServiceKeyRefusal) as refused_issue:
        service_keys.issue_service_key(
            db,
            tenant_id=tenant_db,
            owner_id="owner-A",
            label="late",
            scopes=[service_keys.CONTRACT_READ_SCOPE],
            rate_limit_per_minute=2,
        )
    assert refused_issue.value.status_code == 404


def test_conditional_quota_update_admits_only_limit_across_sessions(tenant_db: str) -> None:
    """Independent transactions cannot overspend one key's minute allowance."""
    raw = str(_issue(tenant_db, limit=3)["service_key"])

    def request() -> int:
        with get_session() as db:
            try:
                service_keys.authorise_service_key(db, raw_key=raw, tenant_id=tenant_db)
            except ServiceKeyRefusal as exc:
                return exc.status_code
            return 200

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(lambda _: request(), range(12)))
    assert results.count(200) == 3
    assert results.count(429) == 9
