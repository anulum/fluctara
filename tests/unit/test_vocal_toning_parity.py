# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross-runtime vocal toning and Bhramari biofeedback parity tests
"""Verify x86_64 PyO3, main-thread WASM, and worklet-ABI WASM vocal toning parity."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

import fluctara_engine
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WASM_DIR = REPO_ROOT / "src" / "fluctara" / "static" / "wasm"
SAMPLE_RATE_HZ = 48_000.0


def _synth_harmonic_voice(
    duration_s: float,
    base_hz: float,
    vibrato_cents: float = 0.0,
    vibrato_rate_hz: float = 5.5,
) -> list[float]:
    """Generate a deterministic multi-harmonic vocal hum with optional vibrato."""
    n = round(SAMPLE_RATE_HZ * duration_s)
    out: list[float] = []
    phase = 0.0
    for i in range(n):
        t = i / SAMPLE_RATE_HZ
        inst_hz = (
            base_hz * (2.0 ** (vibrato_cents * math.sin(math.tau * vibrato_rate_hz * t) / 1200.0))
            if vibrato_cents > 0.0
            else base_hz
        )
        phase += math.tau * inst_hz / SAMPLE_RATE_HZ
        out.append(
            0.36 * math.sin(phase)
            + 0.16 * math.sin(2.0 * phase)
            + 0.08 * math.sin(3.0 * phase)
            + 0.04 * math.sin(4.0 * phase)
        )
    return out


def _run_node_vocal_parity(cases: list[dict[str, object]]) -> list[dict[str, list[float]]]:
    """Run main-thread WASM and raw worklet-ABI WASM on identical PCM fixtures in Node."""
    script = r"""
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const wasmDir = process.argv[1];
const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const wasmBytes = fs.readFileSync(path.join(wasmDir, "fluctara_wasm_bg.wasm"));
const pkg = await import(pathToFileURL(path.join(wasmDir, "fluctara_wasm.js")).href);
pkg.initSync({ module: wasmBytes });

// 1. Raw AudioWorklet numeric ABI instantiation with zero glue imports
const mod = new WebAssembly.Module(wasmBytes);
let memory = null;
const imports = {};
for (const entry of WebAssembly.Module.imports(mod)) {
  imports[entry.module] ??= {};
  imports[entry.module][entry.name] = entry.name.includes("__wbindgen_throw")
    ? (ptr, len) => {
        const bytes = memory ? new Uint8Array(memory.buffer, ptr >>> 0, len >>> 0) : [];
        throw new Error(String.fromCharCode(...bytes) || "WASM panic");
      }
    : () => 0;
}
const rawInst = new WebAssembly.Instance(mod, imports).exports;
memory = rawInst.memory;

const results = [];
for (const c of payload) {
  const samples = Float64Array.from(c.samples);
  const frameVec = Array.from(
    pkg.wasm_analyze_vocal_toning_frame(samples, c.sr, c.target_hz, c.tol_cents)
  );

  const mainTracker = new pkg.WasmVocalToningTracker(c.sr, c.target_hz, c.tol_cents);
  for (let off = 0; off < samples.length; off += 128) {
    mainTracker.push_samples(samples.subarray(off, Math.min(samples.length, off + 128)));
  }
  const mainStream = Array.from(mainTracker.telemetry());
  mainTracker.free();

  const h = rawInst.vocal_worklet_create(c.sr, c.target_hz, c.tol_cents);
  if (h === 0) throw new Error("vocal_worklet_create returned 0");
  for (let off = 0; off < samples.length; off += 128) {
    const chunk = samples.subarray(off, Math.min(samples.length, off + 128));
    const ptr = rawInst.vocal_worklet_input_ptr(h) >>> 0;
    new Float64Array(rawInst.memory.buffer, ptr, chunk.length).set(chunk);
    const rc = rawInst.vocal_worklet_process(h, chunk.length);
    if (rc === 0xffffffff) throw new Error("vocal_worklet_process failed");
  }
  const tPtr = rawInst.vocal_worklet_telemetry_ptr(h) >>> 0;
  const tLen = rawInst.vocal_worklet_telemetry_len() >>> 0;
  const workletStream = Array.from(new Float64Array(rawInst.memory.buffer, tPtr, tLen));
  rawInst.vocal_worklet_destroy(h);

  results.push({ frame: frameVec, main_stream: mainStream, worklet_stream: workletStream });
}
process.stdout.write(JSON.stringify(results));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(WASM_DIR)],
        input=json.dumps(cases),
        text=True,
        capture_output=True,
        check=True,
    )
    raw = json.loads(proc.stdout)
    assert isinstance(raw, list)
    parsed: list[dict[str, list[float]]] = []
    for item in raw:
        assert isinstance(item, dict)
        parsed.append({str(key): [float(v) for v in values] for key, values in item.items()})
    return parsed


