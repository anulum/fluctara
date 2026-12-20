# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account-bound audio resource admission
"""Admit validated generator requests into the durable render queue and answer them.

A render request is admitted atomically with its encrypted queued request, then
waits without holding a worker thread. It receives the retained bytes when the
render finishes within the configured wait, ``202 Accepted`` with its operation
state otherwise, and the recorded failure when a worker confirmed one. Replay of
completed, running or released work needs no entitlement lookup and never
enters the queue again.
"""

from __future__ import annotations

import inspect
import re
import time
from collections.abc import Callable, Coroutine
from functools import partial, wraps
from typing import Any, cast, get_type_hints

import anyio
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel
from starlette.background import BackgroundTask

from fluctara.api.v1.audio_render_queue import (
    RENDER_REQUEST_SCHEMA,
    AudioResourceStores,
    open_resource_stores,
    register_render_route,
)
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.listening import resolve_listening_policy
from fluctara.billing.resource_dispatcher import wait_for_operation_change
from fluctara.billing.resource_execution import ResourcePending, retrieve_resource_stream
from fluctara.billing.resource_ledger import (
    ResourceCapacityExceeded,
    ResourceConflict,
    ResourceIntent,
    ResourceOperation,
)
from fluctara.billing.resource_queue import request_digest
from fluctara.billing.resource_schema import ResourceSchemaError
from fluctara.config import audio_render_wait_seconds
from fluctara.db.field_seal import PHISealError
from fluctara.middleware.quota_manager import RESOURCE_QUOTAS

AUDIO_RESOURCE = "audio_generations"
RELEASED_DETAIL = "Released resource intent requires a new deliberate operation"
_POLL_SECONDS = 0.5


def resource_stores(request: Request) -> AudioResourceStores:
    """Open the application's resource stores, mapping incompatible custody to 503."""
    try:
        return open_resource_stores(request.app)
    except ResourceSchemaError as exc:
        raise HTTPException(503, "Audio resource storage requires a compatible release") from exc
    except ValueError as exc:
        raise HTTPException(503, "Audio render queue configuration is invalid") from exc


def assert_expected_account(request: Request, owner: str) -> None:
    """Refuse with 409 when the caller's ``X-Fluctara-Account-ID`` names another account."""
    expected_owner = request.headers.get("X-Fluctara-Account-ID")
    if expected_owner is not None and expected_owner != owner:
        raise HTTPException(409, "Account changed; reopen the render in the current account")


def audio_owner(request: Request) -> str:
    """Verify authentication and an optional expected-account consistency guard."""
    owner = get_current_user_id(request)
    assert_expected_account(request, owner)
    return owner


def operation_state(stores: AudioResourceStores, operation: ResourceOperation) -> str:
    """Name the public queue state of an owned operation."""
    if operation.status == "reserved":
        states = stores.queue.states(operation.owner, [operation.operation_id])
        state = states.get(operation.operation_id)
        return "queued" if state is not None and state.queued else "waiting"
    return {"started": "running", "succeeded": "completed"}.get(operation.status, "released")


