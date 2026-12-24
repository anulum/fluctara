# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operational Observability and Reconciliation
"""Durable privacy-minimised signals, incident paging and state reconciliation."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy import Integer, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.operations import (
    AlertState,
    DomainDashboard,
    OperationalAlert,
    OperationalDomain,
    OperationalObservation,
    OperationalObservationCreate,
    OperationalOutcome,
    OperationalSeverity,
    OperationalSignal,
    OperationalUnit,
    OperationsDashboard,
    PageState,
    ProjectionFact,
    ReconciliationRequest,
    ReconciliationResult,
)
from fluctara.db.models import (
    OperationalAlertRecord,
    OperationalObservationRecord,
    OperationalPageRecord,
    OperationalProjectionRecord,
    OperationalReconciliationRecord,
)

_OWNER = re.compile(r"^[^\x00-\x1f\x7f-\x9f]{1,128}$")
_MAX_ALERT_LIST = 200
_MAX_RETENTION = 10_000
_SLO_THRESHOLDS: dict[tuple[OperationalSignal, str], float] = {
    (OperationalSignal.LAG, "milliseconds"): 300_000.0,
    (OperationalSignal.BACKLOG, "count"): 0.0,
    (OperationalSignal.DRIFT, "ratio"): 0.01,
}
_QUALITY_MINIMUM = 0.95


class OperationalStoreError(RuntimeError):
    """Base class for operational control-plane failures."""


class OperationalConflict(OperationalStoreError):
    """An idempotency identity was reused with different canonical content."""


class OperationalNotFound(OperationalStoreError):
    """An owner-scoped alert does not exist."""


class OperationalObservability:
    """Own durable operational truth through one explicit SQLAlchemy session."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(self, session: Session, *, retention_days: int = 30) -> None:
        """Set the database session and retention period for operational events."""
        if not 1 <= retention_days <= 365:
            raise ValueError("operational retention_days must be between 1 and 365")
        self._session = session
        self._retention = timedelta(days=retention_days)

    def observe(
        self,
        owner_id: str,
        request: OperationalObservationCreate,
    ) -> OperationalObservation:
        """Append or replay one signal and open/page its incident exactly once."""
        observation, _, _ = self.observe_with_replay(owner_id, request)
        return observation

    def observe_with_replay(
        self,
        owner_id: str,
        request: OperationalObservationCreate,
    ) -> tuple[OperationalObservation, bool, bool]:
        """Return a signal plus replay and newly-opened-page indicators."""
        owner = _validate_owner(owner_id)
        request_sha256 = _digest(request.model_dump(mode="json"))
        lock_identity = f"{owner}\0{request.idempotency_key}"
        with self._lock(lock_identity):
            existing = self._observation(owner, request.idempotency_key)
            if existing is not None:
                if existing.request_sha256 != request_sha256:
                    raise OperationalConflict(
                        "observation idempotency key is bound to different content"
                    )
                return self._observation_view(existing), True, False

            now = datetime.now(UTC)
            alert_id: str | None = None
            page_opened = False
            if _needs_alert(request):
                alert, page_opened = self._open_alert(owner, request, now)
                alert_id = alert.alert_id
            event_identity = _digest({"owner_id": owner, "request_sha256": request_sha256})
            event_id = f"op-event-{event_identity[:32]}"
            row = OperationalObservationRecord(
                event_id=event_id,
                owner_id=owner,
                idempotency_key=request.idempotency_key,
                request_sha256=request_sha256,
                domain=request.domain.value,
                signal=request.signal.value,
                severity=request.severity.value,
                outcome=request.outcome.value,
                correlation_sha256=request.correlation_sha256,
                trace_sha256=request.trace_sha256,
                value=request.value,
                unit=request.unit.value if request.unit is not None else None,
                alert_id=alert_id,
                occurred_at=request.occurred_at,
                recorded_at=now,
                expires_at=now + self._retention,
            )
            self._session.add(row)
            try:
                self._session.commit()
            except IntegrityError as exc:
                self._session.rollback()
                raced = self._observation(owner, request.idempotency_key)
                if raced is None:
                    raise OperationalStoreError("operational observation commit failed") from exc
                if raced.request_sha256 != request_sha256:
                    raise OperationalConflict("observation identity conflict") from exc
                return self._observation_view(raced), True, False
            return self._observation_view(row), False, page_opened

    def list_alerts(self, owner_id: str, *, limit: int = 50) -> tuple[OperationalAlert, ...]:
        """List bounded incidents newest-first for one operational owner."""
        if not 1 <= limit <= _MAX_ALERT_LIST:
            raise ValueError(f"alert limit must be between 1 and {_MAX_ALERT_LIST}")
        owner = _validate_owner(owner_id)
        rows = self._session.scalars(
            select(OperationalAlertRecord)
            .where(OperationalAlertRecord.owner_id == owner)
            .order_by(OperationalAlertRecord.last_seen_at.desc())
            .limit(limit)
        ).all()
        return tuple(self._alert_view(row) for row in rows)

    def resolve_alert(
        self,
        owner_id: str,
        alert_id: str,
        resolved_at: datetime,
    ) -> OperationalAlert:
        """Resolve and acknowledge one incident idempotently."""
        owner = _validate_owner(owner_id)
        row = self._session.get(OperationalAlertRecord, alert_id)
        if row is None or row.owner_id != owner:
            raise OperationalNotFound("operational alert not found")
        if row.state != AlertState.RESOLVED.value:
            when = _utc(resolved_at)
            page = self._session.scalar(
                select(OperationalPageRecord).where(OperationalPageRecord.alert_id == alert_id)
            )
            if page is None:
                raise OperationalStoreError("operational alert has no page outbox row")
            row.state = AlertState.RESOLVED.value
            row.resolved_at = when
            page.state = PageState.ACKNOWLEDGED.value
            page.acknowledged_at = when
            self._commit()
        return self._alert_view(row)

    def reconcile(
        self,
        owner_id: str,
        request: ReconciliationRequest,
    ) -> ReconciliationResult:
        """Replace complete domain projections and replay the exact result."""
        owner = _validate_owner(owner_id)
        request_sha256 = _digest(request.model_dump(mode="json"))
        with self._lock(f"{owner}\0reconcile\0{request.idempotency_key}"):
            existing = self._session.scalar(
                select(OperationalReconciliationRecord).where(
                    OperationalReconciliationRecord.owner_id == owner,
                    OperationalReconciliationRecord.idempotency_key == request.idempotency_key,
                )
            )
            if existing is not None:
                if existing.request_sha256 != request_sha256:
                    raise OperationalConflict(
                        "reconciliation idempotency key is bound to different content"
                    )
                return ReconciliationResult.model_validate_json(existing.result_json)

            now = datetime.now(UTC)
            facts = {
                (fact.domain.value, fact.projection_key_sha256): fact for fact in request.facts
            }
            domains = tuple(domain.value for domain in request.replace_domains)
            rows = self._session.scalars(
                select(OperationalProjectionRecord).where(
                    OperationalProjectionRecord.owner_id == owner,
                    OperationalProjectionRecord.domain.in_(domains),
                )
            ).all()
            existing_rows = {(row.domain, row.projection_key_sha256): row for row in rows}
            repaired = unchanged = 0
            for identity, fact in facts.items():
                row = existing_rows.pop(identity, None)
                if row is None:
                    self._session.add(self._projection(owner, fact, now))
                    repaired += 1
                elif (
                    row.state_sha256 != fact.state_sha256
                    or row.observed_count != fact.observed_count
                    or _utc(row.observed_at) != fact.observed_at
                ):
                    row.state_sha256 = fact.state_sha256
                    row.observed_count = fact.observed_count
                    row.observed_at = fact.observed_at
                    row.updated_at = now
                    repaired += 1
                else:
                    unchanged += 1
            removed = len(existing_rows)
            for row in existing_rows.values():
                self._session.delete(row)
            run_identity = _digest({"owner_id": owner, "request_sha256": request_sha256})
            result = ReconciliationResult(
                run_id=f"op-run-{run_identity[:32]}",
                repaired=repaired,
                removed=removed,
                unchanged=unchanged,
                completed_at=now,
            )
            self._session.add(
                OperationalReconciliationRecord(
                    run_id=result.run_id,
                    owner_id=owner,
                    idempotency_key=request.idempotency_key,
                    request_sha256=request_sha256,
                    result_json=result.model_dump_json(),
                    completed_at=now,
                )
            )
            try:
                self._session.commit()
            except IntegrityError as exc:
                self._session.rollback()
                raced = self._session.scalar(
                    select(OperationalReconciliationRecord).where(
                        OperationalReconciliationRecord.owner_id == owner,
                        OperationalReconciliationRecord.idempotency_key == request.idempotency_key,
                    )
                )
                if raced is None:
                    raise OperationalStoreError("operational reconciliation commit failed") from exc
                if raced.request_sha256 != request_sha256:
                    raise OperationalConflict("reconciliation identity conflict") from exc
                return ReconciliationResult.model_validate_json(raced.result_json)
            except Exception as exc:
                self._session.rollback()
                raise OperationalStoreError("operational reconciliation commit failed") from exc
            return result

    def dashboard(self, owner_id: str) -> OperationsDashboard:
        """Aggregate the dashboard directly from durable SQL truth."""
        owner = _validate_owner(owner_id)
        observations = {
            domain: (int(count), int(failures or 0), _utc(latest) if latest else None)
            for domain, count, failures, latest in self._session.execute(
                select(
                    OperationalObservationRecord.domain,
                    func.count(),
                    func.sum(
                        OperationalObservationRecord.outcome.in_(
                            [OperationalOutcome.FAILED.value, OperationalOutcome.STOPPED.value]
                        ).cast(Integer)
                    ),
                    func.max(OperationalObservationRecord.occurred_at),
                )
                .where(OperationalObservationRecord.owner_id == owner)
                .group_by(OperationalObservationRecord.domain)
            ).all()
        }
        alerts = {
            domain: int(count)
            for domain, count in self._session.execute(
                select(OperationalAlertRecord.domain, func.count())
                .where(
                    OperationalAlertRecord.owner_id == owner,
                    OperationalAlertRecord.state == AlertState.OPEN.value,
                )
                .group_by(OperationalAlertRecord.domain)
            ).all()
        }
        pages = {
            domain: int(count)
            for domain, count in self._session.execute(
                select(OperationalAlertRecord.domain, func.count())
                .join(
                    OperationalPageRecord,
                    OperationalPageRecord.alert_id == OperationalAlertRecord.alert_id,
                )
                .where(
                    OperationalPageRecord.owner_id == owner,
                    OperationalPageRecord.state == PageState.PENDING.value,
                )
                .group_by(OperationalAlertRecord.domain)
            ).all()
        }
        projections = {
            domain: (int(count), int(total or 0))
            for domain, count, total in self._session.execute(
                select(
                    OperationalProjectionRecord.domain,
                    func.count(),
                    func.sum(OperationalProjectionRecord.observed_count),
                )
                .where(OperationalProjectionRecord.owner_id == owner)
                .group_by(OperationalProjectionRecord.domain)
            ).all()
        }
        domains = []
        for domain in OperationalDomain:
            observation_count, failures, latest = observations.get(domain.value, (0, 0, None))
            projection_count, projected_count = projections.get(domain.value, (0, 0))
            domains.append(
                DomainDashboard(
                    domain=domain,
                    observations=observation_count,
                    failures=failures,
                    open_alerts=alerts.get(domain.value, 0),
                    pending_pages=pages.get(domain.value, 0),
                    projections=projection_count,
                    projected_count=projected_count,
                    last_observed_at=latest,
                )
            )
        return OperationsDashboard(generated_at=datetime.now(UTC), domains=tuple(domains))

    def purge_before(self, owner_id: str, cutoff: datetime, *, limit: int = 1000) -> int:
        """Purge a bounded batch of expired observations and closed receipts."""
        if not 1 <= limit <= _MAX_RETENTION:
            raise ValueError(f"operational retention limit must be between 1 and {_MAX_RETENTION}")
        owner = _validate_owner(owner_id)
        before = _utc(cutoff)
        try:
            return self._purge_rows_before(owner, before, limit)
        except Exception as exc:
            self._session.rollback()
            raise OperationalStoreError("operational retention failed") from exc

    def _purge_rows_before(self, owner: str, before: datetime, limit: int) -> int:
        """Delete one already-validated bounded retention batch."""
        event_ids = self._session.scalars(
            select(OperationalObservationRecord.event_id)
            .where(
                OperationalObservationRecord.owner_id == owner,
                OperationalObservationRecord.expires_at < before,
            )
            .order_by(OperationalObservationRecord.expires_at)
            .limit(limit)
        ).all()
        if event_ids:
            self._session.execute(
                delete(OperationalObservationRecord).where(
                    OperationalObservationRecord.event_id.in_(event_ids)
                )
            )
        remaining = limit - len(event_ids)
        alert_ids: list[str] = []
        if remaining:
            alert_ids = list(
                self._session.scalars(
                    select(OperationalAlertRecord.alert_id)
                    .where(
                        OperationalAlertRecord.owner_id == owner,
                        OperationalAlertRecord.state == AlertState.RESOLVED.value,
                        OperationalAlertRecord.last_seen_at < before,
                    )
                    .order_by(OperationalAlertRecord.last_seen_at)
                    .limit(remaining)
                ).all()
            )
            if alert_ids:
                self._session.execute(
                    delete(OperationalPageRecord).where(
                        OperationalPageRecord.alert_id.in_(alert_ids)
                    )
                )
                self._session.execute(
                    delete(OperationalAlertRecord).where(
                        OperationalAlertRecord.alert_id.in_(alert_ids)
                    )
                )
        remaining -= len(alert_ids)
        run_ids: list[str] = []
        if remaining:
            run_ids = list(
                self._session.scalars(
                    select(OperationalReconciliationRecord.run_id)
                    .where(
                        OperationalReconciliationRecord.owner_id == owner,
                        OperationalReconciliationRecord.completed_at < before,
                    )
                    .order_by(OperationalReconciliationRecord.completed_at)
                    .limit(remaining)
                ).all()
            )
            if run_ids:
                self._session.execute(
                    delete(OperationalReconciliationRecord).where(
                        OperationalReconciliationRecord.run_id.in_(run_ids)
                    )
                )
        removed = len(event_ids) + len(alert_ids) + len(run_ids)
        if removed:
            self._commit()
        return removed

    def _open_alert(
        self,
        owner: str,
        request: OperationalObservationCreate,
        now: datetime,
    ) -> tuple[OperationalAlertRecord, bool]:
        """Open or update a correlated incident and reject reuse of a resolved correlation."""
        incident = _digest(
            {
                "owner_id": owner,
                "domain": request.domain.value,
                "signal": request.signal.value,
                "correlation_sha256": request.correlation_sha256,
            }
        )
        alert = self._session.scalar(
            select(OperationalAlertRecord).where(
                OperationalAlertRecord.owner_id == owner,
                OperationalAlertRecord.incident_sha256 == incident,
            )
        )
        if alert is not None:
            if alert.state == AlertState.RESOLVED.value:
                raise OperationalConflict(
                    "resolved incident correlation cannot be reused; create a new correlation"
                )
            alert.severity = _max_severity(alert.severity, request.severity)
            alert.occurrence_count += 1
            alert.last_seen_at = now
            return alert, False
        alert_id = f"op-alert-{incident[:32]}"
        alert = OperationalAlertRecord(
            alert_id=alert_id,
            owner_id=owner,
            incident_sha256=incident,
            domain=request.domain.value,
            signal=request.signal.value,
            severity=request.severity.value,
            state=AlertState.OPEN.value,
            occurrence_count=1,
            first_seen_at=now,
            last_seen_at=now,
            resolved_at=None,
        )
        self._session.add(alert)
        self._session.add(
            OperationalPageRecord(
                page_id=f"op-page-{incident[:32]}",
                owner_id=owner,
                alert_id=alert_id,
                state=PageState.PENDING.value,
                created_at=now,
                acknowledged_at=None,
            )
        )
        return alert, True

    def _alert_view(self, row: OperationalAlertRecord) -> OperationalAlert:
        """Combine the stored alert with its required paging record."""
        page = self._session.scalar(
            select(OperationalPageRecord).where(OperationalPageRecord.alert_id == row.alert_id)
        )
        if page is None:
            raise OperationalStoreError("operational alert has no page outbox row")
        return OperationalAlert(
            alert_id=row.alert_id,
            domain=OperationalDomain(row.domain),
            signal=OperationalSignal(row.signal),
            severity=OperationalSeverity(row.severity),
            state=AlertState(row.state),
            occurrence_count=row.occurrence_count,
            page_state=PageState(page.state),
            first_seen_at=_utc(row.first_seen_at),
            last_seen_at=_utc(row.last_seen_at),
            resolved_at=_utc(row.resolved_at) if row.resolved_at else None,
        )

    def _observation(self, owner: str, idempotency_key: str) -> OperationalObservationRecord | None:
        """Find the observation for one owner and idempotency key."""
        return self._session.scalar(
            select(OperationalObservationRecord).where(
                OperationalObservationRecord.owner_id == owner,
                OperationalObservationRecord.idempotency_key == idempotency_key,
            )
        )

    @staticmethod
    def _observation_view(row: OperationalObservationRecord) -> OperationalObservation:
        """Convert a stored observation into the response returned to the caller."""
        return OperationalObservation(
            event_id=row.event_id,
            idempotency_key=row.idempotency_key,
            domain=OperationalDomain(row.domain),
            signal=OperationalSignal(row.signal),
            severity=OperationalSeverity(row.severity),
            outcome=OperationalOutcome(row.outcome),
            correlation_sha256=row.correlation_sha256,
            trace_sha256=row.trace_sha256,
            value=row.value,
            unit=OperationalUnit(row.unit) if row.unit else None,
            occurred_at=_utc(row.occurred_at),
            alert_id=row.alert_id,
            recorded_at=_utc(row.recorded_at),
            expires_at=_utc(row.expires_at),
        )

    @staticmethod
    def _projection(
        owner: str,
        fact: ProjectionFact,
        now: datetime,
    ) -> OperationalProjectionRecord:
        """Build a projection row with a stable identity for the owner and fact."""
        identity = _digest(
            {
                "owner_id": owner,
                "domain": fact.domain.value,
                "projection_key_sha256": fact.projection_key_sha256,
            }
        )
        return OperationalProjectionRecord(
            projection_id=f"op-projection-{identity[:32]}",
            owner_id=owner,
            domain=fact.domain.value,
            projection_key_sha256=fact.projection_key_sha256,
            state_sha256=fact.state_sha256,
            observed_count=fact.observed_count,
            observed_at=fact.observed_at,
            updated_at=now,
        )

    def _commit(self) -> None:
        """Roll back a failed commit and report it as an operational store error."""
        try:
            self._session.commit()
        except Exception as exc:
            self._session.rollback()
            raise OperationalStoreError("operational transaction failed") from exc

    @classmethod
    def _lock(cls, identity: str) -> threading.RLock:
        """Select the shared lock for an identity using a stable digest."""
        digest = hashlib.sha256(identity.encode()).digest()
        return cls._locks[int.from_bytes(digest[:2], "big") % cls._LOCK_COUNT]


