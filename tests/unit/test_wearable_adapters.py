# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Wearable Adapters
"""Unit tests for BLE heart-rate wearable adapters and vendor cloud OAuth clients."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from typing import Any

import pytest

from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceCategory,
    DeviceType,
)
from fluctara.devices.wearables.base import WearableAdapter
from fluctara.devices.wearables.generic_hr import GenericHRAdapter
from fluctara.devices.wearables.oura import OuraAdapter
from fluctara.devices.wearables.whoop import WHOOPAdapter
from tests.device_cloud_http import authorise, cloud_server, terra_client
from tests.unit._device_events import at_entry


def test_oura_adapter_init() -> None:
    """OuraAdapter stores catalogue metadata and starts disconnected."""
    info = DEVICE_CATALOG[DeviceType.OURA_RING]
    adapter = OuraAdapter(info)
    assert adapter.device_info.display_name == "Oura Ring"
    assert not adapter.is_connected


def test_whoop_adapter_init() -> None:
    """WHOOPAdapter exposes the catalogue display name."""
    info = DEVICE_CATALOG[DeviceType.WHOOP_BAND]
    adapter = WHOOPAdapter(info)
    assert adapter.device_info.display_name == "WHOOP Band"


def test_generic_hr_adapter_init() -> None:
    """GenericHRAdapter exposes the catalogue display name."""
    info = DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR]
    adapter = GenericHRAdapter(info)
    assert adapter.device_info.display_name == "Generic BLE Heart Rate"


def test_parse_hr_8bit() -> None:
    """An 8-bit BLE HR notification without R-R flags yields BPM and no intervals."""
    data = bytes([0x00, 72])
    result = WearableAdapter.parse_hr_notification(data)
    assert result["hr_bpm"] == 72
    assert result["rr_intervals_ms"] == []


def test_parse_hr_16bit_with_rr() -> None:
    """A 16-bit BLE HR notification with R-R flag decodes BPM and interval milliseconds."""
    # flags: 16-bit HR (0x01) + RR present (0x10) = 0x11
    hr_low, hr_high = 140, 0
    rr_low, rr_high = 0, 4  # 1024 raw = 1000ms
    data = bytes([0x11, hr_low, hr_high, rr_low, rr_high])
    result = WearableAdapter.parse_hr_notification(data)
    assert result["hr_bpm"] == 140
    assert len(result["rr_intervals_ms"]) == 1
    assert abs(result["rr_intervals_ms"][0] - 1000.0) < 1.0


def _le16(value: int) -> list[int]:
    """Little-endian bytes of a 16-bit field."""
    return [value & 0xFF, (value >> 8) & 0xFF]


@pytest.mark.parametrize(
    ("flags", "hr_bytes"),
    [(0x18, [72]), (0x19, _le16(72))],
    ids=["8-bit-hr", "16-bit-hr"],
)
def test_parse_hr_skips_energy_expended(flags: int, hr_bytes: list[int]) -> None:
    """With the Energy Expended flag the 2-byte field is skipped, not read as an R-R interval."""
    data = bytes([flags, *hr_bytes, *_le16(350), *_le16(1024), *_le16(512)])
    result = WearableAdapter.parse_hr_notification(data)
    assert result["hr_bpm"] == 72
    assert result["rr_intervals_ms"] == [1000.0, 500.0]


def test_parse_hr_energy_expended_without_rr() -> None:
    """An energy field with no R-R flag yields no interval."""
    result = WearableAdapter.parse_hr_notification(bytes([0x08, 72, *_le16(350)]))
    assert result == {"hr_bpm": 72, "rr_intervals_ms": []}


def test_delivered_intervals_skip_energy_expended() -> None:
    """Each delivered payload carries a real interval, never the energy value."""
    adapter = WearableAdapter(DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR])
    received: list[dict[str, Any]] = []
    adapter.start_stream(received.append)
    adapter.deliver_hr_notification(bytes([0x18, 64, *_le16(350), *_le16(1024)]))
    assert received == [{"hr_bpm": 64, "hr_rr_ms": 1000.0}]


@pytest.mark.parametrize(
    "packet",
    [
        b"",
        bytes([0]),
        bytes([0x01, 60]),
        bytes([0x08, 60, 1]),
        bytes([0x10, 60]),
        bytes([0x10, 60, 0]),
        bytes([0x10, 60, 0, 4, 0]),
        bytes([0x19, 60, 0, 1, 0]),
        bytes([0x19, 60, 0, 1, 0, 0, 4, 0]),
    ],
)
def test_incomplete_heart_rate_notification_is_rejected_before_delivery(packet: bytes) -> None:
    """A truncated notification contributes no beats and leaves the next reading intact."""
    adapter = WearableAdapter(DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR])
    received: list[dict[str, Any]] = []
    adapter.start_stream(received.append)
    with pytest.raises(ValueError, match="BLE"):
        adapter.deliver_hr_notification(packet)
    assert received == []
    adapter.deliver_hr_notification(bytes([0, 64]))
    assert received == [{"hr_bpm": 64}]


def test_catalog_includes_wearables() -> None:
    """Device catalogue registers core wearable entries under the wearable category."""
    wearable_types = [
        DeviceType.OURA_RING,
        DeviceType.WHOOP_BAND,
        DeviceType.GENERIC_BLE_HR,
    ]
    for dt in wearable_types:
        assert dt in DEVICE_CATALOG
        assert DEVICE_CATALOG[dt].category == DeviceCategory.WEARABLE


def test_base_adapter_properties() -> None:
    """WearableAdapter exposes device metadata and disconnected initial state."""
    info = DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR]
    adapter = WearableAdapter(info)
    assert not adapter.is_connected
    assert adapter.device_info is info


@pytest.mark.parametrize(
    ("adapter_type", "device", "bpm", "rr_bpm", "rr_ms"),
    [
        (GenericHRAdapter, DeviceType.GENERIC_BLE_HR, 72, 65, 800),
        (OuraAdapter, DeviceType.OURA_RING, 60, 72, 750),
        (WHOOPAdapter, DeviceType.WHOOP_BAND, 80, 75, 850),
    ],
)
def test_ble_stream(
    adapter_type: type[WearableAdapter], device: DeviceType, bpm: int, rr_bpm: int, rr_ms: int
) -> None:
    """Only an active subscription receives the heart rate and every interval in order."""
    adapter = adapter_type(DEVICE_CATALOG[device])
    assert not adapter.is_connected
    received: list[dict[str, Any]] = []
    hr = bytes([0, bpm])
    adapter.on_notification(None, hr)
    adapter.start_stream(received.append)
    adapter.on_notification(None, hr)
    single = rr_ms * 1024 // 1000
    adapter.on_notification(None, bytes([0x10, rr_bpm, *_le16(single)]))
    first, second = 800 * 1024 // 1000, 900 * 1024 // 1000
    adapter.on_notification(None, bytes([0x10, 70, *_le16(first), *_le16(second)]))
    adapter.stop_stream()
    adapter.on_notification(None, hr)
    assert received == [
        {"hr_bpm": bpm},
        {"hr_bpm": rr_bpm, "hr_rr_ms": single * 1000 / 1024},
        {"hr_bpm": 70, "hr_rr_ms": first * 1000 / 1024},
        {"hr_bpm": 70, "hr_rr_ms": second * 1000 / 1024},
    ]


@pytest.mark.parametrize("change", ["stop", "replace", "restart"])
def test_subscription_change_inside_callback(change: str) -> None:
    """The first beat may end the subscription, even if the same receiver signs up again."""
    adapter = GenericHRAdapter(DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR])
    original: list[dict[str, Any]] = []
    replacement: list[dict[str, Any]] = []

    def receive(reading: dict[str, Any]) -> None:
        original.append(reading)
        if len(original) != 1:
            return
        if change == "replace":
            adapter.start_stream(replacement.append)
        else:
            adapter.stop_stream()
            if change == "restart":
                adapter.start_stream(receive)

    adapter.start_stream(receive)
    adapter.deliver_hr_notification(bytes([0x10, 72, *_le16(1024), *_le16(512)]))
    first = {"hr_bpm": 72, "hr_rr_ms": 1000.0}
    assert original == [first]
    assert replacement == []
    adapter.deliver_hr_notification(bytes([0, 60]))
    assert original == ([first, {"hr_bpm": 60}] if change == "restart" else [first])
    assert replacement == ([{"hr_bpm": 60}] if change == "replace" else [])


def test_subscription_change_while_a_beat_is_in_flight() -> None:
    """Stopping does not have to wait for user code, and the next stream starts clean."""
    adapter = OuraAdapter(DEVICE_CATALOG[DeviceType.OURA_RING])
    original: list[dict[str, Any]] = []
    replacement: list[dict[str, Any]] = []
    entered, release = Event(), Event()

    def receive(reading: dict[str, Any]) -> None:
        original.append(reading)
        entered.set()
        assert release.wait(120)

    adapter.start_stream(receive)
    packet = bytes([0x10, 70, *_le16(512), *_le16(1024)])
    with ThreadPoolExecutor(max_workers=1) as pool:
        delivery = pool.submit(adapter.deliver_hr_notification, packet)
        try:
            assert entered.wait(120)
            adapter.stop_stream()
            adapter.start_stream(replacement.append)
            adapter.deliver_hr_notification(bytes([0, 61]))
        finally:
            release.set()
        delivery.result(timeout=120)
    assert original == [{"hr_bpm": 70, "hr_rr_ms": 500.0}]
    assert replacement == [{"hr_bpm": 61}]


def test_subscription_change_during_heart_rate_parsing() -> None:
    """A rate without intervals also belongs to the subscriber present at packet entry."""
    adapter = WHOOPAdapter(DEVICE_CATALOG[DeviceType.WHOOP_BAND])
    original: list[dict[str, Any]] = []
    replacement: list[dict[str, Any]] = []
    adapter.start_stream(original.append)
    with at_entry(
        lambda _: adapter.start_stream(replacement.append),
        WearableAdapter.parse_hr_notification.__code__,
    ):
        adapter.deliver_hr_notification(bytes([0, 70]))
    adapter.deliver_hr_notification(bytes([0, 71]))
    assert original == []
    assert replacement == [{"hr_bpm": 71}]


# ===================================================================
# 8. TerraClient — async methods
# ===================================================================


class TestTerraClientAsync:
    """Terra uses its own application headers for widget requests and data reads."""

    @pytest.mark.asyncio
    async def test_generate_widget_session(self) -> None:
        """A widget request transmits the reference as JSON and returns the provider URL."""
        path = "/auth/generateWidgetSession"
        response = {"session_id": "sess123", "url": "https://widget.tryterra.co/sess123"}
        async with cloud_server({path: response}) as (base, seen):
            client = terra_client(base)
            assert client.is_configured
            assert await client.generate_widget_session("user_ref_1") == response
        (request,) = seen
        assert (request.method, request.path, request.query) == ("POST", path, {})
        assert request.headers["x-api-key"] == "k-secret"
        assert request.headers["dev-id"] == "d-ident"
        assert request.headers["content-type"] == "application/json"
        assert "authorization" not in request.headers
        assert json.loads(request.body) == {"reference_id": "user_ref_1"}

    @pytest.mark.asyncio
    async def test_data_reads(self) -> None:
        """Each endpoint receives the user and the complete range and returns its own record."""
        responses = {
            "/activity": {"data": [{"steps": 5000}]},
            "/sleep": {"data": [{"duration_s": 28800}]},
            "/body": {"data": [{"weight_kg": 75.0}]},
            "/daily": {"data": [{"calories": 2200}]},
        }
        window = ("uid", "2024-01-01", "2024-01-02")
        async with cloud_server(responses) as (base, seen):
            client = terra_client(base)
            assert await client.get_activity(*window) == responses["/activity"]
            assert await client.get_sleep(*window) == responses["/sleep"]
            assert await client.get_body(*window) == responses["/body"]
            assert await client.get_daily(*window) == responses["/daily"]
        assert [r.path for r in seen] == list(responses)
        for request in seen:
            assert request.method == "GET"
            assert request.query == {
                "user_id": "uid",
                "start_date": "2024-01-01",
                "end_date": "2024-01-02",
            }
            assert request.body == b""
            assert "authorization" not in request.headers
            assert request.headers["x-api-key"] == "k-secret"
            assert request.headers["dev-id"] == "d-ident"

    @pytest.mark.asyncio
    async def test_error_responses(self) -> None:
        """A JSON response with a failing status must never be mistaken for a success."""
        from aiohttp import ClientResponseError

        async with cloud_server(status=503) as (base, seen):
            client = terra_client(base)
            with pytest.raises(ClientResponseError) as widget:
                await client.generate_widget_session("ref-1")
            assert widget.value.status == 503
            with pytest.raises(ClientResponseError) as activity:
                await client.get_activity("uid", "2024-01-01", "2024-01-02")
            assert activity.value.status == 503
        assert [(r.method, r.path) for r in seen] == [
            ("POST", "/auth/generateWidgetSession"),
            ("GET", "/activity"),
        ]


# ===================================================================
# 9. GarminClient
# ===================================================================


class TestGarminClient:
    """Garmin's Health API needs partner approval, so every operation refuses."""

    @pytest.mark.asyncio
    async def test_every_read_refuses_and_names_the_programme(self) -> None:
        """Stress, Body Battery, sleep, activity and heart rate all refuse with the reason."""
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
        from fluctara.devices.wearables.garmin import GarminClient

        client = GarminClient()
        assert client.is_authenticated is False
        for call in (
            client.get_stress("2026-09-16"),
            client.get_body_battery("2026-09-16"),
            client.get_sleep("2026-09-16"),
            client.get_activity("2026-09-16"),
            client.get_heart_rate("2026-09-16"),
        ):
            with pytest.raises(ProviderIntegrationUnavailable) as refusal:
                await call
            assert refusal.value.provider == "garmin"
            assert "Developer Program" in refusal.value.requirement

    @pytest.mark.asyncio
    async def test_sign_in_refuses_too(self) -> None:
        """No authorization URL is built and no code is exchanged without the programme."""
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
        from fluctara.devices.wearables.garmin import GarminClient

        client = GarminClient()
        with pytest.raises(ProviderIntegrationUnavailable):
            client.get_auth_url("https://app.example.test/cb", "sleep")
        with pytest.raises(ProviderIntegrationUnavailable):
            await client.exchange_code("code", "https://app.example.test/cb")

    def test_the_private_web_endpoints_are_gone(self) -> None:
        """The client holds Garmin's documented base and no address it may call today."""
        from fluctara.devices.wearables import garmin

        assert garmin.GarminClient.API_BASE == "https://healthapi.garmin.com/wellness-api/rest"
        assert garmin.ENDPOINTS.authorize_url == ""
        assert garmin.ENDPOINTS.token_url == ""
        assert not hasattr(garmin.GarminClient, "TOKEN_URL")
        assert garmin.device_type() == DeviceType.GARMIN


