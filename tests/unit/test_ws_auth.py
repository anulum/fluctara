# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Auth
"""Tests for WebSocket authentication helper."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, cast

import pytest

from fluctara.platform.auth import ACCESS_COOKIE, create_token


class _FakeWS:
    """Minimal WebSocket double exposing only what authenticate_ws touches."""

    def __init__(
        self,
        *,
        cookie: str | None = None,
        query_token: str | None = None,
        origin: str | None = None,
        app_origins: tuple[str, ...] | None = ("https://app.fluctara.com",),
    ) -> None:
        self.cookies = {ACCESS_COOKIE: cookie} if cookie is not None else {}
        self.query_params = {"token": query_token} if query_token is not None else {}
        self.headers = {"origin": origin} if origin is not None else {}
        app_state = SimpleNamespace()
        if app_origins is not None:
            app_state.websocket_origins = app_origins
        self.app = SimpleNamespace(state=app_state)
        self.accepted = False
        self.close_code: int | None = None
        self.state = SimpleNamespace()

    async def accept(self) -> None:
        self.accepted = True

    async def close(self, code: int) -> None:
        self.close_code = code


class TestWSAuthTokenType:
    """authenticate_ws must accept only a full ``access`` session token."""

    _SECRET = "ws-secret-xyz"

    def _authenticate(self, monkeypatch: Any, ws: _FakeWS) -> str | None:
        from fluctara.ws import auth

        monkeypatch.setattr(auth, "_ws_secret", lambda: self._SECRET)
        return asyncio.run(auth.authenticate_ws(cast(Any, ws)))

    def test_access_token_via_query_param_is_accepted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        token = create_token("wsuser", self._SECRET, token_type="access")
        ws = _FakeWS(query_token=token)
        assert self._authenticate(monkeypatch, ws) == "wsuser"
        assert ws.accepted is True
        assert ws.state.user_id == "wsuser"
        assert ws.state.security_epoch == 0

    def test_access_token_via_cookie_is_accepted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        token = create_token("wsuser", self._SECRET, token_type="access")
        ws = _FakeWS(cookie=token)
        assert self._authenticate(monkeypatch, ws) == "wsuser"
        assert ws.accepted is True

    def test_mfa_challenge_token_is_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # A password-step ``mfa`` challenge must not open a socket.
        mfa = create_token("wsuser", self._SECRET, ttl_s=300, token_type="mfa")
        ws = _FakeWS(query_token=mfa)
        assert self._authenticate(monkeypatch, ws) is None
        assert ws.accepted is False
        assert ws.close_code == 1008


class TestWSAuthModule:
    def test_import(self) -> None:
        from fluctara.ws.auth import _ws_secret, authenticate_ws

        assert callable(authenticate_ws)
        assert callable(_ws_secret)

    def test_secret_matches_server(self) -> None:
        from fluctara.server import _AUTH_SECRET
        from fluctara.ws.auth import _ws_secret

        assert _ws_secret() == _AUTH_SECRET
        assert len(_ws_secret()) > 0


class TestWSAuthProtocol:
    """Tests verifying the auth protocol documentation is accurate."""

    def test_auth_module_uses_verify_token(self) -> None:
        """Auth helper imports verify_token from platform.auth."""
        import inspect

        from fluctara.ws import auth

        source = inspect.getsource(auth)
        assert "verify_token" in source
        assert "WS_1008_POLICY_VIOLATION" in source

    def test_all_ws_endpoints_import_auth(self) -> None:
        """Every WS endpoint imports authenticate_ws."""
        import importlib

        ws_modules = [
            "fluctara.ws.evs",
            "fluctara.ws.entrainment",
            "fluctara.ws.scpn",
            "fluctara.ws.closedloop",
            "fluctara.ws.cymatics",
            "fluctara.ws.ssgf",
            "fluctara.ws.devices",
            "fluctara.ws.notifications",
            "fluctara.ws.orchestrator",
            "fluctara.ws.group_session",
        ]
        for mod_name in ws_modules:
            mod = importlib.import_module(mod_name)
            import inspect

            src = inspect.getsource(mod)
            assert "authenticate_ws" in src, f"{mod_name} missing authenticate_ws import"


class TestWSAuthOrigin:
    """A browser handshake must come from an origin the app admits for CORS."""

    _SECRET = "ws-secret-origin"

    def _authenticate(self, monkeypatch: Any, ws: _FakeWS) -> str | None:
        from fluctara.ws import auth

        monkeypatch.setattr(auth, "_ws_secret", lambda: self._SECRET)
        return asyncio.run(auth.authenticate_ws(cast(Any, ws)))

    def _token(self) -> str:
        return create_token("wsuser", self._SECRET, token_type="access")

    def test_a_foreign_origin_is_refused_even_with_a_valid_token(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A foreign origin is refused even with a valid token."""
        ws = _FakeWS(query_token=self._token(), origin="https://attacker.example")
        assert self._authenticate(monkeypatch, ws) is None
        assert ws.accepted is False
        assert ws.close_code == 1008

    def test_an_admitted_origin_is_accepted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An admitted origin is accepted."""
        ws = _FakeWS(query_token=self._token(), origin="https://app.fluctara.com")
        assert self._authenticate(monkeypatch, ws) == "wsuser"

    def test_a_client_without_an_origin_header_is_accepted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A client without an origin header is accepted."""
        ws = _FakeWS(query_token=self._token())
        assert self._authenticate(monkeypatch, ws) == "wsuser"

    def test_an_app_built_without_create_app_uses_the_configured_origins(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An app built without create_app falls back to the configured CORS origins."""
        monkeypatch.delenv("FLUCTARA_CORS_ORIGINS", raising=False)
        admitted = _FakeWS(
            query_token=self._token(), origin="https://app.fluctara.com", app_origins=None
        )
        assert self._authenticate(monkeypatch, admitted) == "wsuser"
        foreign = _FakeWS(query_token=self._token(), origin="null", app_origins=None)
        assert self._authenticate(monkeypatch, foreign) is None


def test_create_app_records_its_cors_origins_for_sockets() -> None:
    """create_app records the CORS origins it admits for socket handshakes."""
    from fluctara.server import create_app

    app = create_app(cors_origins=["https://example.test"])
    assert app.state.websocket_origins == ("https://example.test",)
