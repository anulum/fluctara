# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operational Observability API
"""Operator-only durable signal, incident, dashboard and reconciliation routes."""

from __future__ import annotations

import os
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from fluctara.api.v1.deps import require_operator
from fluctara.contracts.operations import (
    AlertResolution,
    OperationalAlert,
    OperationalObservation,
    OperationalObservationCreate,
    OperationsDashboard,
    ReconciliationRequest,
    ReconciliationResult,
    RetentionRequest,
    RetentionResult,
)
from fluctara.db.deps import Session, get_db
from fluctara.ops.observability import (
    OperationalConflict,
    OperationalNotFound,
    OperationalObservability,
    OperationalStoreError,
)

router = APIRouter(prefix="/api/v1/operations", tags=["operations"])


def _owner_id() -> str:
    if os.environ.get("FLUCTARA_OPERATIONS_ENABLED", "").strip().lower() != "true":
        raise HTTPException(status_code=503, detail="Operational control plane is disabled")
    owner = os.environ.get("FLUCTARA_OPERATIONS_OWNER_ID", "").strip()
    if not owner:
        raise HTTPException(status_code=503, detail="Operational control plane is not configured")
    if len(owner) > 128 or any(
        ord(character) < 32 or 127 <= ord(character) <= 159 for character in owner
    ):
        raise HTTPException(status_code=503, detail="Invalid operational owner configuration")
    return owner


def _observability(db: Session = Depends(get_db)) -> OperationalObservability:
    raw = os.environ.get("FLUCTARA_OPERATIONS_RETENTION_DAYS", "30")
    try:
        retention_days = int(raw)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Invalid operational retention policy") from exc
    try:
        return OperationalObservability(db, retention_days=retention_days)
    except ValueError:
        raise HTTPException(
            status_code=503, detail="operational retention_days must be between 1 and 365"
        ) from None


OperatorId = Annotated[str, Depends(require_operator)]
OwnerId = Annotated[str, Depends(_owner_id)]
Observability = Annotated[OperationalObservability, Depends(_observability)]


def _raise_store_error(exc: OperationalStoreError) -> NoReturn:
    if isinstance(exc, OperationalNotFound):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, OperationalConflict):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    raise HTTPException(status_code=503, detail="Operational control-plane failure") from exc


@router.post("/observations", response_model=OperationalObservation, status_code=201)
def create_observation(
    payload: OperationalObservationCreate,
    request: Request,
    operator_id: OperatorId,
    owner_id: OwnerId,
    observability: Observability,
) -> OperationalObservation:
    """Persist one controlled signal and project only bounded metric labels."""
    del operator_id
    try:
        observation, replayed, page_opened = observability.observe_with_replay(owner_id, payload)
    except OperationalStoreError as exc:
        _raise_store_error(exc)
    metrics = getattr(request.app.state, "metrics", None)
    if metrics is not None and not replayed:
        metrics.record_operational(
            domain=observation.domain.value,
            signal=observation.signal.value,
            outcome=observation.outcome.value,
            severity=observation.severity.value,
            alert_opened=page_opened,
        )
    return observation


@router.get("/alerts", response_model=list[OperationalAlert])
def list_alerts(
    operator_id: OperatorId,
    owner_id: OwnerId,
    observability: Observability,
    limit: int = Query(default=50, ge=1, le=200),
) -> tuple[OperationalAlert, ...]:
    """List bounded privacy-minimised incidents for operators."""
    del operator_id
    try:
        return observability.list_alerts(owner_id, limit=limit)
    except OperationalStoreError as exc:
        _raise_store_error(exc)


@router.post("/alerts/{alert_id}/resolve", response_model=OperationalAlert)
def resolve_alert(
    alert_id: str,
    payload: AlertResolution,
    operator_id: OperatorId,
    owner_id: OwnerId,
    observability: Observability,
) -> OperationalAlert:
    """Resolve and acknowledge one owner-scoped incident."""
    del operator_id
    try:
        return observability.resolve_alert(owner_id, alert_id, payload.resolved_at)
    except OperationalStoreError as exc:
        _raise_store_error(exc)


@router.post("/reconcile", response_model=ReconciliationResult)
def reconcile(
    payload: ReconciliationRequest,
    operator_id: OperatorId,
    owner_id: OwnerId,
    observability: Observability,
) -> ReconciliationResult:
    """Idempotently repair complete digest-only domain projections."""
    del operator_id
    try:
        return observability.reconcile(owner_id, payload)
    except OperationalStoreError as exc:
        _raise_store_error(exc)


@router.get("/dashboard", response_model=OperationsDashboard)
def dashboard(
    operator_id: OperatorId,
    owner_id: OwnerId,
    observability: Observability,
) -> OperationsDashboard:
    """Render dashboard truth from the durable operational tables."""
    del operator_id
    return observability.dashboard(owner_id)


@router.post("/retention", response_model=RetentionResult)
def apply_retention(
    payload: RetentionRequest,
    operator_id: OperatorId,
    owner_id: OwnerId,
    observability: Observability,
) -> RetentionResult:
    """Apply one bounded owner-selected retention batch."""
    del operator_id
    try:
        removed = observability.purge_before(owner_id, payload.cutoff, limit=payload.limit)
    except OperationalStoreError as exc:
        _raise_store_error(exc)
    return RetentionResult(removed=removed)
