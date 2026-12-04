# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native Host Core C-ABI, UniFFI & WebAssembly Bit-Exact Parity Tests
"""Verify C-ABI compilation, symbol stability, UniFFI generation, and nondegenerate WASM parity."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUST_ROOT = REPO_ROOT / "fluctara-rs"
CRATE_ROOT = RUST_ROOT / "crates" / "fluctara-host-core"
WASM_DIR = REPO_ROOT / "src" / "fluctara" / "static" / "wasm"

EXPECTED_C_ABI_SYMBOLS: tuple[str, ...] = (
    "fluctara_host_abi_info",
    "fluctara_host_abi_version",
    "fluctara_host_artifact_calibrate_asr_flat",
    "fluctara_host_artifact_create",
    "fluctara_host_artifact_destroy",
    "fluctara_host_artifact_process_block_flat",
    "fluctara_host_artifact_reset",
    "fluctara_host_closedloop_create",
    "fluctara_host_closedloop_destroy",
    "fluctara_host_closedloop_ingest_samples",
    "fluctara_host_closedloop_render_interleaved",
    "fluctara_host_closedloop_report_ring_overflow",
    "fluctara_host_closedloop_reset",
    "fluctara_host_closedloop_set_route_profile",
    "fluctara_host_closedloop_telemetry",
    "fluctara_host_dc_blocker_create",
    "fluctara_host_dc_blocker_destroy",
    "fluctara_host_dc_blocker_process_interleaved",
    "fluctara_host_dc_blocker_reset",
    "fluctara_host_limiter_create",
    "fluctara_host_limiter_destroy",
    "fluctara_host_limiter_latency_frames",
    "fluctara_host_limiter_process_interleaved",
    "fluctara_host_limiter_reset",
    "fluctara_host_sspe_create",
    "fluctara_host_sspe_destroy",
    "fluctara_host_sspe_predict_horizon",
    "fluctara_host_sspe_reset",
    "fluctara_host_sspe_update_batch",
    "fluctara_host_synth_create",
    "fluctara_host_synth_destroy",
    "fluctara_host_synth_generate_binaural",
    "fluctara_host_synth_generate_isochronic",
    "fluctara_host_synth_reset",
)

NODE_WASM_PARITY_SCRIPT = r"""
import { readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [wasmDir, cJsonPath] = process.argv.slice(2);
const wasmMod = await import(pathToFileURL(path.join(wasmDir, "fluctara_wasm.js")).href);
const wasmBytes = readFileSync(path.join(wasmDir, "fluctara_wasm_bg.wasm"));
wasmMod.initSync({ module: wasmBytes });

const f32Bits = (arr) => {
  const f = new Float32Array(arr);
  return Array.from(new Uint32Array(f.buffer, f.byteOffset, f.length));
};
const f64Bits = (arr) => {
  const f = new Float64Array(arr);
  return Array.from(new BigUint64Array(f.buffer, f.byteOffset, f.length), (x) => x.toString());
};
const bitsToF32 = (u32List) => {
  const u = new Uint32Array(u32List);
  return new Float32Array(u.buffer, u.byteOffset, u.length);
};
const bitsToF64 = (bitStrings) => {
  const u = new BigUint64Array(bitStrings.map((s) => BigInt(s)));
  return new Float64Array(u.buffer, u.byteOffset, u.length);
};

const cData = JSON.parse(readFileSync(cJsonPath, "utf8"));

// 1. Empty-block continuity + binaural & isochronic synthesis
const synthFresh = new wasmMod.WasmAudioSynthesizer(48000);
const synthAfterEmpty = new wasmMod.WasmAudioSynthesizer(48000);
const emptyBin = synthAfterEmpty.generate_binaural(999.0, 42.0, 0.9, 0);
const emptyIso = synthAfterEmpty.generate_isochronic(999.0, 20.0, 0.9, 0.5, 0);
if (emptyBin.length !== 0 || emptyIso.length !== 0) {
  throw new Error("WASM empty synthesis returned non-empty output");
}
const bin1 = synthFresh.generate_binaural(200.0, 10.0, 0.4, 64);
const bin1AfterEmpty = synthAfterEmpty.generate_binaural(200.0, 10.0, 0.4, 64);
const bin2 = synthFresh.generate_binaural(240.0, 12.0, 0.8, 64);
const iso = synthFresh.generate_isochronic(220.0, 8.0, 0.5, 0.5, 64);
const isoAfterEmpty = synthAfterEmpty.generate_isochronic(220.0, 8.0, 0.5, 0.5, 64);
synthFresh.free();
synthAfterEmpty.free();

// 2. Independent DC blocker (128 frames) & true-peak limiter (512 frames past delay)
const dc = new wasmMod.WasmSymmetricDcBlocker(48000, 10.0);
const dcOut = dc.process_interleaved(bitsToF32(cData.dc_in_bits));
dc.free();

const lim = new wasmMod.WasmLookaheadTruePeakLimiter(48000, -1.0, 5.0, 50.0);
const latFrames = lim.latency_frames();
const limOut = lim.process_interleaved(bitsToF32(cData.limiter_in_bits));
lim.free();

// 3. Closed-loop 0.1 Hz RSA on primary slot 2 + empty-block continuity
const cl = new wasmMod.WasmClosedLoopEngine(48000, 2);
const clEmpty = new wasmMod.WasmClosedLoopEngine(48000, 2);
cl.set_route_profile(12.0, false, true);
clEmpty.set_route_profile(12.0, false, true);
const emptyCl = clEmpty.render_interleaved(0, 12.0);
if (emptyCl.length !== 0) {
  throw new Error("WASM zero-frame closed-loop render returned non-empty output");
}
const rr = new Float64Array([950, 960, 975, 980, 970, 955, 945, 950]);
cl.ingest_samples(2, rr, 1.0, 500000, 0, 10.0);
clEmpty.ingest_samples(2, rr, 1.0, 500000, 0, 10.0);
const clPcm = cl.render_interleaved(128, 12.0);
const clPcmAfterEmpty = clEmpty.render_interleaved(128, 12.0);
const clTel = cl.telemetry();
cl.free();
clEmpty.free();

// 3B. Slim AudioWorklet WASM (fluctara_worklet_wasm_bg.wasm, zero JS imports, <= 120 KB)
const workletBytes = readFileSync(path.join(wasmDir, "fluctara_worklet_wasm_bg.wasm"));
const workletMod = new WebAssembly.Module(workletBytes);
const workletImports = WebAssembly.Module.imports(workletMod).length;
const workletInst = new WebAssembly.Instance(workletMod, {});
const wex = workletInst.exports;
const wh = wex.closedloop_worklet_create(48000, 2);
wex.closedloop_worklet_set_route_profile(wh, 12.0, 0, 1);
const stgPtr = wex.closedloop_worklet_ingest_staging_ptr(wh);
new Float64Array(wex.memory.buffer, stgPtr, rr.length).set(rr);
wex.closedloop_worklet_ingest_staged_samples(wh, 2, rr.length, 1.0, 500000, 0, 10.0);
wex.closedloop_worklet_render_quantum(wh, 128, 12.0);
const wl = new Float32Array(wex.memory.buffer, wex.closedloop_worklet_left_out_ptr(wh), 128);
const wr = new Float32Array(wex.memory.buffer, wex.closedloop_worklet_right_out_ptr(wh), 128);
const workletPcm = new Float32Array(256);
for (let i = 0; i < 128; i += 1) {
  workletPcm[2 * i] = wl[i];
  workletPcm[2 * i + 1] = wr[i];
}
const telLen = wex.closedloop_worklet_telemetry_len();
const workletTel = Float64Array.from(
  new Float64Array(wex.memory.buffer, wex.closedloop_worklet_telemetry_ptr(wh), telLen),
);
wex.closedloop_worklet_destroy(wh);

// 4. SSPE Kalman phase forecaster
const sspe = new wasmMod.WasmSspeForecaster(250.0, 10.0, 0.99, 0.01, 0.05, 1.0, true);
sspe.update_batch(bitsToF64(cData.sspe_in_bits));
const sspePred = sspe.predict_horizon(0.02);
sspe.free();

// 5A. Artifact pipeline — uncalibrated 4-ch micro-veto fallback
const artFb = new wasmMod.WasmArtifactPipeline(250.0, 4, 3, 0, 2);
const artFbClean = artFb.process_block_flat(
  bitsToF64(cData.eeg_fb_in_bits),
  64,
  bitsToF64(cData.imu_fb_in_bits),
);
const artFbMode = artFb.last_mode() === "online_asr" ? 0 : 1;
const artFbVetoed = artFb.last_block_vetoed() ? 1 : 0;
const artFbMask = artFb.last_micro_veto_mask();
artFb.free();

// 5B. Artifact pipeline — calibrated 8-ch Online ASR
const artAsr = new wasmMod.WasmArtifactPipeline(250.0, 8, 3, 0, 2);
artAsr.calibrate_asr_flat(bitsToF64(cData.asr_cal_bits), 750);
const artAsrClean = artAsr.process_block_flat(
  bitsToF64(cData.asr_eeg_in_bits),
  64,
  bitsToF64(cData.asr_imu_in_bits),
);
const artAsrMode = artAsr.last_mode() === "online_asr" ? 0 : 1;
const artAsrRej = artAsr.last_asr_rejected_components();
const artAsrVetoed = artAsr.last_block_vetoed() ? 1 : 0;
const artAsrMask = artAsr.last_micro_veto_mask();
artAsr.free();

process.stdout.write(JSON.stringify({
  limiter_latency_frames: latFrames,
  binaural_block1_bits: f32Bits(bin1),
  binaural_block1_after_empty_bits: f32Bits(bin1AfterEmpty),
  binaural_block2_bits: f32Bits(bin2),
  isochronic_bits: f32Bits(iso),
  isochronic_after_empty_bits: f32Bits(isoAfterEmpty),
  dc_out_bits: f32Bits(dcOut),
  limiter_out_bits: f32Bits(limOut),
  closedloop_pcm_bits: f32Bits(clPcm),
  closedloop_pcm_after_empty_bits: f32Bits(clPcmAfterEmpty),
  closedloop_telemetry_bits: f64Bits(clTel),
  worklet_wasm_bytes: workletBytes.byteLength,
  worklet_wasm_imports: workletImports,
  worklet_closedloop_pcm_bits: f32Bits(workletPcm),
  worklet_closedloop_telemetry_bits: f64Bits(workletTel),
  sspe_predict_bits: f64Bits(sspePred),
  artifact_fb_cleaned_bits: f64Bits(artFbClean),
  artifact_fb_mode_code: artFbMode,
  artifact_fb_vetoed: artFbVetoed,
  artifact_fb_mask: artFbMask,
  artifact_asr_cleaned_bits: f64Bits(artAsrClean),
  artifact_asr_mode_code: artAsrMode,
  artifact_asr_rejected: artAsrRej,
  artifact_asr_vetoed: artAsrVetoed,
  artifact_asr_mask: artAsrMask,
}));
"""


def _require_tool(name: str) -> str:
    """Return absolute path of an external toolchain binary or fail clearly when absent."""
    path = shutil.which(name)
    if path is None:
        pytest.fail(f"Required toolchain binary {name!r} is not on PATH")
    return path


def _resolve_prebuilt_artifacts() -> tuple[Path, Path, Path]:
    """Resolve prebuilt host-core static/shared libraries and UniFFI CLI without invoking Cargo.

    Checks explicit ``FLUCTARA_HOST_CORE_STATIC_LIB``, ``FLUCTARA_HOST_CORE_SHARED_LIB``, and
    ``FLUCTARA_UNIFFI_BINDGEN_BIN`` overrides first, then falls back to ``CARGO_TARGET_DIR/release``
    (or ``fluctara-rs/target/release``). Never triggers an in-test Cargo compilation.
    """
    target_dir = Path(os.environ.get("CARGO_TARGET_DIR", str(RUST_ROOT / "target")))
    release_dir = target_dir / "release"

    static_lib = Path(
        os.environ.get(
            "FLUCTARA_HOST_CORE_STATIC_LIB",
            str(release_dir / "libfluctara_host_core.a"),
        )
    )
    shared_lib = Path(
        os.environ.get(
            "FLUCTARA_HOST_CORE_SHARED_LIB",
            str(release_dir / "libfluctara_host_core.so"),
        )
    )
    bindgen_bin = Path(
        os.environ.get(
            "FLUCTARA_UNIFFI_BINDGEN_BIN",
            str(release_dir / "fluctara-uniffi-bindgen"),
        )
    )

    missing = [str(p) for p in (static_lib, shared_lib, bindgen_bin) if not p.is_file()]
    if missing:
        raise FileNotFoundError(
            "Prebuilt fluctara-host-core artifacts are missing (in-test Cargo builds are "
            "disabled so timed pytest never stalls): "
            + ", ".join(missing)
            + ". Provision them before pytest with: "
            "cargo build --manifest-path fluctara-rs/Cargo.toml -p fluctara-host-core "
            "--profile host-core-release --locked && "
            "cargo build --manifest-path fluctara-rs/Cargo.toml -p fluctara-host-core "
            "--profile host-core-release --locked --features bindgen-cli "
            "--bin fluctara-uniffi-bindgen"
        )
    return static_lib, shared_lib, bindgen_bin


def _bits_to_f32(bits: list[int]) -> list[float]:
    """Decode unsigned 32-bit IEEE-754 patterns to Python floats."""
    return [struct.unpack("<f", struct.pack("<I", b))[0] for b in bits]


def _bits_to_f64(bits: list[str]) -> list[float]:
    """Decode unsigned 64-bit IEEE-754 decimal bit strings to Python floats."""
    return [struct.unpack("<d", struct.pack("<Q", int(b)))[0] for b in bits]


def test_missing_host_core_artifacts_fail_closed_without_invoking_cargo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Empty artifact directory fails closed immediately without launching Cargo."""
    for var in (
        "FLUCTARA_HOST_CORE_STATIC_LIB",
        "FLUCTARA_HOST_CORE_SHARED_LIB",
        "FLUCTARA_UNIFFI_BINDGEN_BIN",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CARGO_TARGET_DIR", str(tmp_path / "empty-target"))

    with pytest.raises(FileNotFoundError, match="Provision them before pytest"):
        _resolve_prebuilt_artifacts()


def test_c99_host_core_binary_and_uniffi_python_match_shipped_wasm_bit_for_bit(
    tmp_path: Path,
) -> None:
    """Verify nondegenerate 0-ULP bit-exact parity across C99 ABI, UniFFI, and shipped WASM."""
    cc = _require_tool("cc")
    node = _require_tool("node")
    static_lib, shared_lib, bindgen_bin = _resolve_prebuilt_artifacts()

    # 1. Compile and execute real C99 smoke binary linking prebuilt libfluctara_host_core.a
    smoke_bin = tmp_path / "c_abi_smoke"
    subprocess.run(
        [
            cc,
            "-std=c99",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{CRATE_ROOT / 'include'}",
            str(CRATE_ROOT / "tests" / "c_abi_smoke.c"),
            str(static_lib),
            "-lm",
            "-lpthread",
            "-ldl",
            "-o",
            str(smoke_bin),
        ],
        check=True,
    )
    c_out = subprocess.run([str(smoke_bin)], check=True, capture_output=True, text=True)
    c_json_path = tmp_path / "c_abi_out.json"
    c_json_path.write_text(c_out.stdout, encoding="utf-8")
    c_data = json.loads(c_out.stdout)

    # 2. Execute shipped browser fluctara_wasm_bg.wasm on the exact same inputs in Node
    wasm_script = tmp_path / "wasm_parity.mjs"
    wasm_script.write_text(NODE_WASM_PARITY_SCRIPT, encoding="utf-8")
    w_out = subprocess.run(
        [node, str(wasm_script), str(WASM_DIR), str(c_json_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    w_data = json.loads(w_out.stdout)

    # Verify empty-block continuity in WASM matches fresh blocks bit-for-bit
    assert w_data["binaural_block1_after_empty_bits"] == w_data["binaural_block1_bits"]
    assert w_data["isochronic_after_empty_bits"] == w_data["isochronic_bits"]
    assert w_data["closedloop_pcm_after_empty_bits"] == w_data["closedloop_pcm_bits"]

    # Verify nondegenerate output energy & active mode invariants (never silently zero!)
    dc_in = _bits_to_f32(c_data["dc_in_bits"])
    dc_out = _bits_to_f32(c_data["dc_out_bits"])
    assert max(abs(x) for x in dc_out) > 0.1
    assert abs(sum(dc_out) / len(dc_out)) < abs(sum(dc_in) / len(dc_in))

    lim_out = _bits_to_f32(c_data["limiter_out_bits"])
    assert c_data["limiter_latency_frames"] == 250
    assert sum(1 for x in lim_out if abs(x) > 1e-6) >= 500
    assert max(abs(x) for x in lim_out) <= 0.91  # brickwall -1.0 dBTP (~0.8913)

    cl_pcm = _bits_to_f32(c_data["closedloop_pcm_bits"])
    assert sum(1 for x in cl_pcm if abs(x) > 1e-6) >= 200

    assert c_data["artifact_fb_mode_code"] == 1
    assert c_data["artifact_asr_mode_code"] == 0
    assert c_data["artifact_asr_rejected"] >= 1
    asr_in = _bits_to_f64(c_data["asr_eeg_in_bits"])
    asr_clean = _bits_to_f64(c_data["artifact_asr_cleaned_bits"])
    assert max(abs(a - b) for a, b in zip(asr_in, asr_clean, strict=True)) > 10.0

    # Assert 0-ULP IEEE-754 bit-exact equality between C99 native host and shipped WASM
    assert c_data["abi_version"] == 1
    assert c_data["limiter_latency_frames"] == w_data["limiter_latency_frames"]
    for key in (
        "binaural_block1_bits",
        "binaural_block2_bits",
        "isochronic_bits",
        "dc_out_bits",
        "limiter_out_bits",
        "closedloop_pcm_bits",
        "closedloop_telemetry_bits",
        "sspe_predict_bits",
        "artifact_fb_cleaned_bits",
        "artifact_fb_mode_code",
        "artifact_fb_vetoed",
        "artifact_fb_mask",
        "artifact_asr_cleaned_bits",
        "artifact_asr_mode_code",
        "artifact_asr_rejected",
        "artifact_asr_vetoed",
        "artifact_asr_mask",
    ):
        assert c_data[key] == w_data[key], f"Bit mismatch between C99 native host and WASM on {key}"

    # Assert 0-ULP bit-exact equality for slim fluctara_worklet_wasm_bg.wasm (< 120 KB, 0 imports)
    assert w_data["worklet_wasm_bytes"] <= 120_000
    assert w_data["worklet_wasm_imports"] == 0
    assert w_data["worklet_closedloop_pcm_bits"] == c_data["closedloop_pcm_bits"]
    assert w_data["worklet_closedloop_telemetry_bits"] == c_data["closedloop_telemetry_bits"]

    # 3. Generate UniFFI Python bindings from prebuilt libfluctara_host_core.so & verify all paths
    py_out = tmp_path / "uniffi_py"
    subprocess.run(
        [
            str(bindgen_bin),
            "generate",
            "--library",
            str(shared_lib),
            "--language",
            "python",
            "--no-format",
            "--out-dir",
            str(py_out),
        ],
        cwd=RUST_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    shutil.copy2(shared_lib, py_out / "libfluctara_host_core.so")
    uniffi_probe = r"""
import json, struct, sys
sys.path.insert(0, sys.argv[1])
import fluctara_host_core as u
c_data = json.loads(open(sys.argv[2], encoding="utf-8").read())
meta = u.host_abi_metadata()
assert meta.abi_version == 1
assert meta.closedloop_telemetry_len == 16

f32b = lambda xs: [struct.unpack("<I", struct.pack("<f", x))[0] for x in xs]
f64b = lambda xs: [str(struct.unpack("<Q", struct.pack("<d", x))[0]) for x in xs]
b2f32 = lambda bs: [struct.unpack("<f", struct.pack("<I", b))[0] for b in bs]
b2f64 = lambda bs: [struct.unpack("<d", struct.pack("<Q", int(b)))[0] for b in bs]

# Empty-block continuity + binaural & isochronic
synth_fresh = u.HostAudioSynthesizer(48000)
synth_empty = u.HostAudioSynthesizer(48000)
assert synth_empty.generate_binaural(999.0, 42.0, 0.9, 0) == []
assert synth_empty.generate_isochronic(999.0, 20.0, 0.9, 0.5, 0) == []
bin1 = synth_fresh.generate_binaural(200.0, 10.0, 0.4, 64)
bin1_empty = synth_empty.generate_binaural(200.0, 10.0, 0.4, 64)
assert f32b(bin1) == f32b(bin1_empty)
bin2 = synth_fresh.generate_binaural(240.0, 12.0, 0.8, 64)
iso = synth_fresh.generate_isochronic(220.0, 8.0, 0.5, 0.5, 64)
iso_empty = synth_empty.generate_isochronic(220.0, 8.0, 0.5, 0.5, 64)
assert f32b(iso) == f32b(iso_empty)

# Independent DC blocker (128 frames) & post-delay true-peak limiter (512 frames)
dc = u.HostDcBlocker(48000, 10.0)
dc_out = dc.process_interleaved(b2f32(c_data["dc_in_bits"]))
lim = u.HostTruePeakLimiter(48000, -1.0, 5.0, 50.0)
lat_frames = lim.latency_frames()
lim_out = lim.process_interleaved(b2f32(c_data["limiter_in_bits"]))

# Closed-loop 0.1 Hz RSA on primary slot 2 + empty-block continuity
cl = u.HostClosedLoopEngine(48000, 2)
cl_empty = u.HostClosedLoopEngine(48000, 2)
cl.set_route_profile(12.0, False, True)
cl_empty.set_route_profile(12.0, False, True)
assert cl_empty.render_interleaved(0, 12.0) == []
rr = [950.0, 960.0, 975.0, 980.0, 970.0, 955.0, 945.0, 950.0]
cl.ingest_samples(2, rr, 1.0, 500000, 0, 10.0)
cl_empty.ingest_samples(2, rr, 1.0, 500000, 0, 10.0)
cl_pcm = cl.render_interleaved(128, 12.0)
cl_pcm_empty = cl_empty.render_interleaved(128, 12.0)
assert f32b(cl_pcm) == f32b(cl_pcm_empty)
cl_tel = cl.telemetry()

# SSPE forecaster
sspe = u.HostSspeForecaster(250.0, 10.0, 0.99, 0.01, 0.05, 1.0, True)
sspe.update_batch(b2f64(c_data["sspe_in_bits"]))
sp = sspe.predict_horizon(0.02)

# Artifact pipeline — uncalibrated 4-ch fallback
art_fb = u.HostArtifactPipeline(250.0, 4, 3, 0, 2)
fb_out = art_fb.process_block_flat(
    b2f64(c_data["eeg_fb_in_bits"]), 64, b2f64(c_data["imu_fb_in_bits"])
)

# Artifact pipeline — calibrated 8-ch Online ASR
art_asr = u.HostArtifactPipeline(250.0, 8, 3, 0, 2)
art_asr.calibrate_asr_flat(b2f64(c_data["asr_cal_bits"]), 750)
asr_out = art_asr.process_block_flat(
    b2f64(c_data["asr_eeg_in_bits"]), 64, b2f64(c_data["asr_imu_in_bits"])
)

print(json.dumps({
    "limiter_latency_frames": lat_frames,
    "binaural_block1_bits": f32b(bin1),
    "binaural_block2_bits": f32b(bin2),
    "isochronic_bits": f32b(iso),
    "dc_out_bits": f32b(dc_out),
    "limiter_out_bits": f32b(lim_out),
    "closedloop_pcm_bits": f32b(cl_pcm),
    "closedloop_telemetry_bits": f64b(cl_tel),
    "sspe_predict_bits": f64b([
        sp.horizon_s, sp.predicted_phase_rad, sp.predicted_amplitude,
        sp.resultant_length, sp.circular_variance, sp.phase_std_rad,
        sp.phase_variance_rad2, sp.tangential_variance,
        sp.state_mean_0, sp.state_mean_1,
        sp.state_cov_00, sp.state_cov_01, sp.state_cov_11,
    ]),
    "artifact_fb_cleaned_bits": f64b(fb_out.cleaned_eeg_flat),
    "artifact_fb_mode_code": fb_out.mode_code,
    "artifact_fb_vetoed": int(fb_out.block_vetoed),
    "artifact_fb_mask": fb_out.micro_veto_mask,
    "artifact_asr_cleaned_bits": f64b(asr_out.cleaned_eeg_flat),
    "artifact_asr_mode_code": asr_out.mode_code,
    "artifact_asr_rejected": asr_out.asr_rejected_components,
    "artifact_asr_vetoed": int(asr_out.block_vetoed),
    "artifact_asr_mask": asr_out.micro_veto_mask,
}))
"""
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = f"{py_out}:{env.get('LD_LIBRARY_PATH', '')}"
    u_out = subprocess.run(
        [sys.executable, "-c", uniffi_probe, str(py_out), str(c_json_path)],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    u_data = json.loads(u_out.stdout)
    for key in (
        "limiter_latency_frames",
        "binaural_block1_bits",
        "binaural_block2_bits",
        "isochronic_bits",
        "dc_out_bits",
        "limiter_out_bits",
        "closedloop_pcm_bits",
        "closedloop_telemetry_bits",
        "sspe_predict_bits",
        "artifact_fb_cleaned_bits",
        "artifact_fb_mode_code",
        "artifact_fb_vetoed",
        "artifact_fb_mask",
        "artifact_asr_cleaned_bits",
        "artifact_asr_mode_code",
        "artifact_asr_rejected",
        "artifact_asr_vetoed",
        "artifact_asr_mask",
    ):
        assert u_data[key] == w_data[key], f"UniFFI parity mismatch on {key}"


def test_c_abi_symbol_table_and_uniffi_swift_kotlin_bindings_are_stable(
    tmp_path: Path,
) -> None:
    """Verify exact exported C-ABI symbol contract and deterministic Swift/Kotlin UniFFI output."""
    nm = _require_tool("nm")
    _, shared_lib, bindgen_bin = _resolve_prebuilt_artifacts()

    nm_out = subprocess.run(
        [nm, "-D", "--defined-only", str(shared_lib)],
        check=True,
        capture_output=True,
        text=True,
    )
    exported = tuple(
        sorted(
            line.split()[2]
            for line in nm_out.stdout.splitlines()
            if len(line.split()) >= 3 and line.split()[2].startswith("fluctara_host_")
        )
    )
    assert exported == EXPECTED_C_ABI_SYMBOLS

    # Verify deterministic Swift & Kotlin bindings generation across two fresh invocations
    digests: dict[str, list[str]] = {"swift": [], "kotlin": []}
    for run_idx in range(2):
        for lang in ("swift", "kotlin"):
            out_dir = tmp_path / f"{lang}_{run_idx}"
            subprocess.run(
                [
                    str(bindgen_bin),
                    "generate",
                    "--library",
                    str(shared_lib),
                    "--language",
                    lang,
                    "--no-format",
                    "--out-dir",
                    str(out_dir),
                ],
                cwd=RUST_ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            files = sorted(p for p in out_dir.rglob("*") if p.is_file())
            assert files, f"UniFFI produced no {lang} files"
            hasher = hashlib.sha256()
            for f in files:
                hasher.update(str(f.relative_to(out_dir)).encode("utf-8"))
                hasher.update(f.read_bytes())
            digests[lang].append(hasher.hexdigest())

    assert digests["swift"][0] == digests["swift"][1]
    assert digests["kotlin"][0] == digests["kotlin"][1]
