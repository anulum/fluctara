# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Wearable Adapters
"""Unit tests for BLE heart-rate wearable adapters and vendor cloud OAuth clients."""

from __future__ import annotations

import sys
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceCategory,
    DeviceInfo,
    DeviceType,
)
from fluctara.devices.wearables.base import WearableAdapter
from fluctara.devices.wearables.generic_hr import GenericHRAdapter
from fluctara.devices.wearables.oura import OuraAdapter
from fluctara.devices.wearables.whoop import WHOOPAdapter


def _make_info(dtype: DeviceType = DeviceType.OPENBCI_CYTON, **kw: object) -> DeviceInfo:
    defaults: dict[str, Any] = {
        "device_type": dtype,
        "category": DeviceCategory.EEG,
        "board_id": 0,
        "sample_rate": 250,
        "eeg_channels": (1, 2, 3, 4),
        "display_name": "Test Device",
    }
    defaults.update(kw)
    return DeviceInfo(**defaults)


def _mock_aiohttp_session(resp_status: int = 200, resp_json: Any = None) -> Any:
    """Return a mock aiohttp module whose ClientSession works with async-with."""
    if resp_json is None:
        resp_json = {}

    mock_resp = AsyncMock()
    mock_resp.status = resp_status
    mock_resp.json = AsyncMock(return_value=resp_json)
    mock_resp.raise_for_status = Mock()

    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=False)

    mock_session = AsyncMock()
    mock_session.post = Mock(return_value=mock_resp)
    mock_session.get = Mock(return_value=mock_resp)
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)

    mock_aiohttp = MagicMock()
    mock_aiohttp.ClientSession = Mock(return_value=mock_session)

    return mock_aiohttp, mock_resp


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


# ===================================================================
# 4. GenericHRAdapter
# ===================================================================


class TestGenericHRAdapter:
    """Notification delivery tests for GenericHRAdapter."""

    def test_init(self) -> None:
        """GenericHRAdapter initialises in the disconnected state."""
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter

        info = DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR]
        a = GenericHRAdapter(info)
        assert a.is_connected is False

    def test_on_notification_no_callback(self) -> None:
        """Notifications arriving before streaming starts are ignored safely."""
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter

        a = GenericHRAdapter(_make_info())
        a._on_notification(None, bytes([0x00, 72]))  # should not raise

    def test_on_notification_hr_only(self) -> None:
        """HR-only BLE notifications forward heart-rate BPM to the stream callback."""
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter

        a = GenericHRAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        a._on_notification(None, bytes([0x00, 72]))
        cb.assert_called_once()
        data = cb.call_args[0][0]
        assert data["hr_bpm"] == 72

    def test_on_notification_with_rr(self) -> None:
        """BLE notifications carrying an R-R interval include hr_rr_ms in the payload."""
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter

        a = GenericHRAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        rr_raw = int(800 * 1024 / 1000)
        data = bytes([0x10, 65, rr_raw & 0xFF, (rr_raw >> 8) & 0xFF])
        a._on_notification(None, data)
        cb.assert_called_once()
        result = cb.call_args[0][0]
        assert result["hr_bpm"] == 65
        assert "hr_rr_ms" in result

    def test_on_notification_multiple_rr(self) -> None:
        """Both intervals in the packet are delivered; HRV is computed from all of them."""
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter

        a = GenericHRAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        rr1 = int(800 * 1024 / 1000)
        rr2 = int(900 * 1024 / 1000)
        data = bytes([0x10, 70, rr1 & 0xFF, (rr1 >> 8) & 0xFF, rr2 & 0xFF, (rr2 >> 8) & 0xFF])
        a._on_notification(None, data)
        assert cb.call_count == 2
        delivered = [call[0][0]["hr_rr_ms"] for call in cb.call_args_list]
        # 1/1024 s resolution, so each value is the packet's raw count converted back.
        assert delivered == [rr1 * 1000.0 / 1024.0, rr2 * 1000.0 / 1024.0]
        assert {call[0][0]["hr_bpm"] for call in cb.call_args_list} == {70}


# ===================================================================
# 5. OuraAdapter
# ===================================================================


