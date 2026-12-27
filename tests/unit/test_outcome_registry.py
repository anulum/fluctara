# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Outcome Registry Persistence Tests
"""Real relational tests for immutable owner-scoped outcome registries."""

from __future__ import annotations

import json
import multiprocessing
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, delete, event, insert, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.outcome_registry import (
    OutcomeRegistryCreate,
    OutcomeRegistryRevisionCreate,
    RegistryContent,
    build_outcome_registry_revision,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, OutcomeRegistryRevisionRecord
from fluctara.outcomes.registry import (
    OutcomeRegistry,
    OutcomeRegistryConflictError,
    OutcomeRegistryIntegrityError,
    OutcomeRegistryNotFoundError,
)

FIXTURE = Path("tests/fixtures/outcome_registry_v1_examples.json")
NOW = datetime(2026, 8, 27, 13, 33, 36, tzinfo=UTC)


def _payload() -> dict[str, Any]:
    examples = json.loads(FIXTURE.read_text())
    payload: dict[str, Any] = deepcopy(examples["self_regulation"])
    return payload


def _create_request(*, registry_id: str | None = "registry.persistence") -> OutcomeRegistryCreate:
    payload = _payload()
    payload["registry_id"] = registry_id
    return OutcomeRegistryCreate.model_validate(payload)


def _revision_request(
    current: OutcomeRegistryCreate,
    *,
    expected_revision: int = 1,
    context_of_use: str = "Revised non-clinical self-regulation research",
) -> OutcomeRegistryRevisionCreate:
    payload = current.model_dump(mode="python", exclude={"registry_id"})
    payload["expected_revision"] = expected_revision
    payload["context_of_use"] = context_of_use
    return OutcomeRegistryRevisionCreate.model_validate(payload)


def _race_create(
    db_url: str,
    ready: Any,
    start: Any,
    results: Any,
) -> None:
    """Run one public create call in an isolated process and real DB session."""
    engine = create_engine(db_url, connect_args={"timeout": 10})
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    ready.put("ready")
    start.wait(timeout=300)
    try:
        OutcomeRegistry(session, now=lambda: NOW).create(
            "owner.race",
            "operator.race",
            _create_request(registry_id="registry.race"),
        )
    except OutcomeRegistryConflictError:
        results.put("conflict")
    else:
        results.put("created")
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_create_get_list_and_context_filter_use_complete_verified_snapshots(db: Session) -> None:
    registry = OutcomeRegistry(db, now=lambda: NOW)
    first = registry.create("owner.one", "operator.one", _create_request())
    generated = registry.create("owner.one", "operator.one", _create_request(registry_id=None))

    assert first.registry_id == "registry.persistence"
    assert first.revision == 1
    assert first.created_at == NOW
    assert generated.registry_id.startswith("outcome-registry-")
    assert registry.get("owner.one", first.registry_id) == first
    assert registry.list("owner.one") == tuple(
        sorted((generated, first), key=lambda item: item.registry_id)
    )
    assert registry.list("owner.one", context_of_use=first.context_of_use) == tuple(
        sorted((generated, first), key=lambda item: item.registry_id)
    )
    assert registry.list("owner.one", context_of_use="Absent context") == ()
    assert registry.verify("owner.one", first.registry_id) is True


def test_registry_identifier_is_unique_per_owner_and_isolated_between_owners(db: Session) -> None:
    registry = OutcomeRegistry(db, now=lambda: NOW)
    request = _create_request()
    owner_revision = registry.create("owner.one", "operator.one", request)
    other_revision = registry.create("owner.two", "operator.one", request)

    with pytest.raises(OutcomeRegistryConflictError, match="already exists"):
        registry.create("owner.one", "operator.one", request)
    with pytest.raises(OutcomeRegistryNotFoundError, match="not found"):
        registry.get("owner.three", owner_revision.registry_id)
    assert registry.get("owner.two", other_revision.registry_id).operator_id == "operator.one"
    assert registry.list("owner.three") == ()


def test_cross_process_create_race_returns_one_conflict(tmp_path: Path) -> None:
    db_url = sqlite_url_for_path(tmp_path / "registry-race.db")
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    engine.dispose()

    context = multiprocessing.get_context("spawn")
    ready = context.Queue()
    start = context.Event()
    results = context.Queue()
    processes = [
        context.Process(target=_race_create, args=(db_url, ready, start, results)) for _ in range(2)
    ]
    for process in processes:
        process.start()
    assert [ready.get(timeout=300) for _ in processes] == ["ready", "ready"]
    start.set()
    for process in processes:
        process.join(timeout=300)
        assert process.exitcode == 0

    assert sorted(results.get(timeout=300) for _ in processes) == ["conflict", "created"]


def test_real_unique_constraint_collision_is_returned_as_conflict(db: Session) -> None:
    def insert_colliding_row(session: Session, *_args: Any) -> None:
        pending = next(
            item for item in session.new if isinstance(item, OutcomeRegistryRevisionRecord)
        )
        session.connection().execute(
            insert(OutcomeRegistryRevisionRecord).values(
                owner_id=pending.owner_id,
                registry_id=pending.registry_id,
                revision=pending.revision,
                context_of_use=pending.context_of_use,
                registry_sha256=pending.registry_sha256,
                registry_json=pending.registry_json,
                created_at=pending.created_at,
            )
        )

    event.listen(db, "before_flush", insert_colliding_row, once=True)
    registry = OutcomeRegistry(db, now=lambda: NOW)
    with pytest.raises(OutcomeRegistryConflictError, match="concurrent outcome registry"):
        registry.create("owner.collision", "operator.collision", _create_request())
    assert registry.list("owner.collision") == ()


def test_revision_requires_current_version_and_content_change(db: Session) -> None:
    registry = OutcomeRegistry(db, now=lambda: NOW)
    request = _create_request()
    first = registry.create("owner.one", "operator.one", request)

    with pytest.raises(OutcomeRegistryConflictError, match="must change canonical content"):
        registry.revise(
            "owner.one",
            "operator.one",
            first.registry_id,
            _revision_request(request, context_of_use=first.context_of_use),
        )
    with pytest.raises(OutcomeRegistryConflictError, match="expected revision 2"):
        registry.revise(
            "owner.one",
            "operator.one",
            first.registry_id,
            _revision_request(request, expected_revision=2),
        )


def test_revision_appends_predecessor_linked_history(db: Session) -> None:
    times = iter((NOW, NOW + timedelta(seconds=1)))
    registry = OutcomeRegistry(db, now=lambda: next(times))
    request = _create_request()
    first = registry.create("owner.one", "operator.one", request)
    second = registry.revise(
        "owner.one",
        "operator.two",
        first.registry_id,
        _revision_request(request),
    )

    assert second.revision == 2
    assert second.previous_revision_sha256 == first.registry_sha256
    assert second.operator_id == "operator.two"
    assert registry.history("owner.one", first.registry_id) == (first, second)
    assert registry.get("owner.one", first.registry_id) == second
    assert registry.list("owner.one") == (second,)


def test_absent_history_and_revision_are_not_found(db: Session) -> None:
    registry = OutcomeRegistry(db, now=lambda: NOW)
    with pytest.raises(OutcomeRegistryNotFoundError, match="not found"):
        registry.history("owner.one", "registry.absent")
    with pytest.raises(OutcomeRegistryNotFoundError, match="not found"):
        registry.revise(
            "owner.one",
            "operator.one",
            "registry.absent",
            _revision_request(_create_request()),
        )


def test_invalid_persisted_json_is_detected_through_public_get(db: Session) -> None:
    registry = OutcomeRegistry(db, now=lambda: NOW)
    created = registry.create("owner.one", "operator.one", _create_request())
    db.execute(
        update(OutcomeRegistryRevisionRecord)
        .where(OutcomeRegistryRevisionRecord.registry_id == created.registry_id)
        .values(registry_json="{invalid")
    )
    db.commit()

    with pytest.raises(OutcomeRegistryIntegrityError, match="content is invalid"):
        registry.get("owner.one", created.registry_id)


def test_row_digest_mismatch_is_detected_through_public_verify(db: Session) -> None:
    registry = OutcomeRegistry(db, now=lambda: NOW)
    created = registry.create("owner.one", "operator.one", _create_request())
    db.execute(
        update(OutcomeRegistryRevisionRecord)
        .where(OutcomeRegistryRevisionRecord.registry_id == created.registry_id)
        .values(registry_sha256="f" * 64)
    )
    db.commit()

    with pytest.raises(OutcomeRegistryIntegrityError, match="digest differs"):
        registry.verify("owner.one", created.registry_id)


def test_missing_revision_is_detected_through_public_history(db: Session) -> None:
    registry = OutcomeRegistry(db, now=lambda: NOW)
    request = _create_request()
    first = registry.create("owner.one", "operator.one", request)
    registry.revise(
        "owner.one",
        "operator.one",
        first.registry_id,
        _revision_request(request),
    )
    db.execute(
        delete(OutcomeRegistryRevisionRecord).where(
            OutcomeRegistryRevisionRecord.registry_id == first.registry_id,
            OutcomeRegistryRevisionRecord.revision == 1,
        )
    )
    db.commit()

    with pytest.raises(OutcomeRegistryIntegrityError, match="sequence is incomplete"):
        registry.history("owner.one", first.registry_id)


def test_invalid_predecessor_is_detected_through_public_history(db: Session) -> None:
    registry = OutcomeRegistry(db, now=lambda: NOW)
    request = _create_request()
    first = registry.create("owner.one", "operator.one", request)
    second = registry.revise(
        "owner.one",
        "operator.one",
        first.registry_id,
        _revision_request(request),
    )
    content = RegistryContent.model_validate(
        second.model_dump(include={"context_of_use", "outcomes", "analyses", "provenance_refs"})
    )
    tampered = build_outcome_registry_revision(
        registry_id=second.registry_id,
        revision=2,
        operator_id=second.operator_id,
        created_at=second.created_at,
        previous_revision_sha256="e" * 64,
        content=content,
    )
    db.execute(
        update(OutcomeRegistryRevisionRecord)
        .where(
            OutcomeRegistryRevisionRecord.registry_id == second.registry_id,
            OutcomeRegistryRevisionRecord.revision == 2,
        )
        .values(
            registry_json=tampered.model_dump_json(by_alias=True),
            registry_sha256=tampered.registry_sha256,
        )
    )
    db.commit()

    with pytest.raises(OutcomeRegistryIntegrityError, match="predecessor digest is invalid"):
        registry.history("owner.one", first.registry_id)
