# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Store Tests
"""Real SQLite lifecycle, isolation, race and tamper tests for the finding ledger."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, delete, event, insert, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.evidence_findings import (
    ConcernLevel,
    EvidenceFindingCreate,
    EvidenceFindingRevision,
    EvidenceFindingRevisionCreate,
    FindingLifecycle,
    FindingLifecycleChange,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
    EvidenceFindingHeadRecord,
    EvidenceFindingRevisionRecord,
)
from fluctara.evidence_findings.integrity import canonical_revision_json
from fluctara.evidence_findings.persistence import finding_content
from fluctara.evidence_findings.repository import current_findings
from fluctara.evidence_findings.store import (
    EvidenceFindingStore,
    FindingConflictError,
    FindingIntegrityError,
    FindingLimitError,
    FindingNotFoundError,
)

FIXTURE = Path("tests/fixtures/evidence_findings_v1_examples.json")
NOW = datetime(2026, 8, 27, 18, tzinfo=UTC)
KEY = b"store-integrity-key-material-at-least-32-bytes"


def _request(
    *,
    finding_id: str = "finding.null.1",
    idempotency_key: str = "request.null.1",
    subject_digit: str = "1",
) -> EvidenceFindingCreate:
    payload: dict[str, Any] = deepcopy(json.loads(FIXTURE.read_text())["null_result"])
    payload["finding_id"] = finding_id
    payload["idempotency_key"] = idempotency_key
    payload["subject_ref"] = f"subject:{subject_digit * 32}"
    return EvidenceFindingCreate.model_validate(payload)


def _revision_request(
    current: EvidenceFindingRevision,
    *,
    expected_revision: int | None = None,
    reason_code: str = "reviewed_null",
) -> EvidenceFindingRevisionCreate:
    payload = finding_content(current).model_dump(mode="python")
    payload["observation"] = current.observation.model_copy(update={"reason_code": reason_code})
    payload["expected_revision"] = expected_revision or current.revision
    payload["expected_sha256"] = current.finding_sha256
    payload["correction_reason"] = "source_review_completed"
    return EvidenceFindingRevisionCreate.model_validate(payload)


@pytest.fixture
def db() -> Iterator[Session]:
    """Provide a real shared-connection in-memory SQLite session."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        yield session
    engine.dispose()


def test_create_replay_owner_isolation_filters_and_generated_identifier(db: Session) -> None:
    """Create, exact replay, filtering and owner boundaries use authenticated heads."""
    store = EvidenceFindingStore(db, integrity_key=KEY, now=lambda: NOW)
    request = _request()
    first = store.create("owner.one", "operator.one", request)
    replay = store.create("owner.one", "operator.one", request)
    other = store.create("owner.two", "operator.two", request)
    generated = store.create(
        "owner.one",
        "operator.one",
        _request(finding_id="finding.generated", idempotency_key="request.generated").model_copy(
            update={"finding_id": None}
        ),
    )

    assert replay == first
    assert other.finding_id == first.finding_id
    assert generated.finding_id.startswith("finding-")
    assert store.get("owner.one", first.finding_id) == first
    assert store.list_current("owner.one", limit=1) == (generated,)
    assert store.list_current("owner.one", concern_level=ConcernLevel.INFORMATIONAL) == (
        generated,
        first,
    )
    assert store.list_current("owner.one", concern_level=ConcernLevel.URGENT_REVIEW) == ()
    assert store.all_current("owner.two") == (other,)
    with pytest.raises(FindingNotFoundError, match="not found"):
        store.get("owner.three", first.finding_id)


def test_create_conflicts_on_reused_key_identifier_and_real_unique_collision(db: Session) -> None:
    """Conflicting replay, duplicate IDs and a database race all return conflict."""
    store = EvidenceFindingStore(db, integrity_key=KEY, now=lambda: NOW)
    request = _request()
    store.create("owner.one", "operator.one", request)

    changed = request.model_copy(
        update={"observation": request.observation.model_copy(update={"reason_code": "changed"})}
    )
    with pytest.raises(FindingConflictError, match="idempotency key conflicts"):
        store.create("owner.one", "operator.one", changed)
    with pytest.raises(FindingConflictError, match="id already exists"):
        store.create(
            "owner.one",
            "operator.one",
            _request(idempotency_key="request.different"),
        )

    def insert_collision(session: Session, *_args: object) -> None:
        pending = next(item for item in session.new if isinstance(item, EvidenceFindingHeadRecord))
        session.connection().execute(
            insert(EvidenceFindingHeadRecord).values(
                owner_id=pending.owner_id,
                finding_id=pending.finding_id,
                idempotency_key=pending.idempotency_key,
                request_digest=pending.request_digest,
                subject_ref=pending.subject_ref,
                current_revision=pending.current_revision,
                current_digest=pending.current_digest,
                current_revision_mac=pending.current_revision_mac,
                head_mac=pending.head_mac,
                integrity_key_id=pending.integrity_key_id,
                created_at=pending.created_at,
                updated_at=pending.updated_at,
            )
        )

    event.listen(db, "before_flush", insert_collision, once=True)
    collision = _request(finding_id="finding.collision", idempotency_key="request.collision")
    with pytest.raises(FindingConflictError, match="concurrent evidence finding create"):
        store.create("owner.collision", "operator.one", collision)


