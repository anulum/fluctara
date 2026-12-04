# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sentry Error Tracking
"""Tests for Sentry error-tracking initialisation.

Covers the skip paths (SDK absent, no DSN, empty DSN — all no-ops returning
``False``) and the initialise path with the SDK faked: the DSN, environment and
sample rate are passed through and ``send_default_pii`` is forced off so no user
data ever reaches the error sink. ``sentry_sdk`` is faked via ``MagicMock`` so
nothing is sent and no DSN is required.
"""

from __future__ import annotations

import gc
import inspect
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import sentry_sdk
from sentry_sdk.consts import ClientConstructor

from fluctara.telemetry import errors as errors_module
from fluctara.telemetry.errors import allowlisted_sentry_event, init_error_tracking


def _install_fake_sentry(monkeypatch: Any) -> Any:
    fake = MagicMock()
    monkeypatch.setattr(errors_module, "sentry_sdk", fake, raising=False)
    monkeypatch.setattr(errors_module, "HAS_SENTRY", True)
    return fake


class TestSkip:
    def test_no_sdk(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(errors_module, "HAS_SENTRY", False)
        assert init_error_tracking("https://k@example.test/1") is False

    def test_no_dsn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _install_fake_sentry(monkeypatch)
        assert init_error_tracking(None) is False

    def test_empty_dsn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = _install_fake_sentry(monkeypatch)
        assert init_error_tracking("") is False
        fake.init.assert_not_called()


class TestInitialise:
    def test_initialises_with_pii_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = _install_fake_sentry(monkeypatch)
        assert init_error_tracking("https://k@example.test/1") is True
        fake.init.assert_called_once()
        kwargs = fake.init.call_args.kwargs
        assert kwargs["dsn"] == "https://k@example.test/1"
        assert kwargs["environment"] == "production"
        assert kwargs["send_default_pii"] is False
        assert kwargs["trace_propagation_targets"] == []
        assert kwargs["include_local_variables"] is False
        assert kwargs["max_request_body_size"] == "never"
        assert kwargs["before_send"] is errors_module._before_send
        assert kwargs["traces_sample_rate"] == 0.0

    def test_passes_environment_and_sample_rate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = _install_fake_sentry(monkeypatch)
        init_error_tracking(
            "https://k@example.test/1", environment="staging", traces_sample_rate=0.25
        )
        kwargs = fake.init.call_args.kwargs
        assert kwargs["environment"] == "staging"
        assert kwargs["traces_sample_rate"] == 0.25


class TestInstalledSdk:
    """The options the initialiser passes exist in the SDK the locks install."""

    def test_the_installed_sdk_accepts_every_option_passed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every keyword ``init_error_tracking`` passes is an option of the real client.

        The other tests fake ``sentry_sdk``, so they would still pass against a release
        that drops an option. Sentry 3 removed ``send_default_pii`` and raises on it,
        which would stop the app factory as soon as a DSN is configured.
        """
        accepted = inspect.signature(ClientConstructor.__init__).parameters
        fake = _install_fake_sentry(monkeypatch)
        init_error_tracking("https://k@example.test/1")
        passed = set(fake.init.call_args.kwargs)
        assert passed == {
            "dsn",
            "environment",
            "traces_sample_rate",
            "send_default_pii",
            "trace_propagation_targets",
            "include_local_variables",
            "max_request_body_size",
            "before_send",
        }
        assert passed <= set(accepted)

    def test_email_and_token_do_not_reach_the_event(self) -> None:
        """The envelope keeps a type name and a fixed sentence, nothing from the request."""
        event = {
            "event_id": "evt-1",
            "timestamp": "2026-12-04T00:00:00Z",
            "environment": "production",
            "user": {"email": "person@example.test"},
            "request": {
                "headers": {"Authorization": "Bearer secret-token"},
                "data": "person@example.test",
            },
            "exception": {
                "values": [
                    {
                        "type": "ValueError",
                        "value": "failed for person@example.test token secret-token",
                        "stacktrace": {"frames": [{"vars": {"token": "secret-token"}}]},
                    }
                ]
            },
        }
        emitted = allowlisted_sentry_event(event, {})
        rendered = str(emitted)
        assert "person@example.test" not in rendered
        assert "secret-token" not in rendered
        assert "Bearer" not in rendered
        grouped = {
            "event_id": "evt-2",
            "timestamp": "2026-12-04T00:00:00Z",
            "environment": "production",
            "exception": {
                "values": [
                    {"type": "ExceptionGroup", "value": "unhandled errors in a TaskGroup"},
                    {"type": "RuntimeError", "value": "person@example.test secret-token"},
                ]
            },
        }
        reported = allowlisted_sentry_event(grouped, {})
        assert reported["exception"]["values"][0]["type"] == "RuntimeError"
        assert reported["fingerprint"] == ["RuntimeError"]
        assert "secret-token" not in str(reported)

        assert emitted["exception"]["values"][0]["type"] == "ValueError"
        assert emitted["exception"]["values"][0]["value"] == "An application error was recorded."
        assert "stacktrace" not in emitted["exception"]["values"][0]


_ALLOWLISTED_KEYS = frozenset(
    {"environment", "event_id", "exception", "fingerprint", "level", "platform", "timestamp"}
)


class _CapturingTransport(sentry_sdk.transport.Transport):
    """Keep envelopes in memory. The SDK calls this instead of the network."""

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        super().__init__(options)
        self.envelopes: list[Any] = []

    def capture_envelope(self, envelope: Any) -> None:
        self.envelopes.append(envelope)

    def flush(self, timeout: float, callback: Any = None) -> None:
        del timeout, callback

    def kill(self) -> None:
        return None

    def is_healthy(self) -> bool:
        return True


def test_a_route_error_is_sent_as_the_allowlisted_event(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The SDK delivers one event through the app, with no email or token in it.

    The probe uses its own database and auth store. An earlier test can leave
    the process engine as a thread-bound SQLite pool, or close that database.
    A connection from that pool is collected on the request thread and Sentry
    then reports ``ProgrammingError`` instead of the injected ``RuntimeError``.
    This test opens a private file database, collects those leftovers on the
    calling thread before the recorder starts, and puts the previous engine,
    stores and Sentry client back.
    """
    from fastapi.testclient import TestClient

    import fluctara.db.engine as engine_mod
    from fluctara.platform.auth import create_token
    from fluctara.platform.user_store_provider import reset_user_store
    from fluctara.server import _AUTH_SECRET, create_app

    database = tmp_path / "sentry-probe.db"
    saved_engine = engine_mod._engine
    saved_sessions = engine_mod._SessionLocal
    previous_client = sentry_sdk.get_client()
    monkeypatch.delenv("FLUCTARA_SENTRY_DSN", raising=False)
    monkeypatch.setenv("FLUCTARA_DB_URL", f"sqlite:///{database}")
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(database))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    engine_mod._engine = None
    engine_mod._SessionLocal = None
    reset_user_store()
    try:
        engine_mod.init_db(f"sqlite:///{database}")
        app = create_app()
        # A SingletonThreadPool connection left by an earlier test is finalized
        # on whichever thread next collects it. Collect it here, before Sentry
        # is listening and before the request runs on a worker thread.
        gc.collect()

        @app.get("/__sentry_probe")
        def probe() -> None:
            raise RuntimeError("person@example.test secret-token")

        transport = _CapturingTransport({"dsn": "http://public@127.0.0.1:9/1"})
        assert init_error_tracking("http://public@127.0.0.1:9/1", transport=transport)
        client = TestClient(app, raise_server_exceptions=False)
        response = client.get(
            "/__sentry_probe",
            headers={"Authorization": f"Bearer {create_token('probe-user', _AUTH_SECRET)}"},
        )
        assert response.status_code == 500
        sentry_sdk.flush(timeout=2)
        events = [
            json.loads(item.get_bytes())
            for envelope in transport.envelopes
            for item in envelope
            if item.type == "event"
        ]
        assert events
        event = events[0]
        assert set(event) == _ALLOWLISTED_KEYS
        rendered = json.dumps(event)
        assert "person@example.test" not in rendered
        assert "secret-token" not in rendered
        assert event["exception"]["values"][0]["type"] == "RuntimeError"
        assert event["exception"]["values"][0]["value"] == "An application error was recorded."
    finally:
        current_engine = engine_mod._engine
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_sessions
        if current_engine is not None and current_engine is not saved_engine:
            current_engine.dispose()
        reset_user_store()
        current_client = sentry_sdk.get_client()
        if current_client is not previous_client:
            current_client.close()
            sentry_sdk.get_global_scope().set_client(previous_client)
