# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN routes never return engine exception text
"""Only authored SCPN refusals reach the caller; any other engine ``ValueError`` is a fixed 422.

Each of the seven SCPN route sites that turns a ``ValueError`` into a 422 is driven
through the real app. An engine error with internal text answers the fixed sentence
and logs the cause; an authored :class:`SCPNParameterRefusal` keeps its sentence.
Bridges are instantiated without their native engine and given a failing method,
because the routes dispatch on the bridge type alone.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.scpn as scpn_module
from fluctara.platform.auth import create_token
from fluctara.scpn.bridge import CompiledKuramotoBridge, SCPNBridge, StochasticSCPNBridge
from fluctara.scpn.refusals import SCPNParameterRefusal
from fluctara.scpn.solver_adapter import SCPNSolverAdapter
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

LAYERS = 16
ACCOUNT = "scpn-engine-text"
INTERNAL = "engine internals at /opt/scpn-codebase/upde.py line 88"
FIXED = "The SCPN engine refused this request."
"""The exact caller text for an engine error, asserted literally, not read from the module."""


def _client() -> TestClient:
    """Return an app client authenticated as the test account."""
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(ACCOUNT, _AUTH_SECRET)}"
    return client


def _raise(error: Exception) -> Callable[..., Any]:
    """Return a callable that raises ``error`` whatever it is given."""

    def failing(*args: Any, **kwargs: Any) -> Any:
        """Raise the prepared error."""
        del args, kwargs
        raise error

    return failing


class _UPDEStandIn:
    """Stand-in for the external UPDE solver whose step raises its own text."""

    def __init__(self, **settings: Any) -> None:
        self.dt = float(settings["dt"])

    def step_rk4(self, states: Any) -> Any:
        """Fail the way an external solver does, with text nobody authored for callers."""
        del states
        raise ValueError(INTERNAL)

    step_euler = step_rk4

    def get_audio_mapping(self, states: Any) -> dict[str, Any]:
        """Return a fixed audio mapping."""
        del states
        return {
            "entrainment_intensity": 0.5,
            "beat_hz": 10.0,
            "pulse_hz": 10.0,
            "brainwave_band": "alpha",
        }

    def detect_phase_transition(self, states: Any) -> dict[str, Any]:
        """Return a fixed coherence reading."""
        del states
        return {"R_global": 0.5, "is_theurgic": False, "layer_coherences": [0.5] * LAYERS}


@pytest.fixture(autouse=True)
def _fresh_registry(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """Start and end every case with no retained SCPN bridge; capture the route log directly."""
    scpn_module.clear_scpn_bridges()
    scpn_module.logger.addHandler(caplog.handler)
    caplog.set_level(logging.WARNING, logger=scpn_module.logger.name)
    yield
    scpn_module.logger.removeHandler(caplog.handler)
    scpn_module.clear_scpn_bridges()


def _python_engine(monkeypatch: pytest.MonkeyPatch, solver_class: type) -> None:
    """Serve the routes from the real adapter around ``solver_class``, without the native engine."""
    monkeypatch.setattr(scpn_module, "_HAS_RUST", False)
    monkeypatch.setenv("SCPN_CODEBASE_PATH", "/opt/scpn-codebase")
    monkeypatch.setattr(
        scpn_module,
        "load_scpn_solver_adapter",
        lambda path: SCPNSolverAdapter(
            solver_class=solver_class,
            omega_n=[1.0] * LAYERS,
            knm_matrix=[[0.1] * LAYERS for _ in range(LAYERS)],
        ),
    )


def _assert_fixed(response: Any, caplog: pytest.LogCaptureFixture) -> None:
    """The caller gets the fixed sentence; the log keeps the engine's text."""
    assert (response.status_code, response.json()["detail"]) == (
        422,
        FIXED,
    )
    assert INTERNAL not in response.text
    assert INTERNAL in caplog.text


def test_native_init_hides_engine_text(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Init on the native engine: an engine ValueError answers the fixed sentence."""
    monkeypatch.setattr(scpn_module, "_HAS_RUST", True)
    monkeypatch.setattr(scpn_module, "SCPNBridge", _raise(ValueError(INTERNAL)))
    _assert_fixed(_client().post("/api/v1/scpn/init"), caplog)


def test_python_init_hides_external_solver_text(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Init on the Python engine: the external solver's constructor error is not shown."""

    class _RefusingSolver(_UPDEStandIn):
        """External solver whose constructor refuses the requested interval with its own text.

        The adapter first initialises itself with the default interval when it is built,
        outside the route's refusal handling; only the route's own request is refused.
        """

        def __init__(self, **settings: Any) -> None:
            if float(settings["dt"]) == 0.02:
                raise ValueError(INTERNAL)
            super().__init__(**settings)

    _python_engine(monkeypatch, _RefusingSolver)
    _assert_fixed(_client().post("/api/v1/scpn/init", params={"dt": 0.02}), caplog)


def test_python_step_hides_external_solver_text_and_keeps_authored_refusals(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Step on the Python engine: solver text is hidden; the adapter's own sentence is kept."""
    _python_engine(monkeypatch, _UPDEStandIn)
    client = _client()
    assert client.post("/api/v1/scpn/init", params={"dt": 0.02}).status_code == 200
    authored = client.post("/api/v1/scpn/step", params={"n_steps": 0})
    assert (authored.status_code, authored.json()["detail"]) == (422, "n_steps must be >= 1")
    _assert_fixed(client.post("/api/v1/scpn/step", params={"n_steps": 1}), caplog)


@pytest.mark.parametrize(
    ("bridge_type", "method", "request_args"),
    [
        (CompiledKuramotoBridge, "step", ("post", "/api/v1/scpn/step", {"n_steps": 1})),
        (SCPNBridge, "step", ("post", "/api/v1/scpn/step", {"n_steps": 1})),
        (StochasticSCPNBridge, "step", ("post", "/api/v1/scpn/step", {"n_steps": 1})),
        (CompiledKuramotoBridge, "evaluate_sec", ("get", "/api/v1/scpn/sec", {"dt": 0.01})),
        (SCPNBridge, "evaluate_sec", ("get", "/api/v1/scpn/sec", {"dt": 0.01})),
    ],
    ids=["compiled-step", "scpn-step", "stochastic-step", "compiled-sec", "scpn-sec"],
)
def test_native_bridges_hide_engine_text_and_keep_authored_refusals(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    bridge_type: type,
    method: str,
    request_args: tuple[str, str, dict[str, float]],
) -> None:
    """Step and SEC on each native bridge: engine text is hidden; an authored refusal is kept."""
    verb, path, params = request_args
    scpn_module.set_account_bridge(ACCOUNT, object.__new__(bridge_type), "rust")
    client = _client()
    monkeypatch.setattr(bridge_type, method, _raise(SCPNParameterRefusal("dt must be finite")))
    authored = client.request(verb, path, params=params)
    assert (authored.status_code, authored.json()["detail"]) == (422, "dt must be finite")
    monkeypatch.setattr(bridge_type, method, _raise(ValueError(INTERNAL)))
    _assert_fixed(client.request(verb, path, params=params), caplog)
