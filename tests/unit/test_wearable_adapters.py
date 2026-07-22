# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Wearable Adapters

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
    info = DEVICE_CATALOG[DeviceType.OURA_RING]
    adapter = OuraAdapter(info)
    assert adapter.device_info.display_name == "Oura Ring"
    assert not adapter.is_connected


def test_whoop_adapter_init() -> None:
    info = DEVICE_CATALOG[DeviceType.WHOOP_BAND]
    adapter = WHOOPAdapter(info)
    assert adapter.device_info.display_name == "WHOOP Band"


def test_generic_hr_adapter_init() -> None:
    info = DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR]
    adapter = GenericHRAdapter(info)
    assert adapter.device_info.display_name == "Generic BLE Heart Rate"


def test_parse_hr_8bit() -> None:
    data = bytes([0x00, 72])
    result = WearableAdapter.parse_hr_notification(data)
    assert result["hr_bpm"] == 72
    assert result["rr_intervals_ms"] == []


def test_parse_hr_16bit_with_rr() -> None:
    # flags: 16-bit HR (0x01) + RR present (0x10) = 0x11
    hr_low, hr_high = 140, 0
    rr_low, rr_high = 0, 4  # 1024 raw = 1000ms
    data = bytes([0x11, hr_low, hr_high, rr_low, rr_high])
    result = WearableAdapter.parse_hr_notification(data)
    assert result["hr_bpm"] == 140
    assert len(result["rr_intervals_ms"]) == 1
    assert abs(result["rr_intervals_ms"][0] - 1000.0) < 1.0


def test_catalog_includes_wearables() -> None:
    wearable_types = [
        DeviceType.OURA_RING,
        DeviceType.WHOOP_BAND,
        DeviceType.GENERIC_BLE_HR,
    ]
    for dt in wearable_types:
        assert dt in DEVICE_CATALOG
        assert DEVICE_CATALOG[dt].category == DeviceCategory.WEARABLE


def test_base_adapter_properties() -> None:
    info = DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR]
    adapter = WearableAdapter(info)
    assert not adapter.is_connected
    assert adapter.device_info is info


# ===================================================================
# 4. GenericHRAdapter
# ===================================================================


class TestGenericHRAdapter:
    def test_init(self) -> None:
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter

        info = DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR]
        a = GenericHRAdapter(info)
        assert a.is_connected is False

    def test_on_notification_no_callback(self) -> None:
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter

        a = GenericHRAdapter(_make_info())
        a._on_notification(None, bytes([0x00, 72]))  # should not raise

    def test_on_notification_hr_only(self) -> None:
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter

        a = GenericHRAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        a._on_notification(None, bytes([0x00, 72]))
        cb.assert_called_once()
        data = cb.call_args[0][0]
        assert data["hr_bpm"] == 72

    def test_on_notification_with_rr(self) -> None:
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
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter

        a = GenericHRAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        rr1 = int(800 * 1024 / 1000)
        rr2 = int(900 * 1024 / 1000)
        data = bytes([0x10, 70, rr1 & 0xFF, (rr1 >> 8) & 0xFF, rr2 & 0xFF, (rr2 >> 8) & 0xFF])
        a._on_notification(None, data)
        cb.assert_called_once()
        result = cb.call_args[0][0]
        # The last RR interval wins (loop overwrites hr_rr_ms)
        assert "hr_rr_ms" in result


# ===================================================================
# 5. OuraAdapter
# ===================================================================


