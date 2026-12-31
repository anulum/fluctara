# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN Solver Adapter
"""Adapter for the external SCPN-CODEBASE VectorizedUPDESolver."""

from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from fluctara.first_use import made_once
from fluctara.scpn.refusals import SCPNParameterRefusal

N_LAYERS = 16
MAX_STEPS = 10_000
"""Most steps of one call; the solver is Python, and a call holds a thread of the server."""


@dataclass
class SCPNSolverAdapter:
    """Stateful wrapper matching the CCW standalone SCPN live bridge."""

    solver_class: Any
    omega_n: Any
    knm_matrix: Any
    dt: float = 0.01
    field_pressure: float = 0.1
    noise_amplitude: float = 0.05

    def __post_init__(self) -> None:
        """Initialise the solver handle, state buffer and simulation clock."""
        self.solver: Any = None
        self.states: npt.NDArray[np.float64] | None = None
        self.sim_time = 0.0
        self.step_count = 0
        self.initialise(
            dt=self.dt,
            field_pressure=self.field_pressure,
            noise_amplitude=self.noise_amplitude,
            initial_phases=None,
        )

    def initialise(
        self,
        *,
        dt: float,
        field_pressure: float,
        noise_amplitude: float,
        initial_phases: list[float] | None,
    ) -> dict[str, Any]:
        """Reset the wrapped UPDE solver and return its current state."""
        _validate_initialise_parameters(
            dt=dt,
            field_pressure=field_pressure,
            noise_amplitude=noise_amplitude,
        )
        self.dt = dt
        self.field_pressure = field_pressure
        self.noise_amplitude = noise_amplitude
        self.sim_time = 0.0
        self.step_count = 0
        self.solver = self.solver_class(
            n_layers=N_LAYERS,
            knm_matrix=np.asarray(self.knm_matrix, dtype=np.float64),
            omega_intrinsic=np.asarray(self.omega_n, dtype=np.float64),
            dt=dt,
            field_pressure=field_pressure,
            noise_amplitude=noise_amplitude,
        )
        if initial_phases is not None:
            if len(initial_phases) != N_LAYERS:
                raise SCPNParameterRefusal("initial_phases must have exactly 16 values")
            self.states = np.array(initial_phases, dtype=np.float64)
        else:
            self.states = np.random.default_rng().uniform(0, 2 * np.pi, size=N_LAYERS)
        return self.get_state()

    def evolve(self, *, n_steps: int, method: str) -> dict[str, Any]:
        """Run the requested integration method and return updated state."""
        if n_steps < 1:
            raise SCPNParameterRefusal("n_steps must be >= 1")
        if n_steps > MAX_STEPS:
            raise SCPNParameterRefusal(f"n_steps must be at most {MAX_STEPS}")
        if method not in {"euler", "rk4"}:
            raise SCPNParameterRefusal("method must be 'euler' or 'rk4'")

        step_fn = self.solver.step_rk4 if method == "rk4" else self.solver.step_euler
        for _ in range(n_steps):
            self.states = step_fn(self.states)
        self.step_count += n_steps
        self.sim_time = self.step_count * self.solver.dt
        return self.get_state()

    def get_state(self) -> dict[str, Any]:
        """Return the current state and standalone-compatible audio mapping."""
        if self.states is None:
            raise RuntimeError("SCPN live engine was not initialised")
        audio = self.solver.get_audio_mapping(self.states)
        info = self.solver.detect_phase_transition(self.states)
        return {
            "time": round(self.sim_time, 4),
            "phases": [round(float(phase), 6) for phase in self.states],
            "R_global": round(float(info["R_global"]), 4),
            "is_theurgic": bool(info["is_theurgic"]),
            "audio_params": _json_safe_audio(audio),
            "layer_coherences": [round(float(c), 4) for c in info["layer_coherences"]],
        }


SCPN_ENGINE_UNAVAILABLE = "The SCPN engine is unavailable right now. Please try again later."
"""Caller text when no SCPN engine can serve; the cause (build step, codebase path) is logged."""


@made_once
def load_scpn_solver_adapter(codebase_path: str | Path) -> SCPNSolverAdapter:
    """Load the external Python SCPN solver from ``codebase_path``."""
    root = Path(codebase_path).expanduser().resolve()
    if not (root / "optimizations").is_dir():
        raise RuntimeError(f"SCPN live engine unavailable: missing optimizations package in {root}")

    previous_sys_path = list(sys.path)
    previous_modules = _snapshot_external_optimizations_modules()
    _promote_codebase_path(root)
    importlib.invalidate_caches()
    _evict_external_optimizations_modules()

    try:
        params = importlib.import_module("optimizations.scpn_params")
        upde = importlib.import_module("optimizations.vectorized_upde")
        omega_n = params.load_omega_n()
        knm_matrix = params.build_knm_matrix(n_layers=N_LAYERS)
        _validate_parameters(omega_n=omega_n, knm_matrix=knm_matrix)
        solver_class = upde.VectorizedUPDESolver
    except Exception as exc:
        raise RuntimeError(f"SCPN live engine unavailable: {exc}") from exc
    finally:
        sys.path[:] = previous_sys_path
        _restore_external_optimizations_modules(previous_modules)

    return SCPNSolverAdapter(
        solver_class=solver_class,
        omega_n=omega_n,
        knm_matrix=knm_matrix,
    )


def _evict_external_optimizations_modules() -> None:
    for module_name in list(sys.modules):
        if module_name == "optimizations" or module_name.startswith("optimizations."):
            del sys.modules[module_name]


def _snapshot_external_optimizations_modules() -> dict[str, Any]:
    return {
        name: module
        for name, module in sys.modules.items()
        if name == "optimizations" or name.startswith("optimizations.")
    }


def _restore_external_optimizations_modules(snapshot: dict[str, Any]) -> None:
    _evict_external_optimizations_modules()
    sys.modules.update(snapshot)


def _promote_codebase_path(root: Path) -> None:
    root_text = str(root)
    sys.path[:] = [path for path in sys.path if path != root_text]
    sys.path.insert(0, root_text)


def _validate_parameters(*, omega_n: Any, knm_matrix: Any) -> None:
    omega = np.asarray(omega_n, dtype=np.float64)
    knm = np.asarray(knm_matrix, dtype=np.float64)
    if omega.shape != (N_LAYERS,):
        raise ValueError(f"omega_n must have shape ({N_LAYERS},), got {omega.shape}")
    if knm.shape != (N_LAYERS, N_LAYERS):
        raise ValueError(f"knm_matrix must have shape ({N_LAYERS}, {N_LAYERS}), got {knm.shape}")


def _validate_initialise_parameters(
    *,
    dt: float,
    field_pressure: float,
    noise_amplitude: float,
) -> None:
    if not 0.0 < dt <= 0.1:
        raise SCPNParameterRefusal("dt must be > 0.0 and <= 0.1")
    if not 0.0 <= field_pressure <= 10.0:
        raise SCPNParameterRefusal("field_pressure must be >= 0.0 and <= 10.0")
    if not 0.0 <= noise_amplitude <= 1.0:
        raise SCPNParameterRefusal("noise_amplitude must be >= 0.0 and <= 1.0")


def _json_safe_audio(audio: dict[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in audio.items():
        if isinstance(value, np.ndarray):
            safe[key] = [round(float(item), 4) for item in value]
        elif isinstance(value, np.generic):
            safe[key] = value.item()
        elif isinstance(value, list):
            safe[key] = [
                round(float(item), 4) if isinstance(item, int | float | np.generic) else item
                for item in value
            ]
        else:
            safe[key] = value
    return safe
