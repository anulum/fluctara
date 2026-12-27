# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearable OAuth over loopback HTTP
"""Exercise the device OAuth client with real form posts and authenticated reads."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import parse_qs

from fluctara.devices.oauth import OAuthClient

_CODE = "sample +/= &?#"
_CALLBACK = "https://example.org/callback?first=one+two&second=three"
_APPLICATION = {"client_id": "example +id", "client_secret": "example &=value"}
_RECORD = {"daily": [{"steps": 423}]}
type Request = tuple[str, str, str | None, dict[str, list[str]]]


class _LocalClient(OAuthClient):
    """Read only the settings reserved for this loopback provider."""

    ENV_PREFIX = "FLUCTARA_TEST_DEVICE_OAUTH"


def _client() -> OAuthClient:
    """Load synthetic application settings and restore the environment before any await."""
    from tests.device_cloud_http import configured_client

    settings = {f"{_LocalClient.ENV_PREFIX}_{k.upper()}": v for k, v in _APPLICATION.items()}
    return configured_client(_LocalClient, **settings)


@asynccontextmanager
async def _provider(
    grant: dict[str, object],
    renewal: dict[str, object] | None = None,
    *,
    reject: str = "",
) -> AsyncIterator[tuple[OAuthClient, list[Request]]]:
    """Accept only the grant, renewal and resource paths on an ephemeral loopback port."""
    from aiohttp import test_utils, web

    seen: list[Request] = []

    async def token(request: web.Request) -> web.Response:
        """Read the wire format independently of the client's form encoder."""
        form = parse_qs(await request.text(), keep_blank_values=True, strict_parsing=True)
        seen.append((request.method, request.path_qs, request.headers.get("Authorization"), form))
        if request.content_type != "application/x-www-form-urlencoded":
            raise web.HTTPUnsupportedMediaType()
        if form.get("grant_type") == ["authorization_code"]:
            return web.json_response(grant, status=400 if reject == "grant" else 200)
        if form.get("grant_type") == ["refresh_token"] and renewal is not None:
            return web.json_response(renewal, status=503 if reject == "renewal" else 200)
        raise web.HTTPBadRequest()

    async def daily(request: web.Request) -> web.Response:
        """Record the credential actually presented for this resource."""
        seen.append((request.method, request.path_qs, request.headers.get("Authorization"), {}))
        return web.json_response(_RECORD, status=403 if reject == "resource" else 200)

    app = web.Application()
    app.router.add_post("/token", token)
    app.router.add_get("/v1/daily", daily)
    async with test_utils.TestServer(app, host="127.0.0.1") as server:
        client = _client()
        client.TOKEN_URL = str(server.make_url("/token"))
        client.API_BASE = str(server.make_url("/v1"))
        yield client, seen


def _post(**fields: str) -> Request:
    """Expect a single copy of each form value and no bearer on the grant endpoint."""
    return "POST", "/token", None, {k: [v] for k, v in (_APPLICATION | fields).items()}


_EXCHANGE = _post(grant_type="authorization_code", code=_CODE, redirect_uri=_CALLBACK)
_RENEWAL = _post(grant_type="refresh_token", refresh_token="original +/=")
_EXPIRED: dict[str, object] = {
    "access_token": "initial",
    "refresh_token": "original +/=",
    "expires_in": 0,
}


async def test_exchange_then_read() -> None:
    """Reserved characters survive the grant and the new bearer goes only to the resource."""
    async with _provider({**_EXPIRED, "expires_in": 7200}) as (client, seen):
        start = time.time()
        credentials = await client.exchange_code(_CODE, _CALLBACK)
        assert credentials is client.credentials
        assert credentials.access_token == "initial"
        assert credentials.refresh_token == "original +/="
        assert start + 7200 <= credentials.expires_at <= time.time() + 7200
        assert client.is_authenticated
        assert seen == [_EXCHANGE]
        assert await client.api_get("/daily?limit=1") == _RECORD
        assert seen == [_EXCHANGE, ("GET", "/v1/daily?limit=1", "Bearer initial", {})]


async def test_optional_grant_fields() -> None:
    """An omitted lifetime defaults to an hour and the grant has no refresh token."""
    async with _provider({"access_token": "single"}) as (client, seen):
        start = time.time()
        credentials = await client.exchange_code(_CODE, _CALLBACK)
        assert start + 3600 <= credentials.expires_at <= time.time() + 3600
        assert credentials.refresh_token == ""
        assert seen == [_EXCHANGE]


async def test_expired_grant_without_refresh() -> None:
    """The public read refuses an expired grant with no way to renew it."""
    import pytest

    async with _provider({"access_token": "single", "expires_in": 0}) as (client, seen):
        await client.exchange_code(_CODE, _CALLBACK)
        with pytest.raises(RuntimeError, match="No refresh token"):
            await client.api_get("/daily")
        assert seen == [_EXCHANGE]


