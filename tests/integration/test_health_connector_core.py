# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Provider-independent connector integration
"""Real SQLite custody and tracker imports, driven by a fake provider only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import PHISealKeyUnset
from fluctara.db.models import Base, GenericStore
from fluctara.health_data.connectors.core import (
    MAX_CURSOR_CHARS,
    MAX_PAGE_RECORDS,
    MAX_PAGES_PER_RUN,
    ConnectorAccountStore,
    ConnectorRefused,
    ImportRecord,
    SyncPage,
    sync_incremental,
)
from fluctara.health_data.observations import ObservationRefused
from fluctara.health_data.store import HealthDataStore
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation


@pytest.fixture
def db(tmp_path: Any) -> Iterator[Session]:
    engine = create_engine(sqlite_url_for_path(tmp_path / "connectors.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _moment(days_ago: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()


class FakeProvider:
    """Deterministic page source; no network or provider credential involved."""

    provider = "oura"

    def __init__(self, pages: dict[str | None, SyncPage]) -> None:
        self.pages = pages
        self.calls: list[str | None] = []

    def fetch_page(self, access_token: str, cursor: str | None) -> SyncPage:
        assert access_token == "test-access-token"
        self.calls.append(cursor)
        return self.pages[cursor]


def _bound(db: Session, owner: str = "owner") -> tuple[HealthDataStore, ConnectorAccountStore, str]:
    observations = HealthDataStore(db)
    consent = observations.grant_consent(owner, source="oura", scope=["hrv_rmssd"])
    connections = ConnectorAccountStore(db)
    status = connections.bind(
        owner,
        "oura",
        consent_id=consent["id"],
        access_token="test-access-token",
        refresh_token="test-refresh-token",
        expires_at=(datetime.now(UTC) + timedelta(days=1)).isoformat(),
    )
    assert status["has_cursor"] is False
    return observations, connections, consent["id"]


def _has_cursor(connections: ConnectorAccountStore) -> bool:
    status = connections.status("owner", "oura")
    assert status is not None
    return status["has_cursor"] is True


def test_sealed_owner_custody_incremental_resume_and_local_disconnect(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "connector-test-key")
    observations, connections, _ = _bound(db)
    row = db.execute(
        select(GenericStore).where(GenericStore.engine == "health_connectors")
    ).scalar_one()
    assert row.user_id == "owner"
    assert row.data_json.startswith("phi1:")
    assert "test-access-token" not in row.data_json
    assert connections.status("other", "oura") is None
    assert "access_token" not in (connections.status("owner", "oura") or {})

    first = ImportRecord("hrv_rmssd", "sample-1", _moment(3), 42.0)
    second = ImportRecord("hrv_rmssd", "sample-2", _moment(2), 44.0)
    third = ImportRecord("hrv_rmssd", "sample-3", _moment(1), 46.0)
    adapter = FakeProvider(
        {
            None: SyncPage((first, second), "cursor-1", True),
            "cursor-1": SyncPage((third,), "cursor-2", False),
            "cursor-2": SyncPage((), None, False),
        }
    )
    receipt = sync_incremental("owner", adapter, connections=connections, observations=observations)
    assert (receipt.processed, receipt.pages, receipt.has_more) == (3, 2, False)
    assert adapter.calls == [None, "cursor-1"]
    assert observations.count_observations("owner") == 3
    assert _has_cursor(connections) is True
    replay = sync_incremental("owner", adapter, connections=connections, observations=observations)
    assert replay.processed == 0
    assert observations.count_observations("owner") == 3
    assert _has_cursor(connections) is True

    exported = (
        GenericStoreRightsAdapter(db)
        .process(RightsOperation.PORTABILITY, "owner", "export")
        .artifact
    )
    assert exported is not None
    connector = next(item for item in exported if item["engine"] == "health_connectors")
    assert "access_token" not in connector["data"]
    assert "refresh_token" not in connector["data"]
    assert "cursor_token" not in connector["data"]
    assert connections.disconnect_local("other", "oura") is False
    assert connections.disconnect_local("owner", "oura") is True
    assert connections.status("owner", "oura") is None
    assert observations.count_observations("owner") == 3  # erasure is a separate right
    with pytest.raises(ConnectorRefused, match="no local connection"):
        sync_incremental("owner", adapter, connections=connections, observations=observations)


def test_failed_page_keeps_cursor_and_replay_deduplicates(db: Session) -> None:
    observations, connections, _ = _bound(db)
    first = ImportRecord("hrv_rmssd", "retry-1", _moment(2), 42.0)
    invalid = ImportRecord("hrv_rmssd", "retry-2", _moment(1), 900.0)
    adapter = FakeProvider({None: SyncPage((first, invalid), "after", False)})
    with pytest.raises(ObservationRefused):
        sync_incremental("owner", adapter, connections=connections, observations=observations)
    assert observations.count_observations("owner") == 1
    assert _has_cursor(connections) is False
    adapter.pages[None] = SyncPage(
        (first, ImportRecord("hrv_rmssd", "retry-2", _moment(1), 45.0)), "after", False
    )
    receipt = sync_incremental("owner", adapter, connections=connections, observations=observations)
    assert receipt.processed == 2  # includes one safe replay
    assert observations.count_observations("owner") == 2


def test_consent_refusal_provider_gates_and_no_token_leak(db: Session) -> None:
    observations, connections, consent_id = _bound(db)
    for provider in ("eightsleep", "garmin", "unknown"):
        with pytest.raises(ConnectorRefused):
            connections.bind(
                "owner", provider, consent_id=consent_id, access_token="test-access-token"
            )
    with pytest.raises(ConnectorRefused, match="active consent"):
        connections.bind("other", "oura", consent_id=consent_id, access_token="test-access-token")
    with pytest.raises(ConnectorRefused, match="expired"):
        connections.bind(
            "owner",
            "oura",
            consent_id=consent_id,
            access_token="test-access-token",
            expires_at=_moment(1),
        )
    observations.withdraw_consent("owner", consent_id)
    adapter = FakeProvider({None: SyncPage((), None, False)})
    with pytest.raises(ConnectorRefused, match="withdrawn"):
        sync_incremental("owner", adapter, connections=connections, observations=observations)
    assert adapter.calls == []


def test_page_bounds_and_scope_refuse_before_import(db: Session) -> None:
    observations, connections, _ = _bound(db)
    wrong_scope = FakeProvider(
        {None: SyncPage((ImportRecord("steps", "step-1", _moment(1), 1000.0),), "next", False)}
    )
    with pytest.raises(ConnectorRefused, match="outside consent"):
        sync_incremental("owner", wrong_scope, connections=connections, observations=observations)
    assert observations.count_observations("owner") == 0
    no_progress = FakeProvider({None: SyncPage((), None, True)})
    with pytest.raises(ConnectorRefused, match="does not advance"):
        sync_incremental("owner", no_progress, connections=connections, observations=observations)
    too_many = FakeProvider(
        {
            None: SyncPage(
                (ImportRecord("hrv_rmssd", "sample", _moment(1), 42.0),) * (MAX_PAGE_RECORDS + 1),
                "next",
                False,
            )
        }
    )
    with pytest.raises(ConnectorRefused, match="exceeds the import bound"):
        sync_incremental("owner", too_many, connections=connections, observations=observations)
    assert observations.count_observations("owner") == 0


def test_bounded_run_and_mid_fetch_withdrawal(db: Session) -> None:
    observations, connections, consent_id = _bound(db)
    pages: dict[str | None, SyncPage] = {}
    cursor: str | None = None
    for index in range(MAX_PAGES_PER_RUN + 1):
        following = f"cursor-{index}"
        pages[cursor] = SyncPage((), following, True)
        cursor = following
    adapter = FakeProvider(pages)
    receipt = sync_incremental("owner", adapter, connections=connections, observations=observations)
    assert receipt.pages == MAX_PAGES_PER_RUN
    assert receipt.has_more is True
    assert len(adapter.calls) == MAX_PAGES_PER_RUN

    class WithdrawDuringFetch(FakeProvider):
        def fetch_page(self, access_token: str, cursor: str | None) -> SyncPage:
            observations.withdraw_consent("owner", consent_id)
            return SyncPage((ImportRecord("hrv_rmssd", "late", _moment(1), 40.0),), "late", False)

    with pytest.raises(ConnectorRefused, match="changed during sync"):
        sync_incremental(
            "owner",
            WithdrawDuringFetch({}),
            connections=connections,
            observations=observations,
        )
    assert observations.count_observations("owner") == 0


def test_provider_error_is_sanitized(db: Session) -> None:
    observations, connections, _ = _bound(db)

    class LeakyProvider(FakeProvider):
        def fetch_page(self, access_token: str, cursor: str | None) -> SyncPage:
            raise RuntimeError(f"provider failed with {access_token}")

    with pytest.raises(ConnectorRefused, match="provider fetch failed") as error:
        sync_incremental(
            "owner", LeakyProvider({}), connections=connections, observations=observations
        )
    assert "test-access-token" not in str(error.value)


def test_reauthorization_during_fetch_cannot_advance_old_connection(db: Session) -> None:
    observations, connections, consent_id = _bound(db)

    class RebindDuringFetch(FakeProvider):
        def fetch_page(self, access_token: str, cursor: str | None) -> SyncPage:
            connections.bind(
                "owner", "oura", consent_id=consent_id, access_token="replacement-token"
            )
            return SyncPage((ImportRecord("hrv_rmssd", "stale", _moment(1), 42.0),), "stale", False)

    with pytest.raises(ConnectorRefused, match="changed during sync"):
        sync_incremental(
            "owner",
            RebindDuringFetch({}),
            connections=connections,
            observations=observations,
        )
    assert observations.count_observations("owner") == 0
    assert _has_cursor(connections) is False


def test_account_erasure_removes_only_subjects_connector(db: Session) -> None:
    _, connections, _ = _bound(db, "owner")
    _bound(db, "other")
    GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, "owner", "erase")
    assert connections.status("owner", "oura") is None
    assert connections.status("other", "oura") is not None


def test_production_cannot_store_connector_token_without_phi_key(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    observations = HealthDataStore(db)
    consent = observations.grant_consent("owner", source="oura", scope=["hrv_rmssd"])
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "1")
    with pytest.raises(PHISealKeyUnset):
        ConnectorAccountStore(db).bind(
            "owner", "oura", consent_id=consent["id"], access_token="test-access-token"
        )


def test_bind_refuses_empty_oversized_malformed_expiry_and_concurrent_removal(
    tmp_path: Any,
) -> None:
    """Empty/oversized tokens, malformed expiry, and concurrent removal during bind fail closed."""
    db_url = sqlite_url_for_path(tmp_path / "bind_edges.db")
    engine1 = create_engine(db_url)
    engine2 = create_engine(db_url)
    with engine1.begin() as conn:
        conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine1)

    with Session(engine1) as session1:
        observations = HealthDataStore(session1)
        consent = observations.grant_consent("owner", source="oura", scope=["hrv_rmssd"])
        connections = ConnectorAccountStore(session1)

        with pytest.raises(ConnectorRefused, match="missing or oversized"):
            connections.bind("owner", "oura", consent_id=consent["id"], access_token="")
        with pytest.raises(ConnectorRefused, match="missing or oversized"):
            connections.bind("owner", "oura", consent_id=consent["id"], access_token="x" * 8193)
        with pytest.raises(ConnectorRefused, match="offset-aware moment"):
            connections.bind(
                "owner",
                "oura",
                consent_id=consent["id"],
                access_token="valid-token",
                expires_at="not-an-iso-moment",
            )

        # Simulate a second worker disconnecting right after bind commits and before status reads.
        wrote_connection = False
        removed_connection = False

        def _disconnect_before_status_read(
            _conn: Any, _cursor: Any, statement: str, *_args: Any
        ) -> None:
            nonlocal wrote_connection, removed_connection
            if "INSERT INTO generic_store" in statement:
                wrote_connection = True
            elif wrote_connection and not removed_connection and "FROM generic_store" in statement:
                removed_connection = True
                with Session(engine2) as session2:
                    ConnectorAccountStore(session2).disconnect_local("owner", "oura")

        event.listen(engine1, "before_cursor_execute", _disconnect_before_status_read)
        try:
            with pytest.raises(ConnectorRefused, match="connection changed during bind"):
                connections.bind(
                    "owner", "oura", consent_id=consent["id"], access_token="valid-token"
                )
        finally:
            event.remove(engine1, "before_cursor_execute", _disconnect_before_status_read)
        assert removed_connection is True

    engine1.dispose()
    engine2.dispose()


def test_advance_guards_expired_sync_cursor_bound_and_missing_resume_cursor(db: Session) -> None:
    """Advance rejects stale/removed bindings; sync rejects expired tokens and bad cursors."""
    observations, connections, consent_id = _bound(db)

    with pytest.raises(ConnectorRefused, match="connection changed during sync"):
        connections.advance(
            "owner",
            "oura",
            expected=None,
            expected_binding="stale-binding-id",
            cursor="cursor-1",
        )

    oversized_cursor = FakeProvider({None: SyncPage((), "c" * (MAX_CURSOR_CHARS + 1), False)})
    with pytest.raises(ConnectorRefused, match="cursor exceeds the storage bound"):
        sync_incremental(
            "owner", oversized_cursor, connections=connections, observations=observations
        )

    no_resume = FakeProvider(
        {None: SyncPage((ImportRecord("hrv_rmssd", "rec-1", _moment(1), 42.0),), None, False)}
    )
    with pytest.raises(ConnectorRefused, match="no advancing resume cursor"):
        sync_incremental("owner", no_resume, connections=connections, observations=observations)

    # Bind a token expiring moments from now, then wait until it passes UTC now cleanly.
    soon = datetime.now(UTC) + timedelta(milliseconds=25)
    connections.bind(
        "owner",
        "oura",
        consent_id=consent_id,
        access_token="test-access-token",
        expires_at=soon.isoformat(),
    )
    while datetime.now(UTC) <= soon:
        pass
    with pytest.raises(ConnectorRefused, match="credential expired"):
        sync_incremental(
            "owner",
            FakeProvider({None: SyncPage((), None, False)}),
            connections=connections,
            observations=observations,
        )

    assert connections.disconnect_local("owner", "oura") is True
    with pytest.raises(ConnectorRefused, match="connection was removed during sync"):
        connections.advance(
            "owner",
            "oura",
            expected=None,
            expected_binding="any-binding",
            cursor="cursor-1",
        )


def test_retired_fitbit_refuses_binding_and_sync(db: Session) -> None:
    """Even valid local consent cannot authorise the retired provider."""
    observations = HealthDataStore(db)
    grant = observations.grant_consent("owner", source="fitbit", scope=["hrv_rmssd"])
    connections = ConnectorAccountStore(db)
    with pytest.raises(ConnectorRefused, match="2026-11-02"):
        connections.bind("owner", "fitbit", consent_id=grant["id"], access_token="obsolete")
    assert connections.status("owner", "fitbit") is None
    provider = FakeProvider({})
    provider.provider = "fitbit"
    with pytest.raises(ConnectorRefused, match="2026-11-02"):
        sync_incremental("owner", provider, connections=connections, observations=observations)
    assert provider.calls == []
