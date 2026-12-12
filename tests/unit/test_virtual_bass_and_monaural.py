# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Virtual Bass, Monaural/Spatial-AM, True-Peak Limiter & Symmetric DC Blocker Tests
"""End-to-end Rust/PyO3/WASM/Python verification for virtual bass, monaural/Spatial-AM,
lookahead true-peak limiting, and phase-matched stereo DC blocking.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

import fluctara_engine
import numpy as np
import pytest

import fluctara.audio.synthesizer as synth_mod
from fluctara.audio.synthesizer import (
    AudioSynthesizer,
    MonauralParams,
    SpatialAmParams,
    VirtualBassParams,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WASM_DIR = REPO_ROOT / "src" / "fluctara" / "static" / "wasm"


def _dft_mag(samples: np.ndarray, sr: int, freq_hz: float) -> float:
    n = samples.size
    t = np.arange(n, dtype=np.float64) / float(sr)
    phase = 2.0 * np.pi * freq_hz * t
    re = float(np.dot(samples.astype(np.float64), np.cos(phase)))
    im = float(-np.dot(samples.astype(np.float64), np.sin(phase)))
    return 2.0 * math.hypot(re, im) / float(n)


def _dft_phase(samples: np.ndarray, sr: int, freq_hz: float) -> float:
    n = samples.size
    t = np.arange(n, dtype=np.float64) / float(sr)
    phase = 2.0 * np.pi * freq_hz * t
    re = float(np.dot(samples.astype(np.float64), np.cos(phase)))
    im = float(-np.dot(samples.astype(np.float64), np.sin(phase)))
    return math.atan2(im, re)


def test_virtual_bass_missing_fundamental_fft_and_bypass() -> None:
    """40 Hz input synthesizes clean 80/120/160 Hz harmonics and bypasses bit-for-bit."""
    sr = 48_000
    synth = AudioSynthesizer(sample_rate=sr)
    t = np.arange(sr * 2, dtype=np.float64) / float(sr)
    wave = (0.5 * np.sin(2.0 * np.pi * 40.0 * t)).astype(np.float32)

    bl, br = synth.virtual_bass(wave, wave, VirtualBassParams(enabled=False))
    np.testing.assert_array_equal(bl, wave)
    np.testing.assert_array_equal(br, wave)

    out_l, out_r = synth.virtual_bass(
        wave,
        wave,
        VirtualBassParams(enabled=True, crossover_hz=100.0, upper_band_hz=360.0, mix=0.6),
    )
    np.testing.assert_array_equal(out_l, out_r)
    steady = out_l[sr:]
    assert _dft_mag(steady, sr, 80.0) > 0.04
    assert _dft_mag(steady, sr, 120.0) > 0.02
    assert _dft_mag(steady, sr, 160.0) > 0.01
    assert _dft_mag(steady, sr, 2_000.0) < 1e-4
    assert _dft_mag(steady, sr, 12_000.0) < 1e-5


@pytest.mark.parametrize("sr", [44_100, 48_000, 88_200, 96_000, 192_000])
def test_lookahead_true_peak_limiter_clamps_plus12_dbfs_step_across_ebu_rates(sr: int) -> None:
    """+12 dBFS step and alternating Nyquist burst are bounded to <= -1.0 dBTP at every EBU rate."""
    synth = AudioSynthesizer(sample_rate=sr)
    n = max(sr // 2, 4096)
    step_amp = float(10.0 ** (12.0 / 20.0))
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    start = n // 4
    left[start : start + 512] = step_amp
    right[start : start + 512 : 2] = step_amp
    right[start + 1 : start + 512 : 2] = -step_amp

    out_l, out_r = synth.limit_true_peak(
        left, right, ceiling_dbtp=-1.0, lookahead_ms=5.0, release_ms=50.0
    )
    assert out_l.shape == left.shape
    assert out_r.shape == right.shape
    ebu = json.loads(fluctara_engine.py_measure_ebu_mode([out_l.tolist(), out_r.tolist()], sr))
    assert ebu["maximum_true_peak_dbtp"] <= -1.0


def test_symmetric_dc_blocker_rejects_dc_and_keeps_interaural_phase_skew_below_1e_6_rad() -> None:
    """10 Hz symmetric DC blocker cuts DC < -80 dBFS with < 1e-6 rad skew at 20-40 Hz."""
    sr = 48_000
    synth = AudioSynthesizer(sample_rate=sr)
    n = sr * 2
    t = np.arange(n, dtype=np.float64) / float(sr)

    dc_wave = (0.5 + 0.2 * np.sin(2.0 * np.pi * 200.0 * t)).astype(np.float32)
    out_l, out_r = synth.block_dc(dc_wave, dc_wave, cutoff_hz=10.0)
    assert float(np.abs(np.mean(out_l[sr:]))) < 1e-4
    assert float(np.abs(np.mean(out_r[sr:]))) < 1e-4

    target_ipd = 0.73
    for freq_hz in (20.0, 30.0, 40.0):
        left = (0.4 * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)
        right = (0.4 * np.sin(2.0 * np.pi * freq_hz * t + target_ipd)).astype(np.float32)
        bl, br = synth.block_dc(left, right, cutoff_hz=10.0)
        phi_l = _dft_phase(bl[sr:], sr, freq_hz)
        phi_r = _dft_phase(br[sr:], sr, freq_hz)
        diff = (phi_r - phi_l - target_ipd + math.pi) % (2.0 * math.pi) - math.pi
        assert abs(diff) < 1e-6, f"phase skew at {freq_hz} Hz = {diff:.3e} rad"


def test_monaural_and_spatial_am_python_rust_parity() -> None:
    """Native Rust monaural and Spatial-AM match analytical definitions and NumPy fallbacks."""
    sr = 48_000
    synth = AudioSynthesizer(sample_rate=sr)
    l_mon, r_mon = synth.monaural_native(
        MonauralParams(carrier_hz=220.0, beat_hz=10.0, amplitude=0.8), 1.0
    )
    np.testing.assert_array_equal(l_mon, r_mon)

    t = np.arange(sr, dtype=np.float64) / float(sr)
    ref = (0.5 * 0.8 * (np.sin(2.0 * np.pi * 215.0 * t) + np.sin(2.0 * np.pi * 225.0 * t))).astype(
        np.float32
    )
    assert float(np.max(np.abs(l_mon - ref))) < 1e-5

    ones = np.ones(sr, dtype=np.float32)
    am_l, am_r = synth.spatial_am(
        ones,
        ones,
        SpatialAmParams(mod_hz=8.0, depth=0.75, interaural_phase_offset_rad=math.pi),
    )
    assert abs(float(am_l[0]) - 1.0) < 1e-6
    assert abs(float(am_r[0]) - 0.25) < 1e-6
    half_cycle = sr // 16
    assert abs(float(am_l[half_cycle]) - 0.25) < 1e-5
    assert abs(float(am_r[half_cycle]) - 1.0) < 1e-5


def test_x86_64_pyo3_equals_wasm32_parity_across_all_five_dsp_processors() -> None:
    """Verify exact x86_64/PyO3 == wasm32 parity in real Node >= 18 ESM execution."""
    node = shutil.which("node")
    assert node is not None, "node >= 18 required for x86_64 == wasm32 parity check"
    sr = 48_000
    frames = 1024

    # 1. PyO3 reference outputs
    mon = fluctara_engine.RustMonauralBeatGenerator(sr, 220.0, 10.0, 0.75)
    mon_l, mon_r = mon.generate_stereo(frames)

    sam = fluctara_engine.RustSpatialAmProcessor(sr, 8.0, 0.6, math.pi / 2.0)
    sam_l, sam_r = sam.process_stereo(mon_l, mon_r)

    vb = fluctara_engine.RustVirtualBassProcessor(sr, True, 100.0, 360.0, 0.5, False)
    # Feed a 40 Hz + 220 Hz stereo input so both crossover bands are active.
    t = np.arange(frames, dtype=np.float64) / float(sr)
    src_l = (0.4 * np.sin(2.0 * np.pi * 40.0 * t) + 0.2 * np.sin(2.0 * np.pi * 220.0 * t)).astype(
        np.float32
    )
    src_r = (
        0.4 * np.sin(2.0 * np.pi * 40.0 * t + 0.5) + 0.2 * np.sin(2.0 * np.pi * 226.0 * t)
    ).astype(np.float32)
    vb_l, vb_r = vb.process_stereo(src_l.tolist(), src_r.tolist())

    dc = fluctara_engine.RustSymmetricDcBlocker(sr, 10.0)
    dc_l, dc_r = dc.process_stereo(
        (src_l + 0.35).astype(np.float32).tolist(),
        (src_r + 0.35).astype(np.float32).tolist(),
    )

    lim = fluctara_engine.RustLookaheadTruePeakLimiter(sr, -1.0, 5.0, 50.0)
    hot_l = (src_l * 4.0).astype(np.float32)
    hot_r = (src_r * 4.0).astype(np.float32)
    lim_l, lim_r = lim.process_stereo(hot_l.tolist(), hot_r.tolist())

    interleaved_src = np.empty(frames * 2, dtype=np.float32)
    interleaved_src[0::2] = src_l
    interleaved_src[1::2] = src_r
    interleaved_dc = np.empty(frames * 2, dtype=np.float32)
    interleaved_dc[0::2] = (src_l + 0.35).astype(np.float32)
    interleaved_dc[1::2] = (src_r + 0.35).astype(np.float32)
    interleaved_hot = np.empty(frames * 2, dtype=np.float32)
    interleaved_hot[0::2] = hot_l
    interleaved_hot[1::2] = hot_r

    script = f"""