async def test_read_renews_once_and_keeps_or_rotates_the_refresh_token() -> None:
    """Only the renewed bearer reaches the provider, including on the second read."""
    for rotate in (False, True):
        response: dict[str, object] = {"access_token": "renewed"}
        if rotate:
            response.update(refresh_token="rotated", expires_in=1800)
        async with _provider(_EXPIRED, response) as (client, seen):
            await client.exchange_code(_CODE, _CALLBACK)
            assert not client.is_authenticated
            start = time.time()
            assert await client.api_get("/daily") == _RECORD
            assert client.is_authenticated
            credentials = client.credentials
            assert credentials.access_token == "renewed"
            assert credentials.refresh_token == ("rotated" if rotate else "original +/=")
            lifetime = 1800 if rotate else 3600
            assert start + lifetime <= credentials.expires_at <= time.time() + lifetime
            read: Request = ("GET", "/v1/daily", "Bearer renewed", {})
            assert seen == [_EXCHANGE, _RENEWAL, read]
            assert await client.api_get("/daily") == _RECORD
            assert seen == [_EXCHANGE, _RENEWAL, read, read]


async def test_grant_rejection() -> None:
    """A 400 response carrying token fields must not authenticate the application."""
    import pytest
    from aiohttp import ClientResponseError

    async with _provider({"access_token": "rejected"}, reject="grant") as (client, seen):
        with pytest.raises(ClientResponseError) as exc:
            await client.exchange_code(_CODE, _CALLBACK)
        assert exc.value.status == 400
        assert not client.credentials.access_token
        assert seen == [_EXCHANGE]


async def test_renewal_rejection() -> None:
    """An unsuccessful renewal leaves the expired grant intact and prevents the read."""
    import pytest
    from aiohttp import ClientResponseError

    async with _provider(_EXPIRED, {"access_token": "rejected"}, reject="renewal") as (
        client,
        seen,
    ):
        await client.exchange_code(_CODE, _CALLBACK)
        with pytest.raises(ClientResponseError) as exc:
            await client.api_get("/daily")
        assert exc.value.status == 503
        assert not client.is_authenticated
        assert client.credentials.access_token == "initial"
        assert client.credentials.refresh_token == "original +/="
        assert seen == [_EXCHANGE, _RENEWAL]


async def test_read_rejection() -> None:
    """A forbidden resource with valid JSON still raises the provider's HTTP error."""
    import pytest
    from aiohttp import ClientResponseError

    async with _provider({"access_token": "limited"}, reject="resource") as (client, seen):
        await client.exchange_code(_CODE, _CALLBACK)
        with pytest.raises(ClientResponseError) as exc:
            await client.api_get("/daily")
        assert exc.value.status == 403
        assert seen == [_EXCHANGE, ("GET", "/v1/daily", "Bearer limited", {})]


async def _check_missing_dependency() -> None:
    """Use public operations to verify the refusal and identify its original cause."""
    from fluctara.devices.wearables.polar import PolarCloudClient
    from fluctara.devices.wearables.terra import TerraClient

    assert find_spec("aiohttp") is None
    oauth = OAuthClient()
    terra = TerraClient()
    polar = PolarCloudClient()
    polar.credentials.access_token = "expired"
    polar.credentials.refresh_token = "rt-polar-1"
    polar.credentials.expires_at = 1.0
    assert polar.credentials.is_expired
    for operation, message in [
        (oauth.exchange_code(_CODE, _CALLBACK), "aiohttp required for OAuth. pip install aiohttp"),
        (oauth.api_get("/daily"), "aiohttp required"),
        (terra.generate_widget_session("ref-1"), "aiohttp required"),
        (terra.get_activity("u1", "2026-11-22", "2026-11-23"), "aiohttp required"),
        (polar.get_daily_activity("2026-12-07"), "aiohttp required"),
    ]:
        try:
            await operation
        except RuntimeError as error:
            assert str(error) == message
            assert isinstance(error.__cause__, ModuleNotFoundError)
            assert error.__cause__.name == "aiohttp"
        else:
            raise AssertionError("Device request succeeded without aiohttp")
    assert polar.credentials.access_token == "expired"
    assert polar.credentials.refresh_token == "rt-polar-1"


def test_missing_dependency(tmp_path: Path) -> None:
    """Run without site packages, exposing only the frame schema and coverage dependencies."""
    import coverage

    # Polar also exports the signal frame converters, which require Pydantic.
    for name in (
        "pydantic",
        "pydantic_core",
        "typing_extensions",
        "typing_inspection",
        "annotated_types",
    ):
        spec = find_spec(name)
        assert spec is not None and spec.origin is not None
        source = Path(spec.origin)
        if source.name == "__init__.py":
            source = source.parent
        (tmp_path / source.name).symlink_to(source, target_is_directory=source.is_dir())

    source_root = Path(__file__).resolve().parents[2] / "src"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(source_root), str(tmp_path)))}
    command = [sys.executable, "-B", "-P", "-S"]
    measured = coverage.Coverage.current()
    if measured is not None:
        (tmp_path / "coverage").symlink_to(Path(coverage.__file__).parent, target_is_directory=True)
        env["COVERAGE_FILE"] = str(measured.get_option("run:data_file"))
        command.extend(["-m", "coverage", "run", "--parallel-mode"])
    result = subprocess.run(
        [*command, __file__], env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    assert not result.stderr


if __name__ == "__main__":
    asyncio.run(_check_missing_dependency())
