# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Archaeoacoustic Partitioned-FFT Convolution & Tuning Lattice Tests
"""Verification for partitioned-FFT IR convolution, EBU loudness compensation,
cross-target x86_64/PyO3 == wasm32 parity, and microtonal cultural tuning lattices.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import fluctara_engine
import numpy as np
import pytest

from fluctara.audio.archaeoacoustics import (
    MICROTONAL_LATTICES,
    SYNTHETIC_ROOM_PRESETS,
    convolve_room_preset,
    resolve_lattice_scale,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WASM_DIR = REPO_ROOT / "src" / "fluctara" / "static" / "wasm"


def test_partitioned_convolver_impulse_and_x86_64_wasm32_parity() -> None:
    """Impulse-input convolution matches exact IR and x86_64/PyO3 == wasm32 within 1e-5."""
    node = shutil.which("node")
    assert node is not None, "node >= 18 required for x86_64 == wasm32 parity check"

    sr = 48_000
    ir = [
        float(math.exp(-0.005 * i) * math.cos(0.19 * i) + (0.6 if i == 0 else 0.0))
        for i in range(600)
    ]
    impulse = [1.0] + [0.0] * 1023

    conv = fluctara_engine.RustPartitionedConvolver(ir, sr)
    assert conv.num_partitions == 5
    assert conv.estimated_memory_bytes > 0
    py_out = np.asarray(conv.process(impulse), dtype=np.float32)
    np.testing.assert_allclose(py_out[: len(ir)], np.asarray(ir, dtype=np.float32), atol=1e-5)
    assert float(np.max(np.abs(py_out[len(ir) :]))) < 1e-5

    # Stereo 128-frame block parity
    ir_l, ir_r = fluctara_engine.py_generate_synthetic_room_ir("intimate_chamber_modal", sr, 0.1)
    sconv = fluctara_engine.RustStereoPartitionedConvolver(ir_l, ir_r, sr, 0.5)
    assert sconv.estimated_memory_bytes > 0
    t = np.arange(128, dtype=np.float64) / float(sr)
    blk_l = (0.3 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
    blk_r = (0.3 * np.sin(2.0 * np.pi * 226.0 * t)).astype(np.float32)
    py_sl, py_sr = sconv.process_block_128(blk_l.tolist(), blk_r.tolist())

    # Real-time non-finite sample guard across stereo 128-frame blocks
    nan_blk = blk_l.tolist()
    nan_blk[0] = float("nan")
    nan_blk[17] = float("inf")
    nan_blk[64] = float("-inf")
    safe_l, safe_r = sconv.process_block_128(nan_blk, nan_blk)
    assert all(math.isfinite(x) for x in safe_l)
    assert all(math.isfinite(x) for x in safe_r)

    # 8-second stereo convolver memory budget (< 14 MB with half-spectrum f32 + shared FFT plan)
    ir8 = [0.0] * (sr * 8)
    ir8[0] = 1.0
    sconv8 = fluctara_engine.RustStereoPartitionedConvolver(ir8, ir8, sr, 0.5)
    assert sconv8.estimated_memory_bytes < 14 * 1024 * 1024

    interleaved = np.empty(256, dtype=np.float32)
    interleaved[0::2] = blk_l
    interleaved[1::2] = blk_r

    script = f"""
import fs from "node:fs";
import {{ pathToFileURL }} from "node:url";
const mod = await import(pathToFileURL({json.dumps(str(WASM_DIR / "fluctara_wasm.js"))}).href);
const wasmBytes = fs.readFileSync({json.dumps(str(WASM_DIR / "fluctara_wasm_bg.wasm"))});
await mod.default({{ module_or_path: wasmBytes }});

const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const conv = new mod.WasmPartitionedConvolver(new Float32Array(payload.ir), {sr});
const monoMemBytes = conv.estimated_memory_bytes();
const impOut = Array.from(conv.process(new Float32Array(payload.impulse)));

const sconv = new mod.WasmStereoPartitionedConvolver(
  new Float32Array(payload.irL),
  new Float32Array(payload.irR),
  {sr},
  0.5,
);
const stereoMemBytes = sconv.estimated_memory_bytes();
const stereoOut = Array.from(sconv.process_interleaved_128(new Float32Array(payload.interleaved)));
const bpTritave = mod.wasm_tuning_lattice_frequency_hz("bohlen_pierce", 220.0, 13);
const shrutiPa = mod.wasm_tuning_lattice_frequency_hz("shruti_22", 220.0, 13);

process.stdout.write(JSON.stringify({{
  impOut, stereoOut, bpTritave, shrutiPa, monoMemBytes, stereoMemBytes,
}}));
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        input=json.dumps(
            {
                "ir": ir,
                "impulse": impulse,
                "irL": ir_l,
                "irR": ir_r,
                "interleaved": interleaved.tolist(),
            }
        ),
        capture_output=True,
        text=True,
        check=True,
    )
    wasm = json.loads(proc.stdout)

    wasm_imp = np.asarray(wasm["impOut"], dtype=np.float32)
    assert float(np.max(np.abs(wasm_imp - py_out))) <= 1e-5

    wasm_st = np.asarray(wasm["stereoOut"], dtype=np.float32)
    assert float(np.max(np.abs(wasm_st[0::2] - np.asarray(py_sl, dtype=np.float32)))) <= 1e-5
    assert float(np.max(np.abs(wasm_st[1::2] - np.asarray(py_sr, dtype=np.float32)))) <= 1e-5
    assert abs(float(wasm["bpTritave"]) - 660.0) < 1e-12
    assert abs(float(wasm["shrutiPa"]) - 330.0) < 1e-12
    # wasm32 uses 4-byte usize vs 8-byte usize on x86_64 for bit-reversal tables
    # (128 entries for short tier; up to 128 + 512 + 2048 = 2688 entries across 3 stereo tiers).
    assert 0 < int(wasm["monoMemBytes"]) <= conv.estimated_memory_bytes
    assert conv.estimated_memory_bytes - int(wasm["monoMemBytes"]) == 128 * 4
    assert 0 < int(wasm["stereoMemBytes"]) <= sconv.estimated_memory_bytes
    assert sconv.estimated_memory_bytes - int(wasm["stereoMemBytes"]) <= (128 + 512 + 2048) * 4