class TestOuraAdapter:
    """Notification delivery tests for OuraAdapter."""

    def test_init(self) -> None:
        """OuraAdapter initialises in the disconnected state."""
        from fluctara.devices.wearables.oura import OuraAdapter

        info = DEVICE_CATALOG[DeviceType.OURA_RING]
        a = OuraAdapter(info)
        assert a.is_connected is False

    def test_on_notification_no_callback(self) -> None:
        """Notifications arriving without a registered callback do not raise."""
        from fluctara.devices.wearables.oura import OuraAdapter

        a = OuraAdapter(_make_info())
        a._on_notification(None, bytes([0x00, 60]))

    def test_on_notification_hr_only(self) -> None:
        """HR-only Oura BLE notifications forward hr_bpm to the callback."""
        from fluctara.devices.wearables.oura import OuraAdapter

        a = OuraAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        a._on_notification(None, bytes([0x00, 60]))
        cb.assert_called_once()
        assert cb.call_args[0][0]["hr_bpm"] == 60

    def test_on_notification_with_rr(self) -> None:
        """Oura BLE notifications carrying R-R data forward both hr_bpm and hr_rr_ms."""
        from fluctara.devices.wearables.oura import OuraAdapter

        a = OuraAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        rr_raw = int(750 * 1024 / 1000)
        data = bytes([0x10, 72, rr_raw & 0xFF, (rr_raw >> 8) & 0xFF])
        a._on_notification(None, data)
        cb.assert_called_once()
        result = cb.call_args[0][0]
        assert result["hr_bpm"] == 72
        assert "hr_rr_ms" in result


# ===================================================================
# 6. WHOOPAdapter
# ===================================================================


class TestWHOOPAdapter:
    """Notification delivery tests for WHOOPAdapter."""

    def test_init(self) -> None:
        """WHOOPAdapter initialises in the disconnected state."""
        from fluctara.devices.wearables.whoop import WHOOPAdapter

        info = DEVICE_CATALOG[DeviceType.WHOOP_BAND]
        a = WHOOPAdapter(info)
        assert a.is_connected is False

    def test_on_notification_no_callback(self) -> None:
        """Notifications arriving without a registered callback do not raise."""
        from fluctara.devices.wearables.whoop import WHOOPAdapter

        a = WHOOPAdapter(_make_info())
        a._on_notification(None, bytes([0x00, 80]))

    def test_on_notification_hr_only(self) -> None:
        """HR-only WHOOP BLE notifications forward hr_bpm to the callback."""
        from fluctara.devices.wearables.whoop import WHOOPAdapter

        a = WHOOPAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        a._on_notification(None, bytes([0x00, 80]))
        cb.assert_called_once()
        assert cb.call_args[0][0]["hr_bpm"] == 80

    def test_on_notification_with_rr(self) -> None:
        """WHOOP BLE notifications carrying R-R data forward both hr_bpm and hr_rr_ms."""
        from fluctara.devices.wearables.whoop import WHOOPAdapter

        a = WHOOPAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        rr_raw = int(850 * 1024 / 1000)
        data = bytes([0x10, 75, rr_raw & 0xFF, (rr_raw >> 8) & 0xFF])
        a._on_notification(None, data)
        cb.assert_called_once()
        result = cb.call_args[0][0]
        assert result["hr_bpm"] == 75
        assert "hr_rr_ms" in result


# ===================================================================
# 8. TerraClient — async methods
# ===================================================================


