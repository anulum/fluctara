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
    assert tel_adapt_veto is not None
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
    assert tel_nan is not None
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
    assert tel_adapt_ok is not None
    assert tel_adapt_ok["state"] == SessionState.ENTRAINING.value
    assert len(evs.samples) == 128

    # The rules run once per second of EEG (the adaptation tick): the first 0.5 s block
    # falls short of the tick, the second completes it and fires the adaptation.
    tel_short = orch._tick_entraining({"eeg_channels": clean_eeg, "hr_rr_ms": 810.0})
    assert tel_short is not None
    assert tel_short.get("adaptation") is None
    tel_ok = orch._tick_entraining({"eeg_channels": clean_eeg, "hr_rr_ms": 808.0})
    assert tel_ok is not None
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

// Processor time of this process: a busy computer stretches the time that passes, not this.
const usedMs = (since) => {{
  const used = process.cpuUsage(since);
  return (used.user + used.system) / 1000;
}};

const pipe8 = WasmArtifactPipeline.default_for(data.fs, 8, 3);
pipe8.calibrate_asr_flat(new Float64Array(data.cal_flat), data.cal_len);
const t0 = process.cpuUsage();
const out8 = data.blocks8.map((b) => runBlock(pipe8, 8, b));
const cpu8Ms = usedMs(t0) / data.blocks8.length;

const pipe4 = WasmArtifactPipeline.default_for(data.fs, 4, 3);
let refused4 = false;
try {{
  const cal4 = new Float64Array(data.cal_flat.slice(0, 4 * data.cal_len));
  pipe4.calibrate_asr_flat(cal4, data.cal_len);
}} catch (_err) {{
  refused4 = true;
}}
const t1 = process.cpuUsage();
const out4 = data.blocks4.map((b) => runBlock(pipe4, 4, b));
const cpu4Ms = usedMs(t1) / data.blocks4.length;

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
  cpu8Ms,
  cpu4Ms,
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
    # 128 samples at 256 Hz are a window of 500 ms; one block may use 50 ms of processor time.
    assert wasm_res["cpu8Ms"] < 50.0, f"WASM 8-ch block used {wasm_res['cpu8Ms']} ms"
    assert wasm_res["cpu4Ms"] < 50.0, f"WASM 4-ch block used {wasm_res['cpu4Ms']} ms"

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


def test_artifact_pipeline_sample_rate_and_sibling_refuse_calibrated_asr() -> None:
    """RustArtifactPipeline exposes sample_rate and builds config-preserving siblings."""
    pipe = fluctara_engine.RustArtifactPipeline(
        256.0,
        4,
        imu_axes=3,
        mains_mode="50hz",
        options={"amplitude_threshold_uv": 200.0},
    )
    assert pipe.sample_rate == 256.0

    sib = pipe.sibling(500.0)
    assert sib.sample_rate == 500.0
    assert sib.n_channels() == 4
    assert sib.imu_axes() == 3
    assert sib.active_mains_hz() == 50.0
    # Preserved 200 uV amplitude threshold admits a 170 uV peak-to-peak sine (default 150 vetoes).
    t = np.arange(250, dtype=np.float64) / 500.0
    eeg = [(85.0 * np.sin(2.0 * math.pi * 10.0 * t)).tolist() for _ in range(4)]
    imu = [[0.0] * 250 for _ in range(3)]
    _cleaned, rep = sib.process_block(eeg, imu)
    assert rep["block_vetoed"] is False

    for bad_rate in (64.0, 5000.0, float("nan")):
        with pytest.raises(ValueError, match="sample_rate_hz"):
            pipe.sibling(bad_rate)

    # Uncalibrated 8-ch pipeline may spawn a sibling; calibrated Online ASR refuses fail-closed.
    pipe8 = fluctara_engine.RustArtifactPipeline(250.0, 8, imu_axes=0, mains_mode="off")
    assert pipe8.sample_rate == 250.0
    assert pipe8.sibling(500.0).sample_rate == 500.0

    rng = np.random.default_rng(42)
    baseline = (10.0 * rng.standard_normal((8, 600))).tolist()
    pipe8.calibrate_asr(baseline)
    assert pipe8.is_asr_calibrated() is True
    with pytest.raises(ValueError, match="ASR-calibrated"):
        pipe8.sibling(500.0)
    with pytest.raises(ValueError, match="ASR-calibrated"):
        pipe8.sibling(250.0)