@pytest.mark.parametrize("wet_mix", [0.0, 0.25, 0.5, 0.75, 1.0])
def test_wet_dry_sweep_stays_loudness_neutral_within_half_lufs(wet_mix: float) -> None:
    """Wet/dry sweep across synthetic modal room IR stays within +/-0.5 LUFS and <= -1 dBTP."""
    sr = 48_000
    t = np.arange(sr * 2, dtype=np.float64) / float(sr)
    left = (0.22 * np.sin(2.0 * np.pi * 220.0 * t) + 0.1 * np.sin(2.0 * np.pi * 330.0 * t)).astype(
        np.float32
    )
    right = (0.22 * np.sin(2.0 * np.pi * 226.0 * t) + 0.1 * np.sin(2.0 * np.pi * 336.0 * t)).astype(
        np.float32
    )

    res = convolve_room_preset(
        left,
        right,
        preset_id="hypogeum_modal",
        sample_rate_hz=sr,
        wet_mix=wet_mix,
        ir_duration_s=1.0,
    )
    assert res["field_recording"] is False
    assert abs(res["output_lufs"] - res["dry_lufs"]) <= 0.5
    assert res["output_true_peak_dbtp"] <= -1.0 + 1e-3


def test_all_nine_microtonal_lattices_and_room_presets_have_exact_cents_and_provenance() -> None:
    """Every lattice has strictly ascending cents, exact ratios, and honest epistemic tier."""
    assert len(SYNTHETIC_ROOM_PRESETS) == 4
    assert all(not p.field_recording for p in SYNTHETIC_ROOM_PRESETS)
    assert len(MICROTONAL_LATTICES) == 9

    for spec in MICROTONAL_LATTICES:
        resolved = resolve_lattice_scale(spec.lattice_id, anchor_hz=220.0)
        cents = resolved["cents"]
        assert len(cents) == spec.degree_count
        assert abs(cents[0]) < 1e-12
        assert all(cents[i + 1] > cents[i] for i in range(len(cents) - 1))
        assert resolved["evidence_tier"] in ("cultural_tradition", "mathematics")

    shruti = resolve_lattice_scale("shruti_22", anchor_hz=220.0)
    assert abs(shruti["cents"][13] - 701.955000865) < 1e-6
    assert abs(shruti["frequencies_hz"][13] - 330.0) < 1e-9

    rast = resolve_lattice_scale("maqam_rast", anchor_hz=220.0)
    assert abs(rast["cents"][2] - 350.0) < 1e-9
    assert abs(rast["cents"][6] - 1050.0) < 1e-9

    bp = resolve_lattice_scale("bohlen_pierce", anchor_hz=220.0)
    assert bp["period_ratio"] == 3.0
    assert abs(bp["cents"][6] - 1200.0 * math.log2(5.0 / 3.0)) < 1e-6


def test_realtime_stereo_convolver_bounds_resonant_modes_and_refuses_invalid_inputs() -> None:
    """Real-time process_block_128 keeps resonant peaks bounded and facade refuses bad inputs."""
    sr = 48_000
    amp = 0.30
    for preset_id, mode_hz in (
        ("hypogeum_modal", 110.0),
        ("stone_dome_modal", 132.0),
        ("timber_hall_modal", 145.0),
        ("intimate_chamber_modal", 196.0),
    ):
        ir_l, ir_r = fluctara_engine.py_generate_synthetic_room_ir(preset_id, sr, 2.0)
        sconv = fluctara_engine.RustStereoPartitionedConvolver(ir_l, ir_r, sr, 0.5)
        peak = 0.0
        n_blocks = (sr * 2) // 128
        for blk in range(n_blocks):
            idx = np.arange(blk * 128, (blk + 1) * 128, dtype=np.float64) / float(sr)
            s = (amp * np.sin(2.0 * np.pi * mode_hz * idx)).astype(np.float32).tolist()
            out_l, out_r = sconv.process_block_128(s, s)
            peak = max(peak, max(abs(v) for v in out_l), max(abs(v) for v in out_r))
        assert peak <= amp + 0.015, f"{preset_id} amplified {mode_hz} Hz to {peak:.4f}"

    # R3: cover ValueError refusals in archaeoacoustics.py (lines 145 and 191) to 100%.
    with pytest.raises(ValueError, match="non-empty 1-D arrays of equal length"):
        convolve_room_preset(
            np.zeros(64, dtype=np.float32),
            np.zeros(32, dtype=np.float32),
            preset_id="hypogeum_modal",
        )
    with pytest.raises(ValueError, match="non-empty 1-D arrays of equal length"):
        convolve_room_preset(
            np.zeros(0, dtype=np.float32),
            np.zeros(0, dtype=np.float32),
            preset_id="hypogeum_modal",
        )
    with pytest.raises(ValueError, match="unsupported_tuning_lattice"):
        resolve_lattice_scale("nonexistent_lattice")