class TestFitbitClient:
    """Retired Fitbit operations fail locally and never echo request values."""

    @pytest.mark.parametrize(
        ("method", "args"),
        [
            ("get_activity", ("2026-12-01",)),
            ("get_sleep", ("2026-12-01", "2026-12-02")),
            ("get_heart_rate", ("2026-12-01",)),
            ("get_hrv", ("2026-12-01",)),
            ("get_spo2", ("2026-12-01",)),
            ("exchange_code", ("obsolete-code", "https://example.org/callback")),
            ("api_get", ("/legacy/path",)),
        ],
    )
    @pytest.mark.asyncio
    async def test_refuses_legacy_request(self, method: str, args: tuple[str, ...]) -> None:
        """Data reads and callbacks fail with a public migration reason."""
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
        from fluctara.devices.wearables.fitbit import FitbitClient

        client = FitbitClient()
        client.credentials.access_token = "unused-access"
        client.credentials.refresh_token = "unused-refresh"
        client.credentials.expires_at = time.time() + 3600
        assert not client.is_authenticated
        with pytest.raises(ProviderIntegrationUnavailable, match="2026-11-02") as exc:
            await getattr(client, method)(*args)
        payload = exc.value.payload()
        assert payload["provider"] == "fitbit"
        assert payload["integration"] == "not_integrated"
        assert "Google Health API" in payload["requirement"]
        assert all(
            argument not in str(payload) for argument in (*args, "unused-access", "unused-refresh")
        )
        assert not client.is_authenticated

    @pytest.mark.asyncio
    async def test_expired_grant_refuses_refresh_through_oauth(self) -> None:
        """The public OAuth read path must stop before renewing an expired grant."""
        from fluctara.devices.oauth import OAuthClient
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
        from fluctara.devices.wearables.fitbit import FitbitClient

        client = FitbitClient()
        client.credentials.access_token = "expired-access"
        client.credentials.refresh_token = "unused-refresh"
        client.credentials.expires_at = time.time() - 60
        with pytest.raises(ProviderIntegrationUnavailable, match="Token refresh") as exc:
            await OAuthClient.api_get(client, "/legacy/path")
        payload = exc.value.payload()
        assert payload["provider"] == "fitbit"
        assert payload["integration"] == "not_integrated"
        assert "2026-11-02" in payload["requirement"]
        assert "Google Health API" in payload["requirement"]
        assert "expired-access" not in str(payload)
        assert "unused-refresh" not in str(payload)
        assert not client.is_authenticated

    def test_auth_url_method(self) -> None:
        """No callback or state is sent to the closed authorisation endpoint."""
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
        from fluctara.devices.wearables.fitbit import FitbitClient

        with pytest.raises(ProviderIntegrationUnavailable, match="2026-11-02") as exc:
            FitbitClient().auth_url("https://example.org/callback", state="private-state")
        assert "private-state" not in str(exc.value)


