# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Online ASR, IMU-RLS, Adaptive Mains Notch & Micro-Veto Tests
"""Verification of Online ASR (>= 8 ch), 4-ch Muse fallback, IMU-RLS/NLMS,
adaptive 50/60 Hz mains notch, Jacobi-vs-LAPACK parity, coordinator gating,
and x86_64/PyO3 == wasm32 determinism."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import fluctara_engine
import numpy as np
import pytest

from fluctara.closedloop.coordinator import ClosedLoopCoordinator


def _snr_db(clean: list[float], observed: list[float]) -> float:
    sig = sum(c * c for c in clean)
    err = sum((t - c) ** 2 for c, t in zip(clean, observed, strict=True))
    return 10.0 * math.log10(sig / max(err, 1e-18))


def _circular_phase_error_rad(
    reference: list[float], candidate: list[float], fs: float, freq_hz: float
) -> float:
    r_cos = r_sin = c_cos = c_sin = 0.0
    for idx, (rv, cv) in enumerate(zip(reference, candidate, strict=True)):
        angle = 2.0 * math.pi * freq_hz * idx / fs
        co, si = math.cos(angle), math.sin(angle)
        r_cos += rv * co
        r_sin += rv * si
        c_cos += cv * co
        c_sin += cv * si
    diff = math.atan2(c_sin, c_cos) - math.atan2(r_sin, r_cos)
    while diff > math.pi:
        diff -= 2.0 * math.pi
    while diff < -math.pi:
        diff += 2.0 * math.pi
    return abs(diff)


def _synth_8ch_fixture(
    fs: float = 256.0,
) -> tuple[list[list[float]], list[list[float]], list[list[float]], list[list[float]]]:
    rng = np.random.default_rng(20261126)
    n_ch = 8
    cal_len = 1536
    test_len = 1024
    t_cal = np.arange(cal_len, dtype=np.float64) / fs
    alpha_cal = 14.0 * np.sin(2.0 * math.pi * 10.0 * t_cal)
    theta_cal = 6.0 * np.sin(2.0 * math.pi * 6.0 * t_cal + 0.4)
    cal = [
        (
            (0.6 + 0.08 * ch) * alpha_cal + 0.5 * theta_cal + 1.8 * rng.standard_normal(cal_len)
        ).tolist()
        for ch in range(n_ch)
    ]

    t_test = np.arange(test_len, dtype=np.float64) / fs
    alpha = 14.0 * np.sin(2.0 * math.pi * 10.0 * t_test)
    theta = 6.0 * np.sin(2.0 * math.pi * 6.0 * t_test + 0.4)
    imu0 = 1.2 * np.sin(2.0 * math.pi * 1.8 * t_test) + 0.3 * rng.standard_normal(test_len)
    imu1 = 0.9 * np.cos(2.0 * math.pi * 2.7 * t_test) + 0.2 * rng.standard_normal(test_len)
    imu2 = 0.7 * np.sin(2.0 * math.pi * 0.9 * t_test + 0.7)
    hum60 = 25.0 * np.sin(2.0 * math.pi * 60.0 * t_test)
    blink = np.zeros(test_len, dtype=np.float64)
    blink[640:704] = 260.0 * np.sin(math.pi * np.arange(64, dtype=np.float64) / 64.0)
    motion = 22.0 * imu0 - 15.0 * imu1 + 10.0 * imu2

    clean: list[list[float]] = []
    dirty: list[list[float]] = []
    for ch in range(n_ch):
        c = (0.6 + 0.08 * ch) * alpha + 0.5 * theta + 1.5 * rng.standard_normal(test_len)
        d = c + hum60 + motion + (blink if ch < 2 else 0.0)
        clean.append(c.tolist())
        dirty.append(d.tolist())
    imu = [imu0.tolist(), imu1.tolist(), imu2.tolist()]
    return cal, clean, dirty, imu


@pytest.mark.parametrize("n", [4, 8, 16, 32])
def test_symmetric_jacobi_matches_numpy_lapack_eigh_to_1e_12(n: int) -> None:
    """Cyclic symmetric Jacobi matches LAPACK DSYEVD (numpy.linalg.eigh) within 1e-12."""
    rng = np.random.default_rng(1000 + n)
    raw = rng.standard_normal((n, n))
    spd = raw @ raw.T + 0.25 * np.eye(n)

    ref_evals_asc, _ = np.linalg.eigh(spd)
    ref_evals = ref_evals_asc[::-1]

    evals, evecs_flat = fluctara_engine.py_symmetric_jacobi_eigen(spd.ravel().tolist(), n)
    evals_arr = np.asarray(evals, dtype=np.float64)
    evecs_arr = np.asarray(evecs_flat, dtype=np.float64).reshape((n, n))

    max_eval_err = float(np.max(np.abs(evals_arr - ref_evals)))
    assert max_eval_err < 1e-12, f"eigenvalue error {max_eval_err} >= 1e-12 for n={n}"

    ortho_err = float(np.max(np.abs(evecs_arr.T @ evecs_arr - np.eye(n))))
    assert ortho_err < 1e-12, f"orthogonality error {ortho_err} >= 1e-12 for n={n}"

    recon = evecs_arr @ np.diag(evals_arr) @ evecs_arr.T
    recon_err = float(np.max(np.abs(recon - spd)))
    assert recon_err < 1e-12, f"reconstruction error {recon_err} >= 1e-12 for n={n}"


def test_eight_channel_asr_imu_rls_and_60hz_notch_snr_and_phase_fidelity() -> None:
    """8-channel Online ASR + IMU-RLS + 60 Hz notch improves SNR > 10 dB with < 0.05 rad skew."""
    fs = 256.0
    cal, clean, dirty, imu = _synth_8ch_fixture(fs)

    pipe = fluctara_engine.RustArtifactPipeline(fs, 8, imu_axes=3)
    assert pipe.active_mode() == "channel_micro_veto_fallback"
    assert not pipe.is_asr_calibrated()
    pipe.calibrate_asr(cal)
    assert pipe.active_mode() == "online_asr"
    assert pipe.is_asr_calibrated()

    cleaned: list[list[float]] = [[] for _ in range(8)]
    total_rejected = 0
    for blk in range(8):
        s, e = blk * 128, (blk + 1) * 128
        out_blk, rep = pipe.process_block(
            [ch[s:e] for ch in dirty],
            [ax[s:e] for ax in imu],
        )
        assert rep["mode"] == "online_asr"
        assert rep["active_mains_hz"] == 60.0
        total_rejected += int(rep["asr_rejected_components"])
        for ch_idx in range(8):
            cleaned[ch_idx].extend(out_blk[ch_idx])

    assert total_rejected >= 1
    assert pipe.active_mains_hz() == 60.0

    for ch_idx in (0, 6):
        before = _snr_db(clean[ch_idx][512:], dirty[ch_idx][512:])
        after = _snr_db(clean[ch_idx][512:], cleaned[ch_idx][512:])
        assert after > before + 10.0, f"ch {ch_idx}: before={before:.2f}, after={after:.2f}"

    phase_err = _circular_phase_error_rad(clean[6][512:], cleaned[6][512:], fs, 10.0)
    assert phase_err < 0.05, f"10 Hz phase error {phase_err:.4f} rad >= 0.05 rad"


def test_four_channel_muse_fallback_refuses_asr_and_runs_micro_veto_plus_imu_rls() -> None:
    """4-channel montage refuses ASR calibration and stays in deterministic micro-veto fallback."""
    fs = 256.0
    pipe = fluctara_engine.RustArtifactPipeline(fs, 4, imu_axes=3)
    assert pipe.active_mode() == "channel_micro_veto_fallback"
    assert pipe.n_channels() == 4
    assert pipe.imu_axes() == 3

    with pytest.raises(ValueError, match="requires at least 8 EEG channels"):
        pipe.calibrate_asr([[1.0] * 512 for _ in range(4)])
    assert not pipe.is_asr_calibrated()

    t = np.arange(256, dtype=np.float64) / fs
    imu0 = np.sin(2.0 * math.pi * 2.0 * t)
    zeros = np.zeros(256, dtype=np.float64)
    eeg = [(10.0 * np.sin(2.0 * math.pi * 10.0 * t) + 15.0 * imu0).tolist() for _ in range(4)]
    for idx in range(100, 124):
        eeg[0][idx] += 320.0 * math.sin(math.pi * (idx - 100) / 24.0)

    _cleaned, rep = pipe.process_block(eeg, [imu0.tolist(), zeros.tolist(), zeros.tolist()])
    assert rep["mode"] == "channel_micro_veto_fallback"
    assert rep["asr_rejected_components"] == 0
    assert rep["micro_veto_channels"][0] is True
    assert rep["block_vetoed"] is True
    assert rep["imu_cancelled_rms"] > 1.0


def test_coordinator_artifact_pipeline_cleans_eeg_vetoes_blinks_and_resets() -> None:
    """ClosedLoopCoordinator cleans EEG/IMU before EVS/rules and holds emission on block veto."""

    class _StubEvs:
        def __init__(self) -> None:
            self.samples: list[float] = []
            self.target_hz: float | None = None

        def set_target(self, hz: float) -> None:
            self.target_hz = hz

        def add_sample(self, v: float) -> dict[str, float]:
            self.samples.append(v)
            return {"evs_score": 0.7}

    class _StubBio:
        def __init__(self) -> None:
            self.rr: list[float] = []

        def add_rr_interval(self, ms: float) -> None:
            self.rr.append(ms)

        def eeg_band_powers(
            self, _window: list[float], sample_rate: float | None = None
        ) -> dict[str, float]:
            del sample_rate
            return {"delta": 0.0, "theta": 0.9, "alpha": 0.1, "beta": 0.0, "smr": 0.0}

        def analyze_hrv(self) -> None:
            return None

    class _StubLoop:
        def evaluate_rules(self, _vec: list[float], _elapsed: float) -> list[dict[str, Any]]:
            return [{"rule": "focus_low_smr", "param_index": 0, "delta": 1.0}]

    fs = 256.0
    pipe = fluctara_engine.RustArtifactPipeline(fs, 4, imu_axes=3)
    coord = ClosedLoopCoordinator(base_frequency=10.0)
    evs = _StubEvs()
    bio = _StubBio()
    coord.configure(evs=evs, bio=bio, loop_engine=_StubLoop())
    coord.attach_artifact_pipeline(pipe)
    coord.start()

    # 1. Clean 10 Hz + 60 Hz hum + IMU motion -> cleaned block passes to EVS and emits adaptation.
    t = np.arange(256, dtype=np.float64) / fs
    imu0 = np.sin(2.0 * math.pi * 1.5 * t)
    zeros = np.zeros(256, dtype=np.float64)
    clean_packet = {
        "eeg_channels": [
            (
                10.0 * np.sin(2.0 * math.pi * 10.0 * t)
                + 20.0 * np.sin(2.0 * math.pi * 60.0 * t)
                + 12.0 * imu0
            ).tolist()
            for _ in range(4)
        ],
        "imu_channels": [imu0.tolist(), zeros.tolist(), zeros.tolist()],
        "rr_intervals_ms": [820.0],
    }
    evt = coord.on_data(clean_packet)
    assert evt is not None
    rep = coord.last_artifact_report
    assert rep is not None
    assert rep["block_vetoed"] is False
    assert rep["active_mains_hz"] == 60.0
    assert len(evs.samples) == 256
    assert bio.rr == [820.0]

    # 2. 340 uV ocular blink -> block_vetoed=True holds EVS/rules but STILL ingests RR intervals!
    blink_eeg = [
        [10.0 * math.sin(2.0 * math.pi * 10.0 * i / fs) for i in range(128)] for _ in range(4)
    ]
    for i in range(20, 44):
        blink_eeg[0][i] += 340.0 * math.sin(math.pi * (i - 20) / 24.0)
    vetoed_evt = coord.on_data(
        {
            "eeg_channels": blink_eeg,
            "imu_channels": [[0.0] * 128] * 3,
            "rr_intervals_ms": [812.0, 798.0],
        }
    )
    assert vetoed_evt is None
    veto_rep = coord.last_artifact_report
    assert veto_rep is not None
    assert veto_rep["block_vetoed"] is True
    assert len(evs.samples) == 256
    assert bio.rr == [820.0, 812.0, 798.0]

    # 3. Single NaN EEG sample -> caught fail-closed as veto (no ValueError escape) & RR preserved!
    nan_eeg = [[5.0] * 32 for _ in range(4)]
    nan_eeg[1][7] = float("nan")
    nan_evt = coord.on_data({"eeg_channels": nan_eeg, "rr_intervals_ms": [805.0]})
    assert nan_evt is None
    nan_rep = coord.last_artifact_report
    assert nan_rep is not None
    assert nan_rep["block_vetoed"] is True
    assert "non-finite" in str(nan_rep.get("error", "")).lower()
    assert len(evs.samples) == 256
    assert bio.rr == [820.0, 812.0, 798.0, 805.0]

    # 4. Starting a fresh session resets runtime mains lock & last_artifact_report.
    coord.start()
    assert coord.last_artifact_report is None
    assert pipe.active_mains_hz() is None


def test_session_orchestrator_honours_attached_artifact_pipeline_and_preserves_rr() -> None:
    """SessionOrchestrator cleans EEG and vetoes corrupted packets without dropping cardiac RR."""
    from fluctara.sessions.models import SessionState
    from fluctara.sessions.orchestrator import SessionOrchestrator

    class _StubEvs:
        def __init__(self) -> None:
            self.samples: list[float] = []

        def set_target(self, _hz: float) -> None:
            return None

        def add_sample(self, v: float) -> dict[str, float]:
            self.samples.append(v)
            return {"evs_score": 0.72}

        def retune(self, sample_rate: float) -> None:
            self.sample_rate = sample_rate

    class _StubBio:
        def __init__(self) -> None:
            self.rr: list[float] = []

        def add_rr_interval(self, ms: float) -> None:
            self.rr.append(ms)

        def eeg_band_powers(
            self, _window: list[float], sample_rate: float | None = None
        ) -> dict[str, float]:
            del sample_rate
            return {"delta": 0.0, "theta": 0.9, "alpha": 0.1, "beta": 0.0, "smr": 0.0}

        def analyze_hrv(self) -> None:
            return None

    class _StubLoop:
        def evaluate_rules(self, _vec: list[float], _elapsed: float) -> list[dict[str, Any]]:
            return [{"rule": "focus_low_smr", "param_index": 0, "delta": 1.0}]

    fs = 256.0
    evs = _StubEvs()
    bio = _StubBio()
    coord = ClosedLoopCoordinator(base_frequency=10.0)
    coord.configure(evs=evs, bio=bio, loop_engine=_StubLoop())
    pipe = fluctara_engine.RustArtifactPipeline(fs, 4, imu_axes=0, mains_mode="off")
    coord.attach_artifact_pipeline(pipe)
    coord.start()

    orch = SessionOrchestrator()
    orch.configure(evs=evs, bio=bio, coordinator=coord)
    orch._state = SessionState.ADAPTING
    orch._entraining_start = 0.0

    # Vetoed blink block in ADAPTING: stays ADAPTING, does NOT feed EVS, MUST record RR!
    blink_eeg = [
        [10.0 * math.sin(2.0 * math.pi * 10.0 * i / fs) for i in range(128)] for _ in range(4)
    ]
    for i in range(20, 44):
        blink_eeg[0][i] += 360.0 * math.sin(math.pi * (i - 20) / 24.0)
    tel_adapt_veto = orch._tick_adapting({"eeg_channels": blink_eeg, "rr_intervals_ms": [815.0]})
    assert tel_adapt_veto["state"] == SessionState.ADAPTING.value
    assert len(evs.samples) == 0
    assert bio.rr == [815.0]
    assert coord.last_artifact_report is not None
    assert coord.last_artifact_report["block_vetoed"] is True

    # Non-finite input in ENTRAINING: fail-closed error_veto without raising, RR still preserved!
    orch._state = SessionState.ENTRAINING
    nan_eeg = [[0.0] * 128 for _ in range(4)]
    nan_eeg[1][5] = float("nan")
    tel_nan = orch._tick_entraining({"eeg_channels": nan_eeg, "hr_rr_ms": 820.0})
    assert tel_nan.get("adaptation") is None
    assert len(evs.samples) == 0
    assert bio.rr == [815.0, 820.0]
    assert coord.last_artifact_report is not None
    assert coord.last_artifact_report["mode"] == "error_veto"
    assert coord.last_artifact_report["block_vetoed"] is True

    # Clean block in ADAPTING transitions cleanly to ENTRAINING, then ENTRAINING fires adaptation.
    clean_eeg = [
        [10.0 * math.sin(2.0 * math.pi * 10.0 * i / fs) for i in range(128)] for _ in range(4)
    ]
    orch._state = SessionState.ADAPTING
    tel_adapt_ok = orch._tick_adapting({"eeg_channels": clean_eeg, "hr_rr_ms": 812.0})
    assert tel_adapt_ok["state"] == SessionState.ENTRAINING.value
    assert len(evs.samples) == 128

    # The rules run once per second of EEG (the adaptation tick): the first 0.5 s block
    # falls short of the tick, the second completes it and fires the adaptation.
    tel_short = orch._tick_entraining({"eeg_channels": clean_eeg, "hr_rr_ms": 810.0})
    assert tel_short.get("adaptation") is None
    tel_ok = orch._tick_entraining({"eeg_channels": clean_eeg, "hr_rr_ms": 808.0})
    assert tel_ok.get("adaptation") is not None
    assert len(evs.samples) == 384
    assert bio.rr == [815.0, 820.0, 812.0, 810.0, 808.0]


def test_auto_mains_25_sample_packets_and_gravity_dc_tilt_via_pyo3() -> None:
    """Verify B1 (gravity+800 uV+20 deg tilt in g & m/s^2) and B2 (25-sample 50/60 Hz lock)."""
    fs = 256.0
    # B2: 25-sample packets lock both 50 Hz and 60 Hz cleanly.
    for line_hz in (50.0, 60.0):
        pipe = fluctara_engine.RustArtifactPipeline(fs, 4, imu_axes=0, mains_mode="auto")
        n_blocks = 120
        t = np.arange(n_blocks * 25, dtype=np.float64) / fs
        dirty = 10.0 * np.sin(2.0 * math.pi * 10.0 * t) + 25.0 * np.sin(2.0 * math.pi * line_hz * t)
        out_ch0: list[float] = []
        for blk in range(n_blocks):
            seg = dirty[blk * 25 : (blk + 1) * 25].tolist()
            cleaned, _rep = pipe.process_block([seg, seg, seg, seg], None)
            out_ch0.extend(cleaned[0])
        assert pipe.active_mains_hz() == line_hz
        tail = np.array(out_ch0[-1024:])
        tt = np.arange(tail.size, dtype=np.float64) / fs
        hum_amp = float(2.0 * abs(np.mean(tail * np.exp(-2j * math.pi * line_hz * tt))))
        assert hum_amp < 0.5, f"{line_hz} Hz residual {hum_amp:.3f} uV on 25-sample packets"

    # B1: gravity + 800 uV offset + 20 deg tilt in both g and m/s^2 injects minimal error.
    n = 30 * 256
    t = np.arange(n, dtype=np.float64) / fs
    tilt = np.clip((t - 20.0) / 1.0, 0.0, 1.0) * math.radians(20.0)
    rng = np.random.default_rng(5)
    base = np.vstack(
        [4.0 * np.sin(2.0 * math.pi * 10.0 * t) + rng.normal(0.0, 1.0, n) for _ in range(4)]
    )
    for g in (1.0, 9.80665):
        imu = np.vstack([g * np.sin(tilt), np.zeros(n), g * np.cos(tilt)]) + (
            0.003 * g * rng.standard_normal((3, n))
        )
        pipe = fluctara_engine.RustArtifactPipeline(fs, 4, imu_axes=3, mains_mode="off")
        out = np.zeros_like(base)
        pre_cancelled = 0.0
        for blk in range(n // 128):
            s, e = blk * 128, (blk + 1) * 128
            cleaned, rep = pipe.process_block((base[:, s:e] + 800.0).tolist(), imu[:, s:e].tolist())
            out[:, s:e] = np.array(cleaned)
            if 34 <= blk < 40:
                pre_cancelled = max(pre_cancelled, float(rep["imu_cancelled_rms"]))
        assert pre_cancelled < 0.05
        post_err = float(np.abs(out[:, 20 * 256 : 23 * 256] - base[:, 20 * 256 : 23 * 256]).max())
        assert post_err < 4.5, f"g={g}: post-tilt error {post_err:.2f} uV"


def test_pyo3_and_wasm32_artifact_pipeline_parity_and_latency(tmp_path: Path) -> None:
    """Verify exact x86_64/PyO3 == wasm32 parity on both 8-ch Online ASR and 4-ch Muse fallback."""
    node_bin = shutil.which("node")
    assert node_bin is not None, (
        "Node.js >= 18 is required on PATH to verify PyO3-vs-wasm32 ArtifactPipeline parity"
    )
    ver_proc = subprocess.run(
        [node_bin, "-p", "process.versions.node"],
        check=True,
        capture_output=True,
        text=True,
    )
    major = int(ver_proc.stdout.strip().split(".", 1)[0])
    assert major >= 18, (
        f"Node.js >= 18 is required for ESM wasm32 parity checks, found v{ver_proc.stdout.strip()}"
    )

    repo_root = Path(__file__).resolve().parents[2]
    wasm_dir = repo_root / "src" / "fluctara" / "static" / "wasm"
    wasm_js = wasm_dir / "fluctara_wasm.js"
    wasm_bin = wasm_dir / "fluctara_wasm_bg.wasm"
    assert wasm_js.exists() and wasm_bin.exists()

    wasm_mjs = tmp_path / "fluctara_wasm.mjs"
    shutil.copy2(wasm_js, wasm_mjs)

    fs = 256.0
    cal, _clean, dirty, imu = _synth_8ch_fixture(fs)

    # PyO3 reference: 8-ch Online ASR across 8 blocks of 128 samples.
    py_pipe8 = fluctara_engine.RustArtifactPipeline(fs, 8, imu_axes=3)
    py_pipe8.calibrate_asr(cal)
    py_blocks8: list[tuple[list[list[float]], Mapping[str, object]]] = []
    for blk in range(8):
        s, e = blk * 128, (blk + 1) * 128
        py_blocks8.append(
            py_pipe8.process_block([ch[s:e] for ch in dirty], [ax[s:e] for ax in imu])
        )

    # PyO3 reference: 4-ch Muse fallback across 2 blocks of 128 samples.
    py_pipe4 = fluctara_engine.RustArtifactPipeline(fs, 4, imu_axes=3)
    py_blocks4: list[tuple[list[list[float]], Mapping[str, object]]] = []
    for blk in range(2):
        s, e = blk * 128, (blk + 1) * 128
        py_blocks4.append(
            py_pipe4.process_block([ch[s:e] for ch in dirty[:4]], [ax[s:e] for ax in imu])
        )

    payload_path = tmp_path / "artifact_vectors.json"
    payload_path.write_text(
        json.dumps(
            {
                "fs": fs,
                "cal_flat": [v for ch in cal for v in ch],
                "cal_len": len(cal[0]),
                "blocks8": [
                    {
                        "eeg_flat": [v for ch in dirty for v in ch[blk * 128 : (blk + 1) * 128]],
                        "imu_flat": [v for ax in imu for v in ax[blk * 128 : (blk + 1) * 128]],
                    }
                    for blk in range(8)
                ],
                "blocks4": [
                    {
                        "eeg_flat": [
                            v for ch in dirty[:4] for v in ch[blk * 128 : (blk + 1) * 128]
                        ],
                        "imu_flat": [v for ax in imu for v in ax[blk * 128 : (blk + 1) * 128]],
                    }
                    for blk in range(2)
                ],
            }
        ),
        encoding="utf-8",
    )

    driver_mjs = tmp_path / "run_artifact_wasm.mjs"
    driver_mjs.write_text(
        f"""
