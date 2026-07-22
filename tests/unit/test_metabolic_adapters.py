# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Metabolic (CGM) Adapters
"""Unit tests for the metabolic continuous-glucose adapters (FreeStyle Libre,
Dexcom). The real adapter logic is exercised against a mocked ``aiohttp``
transport — the vendor clouds cannot be reached in CI.
"""

from __future__ import annotations

import sys
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest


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


# ===================================================================
# FreeStyle Libre (LibreLinkUp)
# ===================================================================


class TestLibreLinkClient:
    def test_init_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("LIBRE_EMAIL", raising=False)
        monkeypatch.delenv("LIBRE_PASSWORD", raising=False)
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        c = LibreLinkClient()
        assert c._email == ""
        assert c._password == ""
        assert c.is_authenticated is False

    def test_init_with_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LIBRE_EMAIL", "test@example.com")
        monkeypatch.setenv("LIBRE_PASSWORD", "pass123")
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        c = LibreLinkClient()
        assert c._email == "test@example.com"
        assert c._password == "pass123"

    def test_is_authenticated_with_token(self) -> None:
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        c = LibreLinkClient()
        c._token = "some_token"
        assert c.is_authenticated is True

    @pytest.mark.asyncio
    async def test_login_success(self) -> None:
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(
            200,
            {"data": {"authTicket": {"token": "abc123"}}},
        )

        c = LibreLinkClient()
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.login()
        assert result is True
        assert c._token == "abc123"

    @pytest.mark.asyncio
    async def test_login_failure_status(self) -> None:
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(401, {})
        mock_resp.status = 401

        c = LibreLinkClient()
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.login()
        assert result is False

    @pytest.mark.asyncio
    async def test_login_no_token_in_response(self) -> None:
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"data": {}})

        c = LibreLinkClient()
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.login()
        assert result is False

    @pytest.mark.asyncio
    async def test_get_connections(self) -> None:
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"data": [{"patientId": "p1"}]})

        c = LibreLinkClient()
        c._token = "tok"
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_connections()
        assert result == [{"patientId": "p1"}]

    @pytest.mark.asyncio
    async def test_get_glucose_history(self) -> None:
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(
            200,
            {"data": {"graphData": [{"value": 120}]}},
        )

        c = LibreLinkClient()
        c._token = "tok"
        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_glucose_history("patient123")
        assert result == [{"value": 120}]


class TestLibreLinkClientWithoutAiohttp:
    """Each network method raises RuntimeError when aiohttp is unavailable."""

    @pytest.mark.asyncio
    async def test_login_requires_aiohttp(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        monkeypatch.setitem(sys.modules, "aiohttp", None)
        with pytest.raises(RuntimeError, match="aiohttp required"):
            await LibreLinkClient().login()

    @pytest.mark.asyncio
    async def test_get_connections_requires_aiohttp(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        monkeypatch.setitem(sys.modules, "aiohttp", None)
        with pytest.raises(RuntimeError, match="aiohttp required"):
            await LibreLinkClient().get_connections()

    @pytest.mark.asyncio
    async def test_get_glucose_history_requires_aiohttp(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        monkeypatch.setitem(sys.modules, "aiohttp", None)
        with pytest.raises(RuntimeError, match="aiohttp required"):
            await LibreLinkClient().get_glucose_history("patient123")


# ===================================================================
# Dexcom (EGV / events / devices)
# ===================================================================


class TestDexcomClient:
    @pytest.mark.asyncio
    async def test_get_egvs(self) -> None:
        from fluctara.devices.metabolic.dexcom import DexcomClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"egvs": [{"value": 120}]})

        c = DexcomClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_egvs("2024-01-01T00:00:00", "2024-01-02T00:00:00")
        assert result == {"egvs": [{"value": 120}]}

    @pytest.mark.asyncio
    async def test_get_events(self) -> None:
        from fluctara.devices.metabolic.dexcom import DexcomClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"events": []})

        c = DexcomClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_events("2024-01-01T00:00:00", "2024-01-02T00:00:00")
        assert result == {"events": []}

    @pytest.mark.asyncio
    async def test_get_devices(self) -> None:
        from fluctara.devices.metabolic.dexcom import DexcomClient

        mock_aiohttp, mock_resp = _mock_aiohttp_session(200, {"devices": [{"model": "G7"}]})

        c = DexcomClient()
        c.credentials.access_token = "tok"
        c.credentials.expires_at = time.time() + 3600

        with patch.dict(sys.modules, {"aiohttp": mock_aiohttp}):
            result = await c.get_devices()
        assert result == {"devices": [{"model": "G7"}]}
