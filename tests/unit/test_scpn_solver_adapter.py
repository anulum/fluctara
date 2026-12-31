# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN Live Engine Tests
"""Tests for the SCPN live-engine adapter."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

from fluctara.scpn.solver_adapter import (
    SCPNSolverAdapter,
    load_scpn_solver_adapter,
)


def _write_fake_scpn_codebase(
    root: Path,
    *,
    beat_hz: float = 12.5,
    omega_count: int = 16,
    knm_size: int = 16,
    params_preamble: str = "",
) -> None:
    optimizations = root / "optimizations"
    optimizations.mkdir(parents=True)
    (optimizations / "__init__.py").write_text("", encoding="utf-8")
    (optimizations / "scpn_params.py").write_text(
        params_preamble + "def load_omega_n():\n"
        f"    return {[float(i + 1) for i in range(omega_count)]!r}\n"
        "def build_knm_matrix(n_layers=16):\n"
        f"    return [[0.0 for _ in range({knm_size})] for _ in range({knm_size})]\n",
        encoding="utf-8",
    )
    (optimizations / "vectorized_upde.py").write_text(
        "import numpy as np\n"
        "class VectorizedUPDESolver:\n"
        "    def __init__(\n"
        "        self, n_layers, knm_matrix, omega_intrinsic, dt, field_pressure, noise_amplitude\n"
        "    ):\n"
        "        self.n_layers = n_layers\n"
        "        self.dt = dt\n"
        "        self.field_pressure = field_pressure\n"
        "        self.noise_amplitude = noise_amplitude\n"
        "    def step_rk4(self, states):\n"
        "        states += 0.25\n"
        "        return states\n"
        "    def step_euler(self, states):\n"
        "        states += 0.5\n"
        "        return states\n"
        "    def compute_order_parameter(self, states):\n"
        "        return float(np.mean(states) / 10.0)\n"
        "    def compute_layer_coherences(self, states):\n"
        "        return np.ones(self.n_layers) * 0.5\n"
        "    def detect_phase_transition(self, states):\n"
        "        coherences = self.compute_layer_coherences(states)\n"
        "        r_global = self.compute_order_parameter(states)\n"
        "        return {\n"
        "            'R_global': r_global,\n"
        "            'is_theurgic': r_global >= 0.95,\n"
        "            'layer_coherences': coherences,\n"
        "        }\n"
        "    def get_audio_mapping(self, states):\n"
        "        r_global = self.compute_order_parameter(states)\n"
        "        return {\n"
        "            'R_global': round(r_global, 4),\n"
        "            'entrainment_intensity': round(r_global, 4),\n"
        f"            'beat_hz': {beat_hz!r},\n"
        "            'pulse_hz': 10.5,\n"
        "            'spatial_angle_deg': 90.0,\n"
        "            'brainwave_band': 'beta',\n"
        "            'layer_coherences': [0.5 for _ in range(self.n_layers)],\n"
        "            'is_theurgic': r_global >= 0.95,\n"
        "        }\n",
        encoding="utf-8",
    )


def test_python_scpn_live_engine_loads_external_solver_and_evolves(tmp_path: Path) -> None:
    _write_fake_scpn_codebase(tmp_path)
    engine = load_scpn_solver_adapter(tmp_path)
    assert isinstance(engine, SCPNSolverAdapter)

    initial = engine.initialise(
        dt=0.02,
        field_pressure=0.3,
        noise_amplitude=0.0,
        initial_phases=[0.0] * 16,
    )
    evolved = engine.evolve(n_steps=2, method="rk4")

    assert initial["time"] == 0.0
    assert initial["R_global"] == 0.0
    assert evolved["time"] == 0.04
    assert evolved["phases"] == [0.5] * 16
    assert evolved["R_global"] == 0.05
    assert evolved["audio_params"]["beat_hz"] == 12.5
    assert evolved["audio_params"]["pulse_hz"] == 10.5
    assert evolved["audio_params"]["brainwave_band"] == "beta"


def test_python_scpn_live_engine_rejects_wrong_phase_count(tmp_path: Path) -> None:
    _write_fake_scpn_codebase(tmp_path)
    engine = load_scpn_solver_adapter(tmp_path)

    with pytest.raises(ValueError, match="exactly 16"):
        engine.initialise(
            dt=0.01,
            field_pressure=0.1,
            noise_amplitude=0.05,
            initial_phases=[0.0, 1.0],
        )


@pytest.mark.parametrize(
    ("dt", "field_pressure", "noise_amplitude", "message"),
    [
        (0.0, 0.1, 0.05, "dt"),
        (0.2, 0.1, 0.05, "dt"),
        (0.01, -0.1, 0.05, "field_pressure"),
        (0.01, 10.1, 0.05, "field_pressure"),
        (0.01, 0.1, -0.01, "noise_amplitude"),
        (0.01, 0.1, 1.1, "noise_amplitude"),
    ],
)
def test_python_scpn_live_engine_rejects_invalid_initialise_parameters(
    tmp_path: Path,
    dt: float,
    field_pressure: float,
    noise_amplitude: float,
    message: str,
) -> None:
    _write_fake_scpn_codebase(tmp_path)
    engine = load_scpn_solver_adapter(tmp_path)

    with pytest.raises(ValueError, match=message):
        engine.initialise(
            dt=dt,
            field_pressure=field_pressure,
            noise_amplitude=noise_amplitude,
            initial_phases=[0.0] * 16,
        )


@pytest.mark.parametrize(
    ("n_steps", "method", "message"),
    [
        (0, "rk4", "n_steps"),
        (1, "midpoint", "method"),
    ],
)
def test_python_scpn_live_engine_rejects_invalid_evolve_request(
    tmp_path: Path,
    n_steps: int,
    method: str,
    message: str,
) -> None:
    _write_fake_scpn_codebase(tmp_path)
    engine = load_scpn_solver_adapter(tmp_path)

    with pytest.raises(ValueError, match=message):
        engine.evolve(n_steps=n_steps, method=method)


def test_python_scpn_live_engine_reports_missing_codebase(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="SCPN live engine unavailable"):
        load_scpn_solver_adapter(tmp_path / "missing")


def test_load_scpn_solver_adapter_reloads_when_codebase_path_changes(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    _write_fake_scpn_codebase(first, beat_hz=12.5)
    _write_fake_scpn_codebase(second, beat_hz=33.0)

    first_engine = load_scpn_solver_adapter(first)
    second_engine = load_scpn_solver_adapter(second)
    first_again_engine = load_scpn_solver_adapter(first)

    assert first_engine.get_state()["audio_params"]["beat_hz"] == 12.5
    assert second_engine.get_state()["audio_params"]["beat_hz"] == 33.0
    assert first_again_engine.get_state()["audio_params"]["beat_hz"] == 12.5


@pytest.mark.parametrize(
    ("omega_count", "knm_size", "message"),
    [
        (15, 16, "omega_n"),
        (16, 15, "knm_matrix"),
    ],
)
def test_load_scpn_solver_adapter_validates_parameter_dimensions(
    tmp_path: Path,
    omega_count: int,
    knm_size: int,
    message: str,
) -> None:
    _write_fake_scpn_codebase(tmp_path, omega_count=omega_count, knm_size=knm_size)

    with pytest.raises(RuntimeError, match=message):
        load_scpn_solver_adapter(tmp_path)


def test_load_scpn_solver_adapter_restores_sys_path_on_failed_load(tmp_path: Path) -> None:
    invalid = tmp_path / "invalid"
    _write_fake_scpn_codebase(invalid, omega_count=15)
    before = list(sys.path)

    with pytest.raises(RuntimeError, match="omega_n"):
        load_scpn_solver_adapter(invalid)

    assert sys.path == before


def test_load_scpn_solver_adapter_restores_modules_on_failed_load(tmp_path: Path) -> None:
    valid = tmp_path / "valid"
    invalid = tmp_path / "invalid"
    _write_fake_scpn_codebase(valid, beat_hz=12.5)
    _write_fake_scpn_codebase(invalid, beat_hz=33.0, omega_count=15)

    load_scpn_solver_adapter(valid)
    before_modules = {
        name: module
        for name, module in sys.modules.items()
        if name == "optimizations" or name.startswith("optimizations.")
    }

    with pytest.raises(RuntimeError, match="omega_n"):
        load_scpn_solver_adapter(invalid)

    after_modules = {
        name: module
        for name, module in sys.modules.items()
        if name == "optimizations" or name.startswith("optimizations.")
    }
    assert after_modules == before_modules
    assert load_scpn_solver_adapter(valid).get_state()["audio_params"]["beat_hz"] == 12.5


def test_solver_adapter_converts_numpy_audio_params_and_guards_uninitialised_state(
    tmp_path: Path,
) -> None:
    """NumPy arrays/scalars in get_audio_mapping convert to JSON types and None state raises."""
    optimizations = tmp_path / "optimizations"
    optimizations.mkdir(parents=True)
    (optimizations / "__init__.py").write_text("", encoding="utf-8")
    (optimizations / "scpn_params.py").write_text(
        "def load_omega_n():\n"
        "    return [float(i + 1) for i in range(16)]\n"
        "def build_knm_matrix(n_layers=16):\n"
        "    return [[0.0 for _ in range(16)] for _ in range(16)]\n",
        encoding="utf-8",
    )
    (optimizations / "vectorized_upde.py").write_text(
        "import numpy as np\n"
        "class VectorizedUPDESolver:\n"
        "    def __init__(\n"
        "        self, n_layers, knm_matrix, omega_intrinsic, dt, field_pressure, noise_amplitude\n"
        "    ):\n"
        "        self.n_layers = n_layers\n"
        "        self.dt = dt\n"
        "    def step_rk4(self, states):\n"
        "        return states + 0.1\n"
        "    def step_euler(self, states):\n"
        "        return None\n"
        "    def detect_phase_transition(self, states):\n"
        "        return {\n"
        "            'R_global': np.float64(0.5),\n"
        "            'is_theurgic': np.bool_(False),\n"
        "            'layer_coherences': np.ones(self.n_layers) * 0.25,\n"
        "        }\n"
        "    def get_audio_mapping(self, states):\n"
        "        return {\n"
        "            'array_band': np.array([0.123456, 0.5]),\n"
        "            'scalar_r': np.float64(0.42),\n"
        "            'mixed_list': [np.float64(1.23456), 'alpha'],\n"
        "            'label': 'theta',\n"
        "        }\n",
        encoding="utf-8",
    )

    engine = load_scpn_solver_adapter(tmp_path)
    state = engine.get_state()
    assert state["audio_params"] == {
        "array_band": [0.1235, 0.5],
        "scalar_r": 0.42,
        "mixed_list": [1.2346, "alpha"],
        "label": "theta",
    }
    assert isinstance(state["audio_params"]["scalar_r"], float)

    with pytest.raises(RuntimeError, match="not initialised"):
        engine.evolve(n_steps=1, method="euler")


def test_load_scpn_solver_adapter_restores_import_state_on_success(
    tmp_path: Path,
) -> None:
    """Successful external solver loads leave process import state untouched."""
    _write_fake_scpn_codebase(tmp_path, beat_hz=17.5)
    before_path = list(sys.path)
    before_modules = dict(sys.modules)

    engine = load_scpn_solver_adapter(tmp_path)
    pkg = engine.solver_class.__module__.partition(".")[0]

    assert engine.get_state()["audio_params"]["beat_hz"] == 17.5
    assert sys.path == before_path
    assert str(tmp_path.resolve()) not in sys.path
    assert {
        key: value for key, value in sys.modules.items() if key == pkg or key.startswith(f"{pkg}.")
    } == {
        key: value
        for key, value in before_modules.items()
        if key == pkg or key.startswith(f"{pkg}.")
    }


def test_load_scpn_solver_adapter_serialises_concurrent_codebase_loads(tmp_path: Path) -> None:
    """Concurrent loads from distinct codebases never cross-contaminate modules."""
    first = tmp_path / "first"
    second = tmp_path / "second"
    marker = tmp_path / "first_entered"
    pause_preamble = (
        "import time\n"
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('entered', encoding='utf-8')\n"
        "time.sleep(0.15)\n"
    )
    _write_fake_scpn_codebase(first, beat_hz=12.5, params_preamble=pause_preamble)
    _write_fake_scpn_codebase(second, beat_hz=33.0)

    results: dict[str, float] = {}
    errors: list[BaseException] = []

    def load_first() -> None:
        try:
            engine = load_scpn_solver_adapter(first)
            results["first"] = float(engine.get_state()["audio_params"]["beat_hz"])
        except BaseException as exc:
            errors.append(exc)

    def load_second() -> None:
        try:
            waiter = threading.Event()
            while not marker.exists():
                waiter.wait(0.005)
            engine = load_scpn_solver_adapter(second)
            results["second"] = float(engine.get_state()["audio_params"]["beat_hz"])
        except BaseException as exc:
            errors.append(exc)

    first_thread = threading.Thread(target=load_first)
    second_thread = threading.Thread(target=load_second)
    first_thread.start()
    second_thread.start()
    first_thread.join(timeout=120.0)
    second_thread.join(timeout=120.0)

    assert not first_thread.is_alive()
    assert not second_thread.is_alive()
    assert errors == []
    assert results == {"first": 12.5, "second": 33.0}
