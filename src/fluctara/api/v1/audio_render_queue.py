# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio render queue lifecycle
"""Own audio resource stores and the render dispatcher for one application.

Queued requests are rendered by the original validated generator endpoints,
looked up by route path, so a queued render and a direct one share one code
path. The application lifespan resumes queued work at startup and stops new
claims at shutdown; without a lifespan (for example an unmanaged test client)
the stores open on first use and idle workers exit on their own.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ValidationError

from fluctara.billing.resource_dispatcher import RenderFactory, ResourceDispatcher
from fluctara.billing.resource_execution import Render
from fluctara.billing.resource_ledger import ResourceLedger, ResourceOperation
from fluctara.billing.resource_queue import RenderFailure, ResourceQueue
from fluctara.billing.resource_results import ResourceResults, ResourceStorageFull
from fluctara.config import audio_render_shutdown_seconds, audio_render_workers, billing_db_path
from fluctara.db.field_seal import PHISealError
from fluctara.logging import get_logger

logger = get_logger(__name__)

RENDER_REQUEST_SCHEMA = "audio-render.v1"
_IDLE_EXIT_SECONDS = 5.0
_open_lock = Lock()
_routes_lock = Lock()


class RenderRequestRefused(ValueError):
    """A stored request no longer names a supported route or valid parameters."""


@dataclass(frozen=True)
class AudioRenderRoute:
    """Original generator endpoint that may render a queued request."""

    path: str
    endpoint: Callable[..., Any]
    model: type[BaseModel]
    owner_parameter: str | None


@dataclass(frozen=True)
class AudioResourceStores:
    """Application-owned admission, custody, queue and dispatcher on one database."""

    ledger: ResourceLedger
    results: ResourceResults
    queue: ResourceQueue
    dispatcher: ResourceDispatcher

    def close(self) -> None:
        """Close every store; call only after the dispatcher has stopped."""
        for store in (self.queue, self.results, self.ledger):
            store.close()


_routes: dict[str, AudioRenderRoute] = {}


def register_render_route(path: str, endpoint: Callable[..., Any], model: type[BaseModel]) -> None:
    """Record the generator that renders queued requests for one POST path.

    Parameters
    ----------
    path : str
        Full route path used in the canonical request.
    endpoint : callable
        Original, unwrapped generator taking ``req`` and optionally ``user_id``.
    model : type of BaseModel
        Validated body model of ``req``.

    Raises
    ------
    RuntimeError
        The endpoint needs parameters a queued render cannot reproduce, or the
        path is already registered to a different generator.
    """
    names = set(inspect.signature(endpoint).parameters)
    unsupported = names - {"req", "user_id"}
    if "req" not in names or unsupported:
        raise RuntimeError(f"Queued audio route {path} has unsupported parameters")
    route = AudioRenderRoute(path, endpoint, model, "user_id" if "user_id" in names else None)
    with _routes_lock:
        existing = _routes.get(path)
        if existing is not None and existing.endpoint is not endpoint:
            raise RuntimeError(f"Queued audio route {path} is registered twice")
        _routes[path] = route


def minimum_pcm_bytes(path: str, body: BaseModel) -> int:
    """Bound retained PCM for current WAV and uncompressed ZIP route contracts."""
    values = body.model_dump()
    if path.endswith("/soundscape-library/build"):
        frames = int(values["duration_seconds"] * values["sample_rate_hz"])
        return frames * (2 + 3 + 4)  # Mono 16-, 24- and 32-bit variants.
    frames = int(values["duration_s"] * values["sample_rate"])
    channels = 1 if path.endswith("/generative") else 2
    if path.endswith("/environmental-mix"):
        channels = 6  # Carrier, environment and composite, all stereo.
    elif path.endswith("/multichannel"):
        channels = sum(
            2 if carrier.get("type") == "binaural" else 1
            for carrier in values["carriers"]
            if carrier.get("type") in {"binaural", "isochronic"}
        )
    return frames * channels * (int(values["bit_depth"]) // 8)


def _route(request: dict[str, Any]) -> tuple[AudioRenderRoute, BaseModel]:
    """Resolve and revalidate a stored request against its current generator contract."""
    importlib.import_module("fluctara.api.v1.audio")  # Registers the generator routes.
    if set(request) != {"schema", "path", "body"} or request["schema"] != RENDER_REQUEST_SCHEMA:
        raise RenderRequestRefused("Queued audio request has an unsupported format")
    with _routes_lock:
        route = _routes.get(request["path"]) if isinstance(request["path"], str) else None
    if route is None:
        raise RenderRequestRefused("Queued audio request names an unavailable generator")
    try:
        body = route.model.model_validate(request["body"])
    except ValidationError as exc:
        raise RenderRequestRefused("Queued audio parameters are no longer valid") from exc
    return route, body


def render_factory(results: ResourceResults) -> RenderFactory:
    """Build the dispatcher's renderer bound to this application's result custody."""

    def build(operation: ResourceOperation, request: dict[str, Any]) -> Render:
        """Return the original generator call for a verified queued request."""

        def render() -> tuple[bytes, str, dict[str, str]]:
            """Refuse impossible PCM custody, then call the admitted native generator."""
            route, body = _route(request)
            results.ensure_capacity(minimum_pcm_bytes(route.path, body))
            arguments: dict[str, Any] = {"req": body}
            if route.owner_parameter is not None:
                arguments[route.owner_parameter] = operation.owner
            value = route.endpoint(**arguments)
            if inspect.iscoroutine(value):
                value = asyncio.run(value)
            if not isinstance(value, Response) or value.status_code != 200 or not value.media_type:
                raise RuntimeError("Audio generator did not return a complete successful response")
            headers = {
                key: header
                for key, header in value.headers.items()
                if key not in {"content-type", "content-length"}
            }
            return bytes(value.body), value.media_type, headers

        return render

    return build


def render_failure(exc: BaseException) -> RenderFailure:
    """Translate a confirmed render failure into the reason its request receives."""
    if isinstance(exc, HTTPException) and isinstance(exc.detail, str | dict):
        try:
            return RenderFailure(exc.status_code, exc.detail)
        except ValueError:
            return RenderFailure(exc.status_code, "Audio generation failed")
    if isinstance(exc, ResourceStorageFull):
        return RenderFailure(503, "Audio result storage capacity is exhausted")
    if isinstance(exc, RenderRequestRefused):
        return RenderFailure(422, str(exc))
    if isinstance(exc, PHISealError):
        return RenderFailure(503, "Audio result custody is unavailable")
    return RenderFailure(500, "Audio generation failed")


def open_resource_stores(app: FastAPI) -> AudioResourceStores:
    """Return the application's stores, opening them and starting workers once.

    Raises
    ------
    ResourceSchemaError
        Existing resource custody needs a compatible release.
    ValueError
        Render worker configuration is invalid.
    """
    with _open_lock:
        stores: AudioResourceStores | None = getattr(app.state, "resource_stores", None)
        if stores is not None:
            return stores
        workers = audio_render_workers()
        path = billing_db_path()
        opened: list[ResourceLedger | ResourceResults | ResourceQueue] = []
        try:
            ledger = ResourceLedger(path)
            opened.append(ledger)
            results = ResourceResults(path)
            opened.append(results)
            queue = ResourceQueue(path)
            opened.append(queue)
        except BaseException:
            for store in reversed(opened):
                store.close()
            raise
        managed = bool(getattr(app.state, "render_queue_lifespan", False))
        dispatcher = ResourceDispatcher(
            ledger,
            results,
            queue,
            renderer=render_factory(results),
            failure=render_failure,
            workers=workers,
            idle_exit_seconds=None if managed else _IDLE_EXIT_SECONDS,
        )
        stores = AudioResourceStores(ledger, results, queue, dispatcher)
        app.state.resource_stores = stores
        dispatcher.start()
        return stores


def resume_render_queue(app: FastAPI) -> None:
    """Start workers at application startup when earlier queue custody exists.

    A missing billing database or one without queue custody cannot hold queued
    work, so nothing is opened and no file is created. Failures are logged and
    leave other routes serving; audio requests then report the storage error.
    """
    app.state.render_queue_lifespan = True
    try:
        path = billing_db_path()
        if path == ":memory:" or not Path(path).is_file():
            return
        probe = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
        try:
            present = probe.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='resource_queue'"
            ).fetchone()
        finally:
            probe.close()
        if present:
            open_resource_stores(app)
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        logger.error("render_queue_resume_failed", error=type(exc).__name__)


def stop_render_queue(app: FastAPI) -> None:
    """Stop new claims, wait for running renders and close stores when they finish.

    Queued and running custody is never released or deleted. When renders are
    still running after the configured wait, the stores stay open for them.
    """
    app.state.render_queue_lifespan = False
    stores: AudioResourceStores | None = getattr(app.state, "resource_stores", None)
    if stores is None:
        return
    try:
        timeout = audio_render_shutdown_seconds()
    except ValueError:
        timeout = 30
    if stores.dispatcher.stop(timeout):
        stores.close()
        del app.state.resource_stores
    else:
        logger.warning(
            "render_queue_shutdown_with_running_renders", workers=stores.dispatcher.workers
        )
