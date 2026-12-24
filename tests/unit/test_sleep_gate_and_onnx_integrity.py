# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Unified Causal Sleep Cue Gate & ONNX Weight Integrity
"""Verify causal N2/N3 sleep gate, 30 s micro-arousal veto, ONNX SHA-256, and WASM parity."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from fluctara.sleep.sleep_gate import (
    NON_CLINICAL_SLEEP_GATE_BOUNDARY,
    SleepCueGateConfig,
    UnifiedSleepCueGate,
    resolve_biosignal_backend,
    verify_onnx_model_sha256,
)
from tests.fixtures.generative_onnx_models import host_lacks_onnx_instructions

REPO_ROOT = Path(__file__).resolve().parents[2]
WASM_DIR = REPO_ROOT / "src" / "fluctara" / "static" / "wasm"


def _sine_block(
    sample_rate: float,
    start_idx: int,
    count: int,
    components: list[tuple[float, float]],
) -> list[float]:
    tau = 2.0 * math.pi
    out: list[float] = []
    for offset in range(count):
        t = (start_idx + offset) / sample_rate
        val = 0.0
        for amp, freq in components:
            val += amp * math.sin(tau * freq * t)
        out.append(val)
    return out


def test_wake_n2_n3_micro_arousal_30s_cooldown_and_recovery() -> None:
    """Wake/REM never admit; clean N3 admits after cooldown + 60 s hysteresis; alpha vetoes 30 s."""
    sr = 256.0
    sr_i = int(sr)
    gate = UnifiedSleepCueGate(SleepCueGateConfig(sample_rate_hz=sr))

    # 1. 15 s wakefulness (10 Hz alpha + 22 Hz beta, weak delta): 0 cues admitted.
    idx = 0
    for _ in range(15):
        block = _sine_block(sr, idx, sr_i, [(25.0, 10.0), (12.0, 22.0)])
        snap = gate.update_block(block)
        idx += sr_i
        assert snap.cues_admitted is False
        assert snap.non_clinical_boundary == NON_CLINICAL_SLEEP_GATE_BOUNDARY

    # 2. 105 s clean N3 slow-wave sleep (1.0 Hz, 55 uV): blocked during initial 85 s
    #    (post-wake 30 s cooldown + 60 s hysteresis), then admitted by 105 s.
    admitted_at_s: int | None = None
    for sec in range(105):
        block = _sine_block(sr, idx, sr_i, [(55.0, 1.0), (5.0, 5.5)])
        snap = gate.update_block(block)
        idx += sr_i
        if snap.cues_admitted and admitted_at_s is None:
            admitted_at_s = sec
    assert admitted_at_s is not None
    assert admitted_at_s >= 88
    assert gate.cues_admitted is True
    assert gate.snapshot().stage == "n3"
    assert gate.snapshot().veto_reason == "none"

    # 3. 2 s alpha micro-arousal spike (10 Hz, 48 uV) -> immediate veto!
    arousal_block = _sine_block(sr, idx, 2 * sr_i, [(48.0, 10.0), (10.0, 1.0)])
    snap = gate.update_block(arousal_block)
    idx += 2 * sr_i
    assert snap.cues_admitted is False
    assert snap.stage == "arousal_veto"
    assert snap.veto_reason == "alpha_micro_arousal"
    assert snap.cooldown_remaining_s >= 29.0

    # 4. Return to clean N3 slow waves -> ZERO cues admitted throughout 30 s cooldown.
    for sec in range(30):
        block = _sine_block(sr, idx, sr_i, [(55.0, 1.0)])
        snap = gate.update_block(block)
        idx += sr_i
        assert snap.cues_admitted is False, f"cue admitted at {sec}s inside 30s cooldown"

    # 5. Continue clean N3 for 65 s -> cues cleanly re-admitted.
    for _ in range(65):
        block = _sine_block(sr, idx, sr_i, [(55.0, 1.0)])
        snap = gate.update_block(block)
        idx += sr_i
    assert snap.cues_admitted is True
    assert snap.veto_reason == "none"


def test_rem_like_theta_n2_spindle_high_beta_imu_and_nan_contracts() -> None:
    """REM-like theta refuses cues; 15 Hz N2 spindle passes; high-beta, IMU, and NaN veto."""
    sr = 256.0
    sr_i = int(sr)
    cfg = SleepCueGateConfig(sample_rate_hz=sr, min_sustained_n2_n3_seconds=5.0)
    gate = UnifiedSleepCueGate(cfg)

    # REM-like 6 Hz theta-dominant block: refused.
    rem = _sine_block(sr, 0, 15 * sr_i, [(35.0, 6.0), (6.0, 1.2)])
    snap = gate.update_block(rem)
    assert snap.cues_admitted is False
    assert snap.veto_reason == "delta_ratio_below_threshold"

    # Enter clean N2/N3 and confirm 15 Hz sigma sleep spindle does not false-veto.
    gate.reset()
    n3 = _sine_block(sr, 0, 10 * sr_i, [(50.0, 1.0)])
    assert gate.update_block(n3).cues_admitted is True
    spindle = _sine_block(sr, 10 * sr_i, 205, [(50.0, 1.0), (18.0, 15.0)])
    assert gate.update_block(spindle).cues_admitted is True

    # Async IMU motion >= 0.15 g triggers immediate 30 s veto.
    imu_snap = gate.observe_imu_motion(0.22)
    assert imu_snap.cues_admitted is False
    assert imu_snap.veto_reason == "imu_movement_arousal"
    assert imu_snap.cooldown_remaining_s == pytest.approx(30.0, abs=1e-6)

    # Non-finite sample fails closed.
    nan_snap = gate.update_sample(float("nan"), 0.0)
    assert nan_snap.cues_admitted is False
    assert nan_snap.veto_reason == "non_finite_sample"
    assert nan_snap.cooldown_remaining_s == pytest.approx(30.0, abs=1e-6)

    # Mismatched IMU block length refused.
    with pytest.raises(ValueError, match="equal length"):
        gate.update_block([1.0, 2.0], [0.0])


def test_onnx_sha256_integrity_refuses_tamper_and_unpinned_weights(tmp_path: Path) -> None:
    """Verified digest passes; 1-byte tamper and missing digest fail closed."""
    # Absent model path resolves cleanly to deterministic rule-based DSP fallback.
    assert resolve_biosignal_backend(None, None) == "rule_based_fallback"

    model_file = tmp_path / "sleep_stage_fixture.onnx"
    payload = b"FLUCTARA-ONNX-WEIGHT-INTEGRITY-FIXTURE-V1"
    model_file.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()

    # Exact digest passes SHA-256 verification (case-insensitive hex normalisation),
    # BUT arbitrary non-ONNX ASCII bytes MUST be refused by resolve_biosignal_backend!
    assert verify_onnx_model_sha256(model_file, digest.upper()) == digest
    with pytest.raises(ValueError, match="ONNX"):
        resolve_biosignal_backend(model_file, digest)

    # Real minimal 72-byte ONNX Identity ModelProto (IR v7, opset 13, x->y float[1]):
    def _pb_field(tag: int, body: bytes) -> bytes:
        return bytes([tag, len(body)]) + body

    def _pb_vi(name: bytes) -> bytes:
        dim = bytes([0x08, 0x01])
        shape = _pb_field(0x0A, dim)
        tensor = bytes([0x08, 0x01]) + _pb_field(0x12, shape)
        tproto = _pb_field(0x0A, tensor)
        return _pb_field(0x0A, name) + _pb_field(0x12, tproto)

    node = _pb_field(0x0A, b"x") + _pb_field(0x12, b"y") + _pb_field(0x22, b"Identity")
    graph = (
        _pb_field(0x0A, node)
        + _pb_field(0x12, b"id")
        + _pb_field(0x5A, _pb_vi(b"x"))
        + _pb_field(0x62, _pb_vi(b"y"))
    )
    valid_onnx = bytes([0x08, 0x07]) + _pb_field(0x3A, graph) + _pb_field(0x42, bytes([0x10, 0x0D]))
    valid_file = tmp_path / "identity.onnx"
    valid_file.write_bytes(valid_onnx)
    valid_digest = hashlib.sha256(valid_onnx).hexdigest()
    assert verify_onnx_model_sha256(valid_file, valid_digest.upper()) == valid_digest
    if host_lacks_onnx_instructions():
        with pytest.raises(ValueError, match="requires AVX2"):
            resolve_biosignal_backend(valid_file, valid_digest)
        assert resolve_biosignal_backend(None, None) == "rule_based_fallback"
    else:
        assert resolve_biosignal_backend(valid_file, valid_digest) == "onnx_verified"

    # Missing digest when a model path is supplied MUST fail closed (no unpinned weights).
    with pytest.raises(ValueError, match="64 hexadecimal"):
        resolve_biosignal_backend(model_file, None)

    # Flip 1 bit -> MUST fail closed with SHA-256 mismatch (never silently falls back!).
    tampered = bytearray(payload)
    tampered[0] ^= 0x01
    model_file.write_bytes(bytes(tampered))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_onnx_model_sha256(model_file, digest)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        resolve_biosignal_backend(model_file, digest)


def test_sleep_gate_pyo3_wasm_node_esm_parity() -> None:
    """Verify bit-accurate x86_64 PyO3 == wasm32 WasmSleepCueGate parity in Node ESM."""
    node = shutil.which("node")
    assert node is not None, "node runtime required for PyO3 == wasm32 parity"
    assert (WASM_DIR / "fluctara_wasm.js").is_file()
    assert (WASM_DIR / "fluctara_wasm_bg.wasm").is_file()

    cfg = SleepCueGateConfig(sample_rate_hz=256.0, min_sustained_n2_n3_seconds=6.0)
    gate = UnifiedSleepCueGate(cfg)
    sr = 256.0
    sr_i = 256

    wake_block = _sine_block(sr, 0, 2 * sr_i, [(25.0, 10.0)])
    n3_block = _sine_block(sr, 2 * sr_i, 40 * sr_i, [(55.0, 1.0)])
    arousal_block = _sine_block(sr, 42 * sr_i, 2 * sr_i, [(45.0, 10.0), (8.0, 1.0)])

    py_s1 = gate.update_block(wake_block)
    py_s2 = gate.update_block(n3_block)
    py_s3 = gate.update_block(arousal_block)
    py_s4 = gate.observe_imu_motion(0.25)

    js_script = """