def _admit(
    request: Request, body: BaseModel
) -> tuple[AudioResourceStores, ResourceOperation, bool]:
    """Resolve identity and policy, then reserve and enqueue one canonical operation.

    Returns the stores, the operation and whether this call admitted or queued it.
    """
    owner = audio_owner(request)
    intent = request.headers.get("Idempotency-Key", "")
    if not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", intent):
        raise HTTPException(428, "A stable Idempotency-Key is required for audio generation")
    # The matched route template, not the URL, names the generator: an included router
    # served under another prefix still resolves to the registered render route.
    route = request.scope.get("route")
    render_request = {
        "schema": RENDER_REQUEST_SCHEMA,
        "path": route.path if isinstance(route, APIRoute) else request.url.path,
        "body": body.model_dump(mode="json"),
    }
    try:
        digest = request_digest(render_request)
    except ValueError as exc:
        raise HTTPException(422, "Audio parameters must be finite JSON values") from exc
    stores = resource_stores(request)
    try:
        existing = stores.ledger.existing(owner, intent, AUDIO_RESOURCE, digest)
        if existing is not None and operation_state(stores, existing) != "waiting":
            # Idle workers may have exited; queued work must not wait for a new admission.
            stores.dispatcher.notify()
            return stores, existing, False
        policy = resolve_listening_policy(request, owner)
        now = int(time.time())
        start, end = stores.ledger.technical_window(owner, now=now)
        admission = ResourceIntent(
            owner,
            intent,
            AUDIO_RESOURCE,
            digest,
            "technical-capacity.v1",
            policy.tier,
            start,
            end,
            RESOURCE_QUOTAS[policy.tier.lower()][AUDIO_RESOURCE],
        )
        # Only the reservation can exhaust capacity; the window it measured is known here.
        try:
            operation = stores.ledger.reserve(
                admission, now=now, within=stores.queue.admission(render_request)
            )
        except ResourceCapacityExceeded as exc:
            retry_after = str(max(1, end - now))
            raise HTTPException(429, str(exc), headers={"Retry-After": retry_after}) from exc
    except ResourceConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except PHISealError as exc:
        raise HTTPException(503, "Audio result custody is unavailable") from exc
    stores.dispatcher.notify()
    return stores, operation, True


def _completed(stores: AudioResourceStores, operation: ResourceOperation) -> Response | None:
    """Stream verified retained output, or None while no result is published yet."""
    if operation.status == "started":
        try:
            stores.results.receipt(operation.owner, operation.operation_id)
        except KeyError:
            return None  # Still rendering: avoid opening a verification spool on every poll.
        except PHISealError as exc:
            raise HTTPException(503, "Audio result custody is unavailable") from exc
    try:
        output = retrieve_resource_stream(
            stores.ledger, stores.results, operation.owner, operation.operation_id
        )
    except ResourcePending:
        return None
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


def _released(
    stores: AudioResourceStores, operation: ResourceOperation, observed: bool
) -> JSONResponse:
    """Report a released render with its recorded reason, if a worker stored one."""
    state = stores.queue.states(operation.owner, [operation.operation_id]).get(
        operation.operation_id
    )
    failure = state.failure if state is not None else None
    headers = {
        "X-Fluctara-Operation-State": "released",
        "X-Fluctara-Operation-ID": operation.operation_id,
    }
    if failure is not None:
        headers["X-Fluctara-Failure-Recorded"] = "true"
    if failure is not None and observed:
        return JSONResponse({"detail": failure.detail}, status_code=failure.status, headers=headers)
    detail = failure.detail if failure is not None else RELEASED_DETAIL
    return JSONResponse({"detail": detail}, status_code=409, headers=headers)


def _accepted(stores: AudioResourceStores, operation: ResourceOperation) -> JSONResponse:
    """Acknowledge durable admission of work that has not finished within the wait."""
    queue = stores.queue.states(operation.owner, [operation.operation_id]).get(
        operation.operation_id
    )
    if operation.status == "reserved":
        state = "queued" if queue is not None and queue.queued else "waiting"
    else:
        state = "running"
    return JSONResponse(
        {
            "operation_id": operation.operation_id,
            "status": operation.status,
            "state": state,
            "queued_ahead": queue.ahead if queue is not None else None,
        },
        status_code=202,
        headers={
            "X-Fluctara-Operation-ID": operation.operation_id,
            "X-Fluctara-Operation-State": state,
            "Location": f"/api/v1/audio/operations/{operation.operation_id}",
            "Retry-After": "2",
            "Cache-Control": "private, no-store",
        },
    )


