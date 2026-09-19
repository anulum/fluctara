# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio capacity and retained result access
"""Read authenticated capacity, queue state and owned results without re-rendering."""

from __future__ import annotations

import time
from functools import partial
from typing import Annotated, Any, Literal, cast

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from fluctara.api.v1.audio_accounting import AUDIO_RESOURCE, audio_owner, resource_stores
from fluctara.api.v1.audio_render_queue import AudioResourceStores
from fluctara.api.v1.listening import resolve_listening_policy
from fluctara.billing.resource_dispatcher import wait_for_operation_change
from fluctara.billing.resource_execution import (
    ResourcePending,
    reconcile_resource,
    retrieve_resource_stream,
)
from fluctara.billing.resource_ledger import ResourceConflict, ResourceOperation, ResourceReleased
from fluctara.billing.resource_queue import QueueState
from fluctara.db.field_seal import PHISealError
from fluctara.middleware.quota_manager import RESOURCE_QUOTAS

_STATUS_POLL_SECONDS = 0.5
OperationStatus = Literal["reserved", "started", "succeeded", "released"]
OperationState = Literal["queued", "waiting", "running", "completed", "released"]


def private_response(response: Response) -> None:
    """Prevent browser or intermediary storage of authenticated operation records."""
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(tags=["audio"], dependencies=[Depends(private_response)])
UserId = Annotated[str, Depends(audio_owner)]


class AudioUsage(BaseModel):
    """Current technical capacity, separate from weekly listening or paid credits."""

    scope: Literal["technical-audio-operations.v1"] = "technical-audio-operations.v1"
    tier: str
    limit: int
    remaining: int
    reserved: int
    running: int
    completed: int
    window_start: int | None
    resets_at: int | None


class AudioFailure(BaseModel):
    """Public reason a worker confirmed failure and released the reservation."""

    status: int
    detail: str | dict[str, Any]


class AudioOperation(BaseModel):
    """Owned receipt with its render queue state; worker credentials are never included.

    ``state`` is ``queued`` (waiting for a render worker, ``queued_ahead`` earlier
    entries across all accounts), ``waiting`` (reserved without a stored request,
    for example admitted before the queue existed), ``running``, ``completed`` or
    ``released``.
    """

    operation_id: str
    owner: str
    intent: str
    resource: str
    status: OperationStatus
    units: int
    window_start: int
    window_end: int
    artifact: str | None
    artifact_sha256: str | None
    state: OperationState
    queued_ahead: int | None
    failure: AudioFailure | None


class OperationPage(BaseModel):
    """Bounded account receipts in stable operation-ID order, not time order."""

    operations: list[AudioOperation]
    next_cursor: str | None


def _describe(operation: ResourceOperation, queue: QueueState | None) -> AudioOperation:
    """Combine a ledger receipt with its queue projection."""
    state: OperationState
    if operation.status == "reserved":
        state = "queued" if queue is not None and queue.queued else "waiting"
    elif operation.status == "started":
        state = "running"
    elif operation.status == "succeeded":
        state = "completed"
    else:
        state = "released"
    failure = queue.failure if queue is not None else None
    return AudioOperation(
        operation_id=operation.operation_id,
        owner=operation.owner,
        intent=operation.intent,
        resource=operation.resource,
        # The ledger table CHECK constrains status to these four values.
        status=cast(OperationStatus, operation.status),
        units=operation.units,
        window_start=operation.window_start,
        window_end=operation.window_end,
        artifact=operation.artifact,
        artifact_sha256=operation.artifact_sha256,
        state=state,
        queued_ahead=queue.ahead if queue is not None else None,
        failure=(
            None if failure is None else AudioFailure(status=failure.status, detail=failure.detail)
        ),
    )


def _owned(stores: AudioResourceStores, user_id: str, operation_id: str) -> AudioOperation:
    """Read one owned audio receipt with queue state; foreign or other resources are 404."""
    try:
        operation = stores.ledger.get(user_id, operation_id)
    except KeyError as exc:
        raise HTTPException(404, "Audio operation not found") from exc
    if operation.resource != AUDIO_RESOURCE:
        raise HTTPException(404, "Audio operation not found")
    try:
        queue = stores.queue.states(user_id, [operation_id]).get(operation_id)
    except PHISealError as exc:
        raise HTTPException(503, "Audio result custody is unavailable") from exc
    return _describe(operation, queue)