import fs from "node:fs";
import {{ performance }} from "node:perf_hooks";
import init, {{ WasmArtifactPipeline }} from {json.dumps(wasm_mjs.as_uri())};

const wasmBytes = fs.readFileSync({json.dumps(str(wasm_bin))});
await init({{ module_or_path: wasmBytes }});
const data = JSON.parse(fs.readFileSync({json.dumps(str(payload_path))}, "utf8"));

const runBlock = (pipe, nCh, b) => {{
  const cleaned = Array.from(
    pipe.process_block_flat(
      new Float64Array(b.eeg_flat),
      128,
      new Float64Array(b.imu_flat),
    )
  );
  const mains = pipe.last_active_mains_hz();
  const mask = pipe.last_micro_veto_mask();
  const microVeto = [];
  for (let ch = 0; ch < nCh; ch += 1) {{
    microVeto.push(((mask >>> ch) & 1) === 1);
  }}
  return {{
    cleaned_flat: cleaned,
    report: {{
      mode: pipe.last_mode(),
      asr_rejected_components: pipe.last_asr_rejected_components(),
      active_mains_hz: Number.isNaN(mains) ? null : mains,
      imu_cancelled_rms: pipe.last_imu_cancelled_rms(),
      block_vetoed: pipe.last_block_vetoed(),
      micro_veto_channels: microVeto,
    }},
  }};
}};

