# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Adapter Tests
"""Tests for all device adapters — biofeedback, neuro, wearables."""

from __future__ import annotations

import sys
import time
import weakref
from queue import Queue
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

import pytest

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType

if TYPE_CHECKING:
    from fluctara.devices._normaliser import NormaliserSession


def _check_stream_lifetime(adapter: NormaliserSession) -> None:
    """The adapter owns the only remaining reference until stop or session close."""
    adapter.open_session()
    for close in (False, True):
        receiver: Queue[dict[str, Any]] = Queue()
        reference = weakref.ref(receiver)
        adapter.start_stream(receiver.put_nowait)
        del receiver
        assert reference() is not None
        if close:
            adapter.close_session()
            assert not adapter.session_open
        else:
            adapter.stop_stream()
            assert adapter.session_open
        assert reference() is None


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


# ---------------------------------------------------------------------------
# Biofeedback __init__ re-exports
# ---------------------------------------------------------------------------
class TestBiofeedbackInit:
    def test_exports(self) -> None:
        """Every public biofeedback export resolves to its concrete implementation class."""
        from fluctara.devices.biofeedback import (
            ApolloNeuroAdapter,
            EmotiBitAdapter,
            HeartMathAdapter,
            LiefAdapter,
            SpireAdapter,
            apollo_neuro,
            emotibit,
            heartmath,
            lief,
            spire,
        )

        assert ApolloNeuroAdapter is apollo_neuro.ApolloNeuroAdapter
        assert EmotiBitAdapter is emotibit.EmotiBitAdapter
        assert HeartMathAdapter is heartmath.HeartMathAdapter
        assert LiefAdapter is lief.LiefAdapter
        assert SpireAdapter is spire.SpireAdapter


# ---------------------------------------------------------------------------
# ApolloNeuroAdapter
# ---------------------------------------------------------------------------
class TestApolloNeuro:
    def test_init_state(self) -> None:
        """A fresh adapter reports no connection, because none can exist."""
        from fluctara.devices.biofeedback.apollo_neuro import ApolloNeuroAdapter

        a = ApolloNeuroAdapter(DEVICE_CATALOG[DeviceType.APOLLO_NEURO])
        assert a.is_connected is False

    def test_connect_is_refused_with_the_catalogue_requirement(self) -> None:
        """Connecting refuses and names what a real connection would need."""
        from fluctara.devices.biofeedback.apollo_neuro import ApolloNeuroAdapter
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable

        a = ApolloNeuroAdapter(DEVICE_CATALOG[DeviceType.APOLLO_NEURO])
        with pytest.raises(ProviderIntegrationUnavailable) as refusal:
            a.connect()
        assert refusal.value.provider == "apollo_neuro"
        assert refusal.value.requirement
        assert a.is_connected is False
        a.disconnect()  # closing nothing is not an error
        assert a.is_connected is False

    def test_modes_are_published_without_claiming_delivery(self) -> None:
        """The mode catalogue is readable; delivering one is refused."""
        from fluctara.devices.biofeedback.apollo_neuro import (
            APOLLO_MODES,
            ApolloNeuroAdapter,
        )
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable

        a = ApolloNeuroAdapter(DEVICE_CATALOG[DeviceType.APOLLO_NEURO])
        assert a.modes() == APOLLO_MODES
        for mode in APOLLO_MODES:
            with pytest.raises(ProviderIntegrationUnavailable):
                a.start_mode(mode, intensity=75)

    def test_start_mode_invalid(self) -> None:
        """An unknown mode is refused as unknown before the integration refusal."""
        from fluctara.devices.biofeedback.apollo_neuro import ApolloNeuroAdapter

        a = ApolloNeuroAdapter(DEVICE_CATALOG[DeviceType.APOLLO_NEURO])
        with pytest.raises(ValueError, match="Unknown mode"):
            a.start_mode("nonexistent")

    def test_stop_mode_is_harmless(self) -> None:
        """Stopping is accepted and does nothing; no mode can be running."""
        from fluctara.devices.biofeedback.apollo_neuro import ApolloNeuroAdapter

        a = ApolloNeuroAdapter(DEVICE_CATALOG[DeviceType.APOLLO_NEURO])
        a.stop_mode()


# ---------------------------------------------------------------------------
# BrainFlow guard
# ---------------------------------------------------------------------------
class TestBrainFlowCatalogueGuard:
    def test_a_device_without_a_local_board_is_refused(self) -> None:
        """A device the catalogue gives no BrainFlow path is refused, not opened as synthetic.

        BrainFlow reads board ``-1`` as its synthetic board, so opening one for a device whose
        catalogue entry carries no board would stream generated samples under that device's name.
        """
        from fluctara.devices.errors import DeviceNotIntegratedError
        from fluctara.devices.neuro.focuscalm import FocusCalmAdapter

        info = DEVICE_CATALOG[DeviceType.FOCUSCALM]
        assert info.board_id == -1
        assert info.server_connectable is False
        adapter = FocusCalmAdapter(info)
        with pytest.raises(DeviceNotIntegratedError, match="cannot be connected by this server"):
            adapter.connect()
        assert adapter.is_connected is False