def test_corrections_withdrawals_and_pseudonymisation_are_append_only(db: Session) -> None:
    """Corrections and both tombstones retain complete predecessor-linked history."""
    times = iter(
        (
            NOW,
            NOW + timedelta(seconds=1),
            NOW + timedelta(seconds=2),
            NOW + timedelta(seconds=3),
            NOW + timedelta(seconds=4),
        )
    )
    store = EvidenceFindingStore(db, integrity_key=KEY, now=lambda: next(times))
    first = store.create("owner.one", "operator.one", _request())
    corrected = store.revise(
        "owner.one",
        "operator.two",
        first.finding_id,
        _revision_request(first),
    )
    withdrawn = store.withdraw(
        "owner.one",
        "operator.three",
        first.finding_id,
        FindingLifecycleChange(
            expected_revision=2,
            expected_sha256=corrected.finding_sha256,
            reason_code="owner_withdrawal",
        ),
    )
    second = store.create(
        "owner.one",
        "operator.one",
        _request(finding_id="finding.rights", idempotency_key="request.rights", subject_digit="2"),
    )
    pseudonymised = store.pseudonymise(
        "owner.one",
        "operator.rights",
        second.finding_id,
        FindingLifecycleChange(
            expected_revision=1,
            expected_sha256=second.finding_sha256,
            reason_code="rights_request_verified",
        ),
    )

    assert [item.lifecycle for item in store.history("owner.one", first.finding_id)] == [
        FindingLifecycle.ACTIVE,
        FindingLifecycle.CORRECTED,
        FindingLifecycle.WITHDRAWN,
    ]
    assert withdrawn.previous_revision_sha256 == corrected.finding_sha256
    assert pseudonymised.subject_ref == "subject:" + "0" * 32
    assert len(store.history("owner.one", second.finding_id)) == 2
    with pytest.raises(FindingConflictError, match="terminal finding lifecycle"):
        store.withdraw(
            "owner.one",
            "operator.three",
            first.finding_id,
            FindingLifecycleChange(
                expected_revision=3,
                expected_sha256=withdrawn.finding_sha256,
                reason_code="second_withdrawal",
            ),
        )


def test_revision_compare_and_set_content_and_source_invariants(db: Session) -> None:
    """Stale, unchanged and source-changing corrections fail before persistence."""
    store = EvidenceFindingStore(db, integrity_key=KEY, now=lambda: NOW)
    first = store.create("owner.one", "operator.one", _request())
    with pytest.raises(FindingConflictError, match="compare-and-set"):
        store.revise(
            "owner.one",
            "operator.one",
            first.finding_id,
            _revision_request(first, expected_revision=2),
        )
    corrected = store.revise(
        "owner.one",
        "operator.one",
        first.finding_id,
        _revision_request(first),
    )
    with pytest.raises(FindingConflictError, match="must change content"):
        store.revise(
            "owner.one",
            "operator.one",
            first.finding_id,
            _revision_request(corrected, reason_code="reviewed_null"),
        )
    changed_source = _revision_request(corrected, reason_code="another_review").model_copy(
        update={"source": corrected.source.model_copy(update={"version": "analysis-v2"})}
    )
    with pytest.raises(FindingConflictError, match="source and graph identity"):
        store.revise("owner.one", "operator.one", first.finding_id, changed_source)


def test_tampered_revision_and_head_fail_closed_across_public_reads(db: Session) -> None:
    """Canonical JSON and authenticated head mutations return integrity failure."""
    store = EvidenceFindingStore(db, integrity_key=KEY, now=lambda: NOW)
    first = store.create("owner.one", "operator.one", _request())
    db.execute(
        update(EvidenceFindingRevisionRecord)
        .where(EvidenceFindingRevisionRecord.finding_id == first.finding_id)
        .values(revision_json="{invalid")
    )
    db.commit()
    with pytest.raises(FindingIntegrityError, match="persisted finding revision is invalid"):
        store.get("owner.one", first.finding_id)

    db.rollback()
    db.execute(
        update(EvidenceFindingRevisionRecord)
        .where(EvidenceFindingRevisionRecord.finding_id == first.finding_id)
        .values(revision_json=canonical_revision_json(first))
    )
    db.execute(
        update(EvidenceFindingHeadRecord)
        .where(EvidenceFindingHeadRecord.finding_id == first.finding_id)
        .values(head_mac="0" * 64)
    )
    db.commit()
    with pytest.raises(FindingIntegrityError, match="head integrity failed"):
        store.history("owner.one", first.finding_id)