def _respond_now(
    stores: AudioResourceStores, operation: ResourceOperation, observed: bool, final: bool
) -> Response | None:
    """Answer from current ledger state, or None to keep waiting.

    Unreadable custody is 503 and a concurrent settlement conflict is 409; neither
    releases capacity or starts replacement work.
    """
    try:
        current = stores.ledger.get(operation.owner, operation.operation_id)
        if current.status in {"started", "succeeded"}:
            completed = _completed(stores, current)
            if completed is not None:
                return completed
        elif current.status == "released":
            return _released(stores, current, observed)
        return _accepted(stores, current) if final else None
    except PHISealError as exc:
        raise HTTPException(503, "Audio result custody is unavailable") from exc
    except ResourceConflict as exc:
        raise HTTPException(409, str(exc)) from exc


def render_wait_seconds() -> int:
    """Read the configured response wait, refusing invalid configuration before admission."""
    try:
        return audio_render_wait_seconds()
    except ValueError as exc:
        raise HTTPException(503, "Audio render queue configuration is invalid") from exc


async def respond_to_operation(
    stores: AudioResourceStores, operation: ResourceOperation, *, observed: bool, wait: int
) -> Response:
    """Wait for a queued or running render within the configured bound, then answer.

    Parameters
    ----------
    stores : AudioResourceStores
        Application stores holding the operation.
    operation : ResourceOperation
        Operation admitted or replayed by this request.
    observed : bool
        This request admitted or queued the work, so a failure recorded while it
        waited is reported with its original status instead of a replay conflict.
    wait : int
        Seconds to wait for completion before answering ``202 Accepted``.

    Returns
    -------
    Response
        HTTP response reflecting the render status at the end of the wait.
    """
    deadline = time.monotonic() + wait
    observed = observed or operation.status in {"reserved", "started"}
    while True:
        final = time.monotonic() >= deadline
        response = await anyio.to_thread.run_sync(
            partial(_respond_now, stores, operation, observed, final)
        )
        if response is not None:
            return response
        await wait_for_operation_change(
            stores.ledger.storage_path,
            operation.operation_id,
            min(_POLL_SECONDS, max(0.0, deadline - time.monotonic())),
        )


def _accounted(
    endpoint: Callable[..., Any], path: str
) -> Callable[..., Coroutine[Any, Any, Response]]:
    """Admit a generator request after FastAPI has validated its original arguments."""
    signature = inspect.signature(endpoint)
    hints = get_type_hints(endpoint, include_extras=True)
    model = hints.get("req")
    if not isinstance(model, type) or not issubclass(model, BaseModel):
        raise RuntimeError(f"Audio route {path} requires a validated request model")
    register_render_route(path, endpoint, model)

    @wraps(endpoint)
    async def wrapped(*args: Any, **kwargs: Any) -> Response:
        """Admit in a worker thread, then wait for the queued render without holding one."""
        # FastAPI binds both from the replaced signature: the Request and the validated model.
        request: Request = kwargs.pop("_resource_request")
        body: BaseModel = kwargs["req"]
        wait = render_wait_seconds()
        stores, operation, admitted = await anyio.to_thread.run_sync(partial(_admit, request, body))
        return await respond_to_operation(stores, operation, observed=admitted, wait=wait)

    parameters = [
        p.replace(annotation=hints.get(p.name, p.annotation)) for p in signature.parameters.values()
    ]
    parameters.append(
        inspect.Parameter("_resource_request", inspect.Parameter.KEYWORD_ONLY, annotation=Request)
    )
    wrapped.__dict__.update(
        __signature__=signature.replace(parameters=parameters, return_annotation=Response),
        __resource_accounted__=True,
    )
    return cast(Callable[..., Coroutine[Any, Any, Response]], wrapped)


class AudioResourceRoute(APIRoute):
    """Queue durable render work for POST generators, leaving catalogue reads unchanged."""

    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        """Preserve route metadata and avoid wrapping again when routers are included."""
        if "POST" in (kwargs.get("methods") or ()) and not getattr(
            endpoint, "__resource_accounted__", False
        ):
            endpoint = _accounted(endpoint, path)
        super().__init__(path, endpoint=endpoint, **kwargs)