def test_coordinator_artifact_pipeline_follows_non_256hz_stream_rates_and_signal_frames() -> None:
    """Attached 256 Hz pipeline follows 200 Hz SignalFrames and 500 Hz dict/orchestrator streams."""
    from fluctara.devices.frames import SignalChannel, SignalFrameFactory
    from fluctara.sessions.models import SessionState
    from fluctara.sessions.orchestrator import SessionOrchestrator

    class _RecordingEvs:
        def __init__(self) -> None:
            self.samples: list[float] = []
            self.target_hz: float | None = None

        def set_target(self, hz: float) -> None:
            self.target_hz = hz

        def add_sample(self, v: float) -> dict[str, float]:
            self.samples.append(v)
            return {"evs_score": 0.75}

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
            return [{"rule": "focus_low_smr", "param_index": 0, "delta": 0.5}]

    # 1. Canonical 200 Hz SignalFrame (Ganglion rate): 10 Hz alpha + 28 Hz beta + 50 Hz mains hum.
    # At 256 Hz (wrong rate), 50 Hz appears at 64 Hz (no lock) and 28 Hz at 35.84 Hz (EMG veto).
    fs_200 = 200.0
    t_200 = np.arange(200, dtype=np.float64) / fs_200
    eeg_200 = [
        (
            10.0 * np.sin(2.0 * math.pi * 10.0 * t_200)
            + 14.0 * np.sin(2.0 * math.pi * 28.0 * t_200)
            + 22.0 * np.sin(2.0 * math.pi * 50.0 * t_200)
        ).tolist()
        for _ in range(4)
    ]
    frame_factory = SignalFrameFactory(
        stream_id="ganglion-200",
        source_id="ganglion-200",
        source_kind="brainflow.ganglion",
        channels=[SignalChannel(f"eeg_{i}", "eeg.potential", "uV") for i in range(4)],
        sample_rate_hz=fs_200,
        epoch_id="epoch-200",
        simulated=True,
        uncertainty_ns=0,
    )
    frame_200 = frame_factory.build(eeg_200, ticks=0, sequence=1)

    coord_200 = ClosedLoopCoordinator(base_frequency=10.0)
    evs_200 = _RecordingEvs()
    coord_200.configure(evs=evs_200, bio=_StubBio(), loop_engine=_StubLoop())
    coord_200.attach_artifact_pipeline(
        fluctara_engine.RustArtifactPipeline(
            256.0,
            4,
            imu_axes=0,
            mains_mode="auto",
            options={"emg_ratio_threshold": 1.2},
        )
    )
    coord_200.start()
    outcome_200 = coord_200.ingest_sensor_frame(frame_200)
    assert outcome_200["admitted"] is True
    rep_200 = coord_200.last_artifact_report
    assert rep_200 is not None
    assert rep_200["block_vetoed"] is False
    assert rep_200["active_mains_hz"] == 50.0
    assert len(evs_200.samples) == 200

    # 2. 500 Hz stream via ClosedLoopCoordinator.on_data and SessionOrchestrator._tick_adapting.
    # At 256 Hz (wrong rate), 60 Hz mains appears at 30.72 Hz and never locks 60 Hz.
    fs_500 = 500.0
    t_500 = np.arange(500, dtype=np.float64) / fs_500
    imu_500 = np.sin(2.0 * math.pi * 1.5 * t_500)
    zeros_500 = np.zeros(500, dtype=np.float64)
    pkt_500 = {
        "stream_id": "muse-500",
        "sample_rate": fs_500,
        "eeg_channels": [
            (
                10.0 * np.sin(2.0 * math.pi * 10.0 * t_500)
                + 24.0 * np.sin(2.0 * math.pi * 60.0 * t_500)
                + 10.0 * imu_500
            ).tolist()
            for _ in range(4)
        ],
        "imu_channels": [imu_500.tolist(), zeros_500.tolist(), zeros_500.tolist()],
        "rr_intervals_ms": [810.0],
    }

    coord_500 = ClosedLoopCoordinator(base_frequency=10.0)
    evs_500 = _RecordingEvs()
    bio_500 = _StubBio()
    coord_500.configure(evs=evs_500, bio=bio_500, loop_engine=_StubLoop())
    coord_500.attach_artifact_pipeline(
        fluctara_engine.RustArtifactPipeline(256.0, 4, imu_axes=3, mains_mode="auto")
    )
    coord_500.start()
    evt_500 = coord_500.on_data(pkt_500)
    assert evt_500 is not None
    rep_500 = coord_500.last_artifact_report
    assert rep_500 is not None
    assert rep_500["block_vetoed"] is False
    assert rep_500["active_mains_hz"] == 60.0
    assert len(evs_500.samples) == 500
    assert bio_500.rr == [810.0]

    # SessionOrchestrator honours the same rate-aware pipeline path at 500 Hz.
    orch_evs = _RecordingEvs()
    orch_bio = _StubBio()
    coord_orch = ClosedLoopCoordinator(base_frequency=10.0)
    coord_orch.configure(evs=orch_evs, bio=orch_bio, loop_engine=_StubLoop())
    coord_orch.attach_artifact_pipeline(
        fluctara_engine.RustArtifactPipeline(256.0, 4, imu_axes=3, mains_mode="auto")
    )
    coord_orch.start()
    orch = SessionOrchestrator()
    orch.configure(evs=orch_evs, bio=orch_bio, coordinator=coord_orch)
    orch._state = SessionState.ADAPTING
    orch._entraining_start = 0.0
    tel = orch._tick_adapting(pkt_500)
    assert tel is not None
    assert tel["state"] == SessionState.ENTRAINING.value
    assert coord_orch.last_artifact_report is not None
    assert coord_orch.last_artifact_report["block_vetoed"] is False
    assert coord_orch.last_artifact_report["active_mains_hz"] == 60.0
    assert len(orch_evs.samples) == 500
    assert orch_bio.rr == [810.0]