def test_history_limit_refuses_an_extra_revision_and_oversized_export(db: Session) -> None:
    """Fill the real history and reject excess stored rows before exporting anything."""
    store = EvidenceFindingStore(db, integrity_key=KEY)
    owner = "owner.one"
    operator = "operator.one"
    current = store.create(owner, operator, _request())
    for revision in range(2, 257):
        change = _revision_request(current, reason_code=f"reviewed_{revision}")
        current = store.revise(owner, operator, current.finding_id, change)
    assert current.revision == 256
    with pytest.raises(FindingLimitError, match="history limit reached"):
        store.revise(owner, operator, current.finding_id, _revision_request(current))
    assert len(store.history(owner, current.finding_id)) == 256
    # Two individually valid histories exceed the combined row budget.
    second = store.create(
        owner, operator, _request(finding_id="finding.second", idempotency_key="request.second")
    )
    assert store.all_current(owner) == (second, current)

    # The writer cannot add row 257. Reproduce an oversized imported history
    # in SQLite by appending a duplicate payload with the next row number.
    row = db.query(EvidenceFindingRevisionRecord).filter_by(revision=256).one()
    db.add(
        EvidenceFindingRevisionRecord(
            owner_id=owner,
            finding_id=current.finding_id,
            revision=257,
            revision_json=row.revision_json,
            revision_digest=row.revision_digest,
            previous_digest=row.previous_digest,
            previous_mac=row.previous_mac,
            revision_mac=row.revision_mac,
            integrity_key_id=row.integrity_key_id,
            recorded_at=row.recorded_at,
        )
    )
    db.commit()
    with pytest.raises(FindingLimitError, match="history exceeds export limit"):
        store.history(owner, current.finding_id)
    with pytest.raises(FindingLimitError, match="history exceeds export limit"):
        store.all_current(owner)


def test_batch_matches_individual_reads_and_rejects_missing_history(db: Session) -> None:
    """Select only this owner, in head order, even for overlapping finding IDs."""
    store = EvidenceFindingStore(db, integrity_key=KEY, now=lambda: NOW)
    first = store.create("a", "operator.one", _request())
    store.create("b", "operator.two", _request())
    corrected = store.revise("a", "operator.one", first.finding_id, _revision_request(first))
    second = store.create(
        "a", "operator.one", _request(finding_id="finding.aaa", idempotency_key="request.aaa")
    )
    assert store.all_current("a") == current_findings(db, "a", 2, store.get) == (second, corrected)
    db.execute(
        delete(EvidenceFindingRevisionRecord).where(
            EvidenceFindingRevisionRecord.owner_id == "a",
            EvidenceFindingRevisionRecord.finding_id == first.finding_id,
        )
    )
    db.commit()
    with pytest.raises(FindingIntegrityError, match="no immutable revisions"):
        store.list_current("a", limit=1)
    assert len(store.all_current("b")) == 1


def test_owner_scans_refuse_partial_results_at_their_respective_limits(db: Session) -> None:
    """Both scans accept the last complete result and refuse the next, scoped to owner."""
    store = EvidenceFindingStore(db, integrity_key=KEY)
    owner = "owner.one"
    template = _request()
    store.create("owner.other", "operator.one", template)

    def add(index: int) -> None:
        request = template.model_copy(
            update={
                "finding_id": f"finding.scan.{index}",
                "idempotency_key": f"request.scan.{index}",
            }
        )
        store.create(owner, "operator.one", request)

    for index in range(1000):
        add(index)
    assert len(store.list_current(owner, limit=1000)) == 1000
    add(1000)
    with pytest.raises(FindingLimitError, match="bounded query limit"):
        store.list_current(owner)
    for index in range(1001, 5000):
        add(index)
    statements: list[str] = []

    def count_sql(_connection: object, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement)

    connection = db.connection()
    event.listen(connection, "before_cursor_execute", count_sql)
    try:
        assert len(store.all_current(owner)) == 5000
    finally:
        event.remove(connection, "before_cursor_execute", count_sql)
    assert len(statements) <= 41
    add(5000)
    with pytest.raises(FindingLimitError, match="bounded query limit"):
        store.all_current(owner)
    assert len(store.all_current("owner.other")) == 1


