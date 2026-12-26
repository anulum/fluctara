# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session history API
"""Authenticated history, comparison, reconstruction, correction and recovery routes."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, NoReturn, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status

from fluctara.api.v1.delivery import get_delivery_store
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.personal_constraint_compiler import compile_registered_constraints
from fluctara.api.v1.plan_access import visible_since
from fluctara.api.v1.privacy import get_rights_store
from fluctara.db.deps import Session, get_db
from fluctara.db.field_seal import EncryptionKeyUnavailable
from fluctara.db.models import SessionHistoryRecord
from fluctara.evidence.delivery import DeliveryReceiptStore
from fluctara.history.contracts import (
    HistoryAnnotationCreate,
    HistoryComparison,
    HistoryCreateRequest,
    HistoryDeletionRequest,
    HistoryDeletionResult,
    HistoryDifference,
    HistoryEntry,
    HistoryExport,
    HistoryPage,
    HistoryReplay,
    HistorySnapshot,
    HistorySyncAcknowledgement,
    HistorySyncRequest,
    HistorySyncResult,
    ReplayEligibility,
)
from fluctara.history.store import (
    HistoryConflictError,
    HistoryNotFoundError,
    HistoryPolicyError,
    SessionHistoryStore,
    sync_request_digest,
)
from fluctara.personalization.constraint_contracts import PersonalConstraintResult
from fluctara.privacy.rights import RightsJobStore

router = APIRouter(prefix="/api/v1/session-history", tags=["session-history"])
logger = logging.getLogger(__name__)

UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]
RightsStore = Annotated[RightsJobStore, Depends(get_rights_store)]
DeliveryStore = Annotated[DeliveryReceiptStore, Depends(get_delivery_store)]
ShownSince = Annotated[datetime | None, Depends(visible_since)]


SESSION_HISTORY_UNAVAILABLE = "Session history is temporarily unavailable. Please try again later."
"""Caller text when the store cannot run because the server lacks its encryption key."""


def _raise_store_error(
    exc: HistoryNotFoundError
    | HistoryConflictError
    | HistoryPolicyError
    | EncryptionKeyUnavailable,
) -> NoReturn:
    if isinstance(exc, EncryptionKeyUnavailable):
        # Server setup, not caller input: log it and answer a fixed sentence.
        logger.warning("session history unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=SESSION_HISTORY_UNAVAILABLE) from None
    if isinstance(exc, HistoryNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if isinstance(exc, HistoryConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    raise HTTPException(status_code=422, detail=str(exc)) from None


def _validate_receipt(
    owner_id: str,
    receipt_id: str,
    expected_ir_id: str,
    expected_ir_sha256: str,
    delivery: DeliveryReceiptStore,
) -> dict[str, Any]:
    receipt = delivery.get_receipt(owner_id, receipt_id)
    integrity = delivery.verify_integrity(owner_id, receipt_id)
    if receipt is None or integrity is None:
        raise HTTPException(status_code=404, detail="delivery receipt not found")
    if not integrity.valid:
        raise HTTPException(status_code=409, detail="delivery receipt integrity failed")
    if receipt["ir_id"] != expected_ir_id or receipt["ir_digest"] != (
        f"sha256:{expected_ir_sha256}"
    ):
        raise HTTPException(status_code=409, detail="receipt does not match compiled output")
    compiled_channels = {
        event["channel_id"]
        for event in receipt["events"]
        if event["checkpoint"] == "compiled" and event["availability"] == "declared"
    }
    if compiled_channels != set(receipt["expected_channel_ids"]):
        raise HTTPException(status_code=409, detail="receipt lacks complete compiler checkpoints")
    return receipt


def _reconstruct(
    owner_id: str,
    snapshot: HistorySnapshot,
    db: Session,
    rights: RightsJobStore,
    delivery: DeliveryReceiptStore,
) -> PersonalConstraintResult:
    _validate_receipt(
        owner_id,
        snapshot.receipt_id,
        snapshot.result.compilation.ir.ir_id,
        snapshot.result.compilation.ir_sha256,
        delivery,
    )
    result = compile_registered_constraints(snapshot.command, owner_id, db, rights)
    if (
        result.constraint_sha256 != snapshot.result.constraint_sha256
        or result.compilation.ir_sha256 != snapshot.result.compilation.ir_sha256
    ):
        raise HTTPException(
            status_code=409,
            detail="historical setup no longer reconstructs exactly",
        )
    return result


def _eligibility(
    owner_id: str,
    snapshot: HistorySnapshot,
    db: Session,
    rights: RightsJobStore,
    delivery: DeliveryReceiptStore,
) -> ReplayEligibility:
    try:
        _reconstruct(owner_id, snapshot, db, rights, delivery)
    except HTTPException as exc:
        detail = exc.detail
        if isinstance(detail, dict):
            code = str(detail.get("code", "setup_unavailable"))
        else:
            code = str(detail).lower().replace(" ", "_")[:128]
        return ReplayEligibility(eligible=False, reasons=(code,))
    return ReplayEligibility(eligible=True, reasons=())


def _entry(
    owner_id: str,
    row: SessionHistoryRecord,
    snapshot: HistorySnapshot,
    store: SessionHistoryStore,
    db: Session,
    rights: RightsJobStore,
    delivery: DeliveryReceiptStore,
) -> HistoryEntry:
    active, annotation_history = store.annotations(owner_id, row.history_id)
    receipt = delivery.get_receipt(owner_id, snapshot.receipt_id)
    receipt_status = cast(
        Literal["complete", "partial"],
        "partial" if receipt is None else receipt["reconciliation"]["status"],
    )
    result = snapshot.result
    return HistoryEntry(
        history_id=row.history_id,
        revision=row.revision,
        data_label=snapshot.data_label,
        programme_id=result.programme_id,
        programme_version=result.programme_version,
        profile_revision=result.profile_revision,
        context_revision=result.context_revision,
        candidate_id=result.selected_candidate_id,
        device_id=snapshot.command.device_id,
        capability_revision=result.capability_revision,
        qualification_id=result.qualification_id,
        qualification_version=result.qualification_version,
        receipt_id=snapshot.receipt_id,
        receipt_status=receipt_status,
        constraint_sha256=result.constraint_sha256,
        ir_sha256=result.compilation.ir_sha256,
        compile_at=result.compile_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        annotations=active,
        annotation_history=annotation_history,
        replay=_eligibility(owner_id, snapshot, db, rights, delivery),
    )


def _page(
    owner_id: str,
    store: SessionHistoryStore,
    db: Session,
    rights: RightsJobStore,
    delivery: DeliveryReceiptStore,
    *,
    cursor: str | None,
    limit: int,
    since: datetime | None = None,
) -> HistoryPage:
    try:
        rows, next_cursor = store.list_rows(owner_id, cursor=cursor, limit=limit, since=since)
    except HistoryPolicyError as exc:
        _raise_store_error(exc)
    return HistoryPage(
        items=tuple(
            _entry(owner_id, row, store.snapshot(row), store, db, rights, delivery) for row in rows
        ),
        next_cursor=next_cursor,
        shown_since=since,
        older_entries=0 if since is None else store.count_before(owner_id, since),
    )


@router.post("", response_model=HistoryEntry, status_code=status.HTTP_201_CREATED)
def create_history(
    request: HistoryCreateRequest,
    user_id: UserId,
    db: Database,
    rights: RightsStore,
    delivery: DeliveryStore,
) -> HistoryEntry:
    """Reconstruct server-held inputs and retain one original receipt-bound record."""
    result = compile_registered_constraints(request.command, user_id, db, rights)
    if result.constraint_sha256 != request.expected_constraint_sha256:
        raise HTTPException(
            status_code=409,
            detail="constraint digest does not match server result",
        )
    if result.compilation.ir_sha256 != request.expected_ir_sha256:
        raise HTTPException(status_code=409, detail="IR digest does not match server result")
    _validate_receipt(
        user_id,
        request.receipt_id,
        result.compilation.ir.ir_id,
        result.compilation.ir_sha256,
        delivery,
    )
    store = SessionHistoryStore(db)
    snapshot = HistorySnapshot(
        receipt_id=request.receipt_id,
        command=request.command,
        result=result,
        recorded_at=datetime.now(UTC),
    )
    try:
        row, retained = store.create(user_id, request.idempotency_key, snapshot)
    except (HistoryConflictError, HistoryPolicyError) as exc:
        _raise_store_error(exc)
    return _entry(user_id, row, retained, store, db, rights, delivery)


@router.get("", response_model=HistoryPage)
def list_history(
    user_id: UserId,
    db: Database,
    rights: RightsStore,
    delivery: DeliveryStore,
    cursor: Annotated[str | None, Query(max_length=1024)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    since: ShownSince = None,
) -> HistoryPage:
    """List newest owner records inside the window that the plan shows."""
    return _page(
        user_id,
        SessionHistoryStore(db),
        db,
        rights,
        delivery,
        cursor=cursor,
        limit=limit,
        since=since,
    )


@router.get("/export", response_model=HistoryExport)
def export_history(
    user_id: UserId,
    db: Database,
    rights: RightsStore,
    delivery: DeliveryStore,
) -> HistoryExport:
    """Export all retained owner records, corrections and deletion tombstones."""
    store = SessionHistoryStore(db)
    entries: list[HistoryEntry] = []
    cursor: str | None = None
    while True:
        page = _page(
            user_id,
            store,
            db,
            rights,
            delivery,
            cursor=cursor,
            limit=100,
        )
        entries.extend(page.items)
        cursor = page.next_cursor
        if cursor is None:
            break
    return HistoryExport(
        exported_at=datetime.now(UTC),
        entries=tuple(entries),
        tombstones=store.tombstones(user_id),
        limitations=(
            "Retrospective associations are not efficacy or causal evidence.",
            "Delivery receipts and source authorities retain their own deletion policies.",
            "Replay eligibility is evaluated against current availability and safety state.",
        ),
    )


@router.get("/compare", response_model=HistoryComparison)
def compare_history(
    left: Annotated[str, Query(min_length=1, max_length=128)],
    right: Annotated[str, Query(min_length=1, max_length=128)],
    user_id: UserId,
    db: Database,
) -> HistoryComparison:
    """Compare two owned source snapshots without inferring an effect."""
    store = SessionHistoryStore(db)
    try:
        left_row = store.get(user_id, left)
        right_row = store.get(user_id, right)
    except HistoryNotFoundError as exc:
        _raise_store_error(exc)
    left_snapshot = store.snapshot(left_row)
    right_snapshot = store.snapshot(right_row)
    fields = (
        "programme_id",
        "programme_version",
        "profile_revision",
        "context_revision",
        "selected_candidate_id",
        "capability_revision",
        "qualification_id",
        "qualification_version",
        "constraint_sha256",
    )
    differences = []
    for field in fields:
        left_value = getattr(left_snapshot.result, field)
        right_value = getattr(right_snapshot.result, field)
        if left_value != right_value:
            differences.append(HistoryDifference(field=field, left=left_value, right=right_value))
    left_annotations, _ = store.annotations(user_id, left)
    right_annotations, _ = store.annotations(user_id, right)
    shared = len(
        {(item.kind, item.summary) for item in left_annotations}
        & {(item.kind, item.summary) for item in right_annotations}
    )
    return HistoryComparison(
        left_history_id=left,
        right_history_id=right,
        differences=tuple(differences),
        shared_annotations=shared,
    )


@router.get("/{history_id}", response_model=HistoryEntry)
def get_history(
    history_id: str,
    user_id: UserId,
    db: Database,
    rights: RightsStore,
    delivery: DeliveryStore,
) -> HistoryEntry:
    """Return one owned history record without a cross-owner identity oracle."""
    store = SessionHistoryStore(db)
    try:
        row = store.get(user_id, history_id)
    except HistoryNotFoundError as exc:
        _raise_store_error(exc)
    return _entry(user_id, row, store.snapshot(row), store, db, rights, delivery)


@router.post("/{history_id}/replay", response_model=HistoryReplay)
def replay_history(
    history_id: str,
    user_id: UserId,
    db: Database,
    rights: RightsStore,
    delivery: DeliveryStore,
) -> HistoryReplay:
    """Reconstruct an exact safe setup without starting audio or physical output."""
    store = SessionHistoryStore(db)
    try:
        row = store.get(user_id, history_id)
    except HistoryNotFoundError as exc:
        _raise_store_error(exc)
    result = _reconstruct(user_id, store.snapshot(row), db, rights, delivery)
    return HistoryReplay(source_history_id=history_id, result=result)


@router.post("/{history_id}/annotations", response_model=HistoryEntry)
def append_history_annotation(
    history_id: str,
    request: HistoryAnnotationCreate,
    expected_revision: Annotated[int, Query(ge=1)],
    user_id: UserId,
    db: Database,
    rights: RightsStore,
    delivery: DeliveryStore,
) -> HistoryEntry:
    """Append an outcome, adverse note, general note or explicit correction."""
    store = SessionHistoryStore(db)
    try:
        store.append_annotation(user_id, history_id, expected_revision, request)
        row = store.get(user_id, history_id)
    except (HistoryConflictError, HistoryNotFoundError, HistoryPolicyError) as exc:
        _raise_store_error(exc)
    return _entry(user_id, row, store.snapshot(row), store, db, rights, delivery)


@router.delete("/{history_id}", response_model=HistoryDeletionResult)
def delete_history(
    history_id: str,
    request: HistoryDeletionRequest,
    user_id: UserId,
    db: Database,
) -> HistoryDeletionResult:
    """Redact one session snapshot and its annotations, leaving a tombstone."""
    try:
        return SessionHistoryStore(db).delete(
            user_id,
            history_id,
            request.idempotency_key,
            request.expected_revision,
        )
    except (HistoryConflictError, HistoryNotFoundError, HistoryPolicyError) as exc:
        _raise_store_error(exc)


@router.post("/sync", response_model=HistorySyncResult)
def sync_history(
    request: HistorySyncRequest,
    user_id: UserId,
    db: Database,
    rights: RightsStore,
    delivery: DeliveryStore,
    since: ShownSince = None,
) -> HistorySyncResult:
    """Apply ordered offline mutations with persistent per-operation receipts."""
    store = SessionHistoryStore(db)
    acknowledgements: list[HistorySyncAcknowledgement] = []
    for operation in request.operations:
        digest = sync_request_digest(operation)
        try:
            replay = store.sync_replay(
                user_id,
                request.device_id,
                operation.operation_id,
                digest,
            )
        except HistoryConflictError as exc:
            acknowledgements.append(
                HistorySyncAcknowledgement(
                    operation_id=operation.operation_id,
                    history_id=operation.history_id,
                    status="conflict",
                    detail=str(exc),
                )
            )
            continue
        if replay is not None:
            acknowledgements.append(replay)
            continue
        try:
            if operation.annotation is not None:
                _, revision = store.append_annotation(
                    user_id,
                    operation.history_id,
                    operation.expected_revision,
                    operation.annotation,
                )
                result = HistorySyncAcknowledgement(
                    operation_id=operation.operation_id,
                    history_id=operation.history_id,
                    status="applied",
                    revision=revision,
                    detail="annotation applied",
                )
            else:
                deleted = store.delete(
                    user_id,
                    operation.history_id,
                    f"sync-{request.device_id}-{operation.operation_id}",
                    operation.expected_revision,
                )
                result = HistorySyncAcknowledgement(
                    operation_id=operation.operation_id,
                    history_id=operation.history_id,
                    status="applied",
                    revision=deleted.revision,
                    detail="history redacted",
                )
            store.remember_sync(
                user_id,
                request.device_id,
                operation.operation_id,
                digest,
                result,
            )
        except HistoryNotFoundError as exc:
            result = HistorySyncAcknowledgement(
                operation_id=operation.operation_id,
                history_id=operation.history_id,
                status="not_found",
                detail=str(exc),
            )
            store.remember_sync(
                user_id,
                request.device_id,
                operation.operation_id,
                digest,
                result,
            )
        except (HistoryConflictError, HistoryPolicyError) as exc:
            result = HistorySyncAcknowledgement(
                operation_id=operation.operation_id,
                history_id=operation.history_id,
                status="conflict",
                detail=str(exc),
            )
        acknowledgements.append(result)
    page = _page(
        user_id,
        store,
        db,
        rights,
        delivery,
        cursor=None,
        limit=20,
        since=since,
    )
    return HistorySyncResult(acknowledgements=tuple(acknowledgements), page=page)


__all__ = ["router"]
