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

import pathlib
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
    """Abbott publishes no interface for LibreView, so every operation refuses."""

    def test_it_holds_no_credentials_and_asks_for_none(self) -> None:
        """The client keeps no LibreView email or password; it has nothing to sign in to."""
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient

        client = LibreLinkClient()
        assert client.is_authenticated is False
        assert not hasattr(client, "_email")
        assert not hasattr(client, "_password")

    @pytest.mark.asyncio
    async def test_every_operation_refuses_with_the_reason(self) -> None:
        """Signing in, listing connections and reading glucose all refuse and say why."""
        from fluctara.devices.metabolic.freestyle_libre import LibreLinkClient
        from fluctara.devices.provider_integration import ProviderIntegrationUnavailable

        client = LibreLinkClient()
        for call in (client.login(), client.get_connections(), client.get_glucose_graph()):
            with pytest.raises(ProviderIntegrationUnavailable) as refusal:
                await call
            assert refusal.value.provider == "freestyle_libre"
            assert "reverse engineering" in refusal.value.requirement

    def test_no_private_endpoint_is_called(self) -> None:
        """No LibreView address is used; the module only names the one it stopped calling."""
        from fluctara.devices.metabolic import freestyle_libre

        source = pathlib.Path(freestyle_libre.__file__).read_text(encoding="utf-8")
        code = "\n".join(
            line for line in source.splitlines() if not line.strip().startswith(("#", '"""', "*"))
        )
        called = [line for line in code.splitlines() if "libreview" in line and "=" in line]
        assert called == []
        assert not hasattr(freestyle_libre.LibreLinkClient, "API_BASE")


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
