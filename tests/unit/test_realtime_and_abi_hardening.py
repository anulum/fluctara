# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real-time audio-thread and FFI boundary hardening tests
"""Live PyO3 and WebAssembly tests for real-time audio-thread and FFI hardening."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import fluctara_engine
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WASM_DIR = REPO_ROOT / "src" / "fluctara" / "static" / "wasm"


def test_pyo3_constructors_reject_invalid_rates_capacities_and_intervals_with_value_error() -> None:
    """Zero sample rates, capacities, and update intervals raise ValueError instead of panics."""
    with pytest.raises(ValueError, match="sample_rate"):
        fluctara_engine.RustBinauralGenerator(0)
    with pytest.raises(ValueError, match="sample_rate"):
        fluctara_engine.RustIsochronicGenerator(0)
    with pytest.raises(ValueError, match="sample_rate"):
        fluctara_engine.RustNoiseGenerator(42, 0)
    with pytest.raises(ValueError, match="sample_rate"):
        fluctara_engine.RustSpatialProcessor(0)
    with pytest.raises(ValueError, match="sample_rate"):
        fluctara_engine.RustSomaticEngine(0)
    with pytest.raises(ValueError, match="capacity"):
        fluctara_engine.RustHRVAnalyzer(0)
    with pytest.raises(ValueError, match="update_interval_ms"):
        fluctara_engine.RustEVSScorer(update_interval_ms=0)
    with pytest.raises(ValueError, match="sample_rate"):
        fluctara_engine.RustEVSScorer(sample_rate=0.0)
    with pytest.raises(ValueError, match="window_seconds"):
        fluctara_engine.RustEVSScorer(window_seconds=-1.0)
    with pytest.raises(ValueError, match="artifact_threshold_uv"):
        fluctara_engine.RustEVSScorer(artifact_threshold_uv=float("nan"))


def test_pyo3_somatic_map_to_nodes_validates_empty_and_non_finite_inputs() -> None:
    """Somatic mapping returns structured dicts and rejects empty or non-finite inputs cleanly."""
    engine = fluctara_engine.RustSomaticEngine(48_000)
    with pytest.raises(ValueError, match="non-empty"):
        engine.map_to_nodes([])
    with pytest.raises(ValueError, match="finite"):
        engine.map_to_nodes([10.0, float("nan")])

    nodes = engine.map_to_nodes([6.0, 12.0, 40.0])
    assert len(nodes) == 20
    assert nodes[0]["id"] == "node_0"
    assert nodes[0]["index"] == 0
    assert nodes[0]["label"] == "Chest_L"
    assert abs(float(nodes[0]["intensity"]) - 0.06) < 1e-6


def test_shipped_wasm_rejects_zero_rate_and_ramps_tonnetz_convolver_and_virtual_bass() -> None:
    """Shipped main-thread WASM throws JS errors on zero rate and glides live parameter changes."""
    node = shutil.which("node")
    assert node is not None, "node runtime must be available to verify the shipped WASM"

    script = r"""
    const fs = require("node:fs");
    const path = require("node:path");
    const { pathToFileURL } = require("node:url");

    (async () => {
      const wasmDir = process.argv[1];
      const mod = await import(pathToFileURL(path.join(wasmDir, "fluctara_wasm.js")).href);
      const wasmBytes = fs.readFileSync(path.join(wasmDir, "fluctara_wasm_bg.wasm"));
      await mod.default({ module_or_path: wasmBytes });

      // 1. Zero sample rate throws a clean JS error rather than an unreachable trap.
      let zeroRateThrew = false;
      let zeroRateMessage = "";
      try {
        new mod.WasmAudioSynthesizer(0);
      } catch (err) {
        zeroRateThrew = true;
        zeroRateMessage = String(err);
      }
      // Instance must remain healthy after the rejected call (not poisoned by unreachable trap).
      const synth = new mod.WasmAudioSynthesizer(48000);
      const healthyBlock = synth.generate_binaural(220.0, 6.0, 0.25, 64);
      synth.free();

      // 2. WasmTonnetzHarmonyEngine.configure_dynamics keeps oscillator phases continuous.
      const tonnetz = new mod.WasmTonnetzHarmonyEngine(48000, 6.0, 2026n, 0, -1.0, 2);
      const pre = tonnetz.render_stereo_interleaved(2400);
      const lastPreLeft = pre[(2400 - 1) * 2];
      let maxNaturalStep = 0;
      for (let i = 1; i < 2400; i += 1) {
        maxNaturalStep = Math.max(maxNaturalStep, Math.abs(pre[i * 2] - pre[(i - 1) * 2]));
      }
      let badDynamicsThrew = false;
      try {
        tonnetz.configure_dynamics(0.0, 0.5, 0.2, 0.1, 0.2);
      } catch (_err) {
        badDynamicsThrew = true;
      }
      tonnetz.configure_dynamics(6.0, 0.4, 0.1, 0.1, 0.15);
      const post = tonnetz.render_stereo_interleaved(1024);
      const tonnetzBoundaryJump = Math.abs(post[0] - lastPreLeft);
      tonnetz.free();

      // 3. WasmStereoPartitionedConvolver.set_wet_mix ramps smoothly without a step click.
      const ir = new Float32Array(64);
      ir[10] = -1.0;
      const conv = new mod.WasmStereoPartitionedConvolver(ir, ir, 48000, 0.0);
      const dryIn = new Float32Array(256).fill(0.5);
      const wetTrace = [];
      for (let b = 0; b < 2; b += 1) {
        const out = conv.process_interleaved_128(dryIn);
        for (let i = 0; i < 128; i += 1) wetTrace.push(out[i * 2]);
      }
      conv.set_wet_mix(1.0);
      for (let b = 0; b < 8; b += 1) {
        const out = conv.process_interleaved_128(dryIn);
        for (let i = 0; i < 128; i += 1) wetTrace.push(out[i * 2]);
      }
      let convolverMaxStep = 0;
      for (let i = 1; i < wetTrace.length; i += 1) {
        convolverMaxStep = Math.max(convolverMaxStep, Math.abs(wetTrace[i] - wetTrace[i - 1]));
      }
      conv.free();

      // 4. WasmVirtualBassProcessor.set_enabled ramps smoothly and returns to bit-exact bypass.
      const vb = new mod.WasmVirtualBassProcessor(48000, false, 100.0, 360.0, 0.45, true);
      const makeStereoTone = (offset, frames) => {
        const arr = new Float32Array(frames * 2);
        for (let i = 0; i < frames; i += 1) {
          const s = 0.6 * Math.sin((2 * Math.PI * 55.0 * (offset + i)) / 48000);
          arr[i * 2] = s;
          arr[i * 2 + 1] = s;
        }
        return arr;
      };
      const t0 = makeStereoTone(0, 1024);
      const out0 = vb.process_interleaved(t0);
      let initialBypassExact = true;
      for (let i = 0; i < t0.length; i += 1) {
        if (out0[i] !== t0[i]) initialBypassExact = false;
      }
      vb.set_enabled(true);
      const t1 = makeStereoTone(1024, 1024);
      const out1 = vb.process_interleaved(t1);
      const vbEnableJump = Math.abs(out1[0] - out0[(1024 - 1) * 2]);
      vb.set_enabled(false);
      vb.process_interleaved(makeStereoTone(2048, 1024));
      const t3 = makeStereoTone(3072, 1024);
      const out3 = vb.process_interleaved(t3);
      let settledBypassExact = true;
      for (let i = 0; i < t3.length; i += 1) {
        if (out3[i] !== t3[i]) settledBypassExact = false;
      }
      vb.free();

      console.log(JSON.stringify({
        zeroRateThrew,
        zeroRateMessage,
        healthyLen: healthyBlock.length,
        badDynamicsThrew,
        tonnetzBoundaryJump,
        maxNaturalStep,
        convolverMaxStep,
        initialBypassExact,
        vbEnableJump,
        settledBypassExact,
      }));
    })().catch((err) => {
      console.error(err);
      process.exit(1);
    });
    """
    proc = subprocess.run(
        [node, "-e", script, str(WASM_DIR)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["zeroRateThrew"] is True
    assert "sample_rate" in res["zeroRateMessage"]
    assert res["healthyLen"] == 128
    assert res["badDynamicsThrew"] is True
    assert res["tonnetzBoundaryJump"] <= res["maxNaturalStep"] * 1.5 + 1e-4
    assert res["convolverMaxStep"] < 0.01
    assert res["initialBypassExact"] is True
    assert res["vbEnableJump"] < 0.02
    assert res["settledBypassExact"] is True
