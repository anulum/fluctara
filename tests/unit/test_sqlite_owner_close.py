# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Owner-bound SQLite connection tests
"""Tests that a single-connection store closes its connection when it is dropped."""

from __future__ import annotations

import gc
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fluctara.billing.listening_store import ListeningStore
from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.billing.resource_queue import ResourceQueue
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.claims.persistence import ClaimLifecyclePersistence
from fluctara.clinical.outcomes import AdverseEventTracker, OutcomeTracker
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror
from fluctara.db.sessions import SessionStore
from fluctara.evidence.delivery import DeliveryReceiptStore
from fluctara.evidence.graph import EvidenceGraphStore
from fluctara.intelligence.arsis_profiles import _ARSISProfileStore
from fluctara.mail.inbound_store import SQLiteInboundMailStore
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.middleware.shared_counters import SqliteSharedCounterStore
from fluctara.platform.auth_audit_store import AuthAuditStore
from fluctara.platform.email_verification_store import EmailVerificationStore
from fluctara.platform.login_guard import LoginGuard
from fluctara.platform.mfa_attempt_guard import MFAAttemptGuard
from fluctara.platform.mfa_store import MFAStore
from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.sqlite_paths import close_with_owner
from fluctara.platform.store import UserStore
from fluctara.privacy.rights import RightsJobStore
from fluctara.safety.flight_bundle_store import SqliteFlightBundleStore
from fluctara.studio.export_store import StudioExportStore
from fluctara.webhooks.replay_store import SqliteReplayStore

_STORES: tuple[Callable[[str], Any], ...] = (
    ListeningStore,
    ResourceLedger,
    ResourceQueue,
    ResourceResults,
    StudioExportStore,
    SQLiteBillingStore,
    AdverseEventTracker,
    OutcomeTracker,
    SessionStore,
    _ARSISProfileStore,
    SQLiteInboundMailStore,
    SQLiteMailStore,
    RightsJobStore,
    SqliteFlightBundleStore,
    SqliteReplayStore,
)


def _is_closed(connection: sqlite3.Connection) -> bool:
    try:
        connection.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return True
    return False


def _connection_of(store: Any) -> sqlite3.Connection:
    for name in ("_conn", "_db", "_connection"):
        connection = getattr(store, name, None)
        if isinstance(connection, sqlite3.Connection):
            return connection
    raise AssertionError(f"{type(store).__name__} holds no connection under a known name")


@pytest.mark.parametrize("build", _STORES, ids=lambda build: build.__name__)
def test_a_dropped_store_closes_its_connection(build: Callable[[str], Any], tmp_path: Path) -> None:
    """A store nobody closed does not leave its connection for the collector."""
    store = build(str(tmp_path / "store.db"))
    connection = _connection_of(store)
    assert not _is_closed(connection)
    del store
    gc.collect()
    assert _is_closed(connection)


@pytest.mark.parametrize("build", _STORES, ids=lambda build: build.__name__)
def test_an_explicit_close_is_still_the_end_of_the_connection(
    build: Callable[[str], Any], tmp_path: Path
) -> None:
    """Dropping a store after ``close()`` closes nothing a second time with an error."""
    store = build(str(tmp_path / "store.db"))
    connection = _connection_of(store)
    store.close()
    assert _is_closed(connection)
    del store
    gc.collect()
    assert _is_closed(connection)


_KEY = b"k" * 32

_IN_MEMORY_STORES: tuple[Callable[[], Any], ...] = (
    UserStore,
    RefreshTokenStore,
    MFAStore,
    EmailVerificationStore,
    PasskeyStore,
    LoginGuard,
    MFAAttemptGuard,
    lambda: AuthAuditStore(":memory:", _KEY),
    lambda: ClaimLifecyclePersistence(":memory:", integrity_key=_KEY),
    lambda: DeliveryReceiptStore(":memory:", integrity_key=_KEY),
    lambda: EvidenceGraphStore(":memory:", integrity_key=_KEY),
    lambda: ClosedLoopStateMirror(":memory:"),
    lambda: SqliteSharedCounterStore(":memory:"),
)
_IN_MEMORY_IDS = (
    "UserStore",
    "RefreshTokenStore",
    "MFAStore",
    "EmailVerificationStore",
    "PasskeyStore",
    "LoginGuard",
    "MFAAttemptGuard",
    "AuthAuditStore",
    "ClaimLifecyclePersistence",
    "DeliveryReceiptStore",
    "EvidenceGraphStore",
    "ClosedLoopStateMirror",
    "SqliteSharedCounterStore",
)


def _shared_connections(store: Any) -> list[sqlite3.Connection]:
    for name in ("_shared", "_keeper_conn"):
        connection = getattr(store, name, None)
        if isinstance(connection, sqlite3.Connection):
            return [connection]
    tracked = list(getattr(store, "_conns", ()))
    assert tracked, f"{type(store).__name__} holds no shared connection under a known name"
    return tracked


@pytest.mark.parametrize("build", _IN_MEMORY_STORES, ids=_IN_MEMORY_IDS)
def test_a_dropped_in_memory_store_closes_its_shared_connection(build: Callable[[], Any]) -> None:
    """An in-memory store keeps one shared connection alive; dropping the store closes it."""
    store = build()
    connections = _shared_connections(store)
    assert not any(_is_closed(connection) for connection in connections)
    del store
    gc.collect()
    assert all(_is_closed(connection) for connection in connections)


def test_the_connection_lives_as_long_as_its_owner() -> None:
    """The connection stays open while its owner exists and is closed when the owner goes."""

    class Owner:
        """Stands in for a store."""

    owner = Owner()
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    close_with_owner(owner, connection)
    gc.collect()
    assert not _is_closed(connection)
    del owner
    gc.collect()
    assert _is_closed(connection)