def _needs_alert(request: OperationalObservationCreate) -> bool:
    """Check severity and outcome before applying signal thresholds in matching units."""
    if request.severity is OperationalSeverity.CRITICAL:
        return True
    if request.outcome in {OperationalOutcome.FAILED, OperationalOutcome.STOPPED}:
        return True
    if request.value is None or request.unit is None:
        return False
    if request.signal is OperationalSignal.QUALITY and request.unit is OperationalUnit.RATIO:
        return request.value < _QUALITY_MINIMUM
    threshold = _SLO_THRESHOLDS.get((request.signal, request.unit.value))
    if threshold is None:
        return False
    return request.value > threshold


def _max_severity(current: str, requested: OperationalSeverity) -> str:
    """Keep the higher severity when another observation joins the incident."""
    order = {
        OperationalSeverity.INFO.value: 0,
        OperationalSeverity.WARNING.value: 1,
        OperationalSeverity.CRITICAL.value: 2,
    }
    return requested.value if order[requested.value] > order[current] else current


def _validate_owner(value: str) -> str:
    """Require a printable owner identifier of one to 128 characters."""
    if _OWNER.fullmatch(value) is None:
        raise ValueError("operational owner_id must contain 1-128 printable characters")
    return value


def _digest(value: object) -> str:
    """Hash a compact JSON representation with keys in deterministic order."""
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _utc(value: datetime) -> datetime:
    """Treat naive observation timestamps as UTC and convert aware values to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


__all__ = [
    "OperationalConflict",
    "OperationalNotFound",
    "OperationalObservability",
    "OperationalStoreError",
]
