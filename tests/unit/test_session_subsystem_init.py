# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session subsystem initialisation failures
"""Each wiring site warns, and safety-critical failures refuse session start."""

from __future__ import annotations

import ast
import importlib
import logging
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from types import SimpleNamespace
from typing import Any, cast

import pytest
import structlog
import structlog.stdlib
import structlog.testing
from fastapi import HTTPException
from fastapi.testclient import TestClient

from fluctara.api.v1.orchestrator import StartRequest, get_status, start_session
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions import registry
from fluctara.sessions.models import SessionGoal, SessionState, StartSessionRequest
from fluctara.sessions.orchestrator import (
    SESSION_START_UNAVAILABLE,
    SessionOrchestrator,
    SessionSafetyUnavailable,
)

_ACCOUNT = "account-init"


def _init_events(
    logs: Sequence[Mapping[str, Any]], caplog: pytest.LogCaptureFixture
) -> list[Mapping[str, Any]]:
    """Return init warnings from structlog, or from the stdlib bridge once logging is cached."""
    captured = [event for event in logs if event.get("event") == "session_subsystem_init_failed"]
    if captured:
        return captured
    found: list[Mapping[str, Any]] = []
    for record in caplog.records:
        payload = record.msg if isinstance(record.msg, dict) else None
        if payload is None:
            text = record.getMessage()
            if text.startswith("{") and "session_subsystem_init_failed" in text:
                parsed = ast.literal_eval(text)
                payload = parsed if isinstance(parsed, dict) else None
        if isinstance(payload, dict) and payload.get("event") == "session_subsystem_init_failed":
            found.append(payload)
    return found


def _start_request() -> StartRequest:
    """A start body with the route's own duration defaults, named for mypy."""
    return StartRequest(
        baseline_duration_s=30.0,
        target_duration_s=600.0,
        cooldown_s=30.0,
    )


def _raiser(exc: BaseException) -> type:
    """A constructor stand-in that raises ``exc``."""

    class _Raiser:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            raise exc

    return _Raiser


def _raiser_fn(exc: BaseException) -> Callable[..., Any]:
    """A function stand-in that raises ``exc``."""

    def _raise(*_args: Any, **_kwargs: Any) -> Any:
        raise exc

    return _raise


def _uncached_logger(module_name: str) -> structlog.stdlib.BoundLogger:
    """A module logger that reads the processor chain on every call."""
    return cast(
        structlog.stdlib.BoundLogger,
        structlog.wrap_logger(
            None,
            cache_logger_on_first_use=False,
            logger_factory_args=(module_name,),
        ),
    )