# ===================================================================
# 11. WithingsClient
# ===================================================================


class TestWithingsClient:
    """Withings OAuth client formats sleep dates as YYYY-MM-DD and validates measure ranges."""

    @pytest.mark.asyncio
    async def test_get_measure_and_get_sleep_over_loopback_http(self) -> None:
        """Loopback HTTP requests carry encoded measure times and YYYY-MM-DD sleep days."""
        from datetime import UTC, date, datetime, timedelta, timezone

        from fluctara.devices.wearables.withings import WithingsClient

        responses = {path: {"body": {"path": path}} for path in ("/measure", "/v2/sleep")}
        async with cloud_server(responses) as (base, seen):
            c = WithingsClient()
            authorise(c, base, "tok")

            assert await c.get_measure(1700000000, 1700086400, meas_type=1) == {
                "body": {"path": "/measure"}
            }
            # Unix seconds convert to UTC YYYY-MM-DD (1700000000 = 2023-11-14T22:13:20Z)
            assert await c.get_sleep(1700000000, 1700086400) == {"body": {"path": "/v2/sleep"}}
            # date, naive datetime, aware datetime (shifted across UTC midnight), and ISO strings
            assert await c.get_sleep(date(2026, 11, 22), date(2026, 11, 23)) == {
                "body": {"path": "/v2/sleep"}
            }
            plus_two = timezone(timedelta(hours=2))
            assert await c.get_sleep(
                datetime(2026, 11, 22, 1, 0, tzinfo=plus_two),
                datetime(2026, 11, 22, 12, 0),
            ) == {"body": {"path": "/v2/sleep"}}
            assert await c.get_sleep("2026-11-20", "2026-11-23") == {"body": {"path": "/v2/sleep"}}
            assert await c.get_sleep(datetime(2026, 11, 22, 0, 0, tzinfo=UTC), "2026-11-22") == {
                "body": {"path": "/v2/sleep"}
            }

        assert all(r.method == "GET" and not r.body for r in seen)
        assert [(r.path, r.query, r.headers["authorization"]) for r in seen] == [
            (
                "/measure",
                {
                    "action": "getmeas",
                    "startdate": "1700000000",
                    "enddate": "1700086400",
                    "meastype": "1",
                },
                "Bearer tok",
            ),
            (
                "/v2/sleep",
                {
                    "action": "getsummary",
                    "startdateymd": "2023-11-14",
                    "enddateymd": "2023-11-15",
                },
                "Bearer tok",
            ),
            (
                "/v2/sleep",
                {
                    "action": "getsummary",
                    "startdateymd": "2026-11-22",
                    "enddateymd": "2026-11-23",
                },
                "Bearer tok",
            ),
            (
                "/v2/sleep",
                {
                    "action": "getsummary",
                    "startdateymd": "2026-11-21",
                    "enddateymd": "2026-11-22",
                },
                "Bearer tok",
            ),
            (
                "/v2/sleep",
                {
                    "action": "getsummary",
                    "startdateymd": "2026-11-20",
                    "enddateymd": "2026-11-23",
                },
                "Bearer tok",
            ),
            (
                "/v2/sleep",
                {
                    "action": "getsummary",
                    "startdateymd": "2026-11-22",
                    "enddateymd": "2026-11-22",
                },
                "Bearer tok",
            ),
        ]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("start", "end"),
        [
            (True, 1700086400),
            (1700000000, False),
            (1700000000.0, 1700086400.0),
            (None, "2026-11-22"),
            (10**20, 10**20),
            ("2026-11-22&action=other", "2026-11-23"),
            ("2026-13-40", "2026-11-23"),
            ("2026-W01-1", "2026-11-23"),
            ("2026-11-24", "2026-11-23"),
        ],
    )
    async def test_get_sleep_refuses_invalid_dates_before_http(
        self,
        start: Any,
        end: Any,
    ) -> None:
        """Invalid dates, floats, None, booleans, injections, and reversed ranges fail closed."""
        from fluctara.devices.wearables.withings import WithingsClient

        async with cloud_server() as (base, seen):
            c = WithingsClient()
            authorise(c, base, "tok")
            with pytest.raises(ValueError):
                await c.get_sleep(start, end)
            assert seen == []
            assert await c.get_sleep("2026-11-22", "2026-11-23") == {
                "ok": True,
                "path": "/v2/sleep",
            }
        assert [(r.method, r.path) for r in seen] == [("GET", "/v2/sleep")]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("start", "end", "meas_type"),
        [
            (True, 10, 1),
            (10, False, 1),
            (10, 20, True),
            ("10", "20", 1),
            (10.5, 20, 1),
            (10, 20, "1"),
            (None, 20, 1),
            (20, 10, 1),
        ],
    )
    async def test_get_measure_refuses_non_integers_and_reversed_ranges(
        self,
        start: Any,
        end: Any,
        meas_type: Any,
    ) -> None:
        """Measure requests refuse booleans, strings, floats, None, and reversed windows."""
        from fluctara.devices.wearables.withings import WithingsClient

        async with cloud_server() as (base, seen):
            c = WithingsClient()
            authorise(c, base, "tok")
            with pytest.raises(ValueError):
                await c.get_measure(start, end, meas_type=meas_type)
            assert seen == []
            assert await c.get_measure(10, 20, meas_type=1) == {"ok": True, "path": "/measure"}
        assert [(r.method, r.path) for r in seen] == [("GET", "/measure")]