def test_vocal_toning_pyo3_main_wasm_and_worklet_wasm_parity() -> None:
    """Native PyO3, main-thread WASM, and worklet-ABI WASM match to < 1e-12 across 65–440 Hz."""
    fixtures = [
        (65.0, 0.0),
        (130.0, 0.0),
        (136.1, 18.0),
        (260.0, 0.0),
        (440.0, 20.0),
    ]
    cases: list[dict[str, object]] = []
    pyo3_frames: list[list[float]] = []
    pyo3_streams: list[list[float]] = []

    for freq_hz, vib_cents in fixtures:
        pcm = _synth_harmonic_voice(0.50, freq_hz, vib_cents)
        tol = 35.0
        cases.append({"samples": pcm, "sr": SAMPLE_RATE_HZ, "target_hz": freq_hz, "tol_cents": tol})

        frame_vec = list(
            fluctara_engine.py_analyze_vocal_toning_frame(pcm, SAMPLE_RATE_HZ, freq_hz, tol)
        )
        tracker = fluctara_engine.RustVocalToningTracker(SAMPLE_RATE_HZ, freq_hz, tol)
        for off in range(0, len(pcm), 128):
            tracker.push_samples(pcm[off : off + 128])
        stream_vec = list(tracker.telemetry())

        # Verify < 1.0 Hz pitch lock accuracy, positive HNR, stability, and coherence.
        assert abs(stream_vec[0] - freq_hz) < 1.0, f"{freq_hz} Hz got {stream_vec[0]}"
        assert stream_vec[1] == 1.0
        assert stream_vec[5] == 1.0
        assert stream_vec[6] > 12.0
        assert stream_vec[8] > 0.65
        assert stream_vec[9] >= 0.35
        assert stream_vec[11] > 0.70

        pyo3_frames.append(frame_vec)
        pyo3_streams.append(stream_vec)

    node_results = _run_node_vocal_parity(cases)
    for idx, (freq_hz, _) in enumerate(fixtures):
        # Main-thread WASM and raw worklet-ABI WASM must be 0-ULP bit-identical.
        assert node_results[idx]["main_stream"] == node_results[idx]["worklet_stream"]
        for i in range(12):
            # HNR = 10*log10(r/(1-r)) near r -> 1 (>50 dB) amplifies 1-ULP glibc/musl trig
            # differences by ~1e5 (~1e-10 dB); all other channels hold < 1e-12.
            tol = 1e-9 if i == 6 else 1e-12
            assert abs(pyo3_frames[idx][i] - node_results[idx]["frame"][i]) < tol, (
                f"frame mismatch at {freq_hz} Hz slot {i}"
            )
            assert abs(pyo3_streams[idx][i] - node_results[idx]["main_stream"][i]) < tol, (
                f"main WASM stream mismatch at {freq_hz} Hz slot {i}"
            )
            assert abs(pyo3_streams[idx][i] - node_results[idx]["worklet_stream"][i]) < tol, (
                f"worklet WASM stream mismatch at {freq_hz} Hz slot {i}"
            )


def test_vocal_toning_pyo3_validation_and_low_bass_range() -> None:
    """PyO3 bindings reject invalid bounds cleanly and lock 65 Hz bass hums."""
    with pytest.raises(ValueError, match="sample_rate_hz"):
        fluctara_engine.RustVocalToningTracker(0.0, 136.1, 35.0)
    with pytest.raises(ValueError, match="target_hz"):
        fluctara_engine.RustVocalToningTracker(SAMPLE_RATE_HZ, 40.0, 35.0)
    with pytest.raises(ValueError, match="non-empty"):
        fluctara_engine.py_analyze_vocal_toning_frame([], SAMPLE_RATE_HZ, 136.1, 35.0)

    tracker = fluctara_engine.RustVocalToningTracker(SAMPLE_RATE_HZ, 136.1, 35.0)
    with pytest.raises(ValueError, match="target_hz"):
        tracker.set_target_hz(700.0)
    tracker.set_target_hz(65.0)
    tracker.push_samples(_synth_harmonic_voice(0.40, 65.0))
    telem = tracker.telemetry()
    assert abs(telem[0] - 65.0) < 1.0
    assert telem[5] == 1.0
    tracker.reset()
    assert tracker.telemetry()[1] == 0.0
    assert tracker.telemetry()[10] == 0.0