# ---------------------------------------------------------------------------
# EmotiBitAdapter
# ---------------------------------------------------------------------------
class TestEmotiBit:
    def test_init_state(self) -> None:
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        e = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        assert e.session_open is False

    def test_connect_disconnect(self) -> None:
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        e = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        e.open_session()
        assert e.session_open is True
        e.close_session()
        assert e.session_open is False

    def test_start_stop_stream(self) -> None:
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        e = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        _check_stream_lifetime(e)

    def test_restart_requires_a_new_listener(self) -> None:
        """Closing and reopening must never resume delivery to the previous receiver."""
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        adapter = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        first: list[dict[str, Any]] = []
        second: list[dict[str, Any]] = []
        adapter.open_session()
        adapter.start_stream(first.append)
        adapter.ingest({"eda": 2.3})
        adapter.close_session()
        adapter.ingest({"eda": 2.3})
        adapter.open_session()
        adapter.ingest({"eda": 2.3})
        adapter.start_stream(second.append)
        adapter.ingest({"eda": 2.3})
        adapter.stop_stream()
        adapter.ingest({"eda": 2.3})
        adapter.close_session()
        assert first == [{"eda_us": 2.3}]
        assert second == [{"eda_us": 2.3}]

    def test_ingest_no_callback(self) -> None:
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        e = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        e.ingest({"eda": 1.5})  # should not raise

    def test_ingest_eda(self) -> None:
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        e = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        received: list[dict[str, Any]] = []
        e.start_stream(received.append)
        e.ingest({"eda": 2.3})
        assert received == [{"eda_us": 2.3}]

    def test_ingest_ppg(self) -> None:
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        e = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        received: list[dict[str, Any]] = []
        e.start_stream(received.append)
        e.ingest({"ppg_ir": 1000})
        assert received == [{"ppg_ir": 1000}]

    def test_ingest_temp(self) -> None:
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        e = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        received: list[dict[str, Any]] = []
        e.start_stream(received.append)
        e.ingest({"temp_c": 36.5})
        assert received == [{"skin_temp_c": 36.5}]

    def test_ingest_accel(self) -> None:
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        e = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        received: list[dict[str, Any]] = []
        e.start_stream(received.append)
        e.ingest({"accel": [0.1, 0.2, 9.8]})
        assert received == [{"accel_g": [0.1, 0.2, 9.8]}]

    def test_ingest_multi(self) -> None:
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        e = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        received: list[dict[str, Any]] = []
        e.start_stream(received.append)
        e.ingest({"eda": 1.0, "ppg_ir": 500, "temp_c": 35.0, "accel": [0, 0, 1]})
        assert len(received) == 1
        data = received[0]
        assert data["eda_us"] == 1.0
        assert data["ppg_ir"] == 500
        assert data["skin_temp_c"] == 35.0
        assert data["accel_g"] == [0, 0, 1]

    def test_ingest_empty_payload(self) -> None:
        from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter

        e = EmotiBitAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
        received: list[dict[str, Any]] = []
        e.start_stream(received.append)
        e.ingest({"unknown_key": 42})
        assert received == []


# ---------------------------------------------------------------------------
# HeartMathAdapter
# ---------------------------------------------------------------------------
class TestHeartMath:
    def test_init_state(self) -> None:
        """Unmeasured coherence starts as None rather than a fabricated 0.0."""
        from fluctara.devices.biofeedback.heartmath import HeartMathAdapter

        h = HeartMathAdapter(DEVICE_CATALOG[DeviceType.HEARTMATH])
        assert h.is_connected is False
        assert h.coherence is None

    def test_inherits_wearable(self) -> None:
        from fluctara.devices.biofeedback.heartmath import HeartMathAdapter
        from fluctara.devices.wearables.base import WearableAdapter

        assert issubclass(HeartMathAdapter, WearableAdapter)

    def test_on_notification_no_callback(self) -> None:
        from fluctara.devices.biofeedback.heartmath import HeartMathAdapter

        h = HeartMathAdapter(DEVICE_CATALOG[DeviceType.HEARTMATH])
        h._on_notification(None, bytes([0x00, 72]))  # should not raise

    def test_on_notification_omits_coherence_for_hr_and_rr(self) -> None:
        """Heart-rate and R-R payloads omit coherence instead of fabricating 0.0."""
        from fluctara.devices.biofeedback.heartmath import HeartMathAdapter

        h = HeartMathAdapter(DEVICE_CATALOG[DeviceType.HEARTMATH])
        received: list[dict[str, Any]] = []
        h.start_stream(received.append)

        # HR-only packet (flags=0x00, HR=72)
        h._on_notification(None, bytes([0x00, 72]))
        assert received == [{"hr_bpm": 72}]

        # HR + R-R packet (flags=0x10, HR=65, RR~800 ms)
        rr_raw = int(800 * 1024 / 1000)
        data = bytes([0x10, 65, rr_raw & 0xFF, (rr_raw >> 8) & 0xFF])
        h._on_notification(None, data)
        assert len(received) == 2
        assert received[1]["hr_bpm"] == 65
        assert "hr_rr_ms" in received[1]
        assert "coherence" not in received[1]


