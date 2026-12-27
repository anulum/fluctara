# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — PostgreSQL Operational Observability Tests
"""Cross-process replay races on the disposable PostgreSQL operations store."""

from __future__ import annotations

import hashlib
import multiprocessing
import os
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from fluctara.contracts.operations import (
    OperationalObservationCreate,
    ReconciliationRequest,
)
from fluctara.db.models import (
    OperationalObservationRecord,
    OperationalReconciliationRecord,
)
from fluctara.ops.observability import OperationalConflict, OperationalObservability

PG_URL = os.environ.get("FLUCTARA_TEST_PG_URL", "")

pytestmark = pytest.mark.skipif(
    not PG_URL,
    reason="FLUCTARA_TEST_PG_URL not set (cross-process races run in the CI postgres job)",
)

if PG_URL:
    pytest.importorskip("psycopg", reason="postgres extra (psycopg) not installed")

_DELAY_FUNCTION = "fluctara_test_delay_operational_insert"
_DELAY_TRIGGER = "fluctara_test_delay_operational_insert"
_ALLOWED_DELAY_TABLES = frozenset({"operational_observations", "operational_reconciliations"})


@pytest.fixture(scope="module")
def pg_engine() -> Iterator[Engine]:
    """Apply the real migration chain and expose the disposable PostgreSQL engine."""

    repo_root = Path(__file__).resolve().parents[2]
    runtime_url = os.environ.get("FLUCTARA_DB_URL")
    config = Config(str(repo_root / "alembic.ini"))
    config.set_main_option("script_location", str(repo_root / "src/fluctara/db/migrations"))
    config.attributes["fluctara_explicit_database_url"] = PG_URL
    command.upgrade(config, "head")
    assert os.environ.get("FLUCTARA_DB_URL") == runtime_url
    engine = create_engine(PG_URL, pool_pre_ping=True)
    try:
        yield engine
    finally:
        engine.dispose()


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _observation_payload(key: str, correlation: str) -> dict[str, object]:
    return {
        "idempotency_key": key,
        "domain": "compiler",
        "signal": "completed",
        "severity": "info",
        "outcome": "ok",
        "correlation_sha256": _digest(correlation),
        "trace_sha256": _digest(f"trace-{correlation}"),
        "occurred_at": datetime(2026, 8, 9, 10, 0, tzinfo=UTC).isoformat(),
    }


def _reconciliation_payload(key: str, domain: str) -> dict[str, object]:
    return {
        "idempotency_key": key,
        "replace_domains": [domain],
        "facts": [],
    }


def _observation_worker(
    url: str,
    owner: str,
    payload: dict[str, object],
    application_name: str,
    barrier: Any,
    results: Any,
) -> None:
    engine = create_engine(
        url,
        poolclass=NullPool,
        connect_args={"application_name": application_name},
    )
    try:
        request = OperationalObservationCreate.model_validate(payload)
        with Session(engine) as db:
            barrier.wait(timeout=300)
            try:
                observation, replayed, page_opened = OperationalObservability(
                    db
                ).observe_with_replay(owner, request)
            except OperationalConflict as exc:
                results.put({"status": "conflict", "detail": str(exc)})
            else:
                results.put(
                    {
                        "status": "ok",
                        "event_id": observation.event_id,
                        "replayed": replayed,
                        "page_opened": page_opened,
                    }
                )
    finally:
        engine.dispose()


def _reconciliation_worker(
    url: str,
    owner: str,
    payload: dict[str, object],
    application_name: str,
    barrier: Any,
    results: Any,
) -> None:
    engine = create_engine(
        url,
        poolclass=NullPool,
        connect_args={"application_name": application_name},
    )
    try:
        request = ReconciliationRequest.model_validate(payload)
        with Session(engine) as db:
            barrier.wait(timeout=300)
            try:
                result = OperationalObservability(db).reconcile(owner, request)
            except OperationalConflict as exc:
                results.put({"status": "conflict", "detail": str(exc)})
            else:
                results.put({"status": "ok", "run_id": result.run_id})
    finally:
        engine.dispose()


def _install_delay_trigger(engine: Engine, table: str) -> None:
    if table not in _ALLOWED_DELAY_TABLES:
        raise ValueError("unsupported operational delay table")
    with engine.begin() as connection:
        connection.execute(text(f"DROP TRIGGER IF EXISTS {_DELAY_TRIGGER} ON {table}"))
        connection.execute(
            text(
                f"CREATE OR REPLACE FUNCTION {_DELAY_FUNCTION}() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN PERFORM pg_sleep(2); RETURN NEW; END $$"
            )
        )
        connection.execute(
            text(
                f"CREATE TRIGGER {_DELAY_TRIGGER} BEFORE INSERT ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION {_DELAY_FUNCTION}()"
            )
        )


def _drop_delay_trigger(engine: Engine, table: str) -> None:
    if table not in _ALLOWED_DELAY_TABLES:
        raise ValueError("unsupported operational delay table")
    with engine.begin() as connection:
        connection.execute(text(f"DROP TRIGGER IF EXISTS {_DELAY_TRIGGER} ON {table}"))
        connection.execute(text(f"DROP FUNCTION IF EXISTS {_DELAY_FUNCTION}()"))


