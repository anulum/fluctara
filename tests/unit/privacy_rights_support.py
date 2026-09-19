# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared building blocks for privacy-rights tests
"""Clock, adapter and journal helpers shared by the privacy-rights test modules.

The rights coordinator accepts any object implementing the public ``RightsAdapter``
protocol, and the journal accepts any timezone-aware clock. These helpers are such
implementations; they do not replace the store, SQLite or the coordinator.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fluctara.privacy.registry import COMPONENTS, MANIFEST_VERSION
from fluctara.privacy.rights import (
    AdapterResult,
    ComponentStatus,
    RightsJobStore,
    RightsOperation,
)

#: A fixed instant well inside the supported date range; tests move it explicitly.
START = datetime(2026, 9, 13, 12, 0, tzinfo=UTC)
TEST_HMAC_KEY = b"rights-test-key"


class ManualClock:
    """A UTC clock that only moves when a test advances it."""

    def __init__(self, start: datetime = START) -> None:
        """Start the clock at ``start``."""
        self.current = start

    def __call__(self) -> datetime:
        """Return the clock's current instant."""
        return self.current

    def advance(self, seconds: float) -> None:
        """Move the clock forward by ``seconds``."""
        self.current += timedelta(seconds=seconds)


class ScriptedAdapter:
    """A ``RightsAdapter`` that returns a settable result or raises a settable error."""

    manifest_version = MANIFEST_VERSION

    def __init__(self, component_id: str, result: AdapterResult | None = None) -> None:
        """Serve ``component_id`` with ``result`` (a completed result by default)."""
        self.component_id = component_id
        self.result = result or AdapterResult(ComponentStatus.COMPLETED, "scripted.completed")
        self.error: Exception | None = None
        self.calls = 0

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Count the call, then raise the configured error or return the result."""
        del operation, subject_id, job_id
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


def open_store(path: Path, clock: ManualClock | None = None) -> RightsJobStore:
    """Open a journal at ``path`` with the test HMAC key and an optional manual clock."""
    if clock is None:
        return RightsJobStore(str(path), hmac_key=TEST_HMAC_KEY)
    return RightsJobStore(str(path), hmac_key=TEST_HMAC_KEY, clock=clock)


def scripted_adapters(*replacements: ScriptedAdapter) -> list[ScriptedAdapter]:
    """Return one adapter per manifest component, using ``replacements`` where given."""
    chosen = {adapter.component_id: adapter for adapter in replacements}
    return [chosen.get(component.id) or ScriptedAdapter(component.id) for component in COMPONENTS]


def adapter_for(adapters: list[ScriptedAdapter], component_id: str) -> ScriptedAdapter:
    """Return the adapter serving ``component_id``."""
    return next(adapter for adapter in adapters if adapter.component_id == component_id)


def execute_sql(path: Path, statement: str, parameters: tuple[object, ...] = ()) -> None:
    """Run one statement on the journal file through a separate SQLite connection.

    Tests use this to install triggers that make SQLite reject a write, or to write a
    journal row as an earlier release or an operator restore could have left it.
    """
    connection = sqlite3.connect(path)
    try:
        connection.execute(statement, parameters)
        connection.commit()
    finally:
        connection.close()


def query_one(
    path: Path, statement: str, parameters: tuple[object, ...] = ()
) -> tuple[object, ...]:
    """Return the first row of a read-only query on the journal file."""
    connection = sqlite3.connect(path)
    try:
        row = connection.execute(statement, parameters).fetchone()
    finally:
        connection.close()
    assert row is not None, "query returned no row"
    return tuple(row)
