# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Outgoing frames of one socket
"""The bounded queue and the single writer of a socket that several senders reach.

A group session and the notifications of an account deliver one frame to many sockets. Each
socket has a mailbox of its own, so none of them waits for another one's network.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections import deque
from collections.abc import Callable
from typing import Any, Protocol, runtime_checkable

from fastapi import WebSocket

#: Maximum queued outbound frames per connected WebSocket before drop-oldest applies.
DEFAULT_SEND_QUEUE_MAXSIZE: int = 64

#: Per-frame write timeout (seconds) on the background WebSocket writer task.
DEFAULT_SEND_TIMEOUT_S: float = 5.0

_dropped_messages_total: int = 0


def dropped_messages_total() -> int:
    """Return the cumulative count of oldest queued WebSocket frames dropped under backpressure."""
    return _dropped_messages_total


def reset_dropped_messages_total() -> None:
    """Reset the cumulative dropped-frame counter (used by isolated tests)."""
    global _dropped_messages_total
    _dropped_messages_total = 0


@runtime_checkable
class TextSender(Protocol):
    """WebSocket interface :class:`ClientMailbox` writes through: serialised JSON text."""

    async def send_text(self, data: str, /) -> None:
        """Send one serialised JSON text frame."""
        ...


@runtime_checkable
class JsonSender(Protocol):
    """Socket interface that takes JSON objects; used only when text frames are absent."""

    async def send_json(self, data: dict[str, Any], /) -> None:
        """Send one JSON object."""
        ...


def encode_frame(payload: dict[str, Any]) -> str:
    """Serialise one outbound JSON frame compactly for wire delivery."""
    return json.dumps(payload, separators=(",", ":"), allow_nan=False)


class ClientMailbox:
    """Bounded per-connection WebSocket send queue with drop-oldest isolation.

    The socket is written exclusively by one background writer task draining a
    bounded :class:`collections.deque`, so a slow or stalled client never blocks
    fan-out to the others and cannot interleave concurrent writes. A room or an
    account has several of them. Broadcasts pre-serialise the JSON frame
    once and enqueue the text string directly; outbound writes are bounded with
    :func:`asyncio.timeout` so each frame incurs zero wrapper-task allocation.
    """

    __slots__ = (
        "left_room",
        "ws",
        "_buf",
        "_closed",
        "_closing",
        "_direct",
        "_maxsize",
        "_on_dead",
        "_on_drop",
        "_send_json",
        "_send_text",
        "_send_timeout_s",
        "_task",
        "_waiter",
    )

    def __init__(
        self,
        ws: TextSender | JsonSender,
        *,
        maxsize: int = DEFAULT_SEND_QUEUE_MAXSIZE,
        send_timeout_s: float = DEFAULT_SEND_TIMEOUT_S,
        on_dead: Callable[[], None],
        on_drop: Callable[[], None] | None = None,
    ) -> None:
        """Initialise the bounded outbound buffer without starting the writer task.

        ``on_drop`` runs once for every queued frame discarded by drop-oldest, so the
        caller can record the backpressure event (for example in the metrics registry).
        """
        self.ws = ws
        # Chosen once: a socket with text frames writes them, any other sends JSON objects.
        self._send_text = ws.send_text if isinstance(ws, TextSender) else None
        self._send_json = ws.send_json if isinstance(ws, JsonSender) else None
        self._maxsize = maxsize
        self._send_timeout_s = send_timeout_s
        self._on_dead = on_dead
        self._on_drop = on_drop
        self._direct: deque[str] = deque()
        self._buf: deque[str] = deque()
        self._waiter: asyncio.Future[None] | None = None
        self._closed = False
        self._closing = False
        self.left_room = False
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Start the background writer task for this connection."""
        self._task = asyncio.create_task(self._writer_loop())

    def _wake_writer(self) -> None:
        """Resume a waiting writer once, leaving an active writer to drain its queues."""
        waiter = self._waiter
        if waiter is not None and not waiter.done():
            self._waiter = None
            waiter.set_result(None)

    def enqueue_text(self, encoded: str) -> bool:
        """Enqueue one pre-serialised broadcast frame without blocking; drops oldest when full."""
        global _dropped_messages_total
        if self._closed or self._closing:
            return False
        if len(self._buf) >= self._maxsize:
            self._buf.popleft()
            _dropped_messages_total += 1
            if self._on_drop is not None:
                self._on_drop()
        self._buf.append(encoded)
        self._wake_writer()
        return True

    def send_direct(self, payload: dict[str, Any]) -> None:
        """Enqueue a direct reply on the priority lane exempt from broadcast drop-oldest."""
        if self._closed or self._closing:
            return
        self._direct.append(encode_frame(payload))
        self._wake_writer()

    async def _send_raw(self, encoded: str) -> None:
        """Send the encoded frame as text or decode it for a JSON-only socket."""
        if self._send_text is not None:
            await self._send_text(encoded)
        elif self._send_json is not None:
            await self._send_json(json.loads(encoded))
        else:
            raise TypeError("the socket has neither send_text nor send_json")

    async def _writer_loop(self) -> None:
        """Drain priority direct replies and queued room frames sequentially."""
        loop = asyncio.get_running_loop()
        try:
            while True:
                while self._direct or self._buf:
                    encoded = self._direct.popleft() if self._direct else self._buf.popleft()
                    try:
                        async with asyncio.timeout(self._send_timeout_s):
                            await self._send_raw(encoded)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        self._closed = True
                        self._direct.clear()
                        self._buf.clear()
                        self._on_dead()
                        return
                if self._closing:
                    self._closed = True
                    return
                waiter = loop.create_future()
                self._waiter = waiter
                await waiter
        except asyncio.CancelledError:
            self._closed = True
            self._waiter = None
            raise

    async def close(self, *, drain_timeout_s: float = 0.25) -> None:
        """Flush pending direct replies briefly, then stop the background writer task cleanly."""
        self._closing = True
        self._buf.clear()
        self._wake_writer()
        task = self._task
        self._task = None
        if task is not None and not task.done():
            if self._direct:
                with contextlib.suppress(TimeoutError, Exception):
                    async with asyncio.timeout(drain_timeout_s):
                        await asyncio.shield(task)
            self._closed = True
            self._waiter = None
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        else:
            self._closed = True
            self._waiter = None


def metrics_drop_observer(ws: WebSocket, endpoint: str) -> Callable[[], None] | None:
    """Return a callback counting one dropped frame of ``endpoint`` in the app's metrics registry.

    The registry exists on ``app.state.metrics`` only when ``/metrics`` is enabled;
    without it the mailbox keeps only the process-local total.
    """
    registry = getattr(ws.app.state, "metrics", None)
    if registry is None:
        return None

    def _record_drop() -> None:
        """Count a discarded broadcast against the path of the socket."""
        registry.inc_ws_dropped_messages(endpoint)

    return _record_drop
