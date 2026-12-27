# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sentry Error Tracking
"""Tests for Sentry 3 error-tracking initialisation and zero-PII enforcement.

Covers the skip paths (SDK absent, no DSN, empty DSN — all no-ops returning
``False``), the option-wiring contract, real Sentry 3 SDK resolved
``data_collection`` settings, signal suppression (logs, metrics, spans and
check-ins), wire-format envelope privacy for route errors, and OpenTelemetry
coexistence in both initialisation orders.
"""

from __future__ import annotations

import copy
import gc
import inspect
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import sentry_sdk
import sentry_sdk.crons
import sentry_sdk.logger
import sentry_sdk.metrics
from sentry_sdk.consts import ClientConstructor
from sentry_sdk.data_collection import _resolve as resolve_data_collection
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration

from fluctara.db.engine import sqlite_url_for_path
from fluctara.telemetry import errors as errors_module
from fluctara.telemetry.errors import (
    RESTRICTED_DATA_COLLECTION,
    allowlisted_sentry_event,
    init_error_tracking,
)
from tests.unit._module_copy import fresh_copy

_EXPECTED_INIT_OPTIONS = frozenset(
    {
        "dsn",
        "environment",
        "traces_sample_rate",
        "trace_propagation_targets",
        "data_collection",
        "attach_stacktrace",
        "max_request_body_size",
        "max_breadcrumbs",
        "default_integrations",
        "auto_enabling_integrations",
        "auto_session_tracking",
        "send_client_reports",
        "enable_db_query_source",
        "enable_http_request_source",
        "integrations",
        "before_send",
        "before_send_log",
        "before_send_metric",
        "before_send_span",
        "before_send_check_in",
    }
)


def _install_fake_sentry(monkeypatch: Any) -> Any:
    fake = MagicMock()
    monkeypatch.setattr(errors_module, "sentry_sdk", fake, raising=False)
    monkeypatch.setattr(errors_module, "HAS_SENTRY", True)
    return fake


