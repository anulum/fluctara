# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operational Observability Tests
"""Durable fault injection, privacy, paging, retention and reconciliation tests."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import Session

from fluctara.contracts.operations import (
    AlertState,
    OperationalDomain,
    OperationalObservationCreate,
    OperationalOutcome,
    OperationalSeverity,
    OperationalSignal,
    OperationalUnit,
    PageState,
    ProjectionFact,
    ReconciliationRequest,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
    OperationalAlertRecord,
    OperationalObservationRecord,
    OperationalPageRecord,
    OperationalProjectionRecord,
    OperationalReconciliationRecord,
)
from fluctara.ops.observability import (
    OperationalConflict,
    OperationalNotFound,
    OperationalObservability,
    OperationalStoreError,
)

NOW = datetime(2026, 8, 9, 1, 30, tzinfo=UTC)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@pytest.fixture()
def session() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def _observation(
    key: str,
    *,
    domain: OperationalDomain = OperationalDomain.COMPILER,
    signal: OperationalSignal = OperationalSignal.COMPLETED,
    severity: OperationalSeverity = OperationalSeverity.INFO,
    outcome: OperationalOutcome = OperationalOutcome.OK,
    correlation: str = "incident-a",
    value: float | None = None,
    unit: OperationalUnit | None = None,
) -> OperationalObservationCreate:
    return OperationalObservationCreate(
        idempotency_key=key,
        domain=domain,
        signal=signal,
        severity=severity,
        outcome=outcome,
        correlation_sha256=_digest(correlation),
        trace_sha256=_digest(f"trace-{key}"),
        value=value,
        unit=unit,
        occurred_at=NOW,
    )


def _fact(
    domain: OperationalDomain,
    key: str,
    state: str,
    count: int,
) -> ProjectionFact:
    return ProjectionFact(
        domain=domain,
        projection_key_sha256=_digest(key),
        state_sha256=_digest(state),
        observed_count=count,
        observed_at=NOW,
    )


def test_contract_forbids_sensitive_or_unbounded_fields() -> None:
    """Raw identity/payload fields cannot enter the closed wire contract."""

    payload = _observation("privacy.1").model_dump(mode="json")
    payload["user_id"] = "raw-person"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        OperationalObservationCreate.model_validate(payload)
    with pytest.raises(ValidationError, match="String should match pattern"):
        OperationalObservationCreate.model_validate(
            {k: v for k, v in payload.items() if k != "user_id"} | {"correlation_sha256": "raw"}
        )
    with pytest.raises(ValidationError, match="value and unit"):
        OperationalObservationCreate.model_validate(
            {k: v for k, v in payload.items() if k != "user_id"} | {"value": 1.0, "unit": None}
        )


def test_contract_requires_absolute_times_and_complete_unique_snapshots() -> None:
    """Reconciliation cannot accept ambiguous time or partial/duplicate identity."""

    with pytest.raises(ValidationError, match="UTC offset"):
        OperationalObservationCreate.model_validate(
            _observation("naive.time").model_dump() | {"occurred_at": NOW.replace(tzinfo=None)}
        )
    fact = _fact(OperationalDomain.QUEUE, "queue", "state", 1)
    with pytest.raises(ValidationError, match="replace_domains must be unique"):
        ReconciliationRequest(
            idempotency_key="duplicate.domains",
            replace_domains=(OperationalDomain.QUEUE, OperationalDomain.QUEUE),
            facts=(fact,),
        )
    with pytest.raises(ValidationError, match="every fact domain"):
        ReconciliationRequest(
            idempotency_key="outside.domain",
            replace_domains=(OperationalDomain.WEBHOOK,),
            facts=(fact,),
        )
    with pytest.raises(ValidationError, match="unique domain/key identities"):
        ReconciliationRequest(
            idempotency_key="duplicate.facts",
            replace_domains=(OperationalDomain.QUEUE,),
            facts=(fact, fact),
        )


def test_observation_replay_owner_isolation_and_conflict(session: Session) -> None:
    """Idempotency is exact per owner and global row identities never collide."""

    store = OperationalObservability(session)
    request = _observation("compiler.complete.1")
    first = store.observe("owner-a", request)
    assert store.observe("owner-a", request) == first
    other = store.observe("owner-b", request)
    assert other.event_id != first.event_id
    with pytest.raises(OperationalConflict, match="different content"):
        store.observe(
            "owner-a",
            request.model_copy(update={"correlation_sha256": _digest("changed")}),
        )
    assert session.scalar(select(func.count()).select_from(OperationalObservationRecord)) == 2


def test_all_required_domains_have_a_durable_signal(session: Session) -> None:
    """The bounded vocabulary covers every task-declared operational domain."""

    store = OperationalObservability(session)
    for index, domain in enumerate(OperationalDomain):
        store.observe("owner", _observation(f"domain.{index}", domain=domain))
    dashboard = store.dashboard("owner")
    assert {item.domain for item in dashboard.domains} == set(OperationalDomain)
    assert all(item.observations == 1 for item in dashboard.domains)


def test_injected_failure_opens_one_alert_and_page(session: Session) -> None:
    """Repeated observations of one incident page once and increment occurrence."""

    store = OperationalObservability(session)
    first = store.observe(
        "owner",
        _observation(
            "webhook.failure.1",
            domain=OperationalDomain.WEBHOOK,
            signal=OperationalSignal.FAILED,
            severity=OperationalSeverity.WARNING,
            outcome=OperationalOutcome.FAILED,
            correlation="webhook-incident",
        ),
    )
    second = store.observe(
        "owner",
        _observation(
            "webhook.failure.2",
            domain=OperationalDomain.WEBHOOK,
            signal=OperationalSignal.FAILED,
            severity=OperationalSeverity.CRITICAL,
            outcome=OperationalOutcome.FAILED,
            correlation="webhook-incident",
        ),
    )
    assert first.alert_id == second.alert_id
    alerts = store.list_alerts("owner")
    assert len(alerts) == 1
    assert alerts[0].occurrence_count == 2
    assert alerts[0].severity is OperationalSeverity.CRITICAL
    assert alerts[0].page_state is PageState.PENDING
    assert session.scalar(select(func.count()).select_from(OperationalPageRecord)) == 1
    assert first.alert_id is not None
    store.resolve_alert("owner", first.alert_id, NOW + timedelta(minutes=1))
    with pytest.raises(OperationalConflict, match="correlation cannot be reused"):
        store.observe(
            "owner",
            _observation(
                "webhook.failure.3",
                domain=OperationalDomain.WEBHOOK,
                signal=OperationalSignal.FAILED,
                severity=OperationalSeverity.CRITICAL,
                outcome=OperationalOutcome.FAILED,
                correlation="webhook-incident",
            ),
        )


def test_slo_thresholds_and_resolution_are_idempotent(session: Session) -> None:
    """Lag at the boundary passes; a breach pages and resolution is replay-safe."""

    store = OperationalObservability(session)
    within = store.observe(
        "owner",
        _observation(
            "evidence.lag.within",
            domain=OperationalDomain.EVIDENCE,
            signal=OperationalSignal.LAG,
            severity=OperationalSeverity.WARNING,
            outcome=OperationalOutcome.DEGRADED,
            value=300_000,
            unit=OperationalUnit.MILLISECONDS,
        ),
    )
    assert within.alert_id is None
    healthy_quality = store.observe(
        "owner",
        _observation(
            "device.quality.healthy",
            domain=OperationalDomain.DEVICE_QUALITY,
            signal=OperationalSignal.QUALITY,
            severity=OperationalSeverity.WARNING,
            outcome=OperationalOutcome.DEGRADED,
            value=0.95,
            unit=OperationalUnit.RATIO,
        ),
    )
    assert healthy_quality.alert_id is None
    poor_quality = store.observe(
        "owner",
        _observation(
            "device.quality.poor",
            domain=OperationalDomain.DEVICE_QUALITY,
            signal=OperationalSignal.QUALITY,
            severity=OperationalSeverity.WARNING,
            outcome=OperationalOutcome.DEGRADED,
            correlation="quality-breach",
            value=0.949,
            unit=OperationalUnit.RATIO,
        ),
    )
    assert poor_quality.alert_id is not None
    unthresholded = store.observe(
        "owner",
        _observation(
            "delivery.bytes",
            domain=OperationalDomain.DELIVERY,
            severity=OperationalSeverity.WARNING,
            outcome=OperationalOutcome.DEGRADED,
            value=1,
            unit=OperationalUnit.BYTES,
        ),
    )
    assert unthresholded.alert_id is None
    failed_without_critical_severity = store.observe(
        "owner",
        _observation(
            "commerce.failed",
            domain=OperationalDomain.COMMERCE,
            signal=OperationalSignal.FAILED,
            severity=OperationalSeverity.WARNING,
            outcome=OperationalOutcome.FAILED,
            correlation="commerce-failure",
        ),
    )
    assert failed_without_critical_severity.alert_id is not None
    breach = store.observe(
        "owner",
        _observation(
            "evidence.lag.breach",
            domain=OperationalDomain.EVIDENCE,
            signal=OperationalSignal.LAG,
            severity=OperationalSeverity.WARNING,
            outcome=OperationalOutcome.DEGRADED,
            correlation="lag-breach",
            value=300_001,
            unit=OperationalUnit.MILLISECONDS,
        ),
    )
    assert breach.alert_id is not None
    resolved = store.resolve_alert("owner", breach.alert_id, NOW + timedelta(minutes=1))
    assert resolved.state is AlertState.RESOLVED
    assert resolved.page_state is PageState.ACKNOWLEDGED
    assert store.resolve_alert("owner", breach.alert_id, NOW + timedelta(minutes=2)) == resolved
    with pytest.raises(OperationalNotFound):
        store.resolve_alert("other", breach.alert_id, NOW)


def test_reconciliation_repairs_removes_and_replays_exactly(session: Session) -> None:
    """Complete domain snapshots repair drift, remove ghosts and then converge."""

    store = OperationalObservability(session)
    initial = ReconciliationRequest(
        idempotency_key="reconcile.1",
        replace_domains=(OperationalDomain.ENTITLEMENT, OperationalDomain.DOWNLOAD),
        facts=(
            _fact(OperationalDomain.ENTITLEMENT, "active", "state-a", 4),
            _fact(OperationalDomain.DOWNLOAD, "completed", "state-b", 2),
        ),
    )
    first = store.reconcile("owner", initial)
    assert (first.repaired, first.removed, first.unchanged) == (2, 0, 0)
    assert store.reconcile("owner", initial) == first
    with pytest.raises(OperationalConflict, match="different content"):
        store.reconcile(
            "owner",
            initial.model_copy(
                update={"facts": (_fact(OperationalDomain.ENTITLEMENT, "active", "changed", 9),)}
            ),
        )

    converged = initial.model_copy(update={"idempotency_key": "reconcile.2"})
    assert store.reconcile("owner", converged).unchanged == 2
    changed = ReconciliationRequest(
        idempotency_key="reconcile.3",
        replace_domains=(OperationalDomain.ENTITLEMENT, OperationalDomain.DOWNLOAD),
        facts=(_fact(OperationalDomain.ENTITLEMENT, "active", "state-c", 5),),
    )
    result = store.reconcile("owner", changed)
    assert (result.repaired, result.removed, result.unchanged) == (1, 1, 0)
    rows = session.scalars(select(OperationalProjectionRecord)).all()
    assert len(rows) == 1 and rows[0].observed_count == 5


def test_dashboard_matches_durable_rows_and_retention_is_bounded(session: Session) -> None:
    """Dashboard counts equal SQL truth and purge removes only bounded closed state."""

    store = OperationalObservability(session, retention_days=1)
    failed = store.observe(
        "owner",
        _observation(
            "queue.failed",
            domain=OperationalDomain.QUEUE,
            signal=OperationalSignal.BACKLOG,
            severity=OperationalSeverity.CRITICAL,
            outcome=OperationalOutcome.FAILED,
            value=3,
            unit=OperationalUnit.COUNT,
        ),
    )
    store.reconcile(
        "owner",
        ReconciliationRequest(
            idempotency_key="queue.reconcile",
            replace_domains=(OperationalDomain.QUEUE,),
            facts=(_fact(OperationalDomain.QUEUE, "backlog", "three", 3),),
        ),
    )
    domain = next(
        item for item in store.dashboard("owner").domains if item.domain is OperationalDomain.QUEUE
    )
    assert (domain.observations, domain.failures, domain.open_alerts) == (1, 1, 1)
    assert (domain.pending_pages, domain.projections, domain.projected_count) == (1, 1, 3)
    assert failed.alert_id is not None
    store.resolve_alert("owner", failed.alert_id, NOW)
    assert store.purge_before("owner", datetime.now(UTC) + timedelta(days=2), limit=1) == 1
    assert session.scalar(select(func.count()).select_from(OperationalObservationRecord)) == 0
    assert session.scalar(select(func.count()).select_from(OperationalAlertRecord)) == 1
    assert store.purge_before("owner", datetime.now(UTC) + timedelta(days=2), limit=1) == 1
    assert session.scalar(select(func.count()).select_from(OperationalAlertRecord)) == 0
    assert store.purge_before("owner", datetime.now(UTC) + timedelta(days=2), limit=1) == 1
    assert session.scalar(select(func.count()).select_from(OperationalReconciliationRecord)) == 0
    assert store.purge_before("owner", datetime.now(UTC) + timedelta(days=2), limit=1) == 0


def test_observation_conflict_and_missing_page_fail_closed(session: Session) -> None:
    """Storage races and incomplete alert outboxes never return false success."""

    store = OperationalObservability(session)
    session.execute(
        text(
            "CREATE TRIGGER reject_observation BEFORE INSERT ON operational_observations "
            "BEGIN SELECT RAISE(ABORT, 'reject'); END"
        )
    )
    session.commit()
    with pytest.raises(OperationalStoreError, match="observation commit failed"):
        store.observe("owner", _observation("rejected.observation"))
    session.execute(text("DROP TRIGGER reject_observation"))
    session.commit()

    failed = store.observe(
        "owner",
        _observation(
            "missing.page",
            signal=OperationalSignal.FAILED,
            severity=OperationalSeverity.CRITICAL,
            outcome=OperationalOutcome.FAILED,
            correlation="missing-page",
        ),
    )
    assert failed.alert_id is not None
    page = session.scalar(
        select(OperationalPageRecord).where(OperationalPageRecord.alert_id == failed.alert_id)
    )
    assert page is not None
    session.delete(page)
    session.commit()
    with pytest.raises(OperationalStoreError, match="no page outbox"):
        store.list_alerts("owner")
    with pytest.raises(OperationalStoreError, match="no page outbox"):
        store.resolve_alert("owner", failed.alert_id, NOW)
    row = session.get(OperationalAlertRecord, failed.alert_id)
    assert row is not None and row.state == AlertState.OPEN.value


def test_failed_resolution_commit_rolls_back_alert_and_page(session: Session) -> None:
    """A database failure cannot leave alert and page lifecycle state split."""

    store = OperationalObservability(session)
    failed = store.observe(
        "owner",
        _observation(
            "rollback.alert",
            signal=OperationalSignal.FAILED,
            severity=OperationalSeverity.CRITICAL,
            outcome=OperationalOutcome.FAILED,
            correlation="rollback-alert",
        ),
    )
    assert failed.alert_id is not None
    session.execute(
        text(
            "CREATE TRIGGER reject_alert_update BEFORE UPDATE ON operational_alerts "
            "BEGIN SELECT RAISE(ABORT, 'reject'); END"
        )
    )
    session.commit()
    with pytest.raises(OperationalStoreError, match="transaction failed"):
        store.resolve_alert("owner", failed.alert_id, NOW)
    session.execute(text("DROP TRIGGER reject_alert_update"))
    session.commit()
    current = store.list_alerts("owner")[0]
    assert current.state is AlertState.OPEN
    assert current.page_state is PageState.PENDING


def test_reconciliation_integrity_failure_rolls_back_projection_and_receipt(
    session: Session,
) -> None:
    """A rejected reconciliation receipt cannot leave an unreceipted projection."""

    session.execute(
        text(
            "CREATE TRIGGER reject_reconciliation "
            "BEFORE INSERT ON operational_reconciliations "
            "BEGIN SELECT RAISE(ABORT, 'receipt rejected'); END"
        )
    )
    session.commit()
    request = ReconciliationRequest(
        idempotency_key="reconcile.rejected",
        replace_domains=(OperationalDomain.QUEUE,),
        facts=(_fact(OperationalDomain.QUEUE, "rejected", "state", 2),),
    )
    with pytest.raises(OperationalStoreError, match="reconciliation commit failed"):
        OperationalObservability(session).reconcile("owner", request)
    assert session.scalar(select(func.count()).select_from(OperationalProjectionRecord)) == 0
    assert session.scalar(select(func.count()).select_from(OperationalReconciliationRecord)) == 0


def test_reconciliation_connection_loss_rolls_back_all_state(tmp_path: Path) -> None:
    """Loss of the live database connection returns a store failure with no partial state."""

    engine = create_engine(sqlite_url_for_path(tmp_path / "connection-loss.db"))
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            event.listen(
                db,
                "before_commit",
                lambda active: active.connection().invalidate(),
                once=True,
            )
            request = ReconciliationRequest(
                idempotency_key="reconcile.connection-loss",
                replace_domains=(OperationalDomain.QUEUE,),
                facts=(_fact(OperationalDomain.QUEUE, "lost", "state", 1),),
            )
            with pytest.raises(OperationalStoreError, match="reconciliation commit failed"):
                OperationalObservability(db).reconcile("owner", request)
        with Session(engine) as check:
            assert check.scalar(select(func.count()).select_from(OperationalProjectionRecord)) == 0
            assert (
                check.scalar(select(func.count()).select_from(OperationalReconciliationRecord)) == 0
            )
    finally:
        engine.dispose()


@pytest.mark.parametrize("days", [0, 366])
def test_invalid_retention_policy_is_rejected(session: Session, days: int) -> None:
    with pytest.raises(ValueError, match="retention_days"):
        OperationalObservability(session, retention_days=days)


def test_bounds_and_owner_validation_fail_closed(session: Session) -> None:
    store = OperationalObservability(session)
    with pytest.raises(ValueError, match="owner_id"):
        store.dashboard("bad\nowner")
    with pytest.raises(ValueError, match="alert limit"):
        store.list_alerts("owner", limit=0)
    with pytest.raises(ValueError, match="retention limit"):
        store.purge_before("owner", NOW, limit=0)


def test_cross_worker_observation_races_replay_exact_match_and_conflict_on_divergence(
    tmp_path: Path,
) -> None:
    """Concurrent SQLite WAL inserts resolve to replay when identical or conflict when diverged."""

    db_url = sqlite_url_for_path(tmp_path / "obs-race.db")
    engine_a = create_engine(db_url, connect_args={"check_same_thread": False})
    engine_b = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        with engine_a.begin() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        Base.metadata.create_all(engine_a)

        same_req = _observation("race.obs.same", correlation="same-corr")
        raced_same = {"done": False}
        winner_ids: list[str] = []

        def _win_same_observation(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not raced_same["done"] and statement.lstrip().upper().startswith(
                "INSERT INTO OPERATIONAL_OBSERVATIONS"
            ):
                raced_same["done"] = True
                with Session(engine_b) as db_b:
                    won = OperationalObservability(db_b).observe("owner", same_req)
                    winner_ids.append(won.event_id)

        event.listen(engine_a, "before_cursor_execute", _win_same_observation)
        try:
            with Session(engine_a) as db_a:
                obs, replayed, page_opened = OperationalObservability(db_a).observe_with_replay(
                    "owner", same_req
                )
                assert (replayed, page_opened) == (True, False)
                assert obs.event_id == winner_ids[0]
        finally:
            event.remove(engine_a, "before_cursor_execute", _win_same_observation)

        winning_div = _observation("race.obs.conflict", correlation="winner-corr")
        losing_div = _observation("race.obs.conflict", correlation="loser-corr")
        raced_div = {"done": False}

        def _win_conflicting_observation(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not raced_div["done"] and statement.lstrip().upper().startswith(
                "INSERT INTO OPERATIONAL_OBSERVATIONS"
            ):
                raced_div["done"] = True
                with Session(engine_b) as db_b:
                    OperationalObservability(db_b).observe("owner", winning_div)

        event.listen(engine_a, "before_cursor_execute", _win_conflicting_observation)
        try:
            with (
                Session(engine_a) as db_a,
                pytest.raises(OperationalConflict, match="observation identity conflict"),
            ):
                OperationalObservability(db_a).observe("owner", losing_div)
        finally:
            event.remove(engine_a, "before_cursor_execute", _win_conflicting_observation)
    finally:
        engine_a.dispose()
        engine_b.dispose()


def test_cross_worker_reconciliation_races_replay_exact_match_and_conflict_on_divergence(
    tmp_path: Path,
) -> None:
    """Concurrent reconciliation commits replay identical snapshots and reject diverged ones."""

    db_url = sqlite_url_for_path(tmp_path / "reconcile-race.db")
    engine_a = create_engine(db_url, connect_args={"check_same_thread": False})
    engine_b = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        with engine_a.begin() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        Base.metadata.create_all(engine_a)

        same_req = ReconciliationRequest(
            idempotency_key="race.reconcile.same",
            replace_domains=(OperationalDomain.QUEUE,),
            facts=(_fact(OperationalDomain.QUEUE, "q1", "s1", 2),),
        )
        raced_same = {"done": False}
        winner_runs: list[str] = []

        def _win_same_reconcile(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not raced_same["done"] and "FROM operational_projections" in statement:
                raced_same["done"] = True
                with Session(engine_b) as db_b:
                    won = OperationalObservability(db_b).reconcile("owner", same_req)
                    winner_runs.append(won.run_id)

        event.listen(engine_a, "after_cursor_execute", _win_same_reconcile)
        try:
            with Session(engine_a) as db_a:
                replayed = OperationalObservability(db_a).reconcile("owner", same_req)
                assert replayed.run_id == winner_runs[0]
        finally:
            event.remove(engine_a, "after_cursor_execute", _win_same_reconcile)

        winning_div = ReconciliationRequest(
            idempotency_key="race.reconcile.conflict",
            replace_domains=(OperationalDomain.WEBHOOK,),
            facts=(_fact(OperationalDomain.WEBHOOK, "w1", "state-win", 1),),
        )
        losing_div = ReconciliationRequest(
            idempotency_key="race.reconcile.conflict",
            replace_domains=(OperationalDomain.WEBHOOK,),
            facts=(_fact(OperationalDomain.WEBHOOK, "w1", "state-lose", 9),),
        )
        raced_div = {"done": False}

        def _win_conflicting_reconcile(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not raced_div["done"] and "FROM operational_projections" in statement:
                raced_div["done"] = True
                with Session(engine_b) as db_b:
                    OperationalObservability(db_b).reconcile("owner", winning_div)

        event.listen(engine_a, "after_cursor_execute", _win_conflicting_reconcile)
        try:
            with (
                Session(engine_a) as db_a,
                pytest.raises(OperationalConflict, match="reconciliation identity conflict"),
            ):
                OperationalObservability(db_a).reconcile("owner", losing_div)
        finally:
            event.remove(engine_a, "after_cursor_execute", _win_conflicting_reconcile)
    finally:
        engine_a.dispose()
        engine_b.dispose()


def test_purge_before_rolls_back_and_wraps_storage_failure(session: Session) -> None:
    """A database failure during retention rolls back and raises OperationalStoreError."""

    store = OperationalObservability(session, retention_days=1)
    store.observe("owner", _observation("purge.blocked"))
    session.execute(
        text(
            "CREATE TRIGGER reject_observation_delete "
            "BEFORE DELETE ON operational_observations "
            "BEGIN SELECT RAISE(ABORT, 'retention blocked'); END"
        )
    )
    session.commit()
    with pytest.raises(OperationalStoreError, match="operational retention failed"):
        store.purge_before("owner", datetime.now(UTC) + timedelta(days=2), limit=10)
    session.execute(text("DROP TRIGGER reject_observation_delete"))
    session.commit()
    assert session.scalar(select(func.count()).select_from(OperationalObservationRecord)) == 1
