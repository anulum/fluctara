# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Metabolic (CGM) Adapters
"""Verify Libre refusals and read Dexcom data over an ephemeral loopback server."""

from __future__ import annotations

import pathlib

import pytest

from tests.device_cloud_http import authorise, cloud_server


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
    """Check each Dexcom resource using the actual client transport."""

    @pytest.mark.asyncio
    async def test_glucose_events_and_devices(self) -> None:
        """Only glucose and event queries carry the time range."""
        from fluctara.devices.metabolic.dexcom import DexcomClient

        responses = {
            "/users/self/egvs": {"egvs": [{"value": 120}]},
            "/users/self/events": {"events": []},
            "/users/self/devices": {"devices": [{"model": "G7"}]},
        }
        start, end = "2024-01-01T00:00:00", "2024-01-02T00:00:00"
        async with cloud_server(responses) as (base, seen):
            client = DexcomClient()
            authorise(client, base, "tok")
            assert await client.get_egvs(start, end) == {"egvs": [{"value": 120}]}
            assert await client.get_events(start, end) == {"events": []}
            assert await client.get_devices() == {"devices": [{"model": "G7"}]}
        window = {"startDate": start, "endDate": end}
        assert [r.path for r in seen] == list(responses)
        assert [r.query for r in seen] == [window, window, {}]
        for request in seen:
            assert request.method == "GET"
            assert request.body == b""
            assert request.headers["authorization"] == "Bearer tok"