import fs from "node:fs";
import {{ pathToFileURL }} from "node:url";
const mod = await import(pathToFileURL({json.dumps(str(WASM_DIR / "fluctara_wasm.js"))}).href);
const wasmBytes = fs.readFileSync({json.dumps(str(WASM_DIR / "fluctara_wasm_bg.wasm"))});
await mod.default({{ module_or_path: wasmBytes }});

const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const mon = new mod.WasmMonauralBeatGenerator({sr}, 220.0, 10.0, 0.75);
const monOut = Array.from(mon.generate_interleaved({frames}));

const sam = new mod.WasmSpatialAmProcessor({sr}, 8.0, 0.6, Math.PI / 2.0);
const samOut = Array.from(sam.process_interleaved(new Float32Array(monOut)));

const vb = new mod.WasmVirtualBassProcessor({sr}, true, 100.0, 360.0, 0.5, false);
const vbOut = Array.from(vb.process_interleaved(new Float32Array(payload.src)));

const dc = new mod.WasmSymmetricDcBlocker({sr}, 10.0);
const dcOut = Array.from(dc.process_interleaved(new Float32Array(payload.dc)));

const lim = new mod.WasmLookaheadTruePeakLimiter({sr}, -1.0, 5.0, 50.0);
const limOut = Array.from(lim.process_interleaved(new Float32Array(payload.hot)));