class TestTerraClientAsync:
    """Async REST client tests for TerraClient."""

    @pytest.mark.asyncio
    async def test_generate_widget_session(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Generating a Terra widget session returns the session payload."""
        monkeypatch.setenv("TERRA_API_KEY", "key")
        monkeypatch.setenv("TERRA_DEV_ID", "dev")
        from fluctara.devices.wearables.terra import TerraClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(
            200, {"session_id": "sess123", "url": "https://widget.tryterra.co/sess123"}
        )

        c = TerraClient()
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.generate_widget_session("user_ref_1")
        assert result["session_id"] == "sess123"

    @pytest.mark.asyncio
    async def test_get_activity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Fetching Terra activity returns the parsed step data."""
        monkeypatch.setenv("TERRA_API_KEY", "key")
        monkeypatch.setenv("TERRA_DEV_ID", "dev")
        from fluctara.devices.wearables.terra import TerraClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"data": [{"steps": 5000}]})

        c = TerraClient()
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_activity("uid", "2024-01-01", "2024-01-02")
        assert result["data"][0]["steps"] == 5000

    @pytest.mark.asyncio
    async def test_get_sleep(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Fetching Terra sleep returns the parsed duration record."""
        monkeypatch.setenv("TERRA_API_KEY", "key")
        monkeypatch.setenv("TERRA_DEV_ID", "dev")
        from fluctara.devices.wearables.terra import TerraClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"data": [{"duration_s": 28800}]})

        c = TerraClient()
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_sleep("uid", "2024-01-01", "2024-01-02")
        assert result["data"][0]["duration_s"] == 28800

    @pytest.mark.asyncio
    async def test_get_body(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Fetching Terra body metrics returns the parsed weight record."""
        monkeypatch.setenv("TERRA_API_KEY", "key")
        monkeypatch.setenv("TERRA_DEV_ID", "dev")
        from fluctara.devices.wearables.terra import TerraClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"data": [{"weight_kg": 75.0}]})

        c = TerraClient()
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_body("uid", "2024-01-01", "2024-01-02")
        assert result["data"][0]["weight_kg"] == 75.0

    @pytest.mark.asyncio
    async def test_get_daily(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Fetching Terra daily summaries returns the parsed calorie record."""
        monkeypatch.setenv("TERRA_API_KEY", "key")
        monkeypatch.setenv("TERRA_DEV_ID", "dev")
        from fluctara.devices.wearables.terra import TerraClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"data": [{"calories": 2200}]})

        c = TerraClient()
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_daily("uid", "2024-01-01", "2024-01-02")
        assert result["data"][0]["calories"] == 2200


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
    """OAuth REST client tests for FitbitClient."""

    @pytest.mark.asyncio
    async def test_get_activity(self) -> None:
        """Fetching Fitbit activity delegates to the OAuth GET helper."""
        from fluctara.devices.wearables.fitbit import FitbitClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"activities": []})

        c = FitbitClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_activity("2024-01-15")
        assert result == {"activities": []}

    @pytest.mark.asyncio
    async def test_get_sleep(self) -> None:
        """Fetching Fitbit sleep returns the decoded JSON payload."""
        from fluctara.devices.wearables.fitbit import FitbitClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"sleep": []})

        c = FitbitClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_sleep("2024-01-01", "2024-01-15")
        assert result == {"sleep": []}

    @pytest.mark.asyncio
    async def test_get_heart_rate(self) -> None:
        """Fetching Fitbit heart rate returns the decoded JSON payload."""
        from fluctara.devices.wearables.fitbit import FitbitClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"hr_zones": []})

        c = FitbitClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_heart_rate("2024-01-15")
        assert result == {"hr_zones": []}

    @pytest.mark.asyncio
    async def test_get_hrv(self) -> None:
        """Fetching Fitbit HRV returns the decoded JSON payload."""
        from fluctara.devices.wearables.fitbit import FitbitClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"hrv": 45})

        c = FitbitClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_hrv("2024-01-15")
        assert result == {"hrv": 45}

    @pytest.mark.asyncio
    async def test_get_spo2(self) -> None:
        """Fetching Fitbit SpO2 returns the decoded JSON payload."""
        from fluctara.devices.wearables.fitbit import FitbitClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"spo2": 98})

        c = FitbitClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_spo2("2024-01-15")
        assert result == {"spo2": 98}

    def test_auth_url_method(self) -> None:
        """Building a Fitbit authorisation URL includes code, scope, and state parameters."""
        from fluctara.devices.wearables.fitbit import FitbitClient

        c = FitbitClient()
        url = c.auth_url("http://localhost/cb", state="st1")
        assert "response_type=code" in url
        assert "scope=" in url
        assert "state=st1" in url


# ===================================================================
# 11. WithingsClient
# ===================================================================


class TestWithingsClient:
    """Withings OAuth client formats sleep dates as YYYY-MM-DD and validates measure ranges."""

    @pytest.mark.asyncio
    async def test_get_measure_and_get_sleep_over_loopback_http(self) -> None:
        """Loopback HTTP requests carry encoded measure times and YYYY-MM-DD sleep days."""
        import socket
        from datetime import UTC, date, datetime, timedelta, timezone

        from aiohttp import web

        from fluctara.devices.wearables.withings import WithingsClient

        seen: list[tuple[str, dict[str, str], str | None]] = []

        async def _handler(request: web.Request) -> web.Response:
            seen.append((request.path, dict(request.query), request.headers.get("Authorization")))
            return web.json_response({"body": {"path": request.path}})

        app = web.Application()
        app.router.add_get("/{tail:.*}", _handler)
        runner = web.AppRunner(app)
        await runner.setup()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        site = web.SockSite(runner, sock)
        await site.start()
        try:
            c = WithingsClient()
            c.API_BASE = f"http://127.0.0.1:{port}"
            c.credentials.access_token = "tok"
            c.credentials.expires_at = time.time() + 3600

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
        finally:
            await runner.cleanup()

        assert seen == [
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
        monkeypatch: pytest.MonkeyPatch,
        start: Any,
        end: Any,
    ) -> None:
        """Invalid dates, floats, None, booleans, injections, and reversed ranges fail closed."""
        from fluctara.devices.wearables.withings import WithingsClient

        async def _no_http(path: str) -> dict[str, Any]:
            raise AssertionError(f"unexpected HTTP call: {path}")

        c = WithingsClient()
        monkeypatch.setattr(c, "api_get", _no_http)
        with pytest.raises(ValueError):
            await c.get_sleep(start, end)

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
        monkeypatch: pytest.MonkeyPatch,
        start: Any,
        end: Any,
        meas_type: Any,
    ) -> None:
        """Measure requests refuse booleans, strings, floats, None, and reversed windows."""
        from fluctara.devices.wearables.withings import WithingsClient

        async def _no_http(path: str) -> dict[str, Any]:
            raise AssertionError(f"unexpected HTTP call: {path}")

        c = WithingsClient()
        monkeypatch.setattr(c, "api_get", _no_http)
        with pytest.raises(ValueError):
            await c.get_measure(start, end, meas_type=meas_type)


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
    """OAuth REST client tests for HuaweiHealthClient."""

    @pytest.mark.asyncio
    async def test_get_activity(self) -> None:
        """Fetching Huawei Health activity returns the parsed payload."""
        from fluctara.devices.wearables.huawei import HuaweiHealthClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"calories": 300})

        c = HuaweiHealthClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_activity("2024-01-15")
        assert result == {"calories": 300}

    @pytest.mark.asyncio
    async def test_get_sleep(self) -> None:
        """Fetching Huawei Health sleep returns the parsed payload."""
        from fluctara.devices.wearables.huawei import HuaweiHealthClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"sleep_h": 7.5})

        c = HuaweiHealthClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_sleep("2024-01-15")
        assert result == {"sleep_h": 7.5}

    @pytest.mark.asyncio
    async def test_get_heart_rate(self) -> None:
        """Fetching Huawei Health heart rate returns the parsed payload."""
        from fluctara.devices.wearables.huawei import HuaweiHealthClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"resting_hr": 62})

        c = HuaweiHealthClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_heart_rate("2024-01-15")
        assert result == {"resting_hr": 62}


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
        import socket

        from aiohttp import web

        from fluctara.devices.wearables.whoop import WhoopCloudClient

        seen: list[tuple[str, str | None]] = []

        async def _handler(request: web.Request) -> web.Response:
            seen.append((request.path, request.headers.get("Authorization")))
            return web.json_response({"path": request.path})

        app = web.Application()
        app.router.add_get("/v2/{tail:.*}", _handler)
        runner = web.AppRunner(app)
        await runner.setup()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        site = web.SockSite(runner, sock)
        await site.start()
        try:
            client = WhoopCloudClient()
            client.API_BASE = f"http://127.0.0.1:{port}/v2/"
            client.credentials.access_token = "whoop-session-value"
            client.credentials.expires_at = time.time() + 3600

            assert await client.get_recovery() == {"path": "/v2/recovery"}
            assert await client.get_cycle() == {"path": "/v2/cycle"}
            assert await client.get_sleep() == {"path": "/v2/activity/sleep"}
            assert await client.get_workout() == {"path": "/v2/activity/workout"}
        finally:
            await runner.cleanup()

        assert seen == [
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
        import socket

        from aiohttp import web

        from fluctara.devices.wearables.polar import PolarCloudClient

        seen: list[tuple[str, str | None]] = []

        async def _handler(request: web.Request) -> web.Response:
            seen.append((request.path, request.headers.get("Authorization")))
            return web.json_response({"path": request.path})

        app = web.Application()
        app.router.add_get("/v3/{tail:.*}", _handler)
        runner = web.AppRunner(app)
        await runner.setup()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        site = web.SockSite(runner, sock)
        await site.start()
        try:
            client = PolarCloudClient()
            client.API_BASE = f"http://127.0.0.1:{port}/v3"
            client.credentials.access_token = "polar-session-value"
            client.credentials.expires_at = time.time() + 3600

            assert await client.get_daily_activity("2026-12-07") == {
                "path": "/v3/users/daily-activity/2026-12-07"
            }
            assert await client.get_sleep("2026-12-07") == {"path": "/v3/users/sleep/2026-12-07"}
            assert await client.get_heart_rate("2026-12-07") == {
                "path": "/v3/users/continuous-heart-rate/2026-12-07"
            }
        finally:
            await runner.cleanup()

        assert seen == [
            ("/v3/users/daily-activity/2026-12-07", "Bearer polar-session-value"),
            ("/v3/users/sleep/2026-12-07", "Bearer polar-session-value"),
            ("/v3/users/continuous-heart-rate/2026-12-07", "Bearer polar-session-value"),
        ]

    @pytest.mark.asyncio
    async def test_refresh_without_aiohttp_raises_runtime_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """OAuth token refresh fails closed with RuntimeError when aiohttp is absent."""
        from fluctara.devices.wearables.polar import PolarCloudClient

        client = PolarCloudClient()
        client.credentials.access_token = "expired"
        client.credentials.refresh_token = "rt-polar-1"
        client.credentials.expires_at = 1.0

        monkeypatch.setitem(sys.modules, "aiohttp", None)
        with pytest.raises(RuntimeError, match="aiohttp required"):
            await client._refresh()