def test_coordinator_artifact_pipeline_isolates_rates_lru_unplug_and_erasure() -> None:
    """Per-stream artefact pipelines stay isolated across rates, changes, LRU, unplug, erasure."""
    coord = ClosedLoopCoordinator(base_frequency=10.0)
    # Without an attached pipeline, clean_eeg_packet returns untouched even with EEG present.
    untouched, vetoed = coord.clean_eeg_packet({"eeg_channels": [[1.0] * 16]})
    assert vetoed is False and untouched["eeg_channels"] == [[1.0] * 16]

    pipe_256 = fluctara_engine.RustArtifactPipeline(256.0, 4, imu_axes=0, mains_mode="auto")
    coord.attach_artifact_pipeline(pipe_256)
    coord.start()

    def _sine_pkt(stream_id: str, fs: float, mains_hz: float) -> dict[str, Any]:
        n = int(fs)
        t = np.arange(n, dtype=np.float64) / fs
        eeg = [
            (
                10.0 * np.sin(2.0 * math.pi * 10.0 * t)
                + 24.0 * np.sin(2.0 * math.pi * mains_hz * t)
            ).tolist()
            for _ in range(4)
        ]
        return {"stream_id": stream_id, "sample_rate": fs, "eeg_channels": eeg}

    # Primary stream matches attached 256 Hz across two consecutive packets.
    _, v1 = coord.clean_eeg_packet(_sine_pkt("primary", 256.0, 50.0))
    _, v2 = coord.clean_eeg_packet(_sine_pkt("primary", 256.0, 50.0))
    assert v1 is False and v2 is False
    assert pipe_256.active_mains_hz() == 50.0

    # Concurrent 200 Hz (50 Hz mains) and 500 Hz (60 Hz mains) streams lock independently.
    _, v200 = coord.clean_eeg_packet(_sine_pkt("ganglion", 200.0, 50.0))
    assert v200 is False
    assert coord.last_artifact_report is not None
    assert coord.last_artifact_report["active_mains_hz"] == 50.0

    _, v500 = coord.clean_eeg_packet(_sine_pkt("muse", 500.0, 60.0))
    assert v500 is False
    assert coord.last_artifact_report is not None
    assert coord.last_artifact_report["active_mains_hz"] == 60.0

    # Primary stream changes rate 256 -> 500 Hz: retires primary, spawns 500 Hz sibling, reuses it.
    _, v_chg1 = coord.clean_eeg_packet(_sine_pkt("primary", 500.0, 60.0))
    _, v_chg2 = coord.clean_eeg_packet(_sine_pkt("primary", 500.0, 60.0))
    assert v_chg1 is False and v_chg2 is False
    assert coord.last_artifact_report is not None
    assert coord.last_artifact_report["active_mains_hz"] == 60.0

    # Exceeding MAX_EEG_RING_STREAMS evicts the least recently used stream pipeline.
    for idx in range(coord.MAX_EEG_RING_STREAMS + 2):
        _, v_lru = coord.clean_eeg_packet(_sine_pkt(f"s-{idx}", 250.0, 50.0))
        assert v_lru is False
    assert len(coord._artifact_streams) == coord.MAX_EEG_RING_STREAMS

    # Unplug removes a cached stream and retires an active primary stream.
    coord.unplug_sensor_stream("s-17")
    assert ("stream", "s-17") not in coord._artifact_streams

    coord.start()
    _, v_prim = coord.clean_eeg_packet(_sine_pkt("live-primary", 256.0, 50.0))
    assert v_prim is False
    coord.unplug_sensor_stream("live-primary")
    assert coord._artifact_primary != ("stream", "live-primary")

    # Local erasure clears cached per-stream pipelines, resets the attached pipeline, drops report.
    _, v_sec = coord.clean_eeg_packet(_sine_pkt("erasure-sec", 500.0, 60.0))
    assert v_sec is False
    assert coord.last_artifact_report is not None
    coord._reset_erased_local()
    assert coord.last_artifact_report is None
    assert len(coord._artifact_streams) == 0
    assert pipe_256.active_mains_hz() is None


