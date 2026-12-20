# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable export units for deliverable exports
"""Charge the ``exports`` unit only for exports that deliver an artefact, and only on success.

Owner decision 2026-09-13: a data subject's own personal-data export never consumes a sold
unit, and reads never count; the export allowance applies to deliverable research and report
exports. Those routes are marked with :func:`charges_export_unit`. Each call reserves one unit
in the durable :class:`~fluctara.billing.resource_ledger.ResourceLedger` under the account's
current tier and technical window before the handler runs, settles it with the digest of
the delivered body when the handler succeeds, and releases it when the handler fails, so a
refused or failed export costs nothing. The former per-process request counters charged
every request, including reads and failures, reset on restart, and never matched the
personal-data export route at all.

Calls carry no idempotency key, so an uncertain retry of a successful export is a second
export and a second unit.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import sqlite3
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial, wraps
from typing import Any, ParamSpec, TypeVar, cast

import anyio
from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder
from starlette.responses import Response

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.listening import resolve_listening_policy
from fluctara.billing.resource_ledger import (
    ResourceCapacityExceeded,
    ResourceIntent,
    ResourceLedger,
)
from fluctara.billing.resource_schema import ResourceSchemaError
from fluctara.config import billing_db_path
from fluctara.middleware.quota_manager import RESOURCE_QUOTAS

EXPORT_RESOURCE = "exports"
EXPORT_POLICY = "export-units.v1"

P = ParamSpec("P")
R = TypeVar("R")


@dataclass(frozen=True)
class ExportAdmission:
    """One reserved and started export unit.

    Attributes
    ----------
    ledger : ResourceLedger
        A connection to the durable resource ledger, closed when the unit settles or is released.
    owner : str
        Authenticated account charged for the unit.
    operation_id : str
        Ledger operation holding the unit.
    worker : str
        Settlement token returned when the operation was started.
    route : str
        Route template the unit was charged for.
    """

    ledger: ResourceLedger
    owner: str
    operation_id: str
    worker: str
    route: str


def admit_export(request: Request, route: str) -> ExportAdmission:
    """Reserve and start one export unit for the authenticated caller.

    Parameters
    ----------
    request : Request
        Incoming request; authentication has already run.
    route : str
        Route template of the charged export.

    Returns
    -------
    ExportAdmission
        The started operation to settle or release.

    Raises
    ------
    BaseException
        Propagate a failure during export admission after cleanup.
    HTTPException
        401 without authentication, 503 when rights or storage cannot be verified, 429 with
        ``Retry-After`` when the window's allowance is used up.
    """
    owner = get_current_user_id(request)
    policy = resolve_listening_policy(request, owner)
    try:
        ledger = ResourceLedger(billing_db_path())
    except (ResourceSchemaError, sqlite3.Error, OSError) as exc:
        raise HTTPException(503, "Export accounting storage is unavailable") from exc
    try:
        return _reserve(ledger, owner, policy.tier, route)
    except BaseException:
        ledger.close()
        raise


def _reserve(ledger: ResourceLedger, owner: str, tier: str, route: str) -> ExportAdmission:
    """Reserve and start the unit on an open ledger connection."""
    now = int(time.time())
    start, end = ledger.technical_window(owner, now=now)
    intent = uuid.uuid4().hex
    try:
        operation = ledger.reserve(
            ResourceIntent(
                owner,
                intent,
                EXPORT_RESOURCE,
                hashlib.sha256(f"{route}\n{intent}".encode()).hexdigest(),
                EXPORT_POLICY,
                tier,
                start,
                end,
                RESOURCE_QUOTAS[tier.lower()][EXPORT_RESOURCE],
            ),
            now=now,
        )
    except ResourceCapacityExceeded as exc:
        raise HTTPException(429, str(exc), headers={"Retry-After": str(max(1, end - now))}) from exc
    worker = ledger.start(owner, operation.operation_id)
    # Invariant: the intent is a fresh random id, so reserve created this operation in the
    # reserved state, and export operations are never queued for a render worker to claim.
    if worker is None:
        raise HTTPException(409, "Export unit could not be started")
    return ExportAdmission(ledger, owner, operation.operation_id, worker, route)


def settle_export(admission: ExportAdmission, result: object) -> None:
    """Settle a delivered export, or release its unit when the handler answered an error.

    Parameters
    ----------
    admission : ExportAdmission
        The unit reserved for this call.
    result : object
        The handler's return value: a response, or a JSON-encodable body.

    """
    if isinstance(result, Response) and result.status_code >= 400:
        release_export(admission)
        return
    try:
        if isinstance(result, Response):
            body = bytes(result.body)
        else:
            encoded = json.dumps(jsonable_encoder(result), sort_keys=True, separators=(",", ":"))
            body = encoded.encode()
        admission.ledger.finish(
            admission.owner,
            admission.operation_id,
            admission.worker,
            artifact=f"export:{admission.route}:{admission.operation_id}",
            sha256=hashlib.sha256(body).hexdigest(),
        )
    finally:
        admission.ledger.close()


def release_export(admission: ExportAdmission) -> None:
    """Return the unit of an export whose handler produced no deliverable.

    Export operations never enter the render queue and publish no retained result, and only
    this call holds the settlement token, so the release cannot conflict; were it to, the
    error surfaces rather than hiding a charged unit.
    """
    try:
        admission.ledger.release(admission.owner, admission.operation_id, worker=admission.worker)
    finally:
        admission.ledger.close()


def charges_export_unit(route: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Charge one export unit for each successful call of a deliverable export endpoint.

    Parameters
    ----------
    route : str
        Route template, recorded with the settled unit.

    Returns
    -------
    Callable[[Callable[P, R]], Callable[P, R]]
        Decorator for a sync or async FastAPI endpoint. The wrapper adds the request to the
        endpoint's signature, so FastAPI still validates and injects the original parameters.
    """

    def decorate(endpoint: Callable[P, R]) -> Callable[P, R]:
        signature = inspect.signature(endpoint)
        parameters = [
            *signature.parameters.values(),
            inspect.Parameter(
                "_export_request", inspect.Parameter.KEYWORD_ONLY, annotation=Request
            ),
        ]

        if inspect.iscoroutinefunction(endpoint):

            @wraps(endpoint)
            async def charged_async(*args: Any, **kwargs: Any) -> Any:
                """Reserve in a worker thread, await the endpoint, then settle or release."""
                request: Request = kwargs.pop("_export_request")
                admission = await anyio.to_thread.run_sync(partial(admit_export, request, route))
                try:
                    result = await endpoint(*args, **kwargs)
                except BaseException:
                    await anyio.to_thread.run_sync(partial(release_export, admission))
                    raise
                await anyio.to_thread.run_sync(partial(settle_export, admission, result))
                return result

            wrapped: Callable[..., Any] = charged_async
        else:

            @wraps(endpoint)
            def charged(*args: Any, **kwargs: Any) -> Any:
                """Reserve, run the endpoint, then settle or release in the same thread."""
                request: Request = kwargs.pop("_export_request")
                admission = admit_export(request, route)
                try:
                    result = endpoint(*args, **kwargs)
                except BaseException:
                    release_export(admission)
                    raise
                settle_export(admission, result)
                return result

            wrapped = charged
        wrapped.__dict__["__signature__"] = signature.replace(parameters=parameters)
        return cast(Callable[P, R], wrapped)

    return decorate