# ===================================================================
# 12. EightSleepClient
# ===================================================================


class TestEightSleepClient:
    """Eight Sleep publishes no API, so the client holds no address and refuses."""

    @pytest.mark.asyncio
    async def test_every_read_refuses_and_names_the_reason(self) -> None:
        """Listing the Pod and reading sleep fitness or intervals all refuse."""
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
        from fluctara.devices.wearables.eightsleep import EightSleepClient

        client = EightSleepClient()
        for call in (
            client.get_user_device(),
            client.get_sleep_fitness("2026-09-16"),
            client.get_intervals("2026-09-16"),
        ):
            with pytest.raises(ProviderIntegrationUnavailable) as refusal:
                await call
            assert refusal.value.provider == "eightsleep"
            assert "publishes no API" in refusal.value.requirement

    def test_the_private_app_endpoints_are_gone(self) -> None:
        """The client holds no address at all: Eight Sleep documents none."""
        from fluctara.devices.wearables import eightsleep

        assert not hasattr(eightsleep.EightSleepClient, "API_BASE")
        assert not hasattr(eightsleep.EightSleepClient, "TOKEN_URL")
        assert eightsleep.ENDPOINTS.api_base == ""


class TestHuaweiHealthClient:
    """Huawei returns the signed-in user's record for each dated endpoint."""

    @pytest.mark.asyncio
    async def test_dated_records(self) -> None:
        """The three resources have distinct paths, payloads and one shared bearer."""
        from fluctara.devices.wearables.huawei import HuaweiHealthClient

        responses = {
            "/activityRecord/2024-01-15": {"calories": 300},
            "/sleepRecord/2024-01-15": {"sleep_h": 7.5},
            "/heartRate/2024-01-15": {"resting_hr": 62},
        }
        async with cloud_server(responses) as (base, seen):
            client = HuaweiHealthClient()
            authorise(client, base, "tok")
            assert await client.get_activity("2024-01-15") == {"calories": 300}
            assert await client.get_sleep("2024-01-15") == {"sleep_h": 7.5}
            assert await client.get_heart_rate("2024-01-15") == {"resting_hr": 62}
        assert [r.path for r in seen] == list(responses)
        for request in seen:
            assert (request.method, request.query, request.body) == ("GET", {}, b"")
            assert request.headers["authorization"] == "Bearer tok"