const pipe8 = WasmArtifactPipeline.default_for(data.fs, 8, 3);
pipe8.calibrate_asr_flat(new Float64Array(data.cal_flat), data.cal_len);
const t0 = performance.now();
const out8 = data.blocks8.map((b) => runBlock(pipe8, 8, b));
const elapsed8Ms = (performance.now() - t0) / data.blocks8.length;

const pipe4 = WasmArtifactPipeline.default_for(data.fs, 4, 3);
let refused4 = false;
try {{
  const cal4 = new Float64Array(data.cal_flat.slice(0, 4 * data.cal_len));
  pipe4.calibrate_asr_flat(cal4, data.cal_len);
}} catch (_err) {{
  refused4 = true;
}}
const t1 = performance.now();
const out4 = data.blocks4.map((b) => runBlock(pipe4, 4, b));
const elapsed4Ms = (performance.now() - t1) / data.blocks4.length;

// Verify fail-closed WASM telemetry reset on NonFiniteInput error (no stale clean report!).
let wasmErrCaught = false;
try {{
  const nanBuf = new Float64Array(4 * 32);
  nanBuf[3] = Number.NaN;
  pipe4.process_block_flat(nanBuf, 32, undefined);
}} catch (_err) {{
  wasmErrCaught = true;
}}
const wasmVetoedAfterError = pipe4.last_block_vetoed();
const wasmMaskAfterError = pipe4.last_micro_veto_mask();