def _wait_for_two_inserts(engine: Engine, application_prefix: str) -> None:
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        with engine.connect() as connection:
            active = int(
                connection.scalar(
                    text(
                        "SELECT COUNT(*) FROM pg_stat_activity "
                        "WHERE application_name LIKE :application_name "
                        "AND state = 'active' AND query LIKE 'INSERT INTO operational_%'"
                    ),
                    {"application_name": f"{application_prefix}%"},
                )
                or 0
            )
        if active == 2:
            return
        time.sleep(0.05)
    pytest.fail("both PostgreSQL writers did not enter the real INSERT path concurrently")


def _run_race(
    engine: Engine,
    worker: Any,
    owner: str,
    payloads: tuple[dict[str, object], dict[str, object]],
) -> list[dict[str, object]]:
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    application_prefix = f"fluctara-ops-race-{uuid.uuid4().hex}-"
    processes = [
        context.Process(
            target=worker,
            args=(
                PG_URL,
                owner,
                payload,
                f"{application_prefix}{index}",
                barrier,
                results,
            ),
        )
        for index, payload in enumerate(payloads)
    ]
    for process in processes:
        process.start()
    _wait_for_two_inserts(engine, application_prefix)
    for process in processes:
        process.join(timeout=300)
        assert process.exitcode == 0
    collected = [results.get(timeout=300), results.get(timeout=300)]
    results.close()
    results.join_thread()
    return collected


def test_observation_cross_process_exact_replay_and_conflict(pg_engine: Engine) -> None:
    """Two proven-concurrent writers replay exact content and reject different content."""

    _install_delay_trigger(pg_engine, "operational_observations")
    try:
        exact_owner = f"observation-exact-{uuid.uuid4().hex}"
        exact = _observation_payload(f"observation.exact.{uuid.uuid4().hex}", "same")
        exact_results = _run_race(
            pg_engine,
            _observation_worker,
            exact_owner,
            (exact, exact),
        )
        assert {result["status"] for result in exact_results} == {"ok"}
        assert {result["event_id"] for result in exact_results} == {exact_results[0]["event_id"]}
        assert {result["replayed"] for result in exact_results} == {False, True}
        assert {result["page_opened"] for result in exact_results} == {False}

        conflict_owner = f"observation-conflict-{uuid.uuid4().hex}"
        conflict_key = f"observation.conflict.{uuid.uuid4().hex}"
        conflict_results = _run_race(
            pg_engine,
            _observation_worker,
            conflict_owner,
            (
                _observation_payload(conflict_key, "first"),
                _observation_payload(conflict_key, "second"),
            ),
        )
        assert {result["status"] for result in conflict_results} == {"conflict", "ok"}
        conflict = next(result for result in conflict_results if result["status"] == "conflict")
        assert conflict["detail"] == "observation identity conflict"
        with Session(pg_engine) as check:
            assert (
                check.scalar(
                    select(func.count())
                    .select_from(OperationalObservationRecord)
                    .where(
                        OperationalObservationRecord.owner_id == conflict_owner,
                        OperationalObservationRecord.idempotency_key == conflict_key,
                    )
                )
                == 1
            )
    finally:
        _drop_delay_trigger(pg_engine, "operational_observations")


def test_reconciliation_cross_process_exact_replay_and_conflict(pg_engine: Engine) -> None:
    """Concurrent complete snapshots converge exactly or fail on changed content."""

    _install_delay_trigger(pg_engine, "operational_reconciliations")
    try:
        exact_owner = f"reconciliation-exact-{uuid.uuid4().hex}"
        exact = _reconciliation_payload(f"reconciliation.exact.{uuid.uuid4().hex}", "queue")
        exact_results = _run_race(
            pg_engine,
            _reconciliation_worker,
            exact_owner,
            (exact, exact),
        )
        assert {result["status"] for result in exact_results} == {"ok"}
        assert {result["run_id"] for result in exact_results} == {exact_results[0]["run_id"]}

        conflict_owner = f"reconciliation-conflict-{uuid.uuid4().hex}"
        conflict_key = f"reconciliation.conflict.{uuid.uuid4().hex}"
        conflict_results = _run_race(
            pg_engine,
            _reconciliation_worker,
            conflict_owner,
            (
                _reconciliation_payload(conflict_key, "queue"),
                _reconciliation_payload(conflict_key, "webhook"),
            ),
        )
        assert {result["status"] for result in conflict_results} == {"conflict", "ok"}
        conflict = next(result for result in conflict_results if result["status"] == "conflict")
        assert conflict["detail"] == "reconciliation identity conflict"
        with Session(pg_engine) as check:
            assert (
                check.scalar(
                    select(func.count())
                    .select_from(OperationalReconciliationRecord)
                    .where(
                        OperationalReconciliationRecord.owner_id == conflict_owner,
                        OperationalReconciliationRecord.idempotency_key == conflict_key,
                    )
                )
                == 1
            )
    finally:
        _drop_delay_trigger(pg_engine, "operational_reconciliations")