def test_coordinator_artifact_pipeline_callable_factory_follows_rates_and_evicts_lru() -> None:
    """A callable (sample_rate_hz) -> pipeline factory creates, caches, and evicts per stream."""
    built: list[float] = []

    def _factory(fs: float) -> fluctara_engine.RustArtifactPipeline:
        built.append(fs)
        return fluctara_engine.RustArtifactPipeline(fs, 4, imu_axes=0, mains_mode="auto")

    coord = ClosedLoopCoordinator(base_frequency=10.0)
    coord.attach_artifact_pipeline(_factory)
    coord.start()

    # Legacy dict without sample_rate uses LEGACY_EEG_SAMPLE_RATE_HZ (256.0).
    t256 = np.arange(256, dtype=np.float64) / 256.0
    eeg256 = [(10.0 * np.sin(2.0 * math.pi * 10.0 * t256)).tolist() for _ in range(4)]
    _, v_legacy = coord.clean_eeg_packet({"eeg_channels": eeg256})
    assert v_legacy is False
    assert built == [256.0]

    # Non-256 Hz stream builds once and reuses on second packet; rate change rebuilds.
    t500 = np.arange(500, dtype=np.float64) / 500.0
    eeg500 = [
        (
            10.0 * np.sin(2.0 * math.pi * 10.0 * t500) + 24.0 * np.sin(2.0 * math.pi * 60.0 * t500)
        ).tolist()
        for _ in range(4)
    ]
    _, v500_a = coord.clean_eeg_packet(
        {"stream_id": "s1", "sample_rate": 500.0, "eeg_channels": eeg500}
    )
    _, v500_b = coord.clean_eeg_packet(
        {"stream_id": "s1", "sample_rate": 500.0, "eeg_channels": eeg500}
    )
    assert v500_a is False and v500_b is False
    assert built == [256.0, 500.0]
    assert coord.last_artifact_report is not None
    assert coord.last_artifact_report["active_mains_hz"] == 60.0

    # Rate change on s1 rebuilds for 200 Hz.
    t200 = np.arange(200, dtype=np.float64) / 200.0
    eeg200 = [(10.0 * np.sin(2.0 * math.pi * 10.0 * t200)).tolist() for _ in range(4)]
    _, v200 = coord.clean_eeg_packet(
        {"stream_id": "s1", "sample_rate": 200.0, "eeg_channels": eeg200}
    )
    assert v200 is False
    assert built == [256.0, 500.0, 200.0]

    # LRU cap bounds factory-built streams, and start/erasure clear cleanly on callables.
    for idx in range(coord.MAX_EEG_RING_STREAMS + 2):
        _, v_lru = coord.clean_eeg_packet(
            {"stream_id": f"f-{idx}", "sample_rate": 250.0, "eeg_channels": eeg200}
        )
        assert v_lru is False
    assert len(coord._artifact_streams) == coord.MAX_EEG_RING_STREAMS
    coord._reset_erased_local()
    assert len(coord._artifact_streams) == 0