# ---------------------------------------------------------------------------
# LiefAdapter
# ---------------------------------------------------------------------------
class TestLief:
    def test_init(self) -> None:
        from fluctara.devices.biofeedback.lief import LiefAdapter

        a = LiefAdapter(DEVICE_CATALOG[DeviceType.LIEF])
        assert a.is_connected is False

    def test_on_notification_no_callback(self) -> None:
        from fluctara.devices.biofeedback.lief import LiefAdapter

        a = LiefAdapter(DEVICE_CATALOG[DeviceType.LIEF])
        a._on_notification(None, bytes([0x00, 70]))

    def test_on_notification_hr(self) -> None:
        from fluctara.devices.biofeedback.lief import LiefAdapter

        a = LiefAdapter(DEVICE_CATALOG[DeviceType.LIEF])
        received: list[dict[str, Any]] = []
        a.start_stream(received.append)
        a._on_notification(None, bytes([0x00, 80]))
        assert len(received) == 1
        assert received[0]["hr_bpm"] == 80

    def test_on_notification_with_rr(self) -> None:
        from fluctara.devices.biofeedback.lief import LiefAdapter

        a = LiefAdapter(DEVICE_CATALOG[DeviceType.LIEF])
        received: list[dict[str, Any]] = []
        a.start_stream(received.append)
        rr_raw = int(750 * 1024 / 1000)
        data = bytes([0x10, 72, rr_raw & 0xFF, (rr_raw >> 8) & 0xFF])
        a._on_notification(None, data)
        assert len(received) == 1
        result = received[0]
        assert result["hr_bpm"] == 72
        assert "hr_rr_ms" in result


# ---------------------------------------------------------------------------
# SpireAdapter
# ---------------------------------------------------------------------------
class TestSpire:
    def test_init_state(self) -> None:
        from fluctara.devices.biofeedback.spire import SpireAdapter

        s = SpireAdapter(DEVICE_CATALOG[DeviceType.SPIRE])
        assert s.session_open is False

    def test_connect_disconnect(self) -> None:
        from fluctara.devices.biofeedback.spire import SpireAdapter

        s = SpireAdapter(DEVICE_CATALOG[DeviceType.SPIRE])
        s.open_session()
        assert s.session_open is True
        s.close_session()
        assert s.session_open is False

    def test_start_stop_stream(self) -> None:
        from fluctara.devices.biofeedback.spire import SpireAdapter

        s = SpireAdapter(DEVICE_CATALOG[DeviceType.SPIRE])
        _check_stream_lifetime(s)

    def test_restart_requires_a_new_listener(self) -> None:
        """Closing and reopening must never resume delivery to the previous receiver."""
        from fluctara.devices.biofeedback.spire import SpireAdapter

        adapter = SpireAdapter(DEVICE_CATALOG[DeviceType.SPIRE])
        first: list[dict[str, Any]] = []
        second: list[dict[str, Any]] = []
        adapter.open_session()
        adapter.start_stream(first.append)
        adapter.ingest({"breath_rate": 14})
        adapter.close_session()
        adapter.ingest({"breath_rate": 14})
        adapter.open_session()
        adapter.ingest({"breath_rate": 14})
        adapter.start_stream(second.append)
        adapter.ingest({"breath_rate": 14})
        adapter.stop_stream()
        adapter.ingest({"breath_rate": 14})
        adapter.close_session()
        assert first == [{"breath_rate_bpm": 14}]
        assert second == [{"breath_rate_bpm": 14}]

    def test_ingest_no_callback(self) -> None:
        from fluctara.devices.biofeedback.spire import SpireAdapter

        s = SpireAdapter(DEVICE_CATALOG[DeviceType.SPIRE])
        s.ingest({"breath_rate": 14})

    def test_ingest_breath_rate(self) -> None:
        from fluctara.devices.biofeedback.spire import SpireAdapter

        s = SpireAdapter(DEVICE_CATALOG[DeviceType.SPIRE])
        received: list[dict[str, Any]] = []
        s.start_stream(received.append)
        s.ingest({"breath_rate": 14})
        assert received == [{"breath_rate_bpm": 14}]

    def test_ingest_state(self) -> None:
        from fluctara.devices.biofeedback.spire import SpireAdapter

        s = SpireAdapter(DEVICE_CATALOG[DeviceType.SPIRE])
        received: list[dict[str, Any]] = []
        s.start_stream(received.append)
        s.ingest({"state": "calm"})
        assert received == [{"breath_state": "calm"}]

    def test_ingest_both(self) -> None:
        from fluctara.devices.biofeedback.spire import SpireAdapter

        s = SpireAdapter(DEVICE_CATALOG[DeviceType.SPIRE])
        received: list[dict[str, Any]] = []
        s.start_stream(received.append)
        s.ingest({"breath_rate": 12, "state": "focus"})
        assert len(received) == 1
        data = received[0]
        assert data["breath_rate_bpm"] == 12
        assert data["breath_state"] == "focus"

    def test_ingest_empty(self) -> None:
        from fluctara.devices.biofeedback.spire import SpireAdapter

        s = SpireAdapter(DEVICE_CATALOG[DeviceType.SPIRE])
        received: list[dict[str, Any]] = []
        s.start_stream(received.append)
        s.ingest({"unknown": 1})
        assert received == []


