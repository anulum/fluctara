# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Files served against a listening admission
"""Serve a file and tell its listening admission how much of it goes out.

A listener may give a prepared session back when it did not start. Without this record a whole
recording could be fetched and the place still be given back.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from pathlib import Path

from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from starlette.types import Message, Receive, Scope, Send

STEPS = 20
"""A file is recorded in steps of at least a twentieth, each before its bytes are sent.

A step may run ahead of a transfer that breaks off. Recorded afterwards, parallel requests
could together fetch a file before the first of them was counted.
"""
DISCONNECT_GRACE_S = 5.0
"""How long a cancelled response waits for its client to leave before the server closes it."""


class _CancelledError(Exception):
    """The admission was cancelled while its file was being sent."""


class AdmittedFileResponse(FileResponse):
    """A file response, with Range support, that records each part before it is sent."""

    #: Several ranges in one request get the whole file, as HTTP allows: the lines between the
    #: parts of such an answer would count as audio. Players ask for one range at a time.
    max_ranges = 1

    def __init__(
        self, path: Path, *, serve: Callable[[int, int], bool | None], media_type: str
    ) -> None:
        """Prepare the file at ``path``.

        Parameters
        ----------
        path : Path
            Complete file to serve.
        serve : Callable[[int, int], bool | None]
            Records the next bytes of a file of the given size. Returns whether the record
            needs no more, or ``None`` when nothing more may be served.
        media_type : str
            Content type of the file.
        """
        super().__init__(str(path), media_type=media_type)
        self._size = path.stat().st_size
        self._serve = serve

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Send the response; stop it when the admission is cancelled meanwhile."""
        left = self._size
        ahead = 0  # recorded already, not sent yet
        settled = False

        async def recording(message: Message) -> None:
            nonlocal left, ahead, settled
            if message["type"] == "http.response.start":
                left = int(dict(message["headers"])[b"content-length"])
                # A refusal, such as a range beyond the end, carries words and no audio.
                settled = message["status"] >= 400
            size = len(message.get("body", b""))
            if size > ahead and not settled:
                step = min(max(size - ahead, self._size // STEPS), left - ahead)
                used = await run_in_threadpool(self._serve, step, self._size)
                if used is None:
                    raise _CancelledError
                settled = used
                ahead += step
            ahead -= size
            left -= size
            await send(message)

        # The body has to pass through here, so the server may not send the file by its path.
        extensions = {
            name: value
            for name, value in scope.get("extensions", {}).items()
            if name != "http.response.pathsend"
        }
        try:
            await super().__call__({**scope, "extensions": extensions}, receive, recording)
        except _CancelledError:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(DISCONNECT_GRACE_S):
                    while (await receive())["type"] != "http.disconnect":
                        pass