class TestOuraAdapter:
    def test_init(self) -> None:
        from fluctara.devices.wearables.oura import OuraAdapter

        info = DEVICE_CATALOG[DeviceType.OURA_RING]
        a = OuraAdapter(info)
        assert a.is_connected is False

    def test_on_notification_no_callback(self) -> None:
        from fluctara.devices.wearables.oura import OuraAdapter

        a = OuraAdapter(_make_info())
        a._on_notification(None, bytes([0x00, 60]))

    def test_on_notification_hr_only(self) -> None:
        from fluctara.devices.wearables.oura import OuraAdapter

        a = OuraAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        a._on_notification(None, bytes([0x00, 60]))
        cb.assert_called_once()
        assert cb.call_args[0][0]["hr_bpm"] == 60

    def test_on_notification_with_rr(self) -> None:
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
    def test_init(self) -> None:
        from fluctara.devices.wearables.whoop import WHOOPAdapter

        info = DEVICE_CATALOG[DeviceType.WHOOP_BAND]
        a = WHOOPAdapter(info)
        assert a.is_connected is False

    def test_on_notification_no_callback(self) -> None:
        from fluctara.devices.wearables.whoop import WHOOPAdapter

        a = WHOOPAdapter(_make_info())
        a._on_notification(None, bytes([0x00, 80]))

    def test_on_notification_hr_only(self) -> None:
        from fluctara.devices.wearables.whoop import WHOOPAdapter

        a = WHOOPAdapter(_make_info())
        cb = Mock()
        a.start_stream(cb)
        a._on_notification(None, bytes([0x00, 80]))
        cb.assert_called_once()
        assert cb.call_args[0][0]["hr_bpm"] == 80

    def test_on_notification_with_rr(self) -> None:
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
    @pytest.mark.asyncio
    async def test_generate_widget_session(self, monkeypatch: pytest.MonkeyPatch) -> None:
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
    @pytest.mark.asyncio
    async def test_get_stress(self) -> None:
        from fluctara.devices.wearables.garmin import GarminClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"stress": 42})

        c = GarminClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_stress("2024-01-15")
        assert result == {"stress": 42}

    @pytest.mark.asyncio
    async def test_get_body_battery(self) -> None:
        from fluctara.devices.wearables.garmin import GarminClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"bb": 85})

        c = GarminClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_body_battery("2024-01-15")
        assert result == {"bb": 85}

    @pytest.mark.asyncio
    async def test_get_sleep(self) -> None:
        from fluctara.devices.wearables.garmin import GarminClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"sleep": "deep"})

        c = GarminClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_sleep("2024-01-15")
        assert result == {"sleep": "deep"}

    @pytest.mark.asyncio
    async def test_get_activity(self) -> None:
        from fluctara.devices.wearables.garmin import GarminClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"steps": 10000})

        c = GarminClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_activity("2024-01-15")
        assert result == {"steps": 10000}

    @pytest.mark.asyncio
    async def test_get_heart_rate(self) -> None:
        from fluctara.devices.wearables.garmin import GarminClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"hr": 72})

        c = GarminClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_heart_rate("2024-01-15")
        assert result == {"hr": 72}


# ===================================================================
# 10. FitbitClient
# ===================================================================


class TestFitbitClient:
    @pytest.mark.asyncio
    async def test_get_activity(self) -> None:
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
        from fluctara.devices.wearables.fitbit import FitbitClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"spo2": 98})

        c = FitbitClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_spo2("2024-01-15")
        assert result == {"spo2": 98}

    def test_auth_url_method(self) -> None:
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
    @pytest.mark.asyncio
    async def test_get_measure(self) -> None:
        from fluctara.devices.wearables.withings import WithingsClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"body": {"measuregrps": []}})

        c = WithingsClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_measure(1700000000, 1700086400, meas_type=1)
        assert result == {"body": {"measuregrps": []}}

    @pytest.mark.asyncio
    async def test_get_sleep(self) -> None:
        from fluctara.devices.wearables.withings import WithingsClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"body": {"series": []}})

        c = WithingsClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_sleep(1700000000, 1700086400)
        assert result == {"body": {"series": []}}


# ===================================================================
# 12. EightSleepClient
# ===================================================================


class TestEightSleepClient:
    @pytest.mark.asyncio
    async def test_get_user_device(self) -> None:
        from fluctara.devices.wearables.eightsleep import EightSleepClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"devices": ["pod_pro"]})

        c = EightSleepClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_user_device()
        assert result == {"devices": ["pod_pro"]}

    @pytest.mark.asyncio
    async def test_get_sleep_fitness(self) -> None:
        from fluctara.devices.wearables.eightsleep import EightSleepClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"score": 85})

        c = EightSleepClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_sleep_fitness("2024-01-15")
        assert result == {"score": 85}

    @pytest.mark.asyncio
    async def test_get_intervals(self) -> None:
        from fluctara.devices.wearables.eightsleep import EightSleepClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"intervals": []})

        c = EightSleepClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_intervals("2024-01-15")
        assert result == {"intervals": []}


# ===================================================================
# 13. HuaweiHealthClient
# ===================================================================


class TestHuaweiHealthClient:
    @pytest.mark.asyncio
    async def test_get_activity(self) -> None:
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
    @pytest.mark.asyncio
    async def test_get_steps(self) -> None:
        from fluctara.devices.wearables.samsung import SamsungHealthClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"steps": 8500})

        c = SamsungHealthClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_steps("2024-01-15")
        assert result == {"steps": 8500}

    @pytest.mark.asyncio
    async def test_get_sleep(self) -> None:
        from fluctara.devices.wearables.samsung import SamsungHealthClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"sleep": "good"})

        c = SamsungHealthClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_sleep("2024-01-15")
        assert result == {"sleep": "good"}

    @pytest.mark.asyncio
    async def test_get_heart_rate(self) -> None:
        from fluctara.devices.wearables.samsung import SamsungHealthClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"hr_avg": 70})

        c = SamsungHealthClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_heart_rate("2024-01-15")
        assert result == {"hr_avg": 70}