# ---------------------------------------------------------------------------
# EmotivAdapter
# ---------------------------------------------------------------------------
class TestEmotiv:
    def test_init_reads_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("EMOTIV_CLIENT_ID", "test_id")
        monkeypatch.setenv("EMOTIV_CLIENT_SECRET", "test_secret")
        from fluctara.devices.neuro.emotiv import EmotivAdapter

        e = EmotivAdapter(DEVICE_CATALOG[DeviceType.EMOTIV_EPOC_X])
        assert e._client_id == "test_id"
        assert e._client_secret == "test_secret"

    def test_init_default_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("EMOTIV_CLIENT_ID", raising=False)
        monkeypatch.delenv("EMOTIV_CLIENT_SECRET", raising=False)
        from fluctara.devices.neuro.emotiv import EmotivAdapter

        e = EmotivAdapter(DEVICE_CATALOG[DeviceType.EMOTIV_EPOC_X])
        assert e._client_id == ""
        assert e._client_secret == ""

    def test_connect_disconnect(self) -> None:
        from fluctara.devices.neuro.emotiv import EmotivAdapter

        e = EmotivAdapter(DEVICE_CATALOG[DeviceType.EMOTIV_EPOC_X])
        assert e.session_open is False
        e.open_session()
        assert e.session_open is True
        e.close_session()
        assert e.session_open is False

    def test_start_stop_stream(self) -> None:
        from fluctara.devices.neuro.emotiv import EmotivAdapter

        e = EmotivAdapter(DEVICE_CATALOG[DeviceType.EMOTIV_EPOC_X])
        _check_stream_lifetime(e)


# ---------------------------------------------------------------------------
# FocusCalmAdapter
# ---------------------------------------------------------------------------
class TestFocusCalm:
    def test_init(self) -> None:
        from fluctara.devices.neuro.focuscalm import FocusCalmAdapter

        f = FocusCalmAdapter(DEVICE_CATALOG[DeviceType.FOCUSCALM])
        assert f.is_connected is False
        assert f.samples_received == 0

    def test_inherits_brainflow(self) -> None:
        from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter
        from fluctara.devices.neuro.focuscalm import FocusCalmAdapter

        assert issubclass(FocusCalmAdapter, BrainFlowAdapter)


# ---------------------------------------------------------------------------
# MendiAdapter
# ---------------------------------------------------------------------------
class TestMendi:
    def test_init_state(self) -> None:
        from fluctara.devices.neuro.mendi import MendiAdapter

        m = MendiAdapter(DEVICE_CATALOG[DeviceType.MENDI_FNIRS])
        assert m.session_open is False

    def test_connect_disconnect(self) -> None:
        from fluctara.devices.neuro.mendi import MendiAdapter

        m = MendiAdapter(DEVICE_CATALOG[DeviceType.MENDI_FNIRS])
        m.open_session()
        assert m.session_open is True
        m.open_session(mac_address="AA:BB:CC:DD:EE:FF")
        assert m.session_open is True
        m.close_session()
        assert m.session_open is False

    def test_start_stop_stream(self) -> None:
        from fluctara.devices.neuro.mendi import MendiAdapter

        m = MendiAdapter(DEVICE_CATALOG[DeviceType.MENDI_FNIRS])
        _check_stream_lifetime(m)

    def test_fnirs_service_uuid(self) -> None:
        from fluctara.devices.neuro.mendi import MendiAdapter

        assert MendiAdapter.FNIRS_SERVICE == "6e400001-b5a3-f393-e0a9-e50e24dcca9e"


# ---------------------------------------------------------------------------
# AppleWatchAdapter
# ---------------------------------------------------------------------------
class TestAppleWatch:
    def test_init(self) -> None:
        from fluctara.devices.wearables.apple_watch import AppleWatchAdapter

        a = AppleWatchAdapter(DEVICE_CATALOG[DeviceType.APPLE_WATCH])
        assert a.is_connected is False

    def test_ingest_no_callback(self) -> None:
        from fluctara.devices.wearables.apple_watch import AppleWatchAdapter

        a = AppleWatchAdapter(DEVICE_CATALOG[DeviceType.APPLE_WATCH])
        a.ingest({"hr_bpm": 72})

    def test_ingest_hr(self) -> None:
        from fluctara.devices.wearables.apple_watch import AppleWatchAdapter

        a = AppleWatchAdapter(DEVICE_CATALOG[DeviceType.APPLE_WATCH])
        received: list[dict[str, Any]] = []
        a.start_stream(received.append)
        a.ingest({"hr_bpm": 72})
        assert received == [{"hr_bpm": 72}]

    def test_ingest_rr(self) -> None:
        from fluctara.devices.wearables.apple_watch import AppleWatchAdapter

        a = AppleWatchAdapter(DEVICE_CATALOG[DeviceType.APPLE_WATCH])
        received: list[dict[str, Any]] = []
        a.start_stream(received.append)
        a.ingest({"hr_rr_ms": 850})
        assert received == [{"hr_rr_ms": 850}]

    def test_ingest_both(self) -> None:
        from fluctara.devices.wearables.apple_watch import AppleWatchAdapter

        a = AppleWatchAdapter(DEVICE_CATALOG[DeviceType.APPLE_WATCH])
        received: list[dict[str, Any]] = []
        a.start_stream(received.append)
        a.ingest({"hr_bpm": 65, "hr_rr_ms": 920})
        assert len(received) == 1
        data = received[0]
        assert data["hr_bpm"] == 65
        assert data["hr_rr_ms"] == 920

    def test_ingest_empty(self) -> None:
        from fluctara.devices.wearables.apple_watch import AppleWatchAdapter

        a = AppleWatchAdapter(DEVICE_CATALOG[DeviceType.APPLE_WATCH])
        received: list[dict[str, Any]] = []
        a.start_stream(received.append)
        a.ingest({"steps": 5000})
        assert received == []


