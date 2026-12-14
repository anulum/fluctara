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

from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.clinical.outcomes import AdverseEventTracker, OutcomeTracker
from fluctara.db.sessions import SessionStore
from fluctara.intelligence.arsis_profiles import _ARSISProfileStore
from fluctara.mail.inbound_store import SQLiteInboundMailStore
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform.sqlite_paths import close_with_owner
from fluctara.privacy.rights import RightsJobStore
from fluctara.safety.flight_bundle_store import SqliteFlightBundleStore
from fluctara.webhooks.replay_store import SqliteReplayStore

_STORES: tuple[Callable[[str], Any], ...] = (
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


@pytest.mark.parametrize("build", _STORES, ids=lambda build: build.__name__)
def test_a_dropped_store_closes_its_connection(build: Callable[[str], Any], tmp_path: Path) -> None:
    """A store nobody closed does not leave its connection for the collector."""
    store = build(str(tmp_path / "store.db"))
    connection = store._conn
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
    connection = store._conn
    store.close()
    assert _is_closed(connection)
    del store
    gc.collect()
    assert _is_closed(connection)


def test_the_connection_lives_as_long_as_its_owner() -> None:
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
