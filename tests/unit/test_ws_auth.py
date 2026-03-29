# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for WebSocket authentication helper."""

from __future__ import annotations

import os


class TestWSAuthModule:
    def test_import(self):
        from fluctara.ws.auth import authenticate_ws, _ws_secret

        assert callable(authenticate_ws)
        assert callable(_ws_secret)

    def test_secret_from_env(self):
        os.environ["FLUCTARA_AUTH_SECRET"] = "test-ws-secret"
        from fluctara.ws.auth import _ws_secret

        assert _ws_secret() == "test-ws-secret"
        del os.environ["FLUCTARA_AUTH_SECRET"]

    def test_secret_empty_when_unset(self):
        old = os.environ.pop("FLUCTARA_AUTH_SECRET", None)
        from fluctara.ws.auth import _ws_secret

        assert _ws_secret() == ""
        if old:
            os.environ["FLUCTARA_AUTH_SECRET"] = old


class TestWSAuthProtocol:
    """Tests verifying the auth protocol documentation is accurate."""

    def test_auth_module_uses_verify_token(self):
        """Auth helper imports verify_token from platform.auth."""
        import inspect

        from fluctara.ws import auth

        source = inspect.getsource(auth)
        assert "verify_token" in source
        assert "WS_1008_POLICY_VIOLATION" in source

    def test_all_ws_endpoints_import_auth(self):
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
            source = importlib.import_module(mod_name).__name__
            # Verify the module has authenticate_ws referenced
            import inspect

            src = inspect.getsource(mod)
            assert "authenticate_ws" in src, f"{mod_name} missing authenticate_ws import"