# ===================================================================
# 14. SamsungHealthClient
# ===================================================================


class TestSamsungHealthClient:
    """Samsung Health data reaches an app through an Android SDK, never through a server."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("operation", ["get_steps", "get_sleep", "get_heart_rate"])
    async def test_every_read_refuses_with_the_real_requirement(self, operation: str) -> None:
        """Each read raises the provider refusal naming what the catalogue requires."""
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
        from fluctara.devices.wearables.samsung import SamsungHealthClient

        client = SamsungHealthClient()
        with pytest.raises(ProviderIntegrationUnavailable) as refusal:
            await getattr(client, operation)("2024-01-15")
        assert "approved Android app" in str(refusal.value)


class TestWhoopCloudClient:
    """WHOOP v2 cloud client reads recovery, cycle, sleep and workout over HTTP."""

    @pytest.mark.asyncio
    async def test_whoop_v2_endpoints_issue_authenticated_gets(self) -> None:
        """Each WHOOP v2 read requests its exact endpoint with Bearer auth over loopback HTTP."""
        from fluctara.devices.wearables.whoop import WhoopCloudClient

        async with cloud_server() as (base, seen):
            client = WhoopCloudClient()
            authorise(client, base + "/v2/", "whoop-session-value")
            assert await client.get_recovery() == {"ok": True, "path": "/v2/recovery"}
            assert await client.get_cycle() == {"ok": True, "path": "/v2/cycle"}
            assert await client.get_sleep() == {"ok": True, "path": "/v2/activity/sleep"}
            assert await client.get_workout() == {"ok": True, "path": "/v2/activity/workout"}

        assert all(r.method == "GET" and not r.query and not r.body for r in seen)
        assert [(r.path, r.headers["authorization"]) for r in seen] == [
            ("/v2/recovery", "Bearer whoop-session-value"),
            ("/v2/cycle", "Bearer whoop-session-value"),
            ("/v2/activity/sleep", "Bearer whoop-session-value"),
            ("/v2/activity/workout", "Bearer whoop-session-value"),
        ]


class TestPolarCloudClient:
    """Polar AccessLink cloud client reads activity, sleep, and heart rate over HTTP."""

    @pytest.mark.asyncio
    async def test_polar_cloud_endpoints_issue_authenticated_gets(self) -> None:
        """Each Polar cloud read requests its exact endpoint with Bearer auth over loopback HTTP."""
        from fluctara.devices.wearables.polar import PolarCloudClient

        async with cloud_server() as (base, seen):
            client = PolarCloudClient()
            authorise(client, base + "/v3", "polar-session-value")
            assert await client.get_daily_activity("2026-12-07") == {
                "ok": True,
                "path": "/v3/users/daily-activity/2026-12-07",
            }
            assert await client.get_sleep("2026-12-07") == {
                "ok": True,
                "path": "/v3/users/sleep/2026-12-07",
            }
            assert await client.get_heart_rate("2026-12-07") == {
                "ok": True,
                "path": "/v3/users/continuous-heart-rate/2026-12-07",
            }

        assert all(r.method == "GET" and not r.query and not r.body for r in seen)
        assert [(r.path, r.headers["authorization"]) for r in seen] == [
            ("/v3/users/daily-activity/2026-12-07", "Bearer polar-session-value"),
            ("/v3/users/sleep/2026-12-07", "Bearer polar-session-value"),
            ("/v3/users/continuous-heart-rate/2026-12-07", "Bearer polar-session-value"),
        ]