process.stdout.write(JSON.stringify({{ monOut, samOut, vbOut, dcOut, limOut }}));
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        input=json.dumps(
            {
                "src": interleaved_src.tolist(),
                "dc": interleaved_dc.tolist(),
                "hot": interleaved_hot.tolist(),
            }
        ),
        capture_output=True,
        text=True,
        check=True,
    )
    wasm_out = json.loads(proc.stdout)

    def _assert_interleaved_close(
        wasm_vec: list[float], ref_l: Sequence[float], ref_r: Sequence[float], label: str
    ) -> None:
        arr = np.asarray(wasm_vec, dtype=np.float32)
        err_l = float(np.max(np.abs(arr[0::2] - np.asarray(ref_l, dtype=np.float32))))
        err_r = float(np.max(np.abs(arr[1::2] - np.asarray(ref_r, dtype=np.float32))))
        assert max(err_l, err_r) <= 1e-6, f"{label} x86_64 vs wasm32 mismatch: L={err_l}, R={err_r}"

    _assert_interleaved_close(wasm_out["monOut"], mon_l, mon_r, "MonauralBeatGenerator")
    _assert_interleaved_close(wasm_out["samOut"], sam_l, sam_r, "SpatialAmProcessor")
    _assert_interleaved_close(wasm_out["vbOut"], vb_l, vb_r, "VirtualBassProcessor")
    _assert_interleaved_close(wasm_out["dcOut"], dc_l, dc_r, "SymmetricDcBlocker")
    _assert_interleaved_close(wasm_out["limOut"], lim_l, lim_r, "LookaheadTruePeakLimiter")


def test_synthesizer_numpy_fallbacks_match_rust_and_refuse_invalid_shapes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NumPy fallback paths match Rust parity and every stereo DSP method refuses invalid shapes."""
    sr = 48_000
    synth = AudioSynthesizer(sample_rate=sr)

    # 1. Parity between Rust and NumPy fallback for monaural_native & spatial_am.
    mon_params = MonauralParams(carrier_hz=220.0, beat_hz=10.0, amplitude=0.75)
    rust_ml, rust_mr = synth.monaural_native(mon_params, 0.25)

    ones = np.ones(sr // 4, dtype=np.float32)
    sam_params = SpatialAmParams(mod_hz=8.0, depth=0.65, interaural_phase_offset_rad=math.pi / 2.0)
    rust_sl, rust_sr = synth.spatial_am(ones, ones, sam_params)

    monkeypatch.setattr(synth_mod, "_HAS_RUST", False)
    np_ml, np_mr = synth.monaural_native(mon_params, 0.25)
    np_sl, np_sr = synth.spatial_am(ones, ones, sam_params)
    assert float(np.max(np.abs(rust_ml - np_ml))) < 1e-5
    assert float(np.max(np.abs(rust_mr - np_mr))) < 1e-5
    assert float(np.max(np.abs(rust_sl - np_sl))) < 1e-5
    assert float(np.max(np.abs(rust_sr - np_sr))) < 1e-5

    # 2. All four stereo DSP facade methods refuse unequal-length and 2-D arrays.
    a = np.zeros(64, dtype=np.float32)
    b_short = np.zeros(32, dtype=np.float32)
    m2d = np.zeros((2, 32), dtype=np.float32)
    for bad_l, bad_r in ((a, b_short), (m2d, m2d)):
        with pytest.raises(ValueError, match="1-D with equal length"):
            synth.spatial_am(bad_l, bad_r, sam_params)
        with pytest.raises(ValueError, match="1-D with equal length"):
            synth.virtual_bass(bad_l, bad_r, VirtualBassParams(enabled=True))
        with pytest.raises(ValueError, match="1-D with equal length"):
            synth.limit_true_peak(bad_l, bad_r)
        with pytest.raises(ValueError, match="1-D with equal length"):
            synth.block_dc(bad_l, bad_r)