def test_real_sqlite_threads_return_one_revision_winner(tmp_path: Path) -> None:
    """Two real sessions racing one revision produce one successor and one conflict."""
    db_url = sqlite_url_for_path(tmp_path / "finding-race.db")
    engine = create_engine(db_url, connect_args={"check_same_thread": False, "timeout": 10})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        first = EvidenceFindingStore(session, integrity_key=KEY, now=lambda: NOW).create(
            "owner.race", "operator.race", _request()
        )
    barrier = threading.Barrier(2)

    def race(reason_code: str) -> str:
        with factory() as session:
            store = EvidenceFindingStore(session, integrity_key=KEY, now=lambda: NOW)
            barrier.wait(timeout=120)
            try:
                store.revise(
                    "owner.race",
                    "operator.race",
                    first.finding_id,
                    _revision_request(first, reason_code=reason_code),
                )
            except FindingConflictError:
                return "conflict"
            return "revised"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = sorted(executor.map(race, ("review-a", "review-b")))
    assert results == ["conflict", "revised"]
    with factory() as session:
        history = EvidenceFindingStore(session, integrity_key=KEY).history(
            "owner.race", first.finding_id
        )
    engine.dispose()
    assert len(history) == 2


def test_committed_finding_between_key_and_id_reads_is_replayed(tmp_path: Path) -> None:
    """A second connection commits after the key miss but before the ID lookup."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "finding-between-reads.db"))
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    request = _request()
    winners: list[EvidenceFindingRevision] = []
    reads = 0

    def commit_before_second_read(
        _connection: object, _cursor: object, statement: str, *_args: object
    ) -> None:
        nonlocal reads
        if not statement.lstrip().upper().startswith("SELECT"):
            return
        reads += 1
        if reads == 2:
            with factory() as other:
                winners.append(
                    EvidenceFindingStore(other, integrity_key=KEY).create(
                        "owner.race", "operator.winner", request
                    )
                )

    try:
        with factory() as session:
            event.listen(session.connection(), "before_cursor_execute", commit_before_second_read)
            store = EvidenceFindingStore(session, integrity_key=KEY)
            replay = store.create("owner.race", "operator.later", request)
            assert winners == [replay]
            assert replay.operator_id == "operator.winner"
            assert store.history("owner.race", replay.finding_id) == (replay,)
    finally:
        engine.dispose()


def test_real_sqlite_external_create_writer_returns_authenticated_replay(tmp_path: Path) -> None:
    """A committed external winner is returned after the local unique collision."""
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "finding-create-race.db"),
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:

        def commit_external_winner(pending_session: Session, *_args: object) -> None:
            head = next(
                item for item in pending_session.new if isinstance(item, EvidenceFindingHeadRecord)
            )
            revision = next(
                item
                for item in pending_session.new
                if isinstance(item, EvidenceFindingRevisionRecord)
            )
            with engine.begin() as connection:
                connection.execute(
                    insert(EvidenceFindingHeadRecord).values(
                        **{
                            column.name: getattr(head, column.name)
                            for column in EvidenceFindingHeadRecord.__table__.columns
                            if column.name != "row_id"
                        }
                    )
                )
                connection.execute(
                    insert(EvidenceFindingRevisionRecord).values(
                        **{
                            column.name: getattr(revision, column.name)
                            for column in EvidenceFindingRevisionRecord.__table__.columns
                            if column.name != "row_id"
                        }
                    )
                )

        event.listen(session, "before_flush", commit_external_winner, once=True)
        revision = EvidenceFindingStore(session, integrity_key=KEY, now=lambda: NOW).create(
            "owner.race", "operator.race", _request()
        )
    engine.dispose()
    assert revision.finding_id == "finding.null.1"


def test_short_key_and_absent_revision_fail_before_mutation(db: Session) -> None:
    """Short integrity keys and missing target revisions fail immediately."""
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        EvidenceFindingStore(db, integrity_key=b"short")
    store = EvidenceFindingStore(db, integrity_key=KEY, now=lambda: NOW)
    with pytest.raises(FindingNotFoundError, match="not found"):
        store.revise(
            "owner.one",
            "operator.one",
            "finding.absent",
            EvidenceFindingRevisionCreate.model_validate(
                {
                    **_request().model_dump(
                        mode="python", exclude={"finding_id", "idempotency_key"}
                    ),
                    "expected_revision": 1,
                    "expected_sha256": "sha256:" + "f" * 64,
                    "correction_reason": "absent_target",
                }
            ),
        )
