# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebSocket Redis Backplane
"""Cross-worker fan-out for WebSocket broadcasts via Redis pub/sub.

A single uvicorn worker keeps its live sockets in process memory, so a
broadcast normally reaches only the clients connected to *that* worker. When
``FLUCTARA_REDIS_URL`` is configured, this backplane relays every broadcast
through one Redis pub/sub channel: the originating worker publishes an
envelope after its local fan-out, every other worker's subscriber task
receives it and re-delivers to its own local sockets, and the originating
worker recognises its own ``origin`` id and skips re-delivery. Without the
URL (the default, and every test) nothing here runs and broadcasts stay
in-process exactly as before.

The redis dependency is optional: the module imports with or without the SDK
and :data:`HAS_REDIS` gates every runtime path, mirroring the telemetry and
device-adapter import-guard pattern.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

try:
    from redis import asyncio as aioredis

    HAS_REDIS = True
except ImportError:
    HAS_REDIS = False

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fastapi import FastAPI

logger = logging.getLogger(__name__)

#: Single pub/sub channel carrying every WebSocket broadcast envelope.
CHANNEL = "fluctara:ws"

#: Envelope kinds mapped to the local fan-out they re-deliver through.
_KIND_SESSIONS = "sessions"
_KIND_USER = "user"
_KIND_ROOM = "room"
#: A room event each worker projects per member from the stored room; its payload is a
#: signal such as ``{"event": "evs", "sender_id": ...}`` and never carries a score.
_KIND_ROOM_VIEW = "room_view"

#: The worker's active backplane, set by the server lifespan when configured.
_active: WsBackplane | None = None


class WsBackplane:
    """Relay WebSocket broadcast envelopes between workers over Redis.

    Parameters
    ----------
    url:
        Redis connection URL (``redis://host:port/db``).
    channel:
        Pub/sub channel name shared by every worker of the deployment.
    """

    def __init__(self, url: str, *, channel: str = CHANNEL) -> None:
        self._url = url
        self._channel = channel
        #: Distinguishes this worker's own envelopes from remote ones.
        self.origin = uuid.uuid4().hex
        self._client: Any | None = None
        self._pubsub: Any | None = None
        self._reader: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        """Return whether the subscriber task is live."""
        return self._reader is not None and not self._reader.done()

    async def ready(self) -> bool:
        """Report a live subscription whose Redis connection answers PING."""
        client = self._client
        if not self.running or client is None:
            return False
        try:
            async with asyncio.timeout(2.0):
                return bool(await client.ping())
        except Exception:
            return False

    async def start(self) -> bool:
        """Connect, subscribe, and spawn the reader task.

        Returns
        -------
        bool
            ``True`` when the subscriber is running; ``False`` when the redis
            SDK is absent or the connection failed (the app then serves with
            in-process broadcasts only — degraded, never broken).
        """
        if not HAS_REDIS:
            logger.warning("FLUCTARA_REDIS_URL set but the redis package is not installed")
            return False
        try:
            self._client = aioredis.from_url(self._url)
            self._pubsub = self._client.pubsub()
            await self._pubsub.subscribe(self._channel)
        except Exception:
            logger.exception("ws backplane: could not connect to redis")
            await self.stop()
            return False
        self._reader = asyncio.ensure_future(self._read_loop())
        logger.info("ws backplane subscribed to %s (origin %s)", self._channel, self.origin)
        return True

    async def stop(self) -> None:
        """Cancel the reader and close the Redis resources."""
        if self._reader is not None:
            self._reader.cancel()
            # Teardown must not raise: cancellation is the expected path and a
            # reader that died on a broken connection was already logged.
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reader
            self._reader = None
        if self._pubsub is not None:
            try:
                await self._pubsub.aclose()
            except Exception:
                logger.debug("ws backplane: pubsub close failed", exc_info=True)
            self._pubsub = None
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:
                logger.debug("ws backplane: client close failed", exc_info=True)
            self._client = None

    async def publish(
        self,
        kind: str,
        target: str | None,
        payload: dict[str, Any],
        *,
        exclude: str | None = None,
    ) -> None:
        """Publish one broadcast envelope for the other workers.

        Parameters
        ----------
        kind:
            Fan-out family — ``"sessions"``, ``"user"``, or ``"room"``.
        target:
            The user id or room id the payload addresses; ``None`` for the
            global sessions stream.
        payload:
            The JSON-serialisable message the remote workers re-deliver.
        exclude:
            Room-broadcast user id to skip on re-delivery (mirrors the local
            fan-out's ``exclude``).
        """
        if self._client is None:
            return
        envelope = {
            "origin": self.origin,
            "kind": kind,
            "target": target,
            "exclude": exclude,
            "payload": payload,
        }
        try:
            await self._client.publish(self._channel, json.dumps(envelope))
        except Exception:
            logger.exception("ws backplane: publish failed")

    async def _read_loop(self) -> None:
        """Deliver remote envelopes to the local fan-outs until cancelled."""
        assert self._pubsub is not None
        async for message in self._pubsub.listen():
            if message.get("type") != "message":
                continue
            await self._handle_raw(message.get("data"))

    async def _handle_raw(self, raw: object) -> None:
        """Decode one pub/sub payload and dispatch it; never raise."""
        try:
            if isinstance(raw, bytes):
                raw = raw.decode()
            envelope = json.loads(str(raw))
        except (ValueError, UnicodeDecodeError):
            logger.warning("ws backplane: discarding undecodable envelope")
            return
        if not isinstance(envelope, dict) or envelope.get("origin") == self.origin:
            return
        await _deliver_local(envelope)


async def _deliver_local(envelope: dict[str, Any]) -> None:
    """Re-deliver a remote envelope through this worker's local fan-out.

    Imports are local so the backplane module stays import-light and free of
    circular imports (the ws modules import :func:`publish` from here).
    """
    kind = envelope.get("kind")
    payload = envelope.get("payload")
    if not isinstance(payload, dict):
        return
    if kind == _KIND_SESSIONS:
        from fluctara.ws.sessions import _local_broadcast

        await _local_broadcast(payload)
    elif kind == _KIND_USER:
        target = envelope.get("target")
        if isinstance(target, str):
            from fluctara.ws.notifications import _local_broadcast_to_user

            await _local_broadcast_to_user(target, payload)
    elif kind == _KIND_ROOM:
        target = envelope.get("target")
        exclude = envelope.get("exclude")
        if isinstance(target, str):
            from fluctara.ws.group_session import _local_broadcast_room

            await _local_broadcast_room(
                target, payload, exclude=exclude if isinstance(exclude, str) else None
            )
    elif kind == _KIND_ROOM_VIEW:
        target = envelope.get("target")
        if isinstance(target, str):
            from fluctara.ws.group_session import _project_room

            await _project_room(target, payload)
    else:
        logger.warning("ws backplane: unknown envelope kind %r", kind)


def active() -> WsBackplane | None:
    """Return the worker's active backplane, or ``None`` when not configured."""
    return _active


async def publish(
    kind: str,
    target: str | None,
    payload: dict[str, Any],
    *,
    exclude: str | None = None,
) -> None:
    """Publish through the active backplane; a no-op when none is active."""
    backplane = _active
    if backplane is not None:
        await backplane.publish(kind, target, payload, exclude=exclude)


def make_lifespan(url: str) -> Any:
    """Build the FastAPI lifespan that runs the backplane for this worker.

    Parameters
    ----------
    url:
        The configured ``FLUCTARA_REDIS_URL``.

    Returns
    -------
    Any
        An async context manager suitable for ``FastAPI(lifespan=...)`` that
        starts the backplane on startup and stops it on shutdown. A failed
        start leaves broadcasts in-process (degraded, logged, never fatal).
    """

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
        global _active
        backplane = WsBackplane(url)
        if await backplane.start():
            _active = backplane
            app.state.ws_backplane = backplane
        try:
            yield
        finally:
            if _active is backplane:
                _active = None
            if getattr(app.state, "ws_backplane", None) is backplane:
                del app.state.ws_backplane
            await backplane.stop()

    return _lifespan
