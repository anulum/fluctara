# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device cloud requests over loopback
"""Observe requests at a real HTTP server bound to a private, ephemeral loopback port."""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fluctara.devices.wearables.terra import TerraClient

if TYPE_CHECKING:
    from fluctara.devices.oauth import OAuthClient


@dataclass(frozen=True, slots=True)
class CloudRequest:
    """What the server received, with lowercase header names and the original body."""

    method: str
    path: str
    query: dict[str, str]
    headers: dict[str, str]
    body: bytes


def configured_client[T](factory: Callable[[], T], **settings: str) -> T:
    """Construct a client with sample settings and restore the environment before any await."""
    previous = {key: os.environ.get(key) for key in settings}
    try:
        os.environ.update(settings)
        return factory()
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def terra_client(base: str) -> TerraClient:
    """Read sample Terra settings and send requests only to the local server."""
    client = configured_client(TerraClient, TERRA_API_KEY="k-secret", TERRA_DEV_ID="d-ident")
    client.API_BASE = base
    return client


def authorise(client: OAuthClient, base: str, token: str) -> None:
    """Give a device client a valid sample bearer and a local address for its requests."""
    client.API_BASE = base
    client.credentials.access_token = token
    client.credentials.expires_at = time.time() + 3600


@asynccontextmanager
async def cloud_server(
    responses: Mapping[str, object] | None = None, *, status: int = 200
) -> AsyncIterator[tuple[str, list[CloudRequest]]]:
    """Reply with JSON for each path or echo the path when only the request matters."""
    from aiohttp import test_utils, web

    seen: list[CloudRequest] = []

    async def record(request: web.Request) -> web.Response:
        """Keep unexpected requests visible and reject duplicate query parameters."""
        query = dict(request.query)
        headers = {key.lower(): value for key, value in request.headers.items()}
        seen.append(
            CloudRequest(request.method, request.path, query, headers, await request.read())
        )
        if len(query) != len(request.query):
            raise web.HTTPBadRequest()
        if responses is None:
            return web.json_response({"ok": True, "path": request.path}, status=status)
        if request.path not in responses:
            raise web.HTTPNotFound()
        return web.json_response(responses[request.path], status=status)

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", record)
    async with test_utils.TestServer(app, host="127.0.0.1") as server:
        yield str(server.make_url("/")).rstrip("/"), seen
