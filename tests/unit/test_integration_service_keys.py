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
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError

from fluctara.db.engine import get_engine, get_session, init_db, sqlite_url_for_path
from fluctara.db.orm.integration_identity import IntegrationServiceKeyRecord
from fluctara.multitenant.orm_tenants import ORMTenantStore
from fluctara.platform import service_keys
from fluctara.platform.service_keys import ServiceKeyRefusal


@pytest.fixture
def tenant_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Provide a file-backed database shared across independent sessions."""
    url = sqlite_url_for_path(tmp_path / "service-keys.sqlite")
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


def test_adapter_rejects_invalid_issue_contract_and_rolls_back_failed_insert(
    tenant_db: str,
) -> None:
    """Storage admission preserves a usable session after SQLite rejects an insert."""
    with get_session() as db:
        for label, scopes, rate in (
            ("", [service_keys.CONTRACT_READ_SCOPE], 2),
            ("reader", ["connector.write"], 2),
            ("reader", [service_keys.CONTRACT_READ_SCOPE], 121),
        ):
            with pytest.raises(ValueError):
                service_keys.issue_service_key(
                    db,
                    tenant_id=tenant_db,
                    owner_id="owner-A",
                    label=label,
                    scopes=scopes,
                    rate_limit_per_minute=rate,
                )
        db.execute(
            text("""
            CREATE TRIGGER reject_service_key_insert
            BEFORE INSERT ON integration_service_keys
            BEGIN SELECT RAISE(ABORT, 'storage refused insert'); END
        """)
        )
        db.commit()
        with pytest.raises(IntegrityError, match="storage refused insert"):
            service_keys.issue_service_key(
                db,
                tenant_id=tenant_db,
                owner_id="owner-A",
                label="reader",
                scopes=[service_keys.CONTRACT_READ_SCOPE],
                rate_limit_per_minute=2,
            )
        assert db.query(IntegrationServiceKeyRecord).count() == 0


def test_failed_revocation_rolls_back_without_withdrawing_key(tenant_db: str) -> None:
    """A rejected durable write must leave the existing key usable."""
    issued = _issue(tenant_db)
    with get_session() as db:
        db.execute(
            text("""
            CREATE TRIGGER reject_service_key_revoke
            BEFORE UPDATE OF revoked_at ON integration_service_keys
            BEGIN SELECT RAISE(ABORT, 'storage refused revoke'); END
        """)
        )
        db.commit()
        with pytest.raises(IntegrityError, match="storage refused revoke"):
            service_keys.revoke_service_key(
                db,
                tenant_id=tenant_db,
                owner_id="owner-A",
                key_id=str(issued["key_id"]),
            )
        record = db.get(IntegrationServiceKeyRecord, str(issued["key_id"]))
        assert record is not None and record.revoked_at is None
    with get_session() as db:
        assert (
            service_keys.authorise_service_key(
                db,
                raw_key=str(issued["service_key"]),
                tenant_id=tenant_db,
            ).key_id
            == issued["key_id"]
        )


def test_revocation_between_read_and_admission_refuses_request(tenant_db: str) -> None:
    """A second committed writer can withdraw authority before quota admission."""
    issued = _issue(tenant_db)
    engine = get_engine()
    withdrawn = False

    def withdraw_on_admission(
        _connection: Any,
        _cursor: Any,
        statement: str,
        _parameters: Any,
        _context: Any,
        _executemany: bool,
    ) -> None:
        """Commit a separate withdrawal at the real SQL admission boundary."""
        nonlocal withdrawn
        if (
            withdrawn
            or "UPDATE integration_service_keys" not in statement
            or "window_count" not in statement
        ):
            return
        withdrawn = True
        with engine.begin() as other:
            other.execute(
                text(
                    "UPDATE integration_service_keys SET revoked_at = CURRENT_TIMESTAMP "
                    "WHERE key_id = :key_id"
                ),
                {"key_id": issued["key_id"]},
            )

    event.listen(engine, "before_cursor_execute", withdraw_on_admission)
    try:
        with get_session() as db, pytest.raises(ServiceKeyRefusal) as refused:
            service_keys.authorise_service_key(
                db,
                raw_key=str(issued["service_key"]),
                tenant_id=tenant_db,
            )
    finally:
        event.remove(engine, "before_cursor_execute", withdraw_on_admission)
    assert withdrawn
    assert refused.value.status_code == 401
    with get_session() as db:
        record = db.get(IntegrationServiceKeyRecord, str(issued["key_id"]))
        assert record is not None and record.revoked_at is not None
