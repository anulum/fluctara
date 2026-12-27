# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cloud Device Client Query Encoding Tests
"""Loopback HTTP tests verifying query parameter percent-encoding across cloud clients."""

from __future__ import annotations

import json

import pytest

from fluctara.devices.metabolic.dexcom import DexcomClient
from fluctara.devices.wearables.oura import OuraCloudClient
from tests.device_cloud_http import authorise, cloud_server, terra_client


class TestTerraQueryEncoding:
    """TerraClient percent-encodes user_id and date parameters on every read endpoint."""

    @pytest.mark.asyncio
    async def test_readers_prevent_query_injection_and_fragment_truncation(self) -> None:
        """Reserved characters (&, #, +, ?) stay inside their intended query values."""
        evil_user = "u1&to_webhook=true#cut"
        start = "2026-11-22T08:00:00+02:00"
        end = "2026-11-23T08:00:00+02:00&extra=1"

        async with cloud_server() as (base, seen):
            client = terra_client(base)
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
            assert (record.method, record.path, record.body) == ("GET", path, b"")
            query, headers = record.query, record.headers
            assert query == expected_query
            assert "to_webhook" not in query
            assert "extra" not in query
            assert headers["x-api-key"] == "k-secret"
            assert headers["dev-id"] == "d-ident"
        assert seen[4].method == "POST"
        assert seen[4].path == "/auth/generateWidgetSession"
        assert json.loads(seen[4].body) == {"reference_id": "ref-1"}


class TestOuraCloudQueryEncoding:
    """OuraCloudClient percent-encodes date and timezone-bearing datetime query values."""

    @pytest.mark.asyncio
    async def test_readers_preserve_reserved_characters_and_utc_offsets(self) -> None:
        """Plus-sign offsets (+02:00) and &/# characters survive untouched in query values."""
        start_day = "2026-11-22&injected=1#drop"
        end_day = "2026-11-23?foo=bar"
        start_dt = "2026-11-22T08:00:00+02:00"
        end_dt = "2026-11-23T08:00:00+02:00&limit=999#tail"

        async with cloud_server() as (base, seen):
            client = OuraCloudClient()
            authorise(client, base + "/v2/usercollection/", "oura-tok")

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

        assert [(r.method, r.path, r.query) for r in seen] == [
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
        assert all(r.headers["authorization"] == "Bearer oura-tok" for r in seen)


class TestDexcomQueryEncoding:
    """DexcomClient percent-encodes startDate and endDate on EGV and event reads."""

    @pytest.mark.asyncio
    async def test_egvs_events_and_devices_encode_queries(self) -> None:
        """Reserved characters in start/end do not inject or truncate Dexcom query parameters."""
        start = "2026-11-22T08:00:00+01:00&injected=1"
        end = "2026-11-23T08:00:00+01:00#frag"

        async with cloud_server() as (base, seen):
            client = DexcomClient()
            authorise(client, base, "dex-tok")

            assert await client.get_egvs(start, end) == {"ok": True, "path": "/users/self/egvs"}
            assert await client.get_events(start, end) == {
                "ok": True,
                "path": "/users/self/events",
            }
            assert await client.get_devices() == {"ok": True, "path": "/users/self/devices"}

        assert [(r.method, r.path, r.query) for r in seen] == [
            ("GET", "/users/self/egvs", {"startDate": start, "endDate": end}),
            ("GET", "/users/self/events", {"startDate": start, "endDate": end}),
            ("GET", "/users/self/devices", {}),
        ]
        assert all(r.headers["authorization"] == "Bearer dex-tok" for r in seen)