# ---------------------------------------------------------------------------
# OAuthClient subclasses (EightSleep, Fitbit, Garmin, Huawei, Samsung, Withings)
# ---------------------------------------------------------------------------
class TestOAuthClients:
    def test_eightsleep_publishes_no_endpoint_to_call(self) -> None:
        """Eight Sleep documents no API, so the client holds no address and refuses."""
        from fluctara.devices.wearables.eightsleep import EightSleepClient

        client = EightSleepClient()
        assert client.ENV_PREFIX == "EIGHTSLEEP"
        assert not hasattr(client, "API_BASE")
        assert client.is_authenticated is False

    def test_fitbit_attrs_and_auth_url(self) -> None:
        """The retired client cannot construct a redirect or use a saved grant."""
        from fluctara.devices.oauth import OAuthClient
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
        from fluctara.devices.wearables.fitbit import SCOPES, FitbitClient

        client = FitbitClient()
        assert isinstance(client, OAuthClient)
        assert client.ENV_PREFIX == "FITBIT"
        assert client.AUTH_URL == client.TOKEN_URL == client.API_BASE == SCOPES == ""
        assert "_client_id" not in vars(client)
        assert "_client_secret" not in vars(client)
        assert client.credentials.access_token == client.credentials.refresh_token == ""
        assert client.credentials is not FitbitClient().credentials
        with pytest.raises(ProviderIntegrationUnavailable, match="Google Health API"):
            client.get_auth_url("https://example.org/callback", "heartrate", "xyz")

    def test_garmin_attrs(self) -> None:
        from fluctara.devices.wearables.garmin import GarminClient

        c = GarminClient()
        assert c.ENV_PREFIX == "GARMIN"
        assert (urlsplit(c.API_BASE).hostname or "").endswith(".garmin.com")

    def test_huawei_attrs(self) -> None:
        from fluctara.devices.wearables.huawei import HuaweiHealthClient

        c = HuaweiHealthClient()
        assert c.ENV_PREFIX == "HUAWEI_HEALTH"
        assert (urlsplit(c.API_BASE).hostname or "").endswith(".huawei.com")

    def test_samsung_declares_no_server_endpoints(self) -> None:
        """Samsung publishes no cloud interface, so the client carries no API base."""
        from fluctara.devices.wearables.samsung import ACCESS_PATH, SamsungHealthClient

        c = SamsungHealthClient()
        assert c.ENV_PREFIX == "SAMSUNG_HEALTH"
        assert not hasattr(c, "API_BASE")
        assert not hasattr(c, "AUTH_URL")
        assert ACCESS_PATH == "android_health_data_sdk"

    def test_withings_attrs(self) -> None:
        from fluctara.devices.wearables.withings import WithingsClient

        c = WithingsClient()
        assert c.ENV_PREFIX == "WITHINGS"
        assert "withings" in c.API_BASE

    def test_polar_cloud_attrs(self) -> None:
        from fluctara.devices.wearables.polar import PolarCloudClient

        c = PolarCloudClient()
        assert c.ENV_PREFIX == "POLAR"
        assert "polaraccesslink" in c.API_BASE

    def test_oauth_is_authenticated_false_by_default(self) -> None:
        from fluctara.devices.wearables.fitbit import FitbitClient

        c = FitbitClient()
        assert c.is_authenticated is False


# ---------------------------------------------------------------------------
# PolarAdapter (BLE)
# ---------------------------------------------------------------------------
class TestPolarBLE:
    def test_init(self) -> None:
        from fluctara.devices.wearables.polar import PolarAdapter

        p = PolarAdapter(DEVICE_CATALOG[DeviceType.POLAR_H10])
        assert p.is_connected is False

    def test_on_notification_no_callback(self) -> None:
        from fluctara.devices.wearables.polar import PolarAdapter

        p = PolarAdapter(DEVICE_CATALOG[DeviceType.POLAR_H10])
        p._on_notification(None, bytes([0x00, 60]))

    def test_on_notification_hr(self) -> None:
        from fluctara.devices.wearables.polar import PolarAdapter

        p = PolarAdapter(DEVICE_CATALOG[DeviceType.POLAR_H10])
        received: list[dict[str, Any]] = []
        p.start_stream(received.append)
        p._on_notification(None, bytes([0x00, 68]))
        assert len(received) == 1
        assert received[0]["hr_bpm"] == 68

    def test_on_notification_with_rr(self) -> None:
        from fluctara.devices.wearables.polar import PolarAdapter

        p = PolarAdapter(DEVICE_CATALOG[DeviceType.POLAR_H10])
        received: list[dict[str, Any]] = []
        p.start_stream(received.append)
        rr_raw = int(900 * 1024 / 1000)
        data = bytes([0x10, 70, rr_raw & 0xFF, (rr_raw >> 8) & 0xFF])
        p._on_notification(None, data)
        assert len(received) == 1
        result = received[0]
        assert result["hr_bpm"] == 70
        assert "hr_rr_ms" in result