class TestSkip:
    """Verify Sentry error tracking skips initialisation when unavailable or unconfigured."""

    def test_no_sdk(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Importing without ``sentry_sdk`` sets ``HAS_SENTRY`` false and skips initialisation."""
        absent = fresh_copy(errors_module, monkeypatch, modules={"sentry_sdk": None})
        assert absent.HAS_SENTRY is False
        assert absent.init_error_tracking("https://k@example.test/1") is False

        monkeypatch.setattr(errors_module, "HAS_SENTRY", False)
        assert init_error_tracking("https://k@example.test/1") is False

    def test_no_dsn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A ``None`` DSN skips Sentry initialisation."""
        _install_fake_sentry(monkeypatch)
        assert init_error_tracking(None) is False

    def test_empty_dsn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An empty DSN skips Sentry initialisation without calling ``sentry_sdk.init``."""
        fake = _install_fake_sentry(monkeypatch)
        assert init_error_tracking("") is False
        fake.init.assert_not_called()


class TestInitialise:
    """Verify option wiring when Sentry error tracking is initialised."""

    def test_initialises_with_restricted_data_collection(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Initialisation passes the restricted data-collection profile and signal droppers."""
        fake = _install_fake_sentry(monkeypatch)
        assert init_error_tracking("https://k@example.test/1") is True
        fake.init.assert_called_once()
        kwargs = fake.init.call_args.kwargs
        assert kwargs["dsn"] == "https://k@example.test/1"
        assert kwargs["environment"] == "production"
        assert kwargs["traces_sample_rate"] == 0.0
        assert kwargs["trace_propagation_targets"] == []
        assert kwargs["data_collection"] == RESTRICTED_DATA_COLLECTION
        assert kwargs["data_collection"] is not RESTRICTED_DATA_COLLECTION
        assert kwargs["attach_stacktrace"] is False
        assert kwargs["max_request_body_size"] == "never"
        assert kwargs["max_breadcrumbs"] == 0
        assert kwargs["default_integrations"] is False
        assert kwargs["auto_enabling_integrations"] is False
        assert kwargs["auto_session_tracking"] is False
        assert kwargs["send_client_reports"] is False
        assert kwargs["enable_db_query_source"] is False
        assert kwargs["enable_http_request_source"] is False
        assert [type(item) for item in kwargs["integrations"]] == [
            StarletteIntegration,
            FastApiIntegration,
        ]
        assert kwargs["before_send"] is errors_module._before_send
        assert kwargs["before_send_log"] is errors_module._drop_signal
        assert kwargs["before_send_metric"] is errors_module._drop_signal
        assert kwargs["before_send_span"] is errors_module._drop_signal
        assert kwargs["before_send_check_in"] is errors_module._drop_signal
        assert "send_default_pii" not in kwargs
        assert "include_local_variables" not in kwargs

    def test_passes_environment_and_sample_rate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Explicit environment and trace sample rate arguments are forwarded to the SDK."""
        fake = _install_fake_sentry(monkeypatch)
        init_error_tracking(
            "https://k@example.test/1", environment="staging", traces_sample_rate=0.25
        )
        kwargs = fake.init.call_args.kwargs
        assert kwargs["environment"] == "staging"
        assert kwargs["traces_sample_rate"] == 0.25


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


class TestInstalledSdk:
    """Verify the options and effective privacy settings against the real Sentry 3 SDK."""

    def test_the_installed_sdk_accepts_every_option_passed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every keyword ``init_error_tracking`` passes is an option of the real Sentry 3 client."""
        major = int(sentry_sdk.VERSION.split(".", maxsplit=1)[0])
        assert major >= 3
        accepted = inspect.signature(ClientConstructor.__init__).parameters
        fake = _install_fake_sentry(monkeypatch)
        init_error_tracking("https://k@example.test/1")
        passed = set(fake.init.call_args.kwargs)
        assert passed == _EXPECTED_INIT_OPTIONS
        assert passed <= set(accepted)
        assert "send_default_pii" not in accepted
        assert "include_local_variables" not in accepted

    def test_effective_settings_disable_all_personal_data_in_real_sdk(self) -> None:
        """Real Sentry 3 init resolves all data-collection categories off and drops signals."""
        # Confirm Sentry 3's defaults would collect personal data if left unset.
        defaults = resolve_data_collection({})
        assert defaults["user_info"] is True
        assert defaults["http_bodies"] != []
        assert defaults["stack_frame_variables"] is True
        assert defaults["frame_context_lines"] > 0

        previous_client = sentry_sdk.get_client()
        transport = _CapturingTransport({"dsn": "http://public@127.0.0.1:9/1"})
        try:
            assert init_error_tracking("http://public@127.0.0.1:9/1", transport=transport)
            client = sentry_sdk.get_client()
            assert client.is_active()
            assert "send_default_pii" not in client.options
            assert "include_local_variables" not in client.options
            resolved = client.options["data_collection"]
            assert resolved == RESTRICTED_DATA_COLLECTION
            assert resolved["user_info"] is False
            assert resolved["cookies"] == {"mode": "off"}
            assert resolved["http_headers"] == {"request": {"mode": "off"}}
            assert resolved["http_bodies"] == []
            assert resolved["url_query_params"] == {"mode": "off"}
            assert resolved["graphql"] == {"document": False, "variables": False}
            assert resolved["gen_ai"] == {"inputs": False, "outputs": False}
            assert resolved["mcp"] == {"inputs": False, "outputs": False}
            assert resolved["database_query_data"] is False
            assert resolved["queues"] is False
            assert resolved["stack_frame_variables"] is False
            assert resolved["frame_context_lines"] == 0
            assert client.options["attach_stacktrace"] is False
            assert client.options["max_request_body_size"] == "never"
            assert client.options["max_breadcrumbs"] == 0
            assert client.options["default_integrations"] is False
            assert client.options["auto_enabling_integrations"] is False
            assert client.options["auto_session_tracking"] is False
            assert client.options["send_client_reports"] is False
            assert client.options["enable_db_query_source"] is False
            assert client.options["enable_http_request_source"] is False
            assert client.options["trace_propagation_targets"] == []
            assert set(client.integrations) == {"fastapi", "starlette"}

            # Non-error Sentry signals are discarded by before_send_*.
            sentry_sdk.logger.error("LOG_SYNTHETIC_MARKER person@example.test")
            sentry_sdk.metrics.count(
                "METRIC_SYNTHETIC_MARKER", 1, attributes={"email": "person@example.test"}
            )
            sentry_sdk.crons.capture_checkin(monitor_slug="CHECKIN_SYNTHETIC_MARKER")
            with sentry_sdk.start_span(name="SPAN_SYNTHETIC_MARKER"):
                pass
            sentry_sdk.flush(timeout=120)
            assert transport.envelopes == []
        finally:
            current_client = sentry_sdk.get_client()
            if current_client is not previous_client:
                current_client.close(timeout=0)
                sentry_sdk.get_global_scope().set_client(previous_client)

    def test_restricted_data_collection_strips_request_and_frame_data_at_sdk_layer(self) -> None:
        """``RESTRICTED_DATA_COLLECTION`` strips request and frame PII before ``_before_send``."""
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        previous_client = sentry_sdk.get_client()
        observed: list[dict[str, Any]] = []

        def _record_raw(event: Any, hint: dict[str, Any]) -> Any:
            del hint
            observed.append(dict(event))
            return event

        transport = _CapturingTransport({"dsn": "http://public@127.0.0.1:9/1"})
        try:
            sentry_sdk.init(
                dsn="http://public@127.0.0.1:9/1",
                transport=transport,
                data_collection=copy.deepcopy(RESTRICTED_DATA_COLLECTION),
                attach_stacktrace=False,
                max_request_body_size="never",
                max_breadcrumbs=0,
                default_integrations=False,
                auto_enabling_integrations=False,
                auto_session_tracking=False,
                send_client_reports=False,
                integrations=[StarletteIntegration(), FastApiIntegration()],
                before_send=_record_raw,
            )
            app = FastAPI()

            @app.post("/probe/{segment}")
            def _boom(segment: str) -> None:
                local_secret = "LOCAL_SDK_LAYER_SECRET"
                raise RuntimeError(f"boom {segment} {len(local_secret)}")

            client = TestClient(
                app,
                raise_server_exceptions=False,
                cookies={"session_id": "COOKIE_SDK_SECRET", "prefs": "PREFS_COOKIE_SDK_SECRET"},
            )
            resp = client.post(
                "/probe/seg?token=QUERY_SDK_SECRET",
                headers={
                    "Authorization": "Bearer AUTH_SDK_SECRET",
                    "X-Custom": "CUSTOM_HEADER_SDK_SECRET",
                },
                json={"email": "BODY_SDK_SECRET@example.test"},
            )
            assert resp.status_code == 500
            sentry_sdk.flush(timeout=120)
            assert len(observed) == 1
            raw_event = observed[0]
            request_section = raw_event.get("request", {})
            assert request_section.get("headers") == {}
            assert "query_string" not in request_section
            assert "cookies" not in request_section
            assert "data" not in request_section
            assert "env" not in request_section
            frames = raw_event["exception"]["values"][0]["stacktrace"]["frames"]
            assert frames
            for frame in frames:
                assert frame.get("vars") is None
                assert "context_line" not in frame
                assert "pre_context" not in frame
                assert "post_context" not in frame
            raw_rendered = json.dumps(raw_event)
            for marker in (
                "LOCAL_SDK_LAYER_SECRET",
                "QUERY_SDK_SECRET",
                "AUTH_SDK_SECRET",
                "CUSTOM_HEADER_SDK_SECRET",
                "COOKIE_SDK_SECRET",
                "PREFS_COOKIE_SDK_SECRET",
                "BODY_SDK_SECRET@example.test",
            ):
                assert marker not in raw_rendered
        finally:
            current_client = sentry_sdk.get_client()
            if current_client is not previous_client:
                current_client.close(timeout=0)
                sentry_sdk.get_global_scope().set_client(previous_client)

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

    def test_message_events_malformed_exceptions_and_custom_environments_clamp_safely(
        self,
    ) -> None:
        """Message events, malformed exception shapes and unknown environments clamp safely."""
        previous_client = sentry_sdk.get_client()
        transport = _CapturingTransport({"dsn": "http://public@127.0.0.1:9/1"})
        dev_transport = _CapturingTransport({"dsn": "http://public@127.0.0.1:9/1"})
        try:
            assert init_error_tracking(
                "http://public@127.0.0.1:9/1",
                environment="staging-person@example.test",
                transport=transport,
            )
            sentry_sdk.capture_message("MESSAGE_WIRE_MARKER person@example.test", level="error")
            sentry_sdk.flush(timeout=120)

            assert len(transport.envelopes) == 1
            assert [item.type for item in transport.envelopes[0]] == ["event"]
            wire_text = transport.envelopes[0].serialize().decode("utf-8")
            for forbidden in (
                "MESSAGE_WIRE_MARKER",
                "person@example.test",
                "staging-person@example.test",
            ):
                assert forbidden not in wire_text

            payload: dict[str, Any] = json.loads(next(iter(transport.envelopes[0])).get_bytes())
            assert set(payload) == _ALLOWLISTED_KEYS
            assert payload["environment"] == "production"
            assert payload["fingerprint"] == ["ApplicationError"]
            assert payload["exception"] == {
                "values": [
                    {"type": "ApplicationError", "value": "An application error was recorded."}
                ]
            }

            # Allowlisted ``development`` environment is preserved verbatim across the wire.
            assert init_error_tracking(
                "http://public@127.0.0.1:9/1",
                environment="development",
                transport=dev_transport,
            )
            sentry_sdk.capture_exception(ValueError("dev-secret@example.test"))
            sentry_sdk.flush(timeout=120)

            assert len(dev_transport.envelopes) == 1
            dev_wire = dev_transport.envelopes[0].serialize().decode("utf-8")
            assert "dev-secret@example.test" not in dev_wire
            dev_payload: dict[str, Any] = json.loads(
                next(iter(dev_transport.envelopes[0])).get_bytes()
            )
            assert set(dev_payload) == _ALLOWLISTED_KEYS
            assert dev_payload["environment"] == "development"
            assert dev_payload["fingerprint"] == ["ValueError"]
            assert dev_payload["exception"] == {
                "values": [{"type": "ValueError", "value": "An application error was recorded."}]
            }
        finally:
            current_client = sentry_sdk.get_client()
            if current_client is not previous_client:
                current_client.close(timeout=0)
                sentry_sdk.get_global_scope().set_client(previous_client)

        non_dict_exc = allowlisted_sentry_event(
            {"exception": "raw-string", "environment": None}, {}
        )
        assert non_dict_exc["environment"] == "production"
        assert non_dict_exc["fingerprint"] == ["ApplicationError"]
        assert non_dict_exc["exception"] == {
            "values": [{"type": "ApplicationError", "value": "An application error was recorded."}]
        }

        non_list_values = allowlisted_sentry_event(
            {"exception": {"values": "raw-values"}, "environment": "development"}, {}
        )
        assert non_list_values["environment"] == "development"
        assert non_list_values["fingerprint"] == ["ApplicationError"]
        assert non_list_values["exception"] == {
            "values": [{"type": "ApplicationError", "value": "An application error was recorded."}]
        }

        hostile_values = allowlisted_sentry_event(
            {
                "exception": {
                    "values": [
                        "not-a-dict",
                        None,
                        {"type": "Error: person@example.test"},
                        {"type": 99},
                        {"type": "BaseExceptionGroup"},
                    ]
                }
            },
            {},
        )
        assert hostile_values["fingerprint"] == ["ApplicationError"]
        assert hostile_values["exception"] == {
            "values": [{"type": "ApplicationError", "value": "An application error was recorded."}]
        }
        assert "person@example.test" not in str(hostile_values)

        mixed_values = allowlisted_sentry_event(
            {
                "exception": {
                    "values": [
                        "not-a-dict",
                        {"type": "LookupError", "value": "person@example.test"},
                    ]
                }
            },
            {},
        )
        assert mixed_values["fingerprint"] == ["LookupError"]
        assert mixed_values["exception"] == {
            "values": [{"type": "LookupError", "value": "An application error was recorded."}]
        }
        assert "person@example.test" not in str(mixed_values)


def test_a_route_error_is_sent_as_the_allowlisted_event(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The SDK delivers one allowlisted error envelope with zero synthetic personal data.

    The probe exercises every personal-data channel (explicit user context,
    path segment, query string, headers, cookies, JSON body, local variables,
    exception text, logs, metrics and check-ins) through the real app factory
    and verifies the raw serialised wire bytes contain none of the synthetic
    markers and exactly one ``event`` item.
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
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(database))
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(database))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    engine_mod._engine = None
    engine_mod._SessionLocal = None
    reset_user_store()
    try:
        engine_mod.init_db(sqlite_url_for_path(database))
        app = create_app()
        # A SingletonThreadPool connection left by an earlier test is finalized
        # on whichever thread next collects it. Collect it here, before Sentry
        # is listening and before the request runs on a worker thread.
        gc.collect()

        @app.post("/__sentry_probe/{segment}")
        def probe(segment: str) -> None:
            sentry_sdk.set_user(
                {
                    "id": "UID_WIRE_MARKER",
                    "email": "user-wire@example.test",
                    "ip_address": "203.0.113.42",
                }
            )
            sentry_sdk.logger.error("LOG_WIRE_MARKER user-wire@example.test")
            sentry_sdk.metrics.count(
                "METRIC_WIRE_MARKER", 1, attributes={"email": "user-wire@example.test"}
            )
            sentry_sdk.crons.capture_checkin(monitor_slug="CHECKIN_WIRE_MARKER")
            local_secret = "LOCAL_WIRE_MARKER"
            raise RuntimeError(f"person@example.test secret-token {segment} {local_secret}")

        transport = _CapturingTransport({"dsn": "http://public@127.0.0.1:9/1"})
        assert init_error_tracking("http://public@127.0.0.1:9/1", transport=transport)
        client = TestClient(
            app,
            raise_server_exceptions=False,
            cookies={"session_id": "COOKIE_WIRE_MARKER", "prefs": "PREFS_WIRE_MARKER"},
        )
        bearer_token = create_token("probe-user", _AUTH_SECRET)
        response = client.post(
            "/__sentry_probe/PATH_WIRE_MARKER?email=query-wire@example.test",
            headers={
                "Authorization": f"Bearer {bearer_token}",
                "X-Patient-Note": "CUSTOM_HEADER_WIRE_MARKER",
            },
            json={"email": "body-wire@example.test"},
        )
        assert response.status_code == 500
        sentry_sdk.flush(timeout=120)

        assert len(transport.envelopes) == 1
        item_types = [item.type for envelope in transport.envelopes for item in envelope]
        assert item_types == ["event"]

        wire_text = transport.envelopes[0].serialize().decode("utf-8")
        for forbidden_marker in (
            "UID_WIRE_MARKER",
            "user-wire@example.test",
            "203.0.113.42",
            "LOG_WIRE_MARKER",
            "METRIC_WIRE_MARKER",
            "CHECKIN_WIRE_MARKER",
            "LOCAL_WIRE_MARKER",
            "person@example.test",
            "secret-token",
            "PATH_WIRE_MARKER",
            "query-wire@example.test",
            bearer_token,
            "CUSTOM_HEADER_WIRE_MARKER",
            "COOKIE_WIRE_MARKER",
            "PREFS_WIRE_MARKER",
            "body-wire@example.test",
        ):
            assert forbidden_marker not in wire_text

        event = json.loads(next(iter(transport.envelopes[0])).get_bytes())
        assert set(event) == _ALLOWLISTED_KEYS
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
            current_client.close(timeout=0)
            sentry_sdk.get_global_scope().set_client(previous_client)


