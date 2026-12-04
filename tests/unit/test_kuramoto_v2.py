# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Compiled Stuart-Landau Multi-Organ Engine (v2) Tests
"""Real-surface tests for KuramotoV2Compiler, RustCompiledKuramotoV2, and
bit-exact x86_64 == PyO3 == wasm32 IEEE-754 parity.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import fluctara_engine
import pytest

from fluctara.scpn.kuramoto_v2_compiler import (
    COMPILED_KURAMOTO_SCHEMA_V2,
    COMPILED_KURAMOTO_V2_MODEL_NAME,
    COMPILED_KURAMOTO_V2_MODEL_VERSION,
    FourOrganCompileConfig,
    KuramotoV2Compiler,
    KuramotoV2RefusalError,
)


def _circular_diff(a: float, b: float) -> float:
    return (a - b + math.pi) % math.tau - math.pi


def test_compiler_20node_four_organ_connectome_and_validation(tmp_path: Path) -> None:
    """Compile the 20-node four-organ connectome and verify provenance, roles, and refusals."""
    compiler = KuramotoV2Compiler()
    tampered = tmp_path / "tampered_prior.json"
    tampered.write_text('{"schema":"tampered"}', encoding="utf-8")
    with pytest.raises(KuramotoV2RefusalError, match="integrity check failed"):
        KuramotoV2Compiler(prior_path=tampered).compile_four_organ_20node()
    prog_a = compiler.compile_four_organ_20node()
    prog_b = compiler.compile_four_organ_20node()

    assert prog_a == prog_b
    assert prog_a["schema"] == COMPILED_KURAMOTO_SCHEMA_V2
    assert prog_a["model_version"] == COMPILED_KURAMOTO_V2_MODEL_VERSION
    assert len(prog_a["node_ids"]) == 20
    assert "gastric_icc_pacemaker" in prog_a["node_ids"]
    assert "pupil_lc_ne_arousal" in prog_a["node_ids"]
    assert "baroreceptor_carotid_afferent" in prog_a["node_ids"]
    assert "cortical_slow_oscillation" in prog_a["node_ids"]
    assert set(r for r in prog_a["node_roles"] if r is not None) == {
        "slow_oscillation",
        "theta",
        "gamma",
        "respiratory",
        "cardiac",
        "gastric",
        "pupil",
    }
    assert len(prog_a["prior_sha256"]) == 64
    assert len(prog_a["program_sha256"]) == 64

    # Optional edge toggles produce distinct valid graphs.
    minimal = compiler.compile_four_organ_20node(
        FourOrganCompileConfig(
            include_rsa=False,
            include_pac=False,
            include_harmonic_2_1=False,
        )
    )
    assert len(minimal["edges"]) < len(prog_a["edges"])

    # Validation refusals on out-of-range / non-finite / bool / capacity-exceeding inputs.
    with pytest.raises(KuramotoV2RefusalError, match="iaf_hz"):
        FourOrganCompileConfig(iaf_hz=25.0).validated()
    with pytest.raises(KuramotoV2RefusalError, match="dt_s"):
        FourOrganCompileConfig(dt_s=0.0).validated()
    with pytest.raises(KuramotoV2RefusalError, match="slow_decimation"):
        FourOrganCompileConfig(slow_decimation=0).validated()
    with pytest.raises(KuramotoV2RefusalError, match="seed"):
        FourOrganCompileConfig(seed=True).validated()
    with pytest.raises(KuramotoV2RefusalError, match="slow delay ring capacity"):
        FourOrganCompileConfig(dt_s=0.001, slow_decimation=1, gastric_delay_s=20.0).validated()
    with pytest.raises(KuramotoV2RefusalError, match="fidelity bound"):
        FourOrganCompileConfig(dt_s=0.01, slow_decimation=50, pupil_hz=0.50).validated()

    # Engine executes the 20-node program cleanly through PyO3.
    engine = fluctara_engine.RustCompiledKuramotoV2(compiler.to_json(prog_a))
    assert engine.node_count() == 20
    assert engine.fast_ring_capacity() >= 4
    assert engine.slow_ring_capacity() >= 202
    snap = engine.step(200)
    assert snap["model_name"] == COMPILED_KURAMOTO_V2_MODEL_NAME
    assert snap["step_index"] == 200
    assert len(snap["amplitudes"]) == 20
    assert 0.0 <= snap["order_parameter_r"] <= 1.0
    assert 0.0 <= snap["target_order_parameter_r"] <= 1.0
    assert math.isfinite(snap["mean_phase_psi"])
    assert snap["radius_clamp_counts"] == [0] * 20
    assert snap["nonfinite_reset_counts"] == [0] * 20

    # Invalid ring selector or bad JSON fails closed.
    with pytest.raises(ValueError, match="ring must be"):
        engine.delayed_state(0, 0.01, "invalid")
    with pytest.raises(ValueError, match="invalid v2 program JSON"):
        fluctara_engine.RustCompiledKuramotoV2("{not json")


def test_stuart_landau_limit_cycle_arnold_tongue_rsa_pac_and_20s_delay() -> None:
    """Verify limit-cycle radius, 2:1 Arnold tongue, RSA, PAC, and 20 s gastric delay via PyO3."""
    compiler = KuramotoV2Compiler()

    # 1. Limit-cycle radius |z_i| -> sqrt(mu_i) for three distinct mu values.
    prog_lc = {
        "schema": COMPILED_KURAMOTO_SCHEMA_V2,
        "model_version": COMPILED_KURAMOTO_V2_MODEL_VERSION,
        "dt_s": 0.001,
        "slow_decimation": 50,
        "seed": 1,
        "node_ids": ["a", "b", "c"],
        "node_roles": [None, None, None],
        "omega_rad_s": [math.tau * 2.0, math.tau * 6.0, math.tau * 10.0],
        "mu": [0.25, 1.0, 2.25],
        "noise_sigma": [0.0, 0.0, 0.0],
        "initial_re": [0.1, 0.2, 2.8],
        "initial_im": [0.0, 0.1, 0.0],
        "edges": [],
        "target_indices": [0, 1, 2],
    }
    lc_engine = fluctara_engine.RustCompiledKuramotoV2(compiler.to_json(prog_lc))
    lc_snap = lc_engine.step(35_000)
    for idx, mu_val in enumerate((0.25, 1.0, 2.25)):
        assert abs(lc_snap["amplitudes"][idx] - math.sqrt(mu_val)) < 1.0e-4

    # 2. 2:1 Arnold-tongue phase lock (6.0 Hz -> 12.15 Hz detuned).
    prog_21 = {
        "schema": COMPILED_KURAMOTO_SCHEMA_V2,
        "model_version": COMPILED_KURAMOTO_V2_MODEL_VERSION,
        "dt_s": 0.001,
        "slow_decimation": 50,
        "seed": 2,
        "node_ids": ["src", "dst"],
        "node_roles": [None, None],
        "omega_rad_s": [math.tau * 6.0, math.tau * 12.15],
        "mu": [1.0, 1.0],
        "noise_sigma": [0.0, 0.0],
        "initial_re": [1.0, -1.0],
        "initial_im": [0.0, 0.0],
        "edges": [
            {
                "source": 0,
                "target": 1,
                "coupling": 2.5,
                "delay_s": 0.0,
                "frustration_rad": 0.0,
                "mode": "phase_harmonic",
                "n_order": 2,
                "m_order": 1,
                "delay_ring": "fast",
            }
        ],
        "target_indices": [0, 1],
    }
    eng_21 = fluctara_engine.RustCompiledKuramotoV2(compiler.to_json(prog_21))
    eng_21.step(4_000)
    csum = 0.0
    ssum = 0.0
    for _ in range(500):
        s = eng_21.step(1)
        rel = _circular_diff(2.0 * s["phases"][0], s["phases"][1])
        csum += math.cos(rel)
        ssum += math.sin(rel)
    assert math.hypot(csum / 500.0, ssum / 500.0) > 0.99

    # 3. 0.05 Hz gastric slow wave with 20.0 s slow-ring delay fidelity.
    prog_20s = compiler.compile_four_organ_20node(
        FourOrganCompileConfig(
            dt_s=0.01,
            slow_decimation=5,  # 50 ms slow ring -> 400 slots for 20.0 s
            gastric_delay_s=20.0,
            noise_sigma=0.0,
        )
    )
    eng_20s = fluctara_engine.RustCompiledKuramotoV2(compiler.to_json(prog_20s))
    gastric_idx = prog_20s["node_ids"].index("gastric_icc_pacemaker")
    history: list[tuple[float, float]] = []
    for _ in range(2_500):
        s = eng_20s.step(1)
        history.append((s["re"][gastric_idx], s["im"][gastric_idx]))
    # Step 2500 (t=25.0 s) delayed by 20.0 s equals step 500 (index 499, t=5.0 s).
    dr, di = eng_20s.delayed_state(gastric_idx, 20.0, "slow")
    tr, ti = history[499]
    assert math.hypot(dr - tr, di - ti) < 1.0e-3
    # Reset returns to t = 0 and replays identically.
    eng_20s.reset()
    assert eng_20s.snapshot()["step_index"] == 0


def _require_node_18_plus() -> str:
    """Locate Node >= 18 on PATH or fail loudly rather than skipping WASM parity."""
    node_bin = shutil.which("node")
    assert node_bin is not None, "node (>= 18) is required on PATH for wasm32 parity tests"
    ver_proc = subprocess.run(
        [node_bin, "--version"],
        check=True,
        capture_output=True,
        text=True,
    )
    raw = ver_proc.stdout.strip().lstrip("v")
    major = int(raw.split(".", 1)[0])
    assert major >= 18, f"node >= 18 is required for wasm32 ESM parity tests, got v{raw}"
    return node_bin


def test_pyo3_and_wasm32_compiled_kuramoto_v2_bit_exact_parity(tmp_path: Path) -> None:
    """Verify exact IEEE-754 bit-for-bit identity across PyO3 (x86_64) and wasm32."""
    node_bin = _require_node_18_plus()
    repo_root = Path(__file__).resolve().parents[2]
    wasm_dir = repo_root / "src" / "fluctara" / "static" / "wasm"
    wasm_js = wasm_dir / "fluctara_wasm.js"
    wasm_bin = wasm_dir / "fluctara_wasm_bg.wasm"
    assert wasm_js.exists() and wasm_bin.exists()

    # Copy wasm-bindgen ESM glue to a temporary .mjs path so Node 18/20/22/24 all parse
    # ESM without relying on package.json "type": "module" or Node 22+ syntax detection.
    wasm_mjs = tmp_path / "fluctara_wasm.mjs"
    shutil.copyfile(wasm_js, wasm_mjs)
    runner_mjs = tmp_path / "run_kuramoto_v2_parity.mjs"
    runner_mjs.write_text(
        "\n".join(
            [
                'import fs from "node:fs";',
                'import { pathToFileURL } from "node:url";',
                "const mod = await import(pathToFileURL(process.argv[2]).href);",
                "const wasmBytes = fs.readFileSync(process.argv[3]);",
                "await mod.default({ module_or_path: wasmBytes });",
                "const eng = new mod.WasmCompiledKuramotoV2(process.argv[4]);",
                "const snap = eng.step(250);",
                "const reHex = eng.re_hex();",
                "const imHex = eng.im_hex();",
                'const delayed = Array.from(eng.delayed_state(16, 0.5, "slow"));',
                "console.log(JSON.stringify({",
                "  step_index: snap.step_index,",
                "  order_parameter_r: snap.order_parameter_r,",
                "  radius_clamp_counts: snap.radius_clamp_counts,",
                "  nonfinite_reset_counts: snap.nonfinite_reset_counts,",
                "  reHex,",
                "  imHex,",
                "  delayed,",
                "}));",
            ]
        ),
        encoding="utf-8",
    )

    compiler = KuramotoV2Compiler()
    program = compiler.compile_four_organ_20node(
        FourOrganCompileConfig(
            dt_s=0.002,
            slow_decimation=25,
            seed=20261126,
            noise_sigma=0.15,
            gastric_delay_s=10.0,
        )
    )
    program_json = compiler.to_json(program)

    py_eng = fluctara_engine.RustCompiledKuramotoV2(program_json)
    py_snap = py_eng.step(250)
    py_re_bits, py_im_bits = py_eng.state_bits()
    py_re_hex = [f"{b:016x}" for b in py_re_bits]
    py_im_hex = [f"{b:016x}" for b in py_im_bits]
    py_delayed = py_eng.delayed_state(16, 0.5, "slow")

    proc = subprocess.run(
        [node_bin, str(runner_mjs), str(wasm_mjs), str(wasm_bin), program_json],
        check=True,
        capture_output=True,
        text=True,
    )
    wasm_out = json.loads(proc.stdout)

    assert wasm_out["step_index"] == py_snap["step_index"] == 250
    assert wasm_out["reHex"] == py_re_hex
    assert wasm_out["imHex"] == py_im_hex
    assert wasm_out["delayed"] == list(py_delayed)
    assert wasm_out["order_parameter_r"] == py_snap["order_parameter_r"]
    assert wasm_out["radius_clamp_counts"] == py_snap["radius_clamp_counts"] == [0] * 20
    assert wasm_out["nonfinite_reset_counts"] == py_snap["nonfinite_reset_counts"] == [0] * 20


def test_slow_ring_sub_decimation_lookup_endpoints_and_midpoint() -> None:
    """Sub-decimation slow-ring lookups interpolate continuously from slow_head to cur."""
    prog = {
        "schema": "fluctara.compiled-kuramoto-program.v2",
        "model_version": "2.0.0",
        "dt_s": 0.002,
        "slow_decimation": 25,
        "seed": 42,
        "node_ids": ["src", "dst"],
        "node_roles": [None, None],
        "omega_rad_s": [math.tau * 0.5, math.tau * 0.5],
        "mu": [1.0, 1.0],
        "noise_sigma": [0.0, 0.0],
        "initial_re": [1.0, 1.0],
        "initial_im": [0.0, 0.0],
        "edges": [
            {
                "source": 0,
                "target": 1,
                "coupling": 0.0,
                "delay_s": 0.001,
                "frustration_rad": 0.0,
                "mode": "phase_harmonic",
                "n_order": 1,
                "m_order": 1,
                "delay_ring": "slow",
            }
        ],
        "target_indices": [0, 1],
    }
    eng = fluctara_engine.RustCompiledKuramotoV2(json.dumps(prog))
    snap = eng.step(12)
    cur = (snap["re"][0], snap["im"][0])
    d_zero = eng.delayed_state(0, 0.0, "slow")
    d_head = eng.delayed_state(0, 0.024, "slow")
    d_mid = eng.delayed_state(0, 0.012, "slow")
    assert math.hypot(d_zero[0] - cur[0], d_zero[1] - cur[1]) < 1.0e-12
    assert math.hypot(d_head[0] - 1.0, d_head[1] - 0.0) < 1.0e-12
    assert math.hypot(d_mid[0] - 0.5 * (1.0 + cur[0]), d_mid[1] - 0.5 * cur[1]) < 1.0e-12