# ---------------------------------------------------------------------------
# TerraClient
# ---------------------------------------------------------------------------
class TestTerra:
    def test_not_configured_by_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("TERRA_API_KEY", raising=False)
        monkeypatch.delenv("TERRA_DEV_ID", raising=False)
        from fluctara.devices.wearables.terra import TerraClient

        t = TerraClient()
        assert t.is_configured is False

    def test_configured_with_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TERRA_API_KEY", "key123")
        monkeypatch.setenv("TERRA_DEV_ID", "dev456")
        from fluctara.devices.wearables.terra import TerraClient

        t = TerraClient()
        assert t.is_configured is True

    def test_headers(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TERRA_API_KEY", "mykey")
        monkeypatch.setenv("TERRA_DEV_ID", "mydev")
        from fluctara.devices.wearables.terra import TerraClient

        t = TerraClient()
        h = t._headers()
        assert h["x-api-key"] == "mykey"
        assert h["dev-id"] == "mydev"
        assert h["Content-Type"] == "application/json"


# ---------------------------------------------------------------------------
# OAuthCredentials
# ---------------------------------------------------------------------------
class TestOAuthCredentials:
    def test_default_expired(self) -> None:
        from fluctara.devices.oauth import OAuthCredentials

        c = OAuthCredentials()
        assert c.is_expired is True

    def test_not_expired(self) -> None:
        from fluctara.devices.oauth import OAuthCredentials

        c = OAuthCredentials(access_token="tok", expires_at=time.time() + 3600)
        assert c.is_expired is False

    def test_expired(self) -> None:
        from fluctara.devices.oauth import OAuthCredentials

        c = OAuthCredentials(access_token="tok", expires_at=time.time() - 1)
        assert c.is_expired is True


class TestOAuthClient:
    def test_get_auth_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TEST_CLIENT_ID", "cid")
        monkeypatch.setenv("TEST_CLIENT_SECRET", "csec")
        from fluctara.devices.oauth import OAuthClient

        class TestClient(OAuthClient):
            AUTH_URL = "https://example.com/auth"
            TOKEN_URL = "https://example.com/token"
            API_BASE = "https://api.example.com"
            ENV_PREFIX = "TEST"

        c = TestClient()
        url = c.get_auth_url("http://localhost/cb", "read write", "state123")
        query = parse_qs(urlsplit(url).query)
        assert urlsplit(url)._replace(query="").geturl() == "https://example.com/auth"
        assert query["response_type"] == ["code"]
        assert query["client_id"] == ["cid"]
        assert query["redirect_uri"] == ["http://localhost/cb"]
        assert query["scope"] == ["read write"]
        assert query["state"] == ["state123"]

    def test_auth_url_encodes_every_value(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A value carrying reserved characters is encoded, not spliced into the query.

        An unencoded state or redirect URI containing ``&`` would add parameters of its own to
        the authorization request — a second ``redirect_uri`` among them, which some
        authorization servers read as the last one given.
        """
        monkeypatch.setenv("TEST_CLIENT_ID", "cid")
        from fluctara.devices.oauth import OAuthClient

        class TestClient(OAuthClient):
            AUTH_URL = "https://example.com/auth"
            ENV_PREFIX = "TEST"

        url = TestClient().get_auth_url(
            "https://app.example.test/cb?next=/session",
            "heartrate sleep",
            "abc&redirect_uri=https://attacker.example.test",
        )
        query = parse_qs(urlsplit(url).query)
        assert query["redirect_uri"] == ["https://app.example.test/cb?next=/session"]
        assert query["scope"] == ["heartrate sleep"]
        assert query["state"] == ["abc&redirect_uri=https://attacker.example.test"]
        assert "attacker.example.test" not in urlsplit(url).query.split("state=")[0]

    def test_auth_url_omits_an_empty_state(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No state means no state parameter, rather than an empty one."""
        monkeypatch.setenv("TEST_CLIENT_ID", "cid")
        from fluctara.devices.oauth import OAuthClient

        class TestClient(OAuthClient):
            AUTH_URL = "https://example.com/auth"
            ENV_PREFIX = "TEST"

        query = parse_qs(urlsplit(TestClient().get_auth_url("http://localhost/cb", "read")).query)
        assert "state" not in query

    def test_not_authenticated_by_default(self) -> None:
        from fluctara.devices.oauth import OAuthClient

        c = OAuthClient()
        assert c.is_authenticated is False


# ---------------------------------------------------------------------------
# WearableAdapter base class (extra coverage for parse_hr_notification)
# ---------------------------------------------------------------------------
class TestWearableAdapterBase:
    def test_parse_hr_8bit(self) -> None:
        from fluctara.devices.wearables.base import WearableAdapter

        result = WearableAdapter.parse_hr_notification(bytes([0x00, 72]))
        assert result["hr_bpm"] == 72
        assert result["rr_intervals_ms"] == []

    def test_parse_hr_16bit(self) -> None:
        from fluctara.devices.wearables.base import WearableAdapter

        # flags=0x01 (16-bit HR), HR=300 (little-endian)
        result = WearableAdapter.parse_hr_notification(bytes([0x01, 0x2C, 0x01]))
        assert result["hr_bpm"] == 300
        assert result["rr_intervals_ms"] == []

    def test_parse_hr_with_rr(self) -> None:
        from fluctara.devices.wearables.base import WearableAdapter

        rr_raw = 1024  # exactly 1000ms
        result = WearableAdapter.parse_hr_notification(
            bytes([0x10, 72, rr_raw & 0xFF, (rr_raw >> 8) & 0xFF])
        )
        assert result["hr_bpm"] == 72
        assert len(result["rr_intervals_ms"]) == 1
        assert abs(result["rr_intervals_ms"][0] - 1000.0) < 0.1

    def test_parse_hr_16bit_with_rr(self) -> None:
        from fluctara.devices.wearables.base import WearableAdapter

        rr_raw = 820
        result = WearableAdapter.parse_hr_notification(
            bytes([0x11, 72, 0, rr_raw & 0xFF, (rr_raw >> 8) & 0xFF])
        )
        assert result["hr_bpm"] == 72
        assert len(result["rr_intervals_ms"]) == 1

    def test_parse_hr_multiple_rr(self) -> None:
        from fluctara.devices.wearables.base import WearableAdapter

        rr1 = 1024
        rr2 = 512
        data = bytes([0x10, 72, rr1 & 0xFF, (rr1 >> 8) & 0xFF, rr2 & 0xFF, (rr2 >> 8) & 0xFF])
        result = WearableAdapter.parse_hr_notification(data)
        assert len(result["rr_intervals_ms"]) == 2

    def test_stream_lifecycle(self) -> None:
        from fluctara.devices.wearables.base import WearableAdapter

        w = WearableAdapter(DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR])
        assert w.is_connected is False
        assert w.device_info is not None
        received: list[dict[str, Any]] = []
        w.start_stream(received.append)
        w.deliver_hr_notification(bytes([0, 72]))
        w.stop_stream()
        w.deliver_hr_notification(bytes([0, 80]))
        assert received == [{"hr_bpm": 72}]


# ===================================================================
# 7. OAuthClient — exchange_code, api_get, _refresh
# ===================================================================


class TestOAuthClientAsync:
    @pytest.mark.asyncio
    async def test_exchange_code(self) -> None:
        from fluctara.devices.oauth import OAuthClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(
            200,
            {
                "access_token": "acc_tok",
                "refresh_token": "ref_tok",
                "expires_in": 7200,
            },
        )

        class TestOAuth(OAuthClient):
            AUTH_URL = "https://example.com/auth"
            TOKEN_URL = "https://example.com/token"
            API_BASE = "https://api.example.com"
            ENV_PREFIX = "TEST_OAUTH"

        c = TestOAuth()
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            creds = await c.exchange_code("auth_code_123", "http://localhost/cb")

        assert creds.access_token == "acc_tok"
        assert creds.refresh_token == "ref_tok"
        assert creds.expires_at > time.time()

    @pytest.mark.asyncio
    async def test_api_get_with_valid_token(self) -> None:
        from fluctara.devices.oauth import OAuthClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"result": "data"})

        class TestOAuth(OAuthClient):
            AUTH_URL = "https://example.com/auth"
            TOKEN_URL = "https://example.com/token"
            API_BASE = "https://api.example.com"
            ENV_PREFIX = "TEST_OAUTH"

        c = TestOAuth()
        c.credentials.access_token = "valid_token"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.api_get("/v1/data")

        assert result == {"result": "data"}

    @pytest.mark.asyncio
    async def test_api_get_triggers_refresh_when_expired(self) -> None:
        from fluctara.devices.oauth import OAuthClient

        # First call is refresh (POST), second is the actual GET
        mock_aiohttp_mod, mock_resp = _mock_aiohttp_session(
            200,
            {
                "access_token": "new_token",
                "refresh_token": "new_ref",
                "expires_in": 3600,
            },
        )

        class TestOAuth(OAuthClient):
            AUTH_URL = "https://example.com/auth"
            TOKEN_URL = "https://example.com/token"
            API_BASE = "https://api.example.com"
            ENV_PREFIX = "TEST_OAUTH"

        c = TestOAuth()
        c.credentials.access_token = "old_token"
        c.credentials.refresh_token = "old_ref"
        c.credentials.expires_at = time.time() - 100  # expired

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp_mod}):
            await c.api_get("/v1/data")

        assert c.credentials.access_token == "new_token"

    @pytest.mark.asyncio
    async def test_refresh_no_refresh_token_raises(self) -> None:
        from fluctara.devices.oauth import OAuthClient

        c = OAuthClient()
        c.credentials.refresh_token = ""
        with pytest.raises(RuntimeError, match="No refresh token"):
            await c._refresh()

    @pytest.mark.asyncio
    async def test_refresh_success(self) -> None:
        from fluctara.devices.oauth import OAuthClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(
            200,
            {
                "access_token": "refreshed_tok",
                "expires_in": 1800,
            },
        )

        class TestOAuth(OAuthClient):
            TOKEN_URL = "https://example.com/token"
            ENV_PREFIX = "TEST_OAUTH"

        c = TestOAuth()
        c.credentials.access_token = "old"
        c.credentials.refresh_token = "ref_tok"
        c.credentials.expires_at = time.time() - 10

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            await c._refresh()

        assert c.credentials.access_token == "refreshed_tok"
        # refresh_token stays same when not returned
        assert c.credentials.refresh_token == "ref_tok"
        assert c.credentials.expires_at > time.time()

    @pytest.mark.asyncio
    async def test_refresh_with_new_refresh_token(self) -> None:
        from fluctara.devices.oauth import OAuthClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(
            200,
            {
                "access_token": "new_acc",
                "refresh_token": "new_ref",
                "expires_in": 3600,
            },
        )

        class TestOAuth(OAuthClient):
            TOKEN_URL = "https://example.com/token"
            ENV_PREFIX = "TEST_OAUTH"

        c = TestOAuth()
        c.credentials.access_token = "old"
        c.credentials.refresh_token = "old_ref"

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            await c._refresh()

        assert c.credentials.refresh_token == "new_ref"

    @pytest.mark.asyncio
    async def test_exchange_code_and_api_get_require_aiohttp(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Public OAuth methods fail closed with RuntimeError when aiohttp is absent."""
        from fluctara.devices.oauth import OAuthClient

        class TestOAuth(OAuthClient):
            TOKEN_URL = "https://example.com/token"
            API_BASE = "https://example.com"
            ENV_PREFIX = "TEST_OAUTH"

        client = TestOAuth()
        monkeypatch.setitem(sys.modules, "aiohttp", None)
        with pytest.raises(RuntimeError, match="aiohttp required"):
            await client.exchange_code("code-1", "https://example.com/cb")
        with pytest.raises(RuntimeError, match="aiohttp required"):
            await client.api_get("/profile")


# ---------------------------------------------------------------------------
# Heart-rate delivery: every R-R interval reaches the pipeline
# ---------------------------------------------------------------------------
class TestHeartRateDelivery:
    @staticmethod
    def _packet(hr: int, *rr_raw: int) -> bytes:
        flags = 0x10 if rr_raw else 0x00
        body = bytearray([flags, hr])
        for value in rr_raw:
            body += bytes([value & 0xFF, (value >> 8) & 0xFF])
        return bytes(body)

    @staticmethod
    def _adapters() -> list[tuple[Any, DeviceType]]:
        from fluctara.devices.biofeedback.lief import LiefAdapter
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter
        from fluctara.devices.wearables.oura import OuraAdapter
        from fluctara.devices.wearables.polar import PolarAdapter
        from fluctara.devices.wearables.whoop import WHOOPAdapter

        return [
            (PolarAdapter, DeviceType.POLAR_H10),
            (WHOOPAdapter, DeviceType.WHOOP_BAND),
            (OuraAdapter, DeviceType.OURA_RING),
            (GenericHRAdapter, DeviceType.GENERIC_BLE_HR),
            (LiefAdapter, DeviceType.LIEF),
        ]

    def test_every_interval_in_one_packet_is_delivered(self) -> None:
        """A packet carrying three intervals yields three payloads from every heart-rate adapter.

        Keeping only the last interval of a packet shortens the beat-to-beat series that every
        HRV measure is computed from, and nothing downstream could tell the samples were lost.
        """
        for adapter_class, kind in self._adapters():
            adapter = adapter_class(DEVICE_CATALOG[kind])
            received: list[dict[str, Any]] = []
            adapter.start_stream(received.append)
            adapter._on_notification(None, self._packet(72, 1024, 512, 1536))
            assert [round(p["hr_rr_ms"]) for p in received] == [1000, 500, 1500], adapter_class
            assert {p["hr_bpm"] for p in received} == {72}

    def test_a_packet_without_intervals_still_reports_the_rate(self) -> None:
        """Without R-R data one payload carries the heart rate and no interval."""
        from fluctara.devices.wearables.generic_hr import GenericHRAdapter

        adapter = GenericHRAdapter(DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR])
        received: list[dict[str, Any]] = []
        adapter.start_stream(received.append)
        adapter._on_notification(None, self._packet(64))
        assert received == [{"hr_bpm": 64}]

    def test_extra_fields_ride_on_every_payload(self) -> None:
        """Extra device fields passed to deliver_hr_notification ride on every interval."""
        from fluctara.devices.wearables.base import WearableAdapter

        adapter = WearableAdapter(DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR])
        received: list[dict[str, Any]] = []
        adapter.start_stream(received.append)
        adapter.deliver_hr_notification(self._packet(80, 1024, 512), quality=0.9)
        assert len(received) == 2
        assert all(payload["quality"] == 0.9 for payload in received)

    def test_nothing_is_delivered_without_a_listener(self) -> None:
        """A notification before any stream started is dropped without error."""
        from fluctara.devices.wearables.whoop import WHOOPAdapter

        adapter = WHOOPAdapter(DEVICE_CATALOG[DeviceType.WHOOP_BAND])
        adapter._on_notification(None, self._packet(70, 1024))
