# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — PostgreSQL Evidence Findings Tests
"""Live PostgreSQL persistence, replay-race and revision-CAS proof."""

from __future__ import annotations

import json
import multiprocessing
import os
import uuid
from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from fluctara.contracts.evidence_findings import (
    EvidenceFindingCreate,
    EvidenceFindingRevision,
    EvidenceFindingRevisionCreate,
)
from fluctara.evidence_findings.persistence import finding_content
from fluctara.evidence_findings.store import EvidenceFindingStore, FindingConflictError

PG_URL = os.environ.get("FLUCTARA_TEST_PG_URL", "")
FIXTURE = Path("tests/fixtures/evidence_findings_v1_examples.json")
KEY = b"postgres-finding-integrity-key-at-least-32-bytes"

pytestmark = pytest.mark.skipif(
    not PG_URL,
    reason="FLUCTARA_TEST_PG_URL not set (live PostgreSQL runs in the CI postgres job)",
)

if PG_URL:
    pytest.importorskip("psycopg", reason="postgres extra (psycopg) not installed")


@pytest.fixture(scope="module")
def pg_engine() -> Iterator[Engine]:
    """Apply the real migration chain and expose the disposable CI database."""
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "src/fluctara/db/migrations"))
    config.attributes["fluctara_explicit_database_url"] = PG_URL
    command.upgrade(config, "head")
    engine = create_engine(PG_URL, poolclass=NullPool)
    yield engine
    engine.dispose()


def _request(owner_token: str) -> EvidenceFindingCreate:
    payload: dict[str, Any] = deepcopy(json.loads(FIXTURE.read_text())["null_result"])
    payload["finding_id"] = f"finding.pg.{owner_token}"
    payload["idempotency_key"] = f"request.pg.{owner_token}"
    return EvidenceFindingCreate.model_validate(payload)


def _revision(current: EvidenceFindingRevision, reason: str) -> EvidenceFindingRevisionCreate:
    payload = finding_content(current).model_dump(mode="python")
    payload["observation"] = current.observation.model_copy(update={"reason_code": reason})
    payload.update(
        expected_revision=current.revision,
        expected_sha256=current.finding_sha256,
        correction_reason="postgres_concurrency_review",
    )
    return EvidenceFindingRevisionCreate.model_validate(payload)


def _create_worker(
    url: str,
    owner: str,
    payload: dict[str, Any],
    barrier: Any,
    results: Any,
) -> None:
    engine = create_engine(url, poolclass=NullPool)
    try:
        with Session(engine) as db:
            barrier.wait(timeout=15)
            try:
                revision = EvidenceFindingStore(db, integrity_key=KEY).create(
                    owner,
                    "operator.pg",
                    EvidenceFindingCreate.model_validate(payload),
                )
            except Exception as exc:
                results.put(("error", type(exc).__name__, str(exc)))
            else:
                results.put(("ok", revision.finding_sha256))
    finally:
        engine.dispose()


def _revision_worker(
    url: str,
    owner: str,
    current_payload: dict[str, Any],
    reason: str,
    barrier: Any,
    results: Any,
) -> None:
    engine = create_engine(url, poolclass=NullPool)
    try:
        current = EvidenceFindingRevision.model_validate(current_payload)
        with Session(engine) as db:
            barrier.wait(timeout=15)
            try:
                EvidenceFindingStore(db, integrity_key=KEY).revise(
                    owner,
                    "operator.pg",
                    current.finding_id,
                    _revision(current, reason),
                )
            except FindingConflictError:
                results.put("conflict")
            else:
                results.put("revised")
    finally:
        engine.dispose()


def _run_processes(target: Any, arguments: list[tuple[Any, ...]]) -> list[Any]:
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(len(arguments))
    results = context.Queue()
    processes = [
        context.Process(target=target, args=(*items, barrier, results)) for items in arguments
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=30)
        assert process.exitcode == 0
    return [results.get(timeout=5) for _process in processes]


def test_schema_and_concurrent_idempotent_create(pg_engine: Engine) -> None:
    """Real PostgreSQL has exact indexes and converges concurrent create replay."""
    inspector = inspect(pg_engine)
    assert {index["name"] for index in inspector.get_indexes("evidence_finding_heads")} == {
        "ix_evidence_finding_owner_updated",
        "uq_evidence_finding_owner_id",
        "uq_evidence_finding_owner_idempotency",
    }
    token = uuid.uuid4().hex
    owner = f"owner.pg.{token}"
    request = _request(token)

    try:
        url = pg_engine.url.render_as_string(hide_password=False)
        outcomes = _run_processes(
            _create_worker,
            [
                (url, owner, request.model_dump(mode="json")),
                (url, owner, request.model_dump(mode="json")),
            ],
        )
        assert outcomes[0][0] == outcomes[1][0] == "ok"
        assert outcomes[0][1] == outcomes[1][1]
        with Session(pg_engine) as db:
            assert (
                len(
                    EvidenceFindingStore(db, integrity_key=KEY).history(
                        owner, request.finding_id or ""
                    )
                )
                == 1
            )
    finally:
        with pg_engine.begin() as connection:
            connection.execute(
                text("DELETE FROM evidence_finding_revisions WHERE owner_id=:owner"),
                {"owner": owner},
            )
            connection.execute(
                text("DELETE FROM evidence_finding_heads WHERE owner_id=:owner"),
                {"owner": owner},
            )


def test_concurrent_revision_compare_and_set_has_one_winner(pg_engine: Engine) -> None:
    """Two PostgreSQL writers produce exactly one successor and one conflict."""
    token = uuid.uuid4().hex
    owner = f"owner.pg.{token}"
    request = _request(token)
    with Session(pg_engine) as db:
        first = EvidenceFindingStore(db, integrity_key=KEY).create(owner, "operator.pg", request)

    try:
        url = pg_engine.url.render_as_string(hide_password=False)
        assert sorted(
            _run_processes(
                _revision_worker,
                [
                    (url, owner, first.model_dump(mode="json"), "review-a"),
                    (url, owner, first.model_dump(mode="json"), "review-b"),
                ],
            )
        ) == [
            "conflict",
            "revised",
        ]
        with Session(pg_engine) as db:
            history = EvidenceFindingStore(db, integrity_key=KEY).history(owner, first.finding_id)
            assert len(history) == 2
    finally:
        with pg_engine.begin() as connection:
            connection.execute(
                text("DELETE FROM evidence_finding_revisions WHERE owner_id=:owner"),
                {"owner": owner},
            )
            connection.execute(
                text("DELETE FROM evidence_finding_heads WHERE owner_id=:owner"),
                {"owner": owner},
            )
