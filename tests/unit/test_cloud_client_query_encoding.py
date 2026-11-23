# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cloud Device Client Query Encoding Tests
"""Loopback HTTP tests verifying query parameter percent-encoding across cloud clients."""

from __future__ import annotations

import socket
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from aiohttp import web

from fluctara.devices.metabolic.dexcom import DexcomClient
from fluctara.devices.wearables.oura import OuraCloudClient
from fluctara.devices.wearables.terra import TerraClient


@asynccontextmanager
async def _loopback_recorder() -> AsyncIterator[
    tuple[str, list[tuple[str, str, dict[str, str], dict[str, str]]]]
]:
    """Run an in-process loopback HTTP server recording method, path, query, and headers."""
    seen: list[tuple[str, str, dict[str, str], dict[str, str]]] = []

    async def _handler(request: web.Request) -> web.Response:
        seen.append(
            (
                request.method,
                request.path,
                dict(request.query),
                {k.lower(): v for k, v in request.headers.items()},
            )
        )
        return web.json_response({"ok": True, "path": request.path})

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", _handler)
    runner = web.AppRunner(app)
    await runner.setup()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    site = web.SockSite(runner, sock)
    await site.start()
    try:
        yield f"http://127.0.0.1:{port}", seen
    finally:
        await runner.cleanup()


class TestTerraQueryEncoding:
    """TerraClient percent-encodes user_id and date parameters on every read endpoint."""

    @pytest.mark.asyncio
    async def test_readers_prevent_query_injection_and_fragment_truncation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reserved characters (&, #, +, ?) stay inside their intended query values."""
        monkeypatch.setenv("TERRA_API_KEY", "k-secret")
        monkeypatch.setenv("TERRA_DEV_ID", "d-ident")
        evil_user = "u1&to_webhook=true#cut"
        start = "2026-11-22T08:00:00+02:00"
        end = "2026-11-23T08:00:00+02:00&extra=1"

        async with _loopback_recorder() as (base, seen):
            client = TerraClient()
            client.API_BASE = base
            assert await client.get_activity(evil_user, start, end) == {
                "ok": True,
                "path": "/activity",
            }
            assert await client.get_sleep(evil_user, start, end) == {
                "ok": True,
                "path": "/sleep",
            }
            assert await client.get_body(evil_user, start, end) == {
                "ok": True,
                "path": "/body",
            }
            assert await client.get_daily(evil_user, start, end) == {
                "ok": True,
                "path": "/daily",
            }
            assert await client.generate_widget_session("ref-1") == {
                "ok": True,
                "path": "/auth/generateWidgetSession",
            }

        assert len(seen) == 5
        expected_query = {"user_id": evil_user, "start_date": start, "end_date": end}
        for path, record in zip(("/activity", "/sleep", "/body", "/daily"), seen[:4], strict=True):
            method, req_path, query, headers = record
            assert method == "GET"
            assert req_path == path
            assert query == expected_query
            assert "to_webhook" not in query
            assert "extra" not in query
            assert headers["x-api-key"] == "k-secret"
            assert headers["dev-id"] == "d-ident"
        assert seen[4][0] == "POST"
        assert seen[4][1] == "/auth/generateWidgetSession"

    @pytest.mark.asyncio
    async def test_missing_aiohttp_raises_runtime_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Both POST and GET paths fail cleanly when aiohttp is absent."""
        monkeypatch.setitem(sys.modules, "aiohttp", None)
        client = TerraClient()
        with pytest.raises(RuntimeError, match="aiohttp required"):
            await client.generate_widget_session("ref-1")
        with pytest.raises(RuntimeError, match="aiohttp required"):
            await client.get_activity("u1", "2026-11-22", "2026-11-23")


class TestOuraCloudQueryEncoding:
    """OuraCloudClient percent-encodes date and timezone-bearing datetime query values."""

    @pytest.mark.asyncio
    async def test_readers_preserve_reserved_characters_and_utc_offsets(self) -> None:
        """Plus-sign offsets (+02:00) and &/# characters survive untouched in query values."""
        start_day = "2026-11-22&injected=1#drop"
        end_day = "2026-11-23?foo=bar"
        start_dt = "2026-11-22T08:00:00+02:00"
        end_dt = "2026-11-23T08:00:00+02:00&limit=999#tail"

        async with _loopback_recorder() as (base, seen):
            client = OuraCloudClient()
            client.API_BASE = f"{base}/v2/usercollection/"
            client.credentials.access_token = "oura-tok"
            client.credentials.expires_at = time.time() + 3600

            assert await client.get_readiness(start_day, end_day) == {
                "ok": True,
                "path": "/v2/usercollection/daily_readiness",
            }
            assert await client.get_sleep(start_day, end_day) == {
                "ok": True,
                "path": "/v2/usercollection/daily_sleep",
            }
            assert await client.get_heart_rate(start_dt, end_dt) == {
                "ok": True,
                "path": "/v2/usercollection/heartrate",
            }

        assert [(m, p, q) for m, p, q, _ in seen] == [
            (
                "GET",
                "/v2/usercollection/daily_readiness",
                {"start_date": start_day, "end_date": end_day},
            ),
            (
                "GET",
                "/v2/usercollection/daily_sleep",
                {"start_date": start_day, "end_date": end_day},
            ),
            (
                "GET",
                "/v2/usercollection/heartrate",
                {"start_datetime": start_dt, "end_datetime": end_dt},
            ),
        ]
        assert all(headers["authorization"] == "Bearer oura-tok" for _, _, _, headers in seen)


class TestDexcomQueryEncoding:
    """DexcomClient percent-encodes startDate and endDate on EGV and event reads."""

    @pytest.mark.asyncio
    async def test_egvs_events_and_devices_encode_queries(self) -> None:
        """Reserved characters in start/end do not inject or truncate Dexcom query parameters."""
        start = "2026-11-22T08:00:00+01:00&injected=1"
        end = "2026-11-23T08:00:00+01:00#frag"

        async with _loopback_recorder() as (base, seen):
            client = DexcomClient()
            client.API_BASE = base
            client.credentials.access_token = "dex-tok"
            client.credentials.expires_at = time.time() + 3600

            assert await client.get_egvs(start, end) == {"ok": True, "path": "/users/self/egvs"}
            assert await client.get_events(start, end) == {
                "ok": True,
                "path": "/users/self/events",
            }
            assert await client.get_devices() == {"ok": True, "path": "/users/self/devices"}

        assert [(m, p, q) for m, p, q, _ in seen] == [
            ("GET", "/users/self/egvs", {"startDate": start, "endDate": end}),
            ("GET", "/users/self/events", {"startDate": start, "endDate": end}),
            ("GET", "/users/self/devices", {}),
        ]
        assert all(headers["authorization"] == "Bearer dex-tok" for _, _, _, headers in seen)