process.stdout.write(JSON.stringify({{
  mode8: pipe8.active_mode(),
  mode4: pipe4.active_mode(),
  refused4,
  elapsed8Ms,
  elapsed4Ms,
  wasmErrCaught,
  wasmVetoedAfterError,
  wasmMaskAfterError,
  out8,
  out4,
}}));
""",
        encoding="utf-8",
    )

    proc = subprocess.run([node_bin, str(driver_mjs)], check=True, capture_output=True, text=True)
    wasm_res = json.loads(proc.stdout)

    assert wasm_res["mode8"] == "online_asr"
    assert wasm_res["mode4"] == "channel_micro_veto_fallback"
    assert wasm_res["refused4"] is True
    assert wasm_res["wasmErrCaught"] is True
    assert wasm_res["wasmVetoedAfterError"] is True
    assert wasm_res["wasmMaskAfterError"] == 0b1111
    # Bounded real-time WASM latency sanity: 128 samples at 256 Hz = 500 ms window;
    # WASM execution must complete in well under 50 ms per block.
    assert wasm_res["elapsed8Ms"] < 50.0, f"WASM 8-ch block too slow: {wasm_res['elapsed8Ms']} ms"
    assert wasm_res["elapsed4Ms"] < 50.0, f"WASM 4-ch block too slow: {wasm_res['elapsed4Ms']} ms"

    for blk_idx, ((py_eeg, py_rep), w_blk) in enumerate(
        zip(py_blocks8, wasm_res["out8"], strict=True)
    ):
        py_flat = [v for ch in py_eeg for v in ch]
        w_flat = w_blk["cleaned_flat"]
        max_diff = max(abs(a - b) for a, b in zip(py_flat, w_flat, strict=True))
        assert max_diff < 1e-12, f"8-ch block {blk_idx} PyO3 vs wasm32 diff {max_diff} >= 1e-12"
        w_rep = w_blk["report"]
        assert w_rep["mode"] == py_rep["mode"]
        assert w_rep["asr_rejected_components"] == py_rep["asr_rejected_components"]
        assert w_rep["active_mains_hz"] == py_rep["active_mains_hz"]
        assert w_rep["block_vetoed"] == py_rep["block_vetoed"]
        assert w_rep["micro_veto_channels"] == py_rep["micro_veto_channels"]
        assert abs(w_rep["imu_cancelled_rms"] - py_rep["imu_cancelled_rms"]) < 1e-12

    for blk_idx, ((py_eeg, py_rep), w_blk) in enumerate(
        zip(py_blocks4, wasm_res["out4"], strict=True)
    ):
        py_flat = [v for ch in py_eeg for v in ch]
        w_flat = w_blk["cleaned_flat"]
        max_diff = max(abs(a - b) for a, b in zip(py_flat, w_flat, strict=True))
        assert max_diff < 1e-12, f"4-ch block {blk_idx} PyO3 vs wasm32 diff {max_diff} >= 1e-12"
        w_rep = w_blk["report"]
        assert w_rep["mode"] == py_rep["mode"]
        assert w_rep["block_vetoed"] == py_rep["block_vetoed"]
        assert w_rep["micro_veto_channels"] == py_rep["micro_veto_channels"]


def test_imu_head_reorientations_without_artefact_stay_bounded_and_stillness_gates_zero() -> None:
    """Verify posture re-orientations inject bounded error and stillness gates y_hat to zero."""
    import numpy as np

    fs = 256.0
    total = 20 * 256
    blk = 128
    n_ch = 4
    rng = np.random.default_rng(20261126)
    t = np.arange(total, dtype=np.float64) / fs
    base = np.zeros((n_ch, total), dtype=np.float64)
    for ch in range(n_ch):
        white = rng.standard_normal(total)
        # Deterministic smooth pink-like scalp EEG (>= 10 uV RMS).
        slow = np.zeros(total, dtype=np.float64)
        for i in range(1, total):
            slow[i] = 0.99 * slow[i - 1] + 1.1 * white[i]
        base[ch] = (
            slow
            + 11.0 * np.sin(2.0 * math.pi * (9.5 + 0.5 * ch) * t + ch)
            + 5.0 * np.sin(2.0 * math.pi * 1.4 * t + 0.2 * ch)
        )
    eeg_rms = float(np.sqrt(np.mean(base**2)))
    assert eeg_rms >= 10.0

    ref_pipe = fluctara_engine.RustArtifactPipeline(fs, n_ch, imu_axes=0, mains_mode="off")
    ref_out = np.zeros_like(base)
    for s_idx in range(0, total, blk):
        cleaned, _ = ref_pipe.process_block(base[:, s_idx : s_idx + blk].tolist(), None)
        ref_out[:, s_idx : s_idx + blk] = cleaned

    for deg, ramp_s in (
        (20.0, 0.5),
        (20.0, 0.0),
        (45.0, 0.5),
        (90.0, 1.0),
        (90.0, 0.3),
        (90.0, 0.0),
    ):
        noise_rng = np.random.default_rng(100 + int(deg * 10 + ramp_s * 10))
        if ramp_s <= 0.0:
            frac = (t >= 10.0).astype(np.float64)
        else:
            frac = np.clip((t - 10.0) / ramp_s, 0.0, 1.0)
        theta = math.radians(deg) * frac
        imu = np.vstack(
            [
                np.sin(theta) + 0.003 * noise_rng.standard_normal(total),
                0.003 * noise_rng.standard_normal(total),
                np.cos(theta) + 0.003 * noise_rng.standard_normal(total),
            ]
        )
        pipe = fluctara_engine.RustArtifactPipeline(fs, n_ch, imu_axes=3, mains_mode="off")
        out = np.zeros_like(base)
        for s_idx in range(0, total, blk):
            cleaned, _ = pipe.process_block(
                (base[:, s_idx : s_idx + blk] + 800.0).tolist(),
                imu[:, s_idx : s_idx + blk].tolist(),
            )
            out[:, s_idx : s_idx + blk] = cleaned
        diff = np.abs(out - ref_out)
        pre_rms = float(np.sqrt(np.mean(diff[:, 8 * 256 : 10 * 256] ** 2)))
        post_rms = float(np.sqrt(np.mean(diff[:, 10 * 256 : 12 * 256] ** 2)))
        post_pk = float(np.max(diff[:, 10 * 256 : 12 * 256]))
        assert post_rms <= pre_rms + 0.5 * eeg_rms, (deg, ramp_s, post_rms, pre_rms, eeg_rms)
        assert post_pk <= 3.0 * eeg_rms, (deg, ramp_s, post_pk, eeg_rms)

    # Stillness gate (n1 / W4d): after motion stops, imu_cancelled_rms drops to 0.0.
    nod = 0.2 * np.sin(2.0 * math.pi * 1.5 * t) * ((t > 3.0) & (t < 14.0))
    noise_rng2 = np.random.default_rng(777)
    imu_nod = np.vstack(
        [
            nod + 0.003 * noise_rng2.standard_normal(total),
            0.003 * noise_rng2.standard_normal(total),
            1.0 + 0.2 * nod + 0.003 * noise_rng2.standard_normal(total),
        ]
    )
    pipe_still = fluctara_engine.RustArtifactPipeline(fs, n_ch, imu_axes=3, mains_mode="off")
    still_max = 0.0
    for s_idx in range(0, total, blk):
        _, rep = pipe_still.process_block(
            (base[:, s_idx : s_idx + blk] + 300.0 * nod[s_idx : s_idx + blk]).tolist(),
            imu_nod[:, s_idx : s_idx + blk].tolist(),
        )
        if s_idx >= 17 * 256:
            still_max = max(still_max, float(rep["imu_cancelled_rms"]))
    assert still_max == 0.0
