# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebSocket Redis Backplane
"""Cross-worker fan-out for WebSocket broadcasts via sharded Redis pub/sub.

A single uvicorn worker keeps its live sockets in process memory, so a
broadcast normally reaches only the clients connected to *that* worker. When
``FLUCTARA_REDIS_URL`` is configured, this backplane relays broadcasts across
workers:

- Global session events and per-user notifications travel on :data:`CHANNEL`.
- Room events (``room`` and ``room_view``) travel on per-room sharded channels
  ``f"{CHANNEL}:room:{room_id}"`` so workers only receive traffic for rooms that
  actually hold local sockets.
- When the Redis connection drops, the reader task reconnects with bounded
  exponential backoff and re-subscribes to the base channel plus every active
  room channel without losing subscriptions.

The redis dependency is optional: the module imports with or without the SDK
and :data:`HAS_REDIS` gates every runtime path, mirroring the telemetry and
device-adapter import-guard pattern.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import uuid
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fastapi import FastAPI

if TYPE_CHECKING:
    from redis import asyncio as aioredis
else:
    try:
        from redis import asyncio as aioredis
    except ImportError:
        aioredis = None

HAS_REDIS = aioredis is not None

logger = logging.getLogger(__name__)

#: Base pub/sub channel carrying global session and user broadcast envelopes.
CHANNEL = "fluctara:ws"

#: Initial reconnect delay (seconds) after a dropped Redis pub/sub connection.
DEFAULT_RECONNECT_INITIAL_S: float = 0.25

#: Maximum reconnect delay ceiling (seconds) for bounded exponential backoff.
DEFAULT_RECONNECT_MAX_S: float = 10.0

#: Envelope kinds mapped to the local fan-out they re-deliver through.
_KIND_USER = "user"
_KIND_ROOM = "room"
#: A room event each worker projects per member from the stored room; its payload is a
#: signal such as ``{"event": "evs", "sender_id": ...}`` and never carries a score.
_KIND_ROOM_VIEW = "room_view"

#: The worker's active backplane, set by the server lifespan when configured.
_active: WsBackplane | None = None


def room_channel(room_id: str, *, base_channel: str = CHANNEL) -> str:
    """Return the sharded Redis pub/sub channel name for ``room_id``."""
    return f"{base_channel}:room:{room_id}"


def _finite_number(text: str) -> float:
    """Refuse non-finite constants and exponents outside the range of a float."""
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("A broadcast must contain only finite numbers")
    return number


class WsBackplane:
    """Relay WebSocket broadcast envelopes between workers over sharded Redis channels."""

    def __init__(
        self,
        url: str,
        *,
        channel: str = CHANNEL,
        reconnect_initial_s: float = DEFAULT_RECONNECT_INITIAL_S,
        reconnect_max_s: float = DEFAULT_RECONNECT_MAX_S,
    ) -> None:
        """Validate backoff bounds and initialise disconnected backplane state.

        Parameters
        ----------
        url : str
            Redis connection URL (``redis://host:port/db``).
        channel : str
            Base pub/sub channel name shared by every worker of the deployment.
        reconnect_initial_s : float
            Initial delay in seconds before reconnecting after a dropped pub/sub stream.
        reconnect_max_s : float
            Maximum backoff delay in seconds during sustained Redis outages.

        Raises
        ------
        ValueError
            The reconnect intervals are non-finite or outside the allowed range.
        """
        if not math.isfinite(reconnect_initial_s) or reconnect_initial_s <= 0.0:
            raise ValueError("reconnect_initial_s must be a positive finite number")
        if not math.isfinite(reconnect_max_s) or reconnect_max_s < reconnect_initial_s:
            raise ValueError("reconnect_max_s must be finite and >= reconnect_initial_s")
        self._url = url
        self._channel = channel
        self._reconnect_initial_s = reconnect_initial_s
        self._reconnect_max_s = reconnect_max_s
        #: Distinguishes this worker's own envelopes from remote ones.
        self.origin = uuid.uuid4().hex
        #: Number of successful pub/sub reconnect recoveries since :meth:`start`.
        self.reconnect_count: int = 0
        self._client: Any | None = None
        self._pubsub: Any | None = None
        self._reader: asyncio.Task[None] | None = None
        self._room_channels: set[str] = set()
        self._lifecycle = asyncio.Lock()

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

    @property
    def subscribed_room_channels(self) -> frozenset[str]:
        """Return the set of per-room sharded channels currently tracked by this worker."""
        return frozenset(self._room_channels)

    def channel_for(self, kind: str, target: str | None) -> str:
        """Resolve the pub/sub channel for ``(kind, target)``."""
        if kind in (_KIND_ROOM, _KIND_ROOM_VIEW) and isinstance(target, str) and target:
            return room_channel(target, base_channel=self._channel)
        return self._channel

    async def _close_transport(self) -> None:
        """Close the active pub/sub and Redis client handles without raising."""
        for name, resource in (("pubsub", self._pubsub), ("client", self._client)):
            if resource is not None:
                try:
                    await resource.aclose()
                except Exception:
                    logger.debug("ws backplane: %s close failed", name, exc_info=True)
        self._pubsub = None
        self._client = None

    async def _connect_and_subscribe(self) -> None:
        """Open a fresh Redis client + pubsub and subscribe to base and active room channels."""
        client = aioredis.from_url(self._url)
        pubsub = client.pubsub()
        self._client = client
        self._pubsub = pubsub
        await pubsub.subscribe(self._channel, *sorted(self._room_channels))

    async def start(self) -> bool:
        """Start one reader per instance, even when several callers start it together.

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
        async with self._lifecycle:
            if self.running:
                return True
            async with contextlib.AsyncExitStack() as opening:
                opening.push_async_callback(self._close_transport)
                try:
                    await self._connect_and_subscribe()
                except Exception:
                    logger.exception("ws backplane: could not connect to redis")
                    return False
                self._reader = asyncio.create_task(self._read_loop())
                opening.pop_all()
            logger.info("ws backplane subscribed to %s (origin %s)", self._channel, self.origin)
            return True

    async def stop(self) -> None:
        """Stop reconnects, cancel the reader, and close the Redis resources."""
        async with self._lifecycle:
            if self._reader is not None:
                # The reader owns the retry loop. Cancel it even during backoff.
                self._reader.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await self._reader
                self._reader = None
            await self._close_transport()

    async def subscribe_room(self, room_id: str) -> None:
        """Track ``room_id`` and subscribe its sharded channel on the active pub/sub."""
        if not room_id:
            return
        ch = room_channel(room_id, base_channel=self._channel)
        is_new = ch not in self._room_channels
        self._room_channels.add(ch)
        if is_new and self._pubsub is not None:
            try:
                await self._pubsub.subscribe(ch)
            except Exception:
                logger.warning("ws backplane: failed to subscribe %s", ch, exc_info=True)

    async def unsubscribe_room(self, room_id: str) -> None:
        """Stop tracking ``room_id`` and unsubscribe its sharded channel when present."""
        if not room_id:
            return
        ch = room_channel(room_id, base_channel=self._channel)
        was_present = ch in self._room_channels
        self._room_channels.discard(ch)
        if was_present and self._pubsub is not None:
            try:
                await self._pubsub.unsubscribe(ch)
            except Exception:
                logger.warning("ws backplane: failed to unsubscribe %s", ch, exc_info=True)

    async def publish(
        self,
        kind: str,
        target: str | None,
        payload: dict[str, Any],
        *,
        exclude: str | None = None,
    ) -> None:
        """Publish one broadcast envelope to the appropriate sharded or base channel."""
        client = self._client
        if client is None:
            return
        envelope = {
            "origin": self.origin,
            "kind": kind,
            "target": target,
            "exclude": exclude,
            "payload": payload,
        }
        channel = self.channel_for(kind, target)
        try:
            await client.publish(channel, json.dumps(envelope, allow_nan=False))
        except Exception:
            logger.exception("ws backplane: publish failed")

    async def _reconnect(self) -> None:
        """Reconnect with bounded exponential backoff until stopped or connected."""
        delay = self._reconnect_initial_s
        while True:
            await self._close_transport()
            await asyncio.sleep(delay)
            try:
                await self._connect_and_subscribe()
            except Exception:
                logger.warning(
                    "ws backplane: reconnect failed; retrying in %.2fs",
                    min(delay * 2.0, self._reconnect_max_s),
                    exc_info=True,
                )
                delay = min(delay * 2.0, self._reconnect_max_s)
                continue
            self.reconnect_count += 1
            logger.info(
                "ws backplane reconnected (attempt #%d, channels=%d)",
                self.reconnect_count,
                1 + len(self._room_channels),
            )
            return

    async def _read_loop(self) -> None:
        """Deliver remote envelopes to local fan-outs, reconnecting on transport drops."""
        while True:
            pubsub = self._pubsub
            assert pubsub is not None
            try:
                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    await self._handle_raw(message.get("data"))
            except Exception:
                logger.warning(
                    "ws backplane: pubsub stream interrupted; reconnecting", exc_info=True
                )
            await self._reconnect()

    async def _handle_raw(self, raw: object) -> None:
        """Decode one pub/sub payload and dispatch it; never raise."""
        try:
            if isinstance(raw, bytes):
                raw = raw.decode()
            envelope = json.loads(
                str(raw), parse_float=_finite_number, parse_constant=_finite_number
            )
        except ValueError, UnicodeDecodeError:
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
    if kind == _KIND_USER:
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


async def subscribe_room(room_id: str) -> None:
    """Subscribe to ``room_id``'s sharded channel on the active backplane if configured."""
    backplane = _active
    if backplane is not None:
        await backplane.subscribe_room(room_id)


async def unsubscribe_room(room_id: str) -> None:
    """Unsubscribe from ``room_id``'s sharded channel on the active backplane if configured."""
    backplane = _active
    if backplane is not None:
        await backplane.unsubscribe_room(room_id)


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
    url : str
        The configured ``FLUCTARA_REDIS_URL``.

    Returns
    -------
    Any
        An async context manager suitable for ``FastAPI(lifespan=...)`` that
        starts the backplane on startup and stops it on shutdown. A failed
        start leaves broadcasts in-process (degraded, never fatal).
    """

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Expose a started backplane until shutdown and stop it even after a degraded start."""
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