@pytest.fixture(autouse=True)
def _structlog_capture_sees_module_warnings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep ``capture_logs`` attached after another test has configured logging.

    ``configure_logging`` sets ``cache_logger_on_first_use``. The first call then
    freezes that logger's processor chain. A later ``configure_logging`` installs
    a new chain, and ``capture_logs`` only rewrites the new one, so the warning
    reaches stdout while the capture list stays empty. ``reset_defaults`` does
    not uncache a proxy that has already bound. These tests install loggers that
    bind on every call and put the previous structlog configuration back.
    """
    import fluctara.sessions.orchestrator as orchestrator_module

    previous = structlog.get_config()
    saved = {
        "processors": list(previous["processors"]),
        "wrapper_class": previous["wrapper_class"],
        "context_class": previous["context_class"],
        "logger_factory": previous["logger_factory"],
        "cache_logger_on_first_use": previous["cache_logger_on_first_use"],
    }
    was_configured = structlog.is_configured()
    structlog.configure(cache_logger_on_first_use=False)
    monkeypatch.setattr(
        orchestrator_module, "logger", _uncached_logger(orchestrator_module.__name__)
    )
    monkeypatch.setattr(registry, "logger", _uncached_logger(registry.__name__))
    try:
        yield
    finally:
        if was_configured:
            structlog.configure(**saved)
        else:
            structlog.reset_defaults()


@pytest.fixture(autouse=True)
def _empty_registry() -> Iterator[None]:
    """Start and end each test with no orchestrator held."""
    registry.reset()
    yield
    registry.reset()


@pytest.mark.parametrize(
    ("module_name", "attribute", "replacement", "subsystem", "safety", "error_type"),
    [
        (
            "fluctara.evs.scorer",
            "EVSScorer",
            _raiser(RuntimeError("EVSScorer requires the compiled Rust extension")),
            "evs",
            True,
            "RuntimeError",
        ),
        (
            "fluctara.biometrics.processing",
            "BiometricsAnalyzer",
            _raiser(RuntimeError("BiometricsAnalyzer requires the Rust engine")),
            "bio",
            True,
            "RuntimeError",
        ),
        (
            "fluctara.closedloop.provider",
            "get_coordinator",
            _raiser_fn(sqlite3.OperationalError("unable to open database file")),
            "coordinator",
            True,
            "OperationalError",
        ),
        (
            "fluctara.intelligence.recommender",
            "ProtocolRecommender",
            _raiser(ImportError("recommender")),
            "recommender",
            False,
            "ImportError",
        ),
        (
            "fluctara.devices.orchestrator",
            "DeviceOrchestrator",
            _raiser(ImportError("device")),
            "device_manager",
            False,
            "ImportError",
        ),
        (
            "fluctara.coherencehealing.simulator",
            "CoherenceHealingSimulator",
            _raiser(ImportError("lazarus")),
            "lazarus",
            False,
            "ImportError",
        ),
        (
            "fluctara.sacredgeometry.visualizer",
            "SacredGeometryVisualizer",
            _raiser(ImportError("vibrana")),
            "vibrana",
            False,
            "ImportError",
        ),
        (
            "fluctara.atlas.body_atlas",
            "BodyAtlas",
            _raiser(ImportError("atlas")),
            "atlas",
            False,
            "ImportError",
        ),
        (
            "fluctara.temporal.analyzer",
            "TemporalAnalyzer",
            _raiser(ImportError("temporal")),
            "temporal",
            False,
            "ImportError",
        ),
        (
            "fluctara.voiceai.suite",
            "VoiceAI",
            _raiser(ImportError("voiceai")),
            "voiceai",
            False,
            "ImportError",
        ),
        (
            "fluctara.spaceweather.provider",
            "SpaceWeatherProvider",
            _raiser(ImportError("spaceweather")),
            "spaceweather",
            False,
            "ImportError",
        ),
        (
            "fluctara.devices.metabolic.cgm_reports",
            "CGMReportBuilder",
            _raiser(ImportError("cgm")),
            "cgm",
            False,
            "ImportError",
        ),
    ],
)
def test_init_failure_warns_and_uses_the_real_entry_point(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    module_name: str,
    attribute: str,
    replacement: Any,
    subsystem: str,
    safety: bool,
    error_type: str,
) -> None:
    """A broken callee is logged. Safety failures refuse start; optional ones stay listed."""
    module = importlib.import_module(module_name)
    monkeypatch.setattr(module, attribute, replacement)
    caplog.set_level(logging.WARNING, logger="fluctara.sessions.registry")
    with structlog.testing.capture_logs() as logs:
        orchestrator = registry.orchestrator_for(_ACCOUNT)
        if safety:
            with pytest.raises(SessionSafetyUnavailable) as raised:
                orchestrator.start(StartSessionRequest())
            assert raised.value.subsystems == (subsystem,)
            assert orchestrator.state is SessionState.IDLE
            with pytest.raises(HTTPException) as http_error:
                start_session(_start_request(), user_id=_ACCOUNT)
            assert http_error.value.status_code == 503
            assert http_error.value.detail == SESSION_START_UNAVAILABLE
            assert subsystem not in get_status(_ACCOUNT)["unavailable_subsystems"]
        else:
            assert subsystem in get_status(_ACCOUNT)["unavailable_subsystems"]
            started = start_session(_start_request(), user_id=_ACCOUNT)
            assert started["state"] == "baseline"
    matched = _init_events(logs, caplog)
    assert [event["subsystem"] for event in matched] == [subsystem]
    assert matched[0]["error_type"] == error_type
    assert "account_id" not in matched[0]


def test_an_unexpected_exception_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A recommender failure other than ImportError still propagates."""
    module = importlib.import_module("fluctara.intelligence.recommender")
    monkeypatch.setattr(module, "ProtocolRecommender", _raiser(RuntimeError("unexpected")))
    with structlog.testing.capture_logs() as logs, pytest.raises(RuntimeError, match="unexpected"):
        registry.orchestrator_for(_ACCOUNT)
    assert logs == []
    assert _ACCOUNT not in registry._orchestrators._entries


def test_wired_session_starts_without_a_warning() -> None:
    """A complete wiring start has no unavailable components and no init warning."""
    with structlog.testing.capture_logs() as logs:
        started = start_session(_start_request(), user_id="account-healthy")
        status = get_status("account-healthy")
    assert started["state"] == "baseline"
    assert status["unavailable_subsystems"] == []
    assert [event for event in logs if event["event"] == "session_subsystem_init_failed"] == []