@router.get("/usage", response_model=AudioUsage)
def audio_usage(request: Request, user_id: UserId) -> AudioUsage:
    """Report real reservation and result units without starting the account clock."""
    policy = resolve_listening_policy(request, user_id)
    stores = resource_stores(request)
    try:
        usage = stores.ledger.usage(user_id, AUDIO_RESOURCE, now=int(time.time()))
    except ResourceConflict as exc:
        raise HTTPException(503, "Audio capacity clock is unavailable") from exc
    limit = RESOURCE_QUOTAS[policy.tier.lower()][AUDIO_RESOURCE]
    return AudioUsage(
        tier=policy.tier,
        limit=limit,
        remaining=max(0, limit - usage.reserved - usage.started - usage.succeeded),
        reserved=usage.reserved,
        running=usage.started,
        completed=usage.succeeded,
        window_start=usage.window_start,
        resets_at=usage.window_end,
    )


@router.get("/operations", response_model=OperationPage)
def list_operations(
    request: Request,
    user_id: UserId,
    after: Annotated[str, Query(pattern=r"^(|[a-f0-9]{32})$")] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> OperationPage:
    """List owned operations across windows without checking current paid entitlement."""
    stores = resource_stores(request)
    operations, cursor = stores.ledger.operations(user_id, AUDIO_RESOURCE, after=after, limit=limit)
    try:
        states = stores.queue.states(user_id, [row.operation_id for row in operations])
    except PHISealError as exc:
        raise HTTPException(503, "Audio result custody is unavailable") from exc
    return OperationPage(
        operations=[_describe(row, states.get(row.operation_id)) for row in operations],
        next_cursor=cursor,
    )


@router.get("/operations/{operation_id}", response_model=AudioOperation)
async def operation_status(
    operation_id: str,
    request: Request,
    user_id: UserId,
    wait: Annotated[int, Query(ge=0, le=25)] = 0,
) -> AudioOperation:
    """Return an owned receipt, optionally waiting up to ``wait`` seconds for a change.

    A long wait lets a client follow queued work with few requests; it holds no
    worker thread and ends early when the state or queue position changes.
    """
    stores = await anyio.to_thread.run_sync(partial(resource_stores, request))
    current = await anyio.to_thread.run_sync(partial(_owned, stores, user_id, operation_id))
    deadline = time.monotonic() + wait
    while current.state in {"queued", "waiting", "running"} and time.monotonic() < deadline:
        await wait_for_operation_change(
            stores.ledger.storage_path,
            operation_id,
            min(_STATUS_POLL_SECONDS, max(0.0, deadline - time.monotonic())),
        )
        latest = await anyio.to_thread.run_sync(partial(_owned, stores, user_id, operation_id))
        if (latest.state, latest.queued_ahead) != (current.state, current.queued_ahead):
            return latest
        current = latest
    return current


@router.get("/operations/{operation_id}/result")
def operation_result(operation_id: str, request: Request, user_id: UserId) -> StreamingResponse:
    """Stream the verified original result, reconciling publication if needed."""
    stores = resource_stores(request)
    _owned(stores, user_id, operation_id)
    try:
        output = retrieve_resource_stream(stores.ledger, stores.results, user_id, operation_id)
    except ResourceReleased as exc:
        raise HTTPException(410, "This render ended without a retained result") from exc
    except ResourcePending as exc:
        raise HTTPException(409, str(exc), headers={"Retry-After": "2"}) from exc
    except ResourceConflict as exc:
        # Retained custody names a different worker than the one the ledger admitted.
        raise HTTPException(409, str(exc)) from exc
    except PHISealError as exc:
        raise HTTPException(503, "Audio result custody is unavailable") from exc
    return StreamingResponse(
        content=output.chunks,
        media_type=output.media_type,
        headers={
            **output.headers,
            "X-Fluctara-Operation-ID": output.operation.operation_id,
            "Cache-Control": "private, no-store",
            "Content-Length": str(output.size),
        },
        background=BackgroundTask(output.close),
    )


@router.post("/operations/{operation_id}/reconcile", response_model=AudioOperation)
def reconcile_operation(operation_id: str, request: Request, user_id: UserId) -> AudioOperation:
    """Recover an owned result or release a proven abandoned worker; queued work stays."""
    stores = resource_stores(request)
    _owned(stores, user_id, operation_id)
    try:
        reconcile_resource(
            stores.ledger,
            stores.results,
            user_id,
            operation_id,
            keep_reserved=stores.queue.refuse_queued,
        )
    except ResourcePending as exc:
        raise HTTPException(409, str(exc), headers={"Retry-After": "2"}) from exc
    except ResourceConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except PHISealError as exc:
        raise HTTPException(503, "Audio result custody is unavailable") from exc
    return _owned(stores, user_id, operation_id)