import { readFile } from 'node:fs/promises';
import init, { WasmSleepCueGate } from './fluctara_wasm.js';
const wasmBytes = await readFile('./fluctara_wasm_bg.wasm');
await init({ module_or_path: wasmBytes });
const params = new Float64Array([256.0, 6.0, 30.0, 0.45, 18.0, 0.25, 0.18, 0.15, 5.0]);
const gate = new WasmSleepCueGate(params);
const sr = 256.0;
const tau = 2.0 * Math.PI;
function sineBlock(startIdx, count, comps) {
  const out = new Float64Array(count);
  for (let i = 0; i < count; i++) {
    const t = (startIdx + i) / sr;
    let v = 0.0;
    for (const [amp, freq] of comps) v += amp * Math.sin(tau * freq * t);
    out[i] = v;
  }
  return out;
}
const s1 = Array.from(gate.update_block(sineBlock(0, 512, [[25.0, 10.0]])));
const s2 = Array.from(gate.update_block(sineBlock(512, 10240, [[55.0, 1.0]])));
const s3 = Array.from(gate.update_block(sineBlock(10752, 512, [[45.0, 10.0], [8.0, 1.0]])));
const s4 = Array.from(gate.observe_imu_motion(0.25));
console.log(JSON.stringify({ s1, s2, s3, s4 }));
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", js_script],
        cwd=WASM_DIR,
        capture_output=True,
        text=True,
        check=True,
    )
    wasm_out = json.loads(proc.stdout)

    for label, py_snap, wasm_vec in [
        ("wake", py_s1, wasm_out["s1"]),
        ("n3_admitted", py_s2, wasm_out["s2"]),
        ("alpha_arousal", py_s3, wasm_out["s3"]),
        ("imu_veto", py_s4, wasm_out["s4"]),
    ]:
        assert int(wasm_vec[0]) == py_snap.stage_code, f"{label} stage_code mismatch"
        assert int(wasm_vec[1]) == py_snap.veto_reason_code, f"{label} veto_reason_code mismatch"
        assert bool(wasm_vec[2] > 0.5) is py_snap.cues_admitted, f"{label} cues_admitted mismatch"
        assert wasm_vec[3] == pytest.approx(py_snap.cooldown_remaining_s, abs=1e-9), label
        assert wasm_vec[4] == pytest.approx(py_snap.sustained_n2_n3_s, abs=1e-9), label
        assert wasm_vec[5] == pytest.approx(py_snap.delta_total_ratio, abs=1e-9), label
        assert wasm_vec[6] == pytest.approx(py_snap.slow_wave_rms_uv, abs=1e-9), label
        assert wasm_vec[7] == pytest.approx(py_snap.alpha_fast_ratio, abs=1e-9), label
        assert wasm_vec[8] == pytest.approx(py_snap.high_beta_fast_ratio, abs=1e-9), label
        assert int(wasm_vec[9]) == py_snap.arousal_veto_count, label


def test_sleep_gate_config_property_and_low_amplitude_delta_refusal() -> None:
    """Verify UnifiedSleepCueGate.config round-trips and low-amplitude delta is refused."""
    cfg = SleepCueGateConfig(sample_rate_hz=256.0, min_sustained_n2_n3_seconds=5.0)
    gate = UnifiedSleepCueGate(cfg)
    assert gate.config == cfg
    low_delta = _sine_block(256.0, 0, 20 * 256, [(10.0, 1.0)])
    snap = gate.update_block(low_delta)
    assert snap.delta_total_ratio > 0.90
    assert snap.slow_wave_rms_uv < 12.0
    assert snap.cues_admitted is False
    assert snap.veto_reason == "slow_wave_envelope_low"