def test_coordinator_artifact_pipeline_fails_closed_on_bad_rate_asr_and_fixed_stub() -> None:
    """Unusable rates, <100 Hz rates, ASR mismatches, and fixed stubs veto EEG but preserve RR."""

    class _StubBio:
        def __init__(self) -> None:
            self.rr: list[float] = []

        def add_rr_interval(self, ms: float) -> None:
            self.rr.append(ms)

        def eeg_band_powers(
            self, _window: list[float], sample_rate: float | None = None
        ) -> dict[str, float]:
            del sample_rate
            return {"delta": 0.0, "theta": 0.5, "alpha": 0.5, "beta": 0.0, "smr": 0.0}

        def analyze_hrv(self) -> None:
            return None

    class _FixedRateStub:
        sample_rate = 256.0

        def process_block(
            self, eeg: list[list[float]], _imu: list[list[float]] | None = None
        ) -> tuple[list[list[float]], dict[str, Any]]:
            return eeg, {"mode": "channel_micro_veto_fallback", "block_vetoed": False}

        def reset(self) -> None:
            return None

    class _RatelessStub:
        def process_block(
            self, eeg: list[list[float]], _imu: list[list[float]] | None = None
        ) -> tuple[list[list[float]], dict[str, Any]]:
            return eeg, {"mode": "channel_micro_veto_fallback", "block_vetoed": False}

        def reset(self) -> None:
            return None

    # 1. Unusable rates (NaN, 32 Hz) and out-of-pipeline-domain rate (64 Hz < 100 Hz).
    bio = _StubBio()
    coord = ClosedLoopCoordinator(base_frequency=10.0)
    coord.configure(bio=bio)
    coord.attach_artifact_pipeline(
        fluctara_engine.RustArtifactPipeline(256.0, 4, imu_axes=0, mains_mode="off")
    )
    coord.start()
    eeg4 = [[5.0] * 32 for _ in range(4)]

    for bad_rate, rr_val, expected_err in (
        (float("nan"), 801.0, "unusable"),
        (32.0, 802.0, "unusable"),
        (64.0, 803.0, "sample_rate_hz"),
    ):
        assert (
            coord.on_data(
                {
                    "stream_id": "bad-rate",
                    "sample_rate": bad_rate,
                    "eeg_channels": eeg4,
                    "rr_intervals_ms": [rr_val],
                }
            )
            is None
        )
        rep = coord.last_artifact_report
        assert rep is not None
        assert rep["mode"] == "error_veto"
        assert rep["block_vetoed"] is True
        assert expected_err in str(rep.get("error", ""))
    assert bio.rr == [801.0, 802.0, 803.0]

    # 2. ASR-calibrated 8-ch pipeline at 250 Hz refuses 500 Hz fail-closed without poisoning
    # the primary slot, accepts 250 Hz on primary in online_asr mode, and refuses a second stream.
    rng = np.random.default_rng(7)
    pipe8 = fluctara_engine.RustArtifactPipeline(250.0, 8, imu_axes=0, mains_mode="off")
    pipe8.calibrate_asr((10.0 * rng.standard_normal((8, 600))).tolist())
    bio_asr = _StubBio()
    coord_asr = ClosedLoopCoordinator(base_frequency=10.0)
    coord_asr.configure(bio=bio_asr)
    coord_asr.attach_artifact_pipeline(pipe8)
    coord_asr.start()
    eeg8 = (8.0 * rng.standard_normal((8, 64))).tolist()

    assert (
        coord_asr.on_data(
            {
                "stream_id": "wrong-rate",
                "sample_rate": 500.0,
                "eeg_channels": eeg8,
                "rr_intervals_ms": [811.0],
            }
        )
        is None
    )
    assert coord_asr.last_artifact_report is not None
    assert coord_asr.last_artifact_report["mode"] == "error_veto"
    assert coord_asr.last_artifact_report["block_vetoed"] is True
    assert "ASR-calibrated" in str(coord_asr.last_artifact_report.get("error", ""))

    # Valid 250 Hz primary still succeeds in online_asr mode after the refused 500 Hz packet.
    _, veto_ok = coord_asr.clean_eeg_packet(
        {"stream_id": "cap-250", "sample_rate": 250.0, "eeg_channels": eeg8}
    )
    assert veto_ok is False
    assert coord_asr.last_artifact_report is not None
    assert coord_asr.last_artifact_report["mode"] == "online_asr"

    # A second headset at 250 Hz cannot reuse the primary headset's ASR calibration.
    assert (
        coord_asr.on_data(
            {
                "stream_id": "second-headset",
                "sample_rate": 250.0,
                "eeg_channels": eeg8,
                "rr_intervals_ms": [812.0],
            }
        )
        is None
    )
    assert coord_asr.last_artifact_report is not None
    assert coord_asr.last_artifact_report["mode"] == "error_veto"
    assert coord_asr.last_artifact_report["block_vetoed"] is True
    assert bio_asr.rr == [811.0, 812.0]

    # 3. Fixed-rate pipeline without sibling() vetoes mismatched rate fail-closed.
    bio_stub = _StubBio()
    coord_stub = ClosedLoopCoordinator(base_frequency=10.0)
    coord_stub.configure(bio=bio_stub)
    coord_stub.attach_artifact_pipeline(_FixedRateStub())
    coord_stub.start()
    _, v_ok = coord_stub.clean_eeg_packet(
        {"stream_id": "s0", "sample_rate": 256.0, "eeg_channels": eeg4}
    )
    assert v_ok is False
    assert (
        coord_stub.on_data(
            {
                "stream_id": "s0",
                "sample_rate": 500.0,
                "eeg_channels": eeg4,
                "rr_intervals_ms": [820.0],
            }
        )
        is None
    )
    assert coord_stub.last_artifact_report is not None
    assert coord_stub.last_artifact_report["mode"] == "error_veto"
    assert coord_stub.last_artifact_report["block_vetoed"] is True
    assert bio_stub.rr == [820.0]

    # 4. Rate-less stub without sibling() handles its primary stream and refuses a second stream.
    coord_rateless = ClosedLoopCoordinator(base_frequency=10.0)
    coord_rateless.attach_artifact_pipeline(_RatelessStub())
    coord_rateless.start()
    _, v_r1 = coord_rateless.clean_eeg_packet({"stream_id": "r1", "eeg_channels": eeg4})
    assert v_r1 is False
    _, v_r2 = coord_rateless.clean_eeg_packet({"stream_id": "r2", "eeg_channels": eeg4})
    assert v_r2 is True
    assert coord_rateless.last_artifact_report is not None
    assert coord_rateless.last_artifact_report["mode"] == "error_veto"