def test_voice_twin_failure_warns_and_uses_the_goal() -> None:
    """A twin lookup failure is warned and the goal map still names the protocol."""
    orchestrator = SessionOrchestrator(account_id=_ACCOUNT)

    class _Voice:
        def get_twin(self, _account_id: str) -> dict[str, str]:
            raise json_error()

    orchestrator.configure(voiceai=_Voice())
    orchestrator._config = StartSessionRequest(goal=SessionGoal.FOCUS, protocol_id=None)
    with structlog.testing.capture_logs() as logs:
        protocol_id = orchestrator._select_protocol()
    assert protocol_id == "deep_focus"
    assert logs[0]["event"] == "session_voice_twin_protocol_unavailable"
    assert logs[0]["subsystem"] == "voiceai"
    assert logs[0]["error_type"] == "JSONDecodeError"


def json_error() -> BaseException:
    """Build the JSON error ``json.loads`` raises on an empty payload."""
    try:
        import json

        json.loads("")
    except json.JSONDecodeError as exc:
        return exc
    raise AssertionError("json.loads must fail")


def test_voice_twin_recommendation_is_kept() -> None:
    """A twin that names a protocol still selects it, with no warning."""

    class _Voice:
        def get_twin(self, _account_id: str) -> dict[str, str]:
            return {"recommended_protocol": "twin_protocol"}

    orchestrator = SessionOrchestrator(account_id=_ACCOUNT)
    orchestrator.configure(voiceai=_Voice())
    orchestrator._config = StartSessionRequest(protocol_id=None)
    with structlog.testing.capture_logs() as logs:
        assert orchestrator._select_protocol() == "twin_protocol"
    assert logs == []


def _entraining(orchestrator: SessionOrchestrator) -> None:
    orchestrator._state = SessionState.ENTRAINING
    orchestrator._config = StartSessionRequest(target_duration_s=999)
    orchestrator._entraining_start = 0.0


def test_cgm_failure_warns_and_omits_adaptation(monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-numeric CGM summary is warned and the tick carries no glucose action."""
    monkeypatch.setattr("time.monotonic", lambda: 1.0)
    orchestrator = SessionOrchestrator(account_id=_ACCOUNT)
    _entraining(orchestrator)

    class _Cgm:
        def summarize(self, _readings: list[Any]) -> Any:
            raise TypeError("unsupported operand type(s) for +: 'int' and 'str'")

    orchestrator.configure(cgm=_Cgm())
    with structlog.testing.capture_logs() as logs:
        event = orchestrator._tick_entraining(
            {"cgm_readings": [{"value_mg_dl": 40, "timestamp": "t", "device": "sensor"}]}
        )
    assert event is not None
    assert "cgm" not in event
    assert logs[0]["event"] == "session_cgm_adaptation_unavailable"
    assert logs[0]["subsystem"] == "cgm"
    assert logs[0]["error_type"] == "TypeError"


def test_low_glucose_still_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """A real low-glucose summary still asks the session to pause, with no warning."""
    monkeypatch.setattr("time.monotonic", lambda: 1.0)
    orchestrator = SessionOrchestrator(account_id=_ACCOUNT)
    _entraining(orchestrator)

    class _Cgm:
        def summarize(self, _readings: list[Any]) -> SimpleNamespace:
            return SimpleNamespace(
                mean_mg_dl=40.0,
                time_in_range_pct=0.0,
                min_mg_dl=40.0,
                max_mg_dl=40.0,
            )

    orchestrator.configure(cgm=_Cgm())
    with structlog.testing.capture_logs() as logs:
        event = orchestrator._tick_entraining(
            {"cgm_readings": [{"value_mg_dl": 40, "timestamp": "t", "device": "sensor"}]}
        )
    assert event is not None
    assert event["cgm"]["action"] == "pause"
    assert logs == []


def test_websocket_start_maps_a_safety_failure_to_the_caller_safe_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The orchestrator socket refuses start when EVS cannot be built."""
    module = importlib.import_module("fluctara.evs.scorer")
    monkeypatch.setattr(
        module,
        "EVSScorer",
        _raiser(RuntimeError("EVSScorer requires the compiled Rust extension")),
    )
    token = create_token("g1-ws-safety", _AUTH_SECRET)
    client = TestClient(create_app())
    with client.websocket_connect(f"/ws/orchestrator?token={token}") as socket:
        socket.send_json({"action": "start", "goal": "relax"})
        response = socket.receive_json()
    assert response == {"type": "error", "msg": SESSION_START_UNAVAILABLE}