@pytest.mark.parametrize("init_order", ["otel-first", "sentry-first"])
def test_sentry_and_opentelemetry_coexist_in_both_init_orders(init_order: str) -> None:
    """Sentry 3 preserves OpenTelemetry tracer provider and propagator identity in both orders."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from opentelemetry import propagate, trace
    from opentelemetry.sdk.trace import TracerProvider

    from fluctara.telemetry.tracing import TracingMiddleware, get_tracer, init_tracing

    received_paths: list[tuple[str, int]] = []

    class _CollectorHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length > 0 else b""
            received_paths.append((self.path, len(body)))
            self.send_response(200)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            del format, args
            return None

    collector = HTTPServer(("127.0.0.1", 0), _CollectorHandler)
    port = collector.server_address[1]
    thread = threading.Thread(target=collector.serve_forever, daemon=True)
    thread.start()

    previous_client = sentry_sdk.get_client()
    saved_provider = getattr(trace, "_TRACER_PROVIDER", None)
    saved_once_done = trace._TRACER_PROVIDER_SET_ONCE._done
    saved_propagator = propagate.get_global_textmap()
    transport = _CapturingTransport({"dsn": "http://public@127.0.0.1:9/1"})
    provider: TracerProvider | None = None
    try:
        trace._TRACER_PROVIDER_SET_ONCE._done = False
        trace._TRACER_PROVIDER = None
        endpoint = f"http://127.0.0.1:{port}/v1/traces"

        if init_order == "otel-first":
            assert init_tracing(endpoint)
            active = trace.get_tracer_provider()
            assert isinstance(active, TracerProvider)
            provider = active
            propagator_before = propagate.get_global_textmap()
            assert init_error_tracking("http://public@127.0.0.1:9/1", transport=transport)
            assert trace.get_tracer_provider() is provider
            assert propagate.get_global_textmap() is propagator_before
        else:
            propagator_before = propagate.get_global_textmap()
            assert init_error_tracking("http://public@127.0.0.1:9/1", transport=transport)
            assert propagate.get_global_textmap() is propagator_before
            assert init_tracing(endpoint)
            active = trace.get_tracer_provider()
            assert isinstance(active, TracerProvider)
            provider = active
            assert trace.get_tracer_provider() is provider
            assert propagate.get_global_textmap() is propagator_before

        app = FastAPI()
        app.add_middleware(TracingMiddleware, tracer=get_tracer())

        @app.get("/health")
        def _health() -> dict[str, str]:
            return {"status": "ok"}

        client = TestClient(app)
        assert client.get("/health").status_code == 200
        assert provider.force_flush(timeout_millis=5_000)
        assert any(path == "/v1/traces" and size > 0 for path, size in received_paths)
        sentry_sdk.flush(timeout=120)
        assert transport.envelopes == []
    finally:
        if provider is not None:
            provider.shutdown()
        trace._TRACER_PROVIDER = saved_provider
        trace._TRACER_PROVIDER_SET_ONCE._done = saved_once_done
        propagate.set_global_textmap(saved_propagator)
        current_client = sentry_sdk.get_client()
        if current_client is not previous_client:
            current_client.close(timeout=0)
            sentry_sdk.get_global_scope().set_client(previous_client)
        collector.shutdown()
        collector.server_close()
        thread.join(timeout=120)
