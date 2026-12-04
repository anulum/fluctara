# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal SSPE Kalman Forecaster, Burg AR(p) & ControlTrustGate Tests
"""Real-surface tests for the State-Space Phase Estimator (SSPE), causal Burg AR(p),
ControlTrustGate phase-uncertainty gating, and PyO3-to-WASM bit-exact parity.
"""

from __future__ import annotations

import json
import math
import random
import shutil
import subprocess
from pathlib import Path

import fluctara_engine
import pytest

from fluctara.closedloop.trust import (
    DEFAULT_MAX_PHASE_VARIANCE_RAD2,
    ControlAdmission,
    ControlTrustGate,
    TrustPolicy,
)
from fluctara.contracts.frames import AuthorizationReference
from fluctara.devices.acquisition import AcquisitionMonitor, AcquisitionObservation
from fluctara.devices.frames import SignalChannel, SignalFrameFactory


def _signed_angle_diff(a: float, b: float) -> float:
    return (a - b + math.pi) % (2.0 * math.pi) - math.pi


def _make_observer() -> tuple[SignalFrameFactory, AcquisitionMonitor]:
    factory = SignalFrameFactory(
        stream_id="test:sspe",
        source_id="test:sspe",
        source_kind="test.replay",
        channels=[SignalChannel("Fz", "eeg.potential", "uV")],
        sample_rate_hz=256,
        epoch_id="epoch-1",
        simulated=True,
        authorization_refs=[
            AuthorizationReference(
                authority_id="test-consent",
                purpose_id="test",
                basis="consent",
                policy_version="v1",
            )
        ],
    )
    return factory, AcquisitionMonitor()


def _contiguous_obs(
    factory: SignalFrameFactory,
    monitor: AcquisitionMonitor,
    *,
    sequence: int,
    arrival_ns: int,
) -> AcquisitionObservation:
    frame = factory.build([[1.0, 2.0]], ticks=arrival_ns, sequence=sequence)
    return monitor.observe(
        frame,
        stream_key="eeg.frontal",
        arrival_ns=arrival_ns,
        arrival_epoch_id="host-1",
        retention_policy_ref=None,
    )


def test_sspe_snr_sweep_rmse_tracks_analytical_posterior_std() -> None:
    """Empirical forecast RMSE tracks the model's own analytical posterior std across 3..20 dB."""
    fs = 256.0
    f0 = 6.0
    a = 0.996
    q_var = 5.0e-4
    k_horizon = 9
    tau_s = k_horizon / fs
    stat_var = q_var / (1.0 - a * a)
    n_samples = 4_000
    cw, sw = math.cos(2.0 * math.pi * f0 / fs), math.sin(2.0 * math.pi * f0 / fs)
    q_std = math.sqrt(q_var)

    # Paired latent trajectory across SNRs so amplitude excursions are identical and
    # only observation noise varies across 20, 12, 6, and 3 dB.
    latent_rng = random.Random(1000)
    tx = [0.0] * (n_samples + k_horizon + 1)
    ty = [0.0] * (n_samples + k_horizon + 1)
    tx[0] = math.sqrt(stat_var)
    for n in range(1, len(tx)):
        tx[n] = a * (cw * tx[n - 1] - sw * ty[n - 1]) + latent_rng.gauss(0.0, q_std)
        ty[n] = a * (sw * tx[n - 1] + cw * ty[n - 1]) + latent_rng.gauss(0.0, q_std)

    prev_rms_std = 0.0
    for snr_db in (20.0, 12.0, 6.0, 3.0):
        obs_rng = random.Random(2000 + int(snr_db))
        noise_var = stat_var / (10.0 ** (snr_db / 10.0))
        noise_std = math.sqrt(noise_var)

        sspe = fluctara_engine.RustSspeForecaster(
            sample_rate_hz=fs,
            center_hz=f0,
            damping_a=a,
            process_noise_var=q_var,
            observation_noise_var=noise_var,
            initial_cov=1.0,
            adaptive_rms=False,
        )
        assert math.isclose(sspe.omega_rad_s(), 2.0 * math.pi * f0, rel_tol=1e-12)

        err_sq_sum = 0.0
        var_sum = 0.0
        count = 0
        for n in range(n_samples):
            sspe.update(tx[n] + obs_rng.gauss(0.0, noise_std))
            if n >= 512:
                pred = sspe.predict_horizon(tau_s)
                true_phi = math.atan2(ty[n + k_horizon], tx[n + k_horizon]) % (2.0 * math.pi)
                err = _signed_angle_diff(pred["predicted_phase_rad"], true_phi)
                err_sq_sum += err * err
                var_sum += pred["phase_variance_rad2"]
                count += 1

        empirical_rmse = math.sqrt(err_sq_sum / count)
        rms_analytical_std = math.sqrt(var_sum / count)
        ratio = empirical_rmse / rms_analytical_std
        assert 0.85 <= ratio <= 1.15, (
            f"SNR={snr_db} dB: empirical_rmse={empirical_rmse:.4f}, "
            f"rms_analytical_std={rms_analytical_std:.4f}, ratio={ratio:.3f}"
        )
        assert rms_analytical_std > prev_rms_std
        prev_rms_std = rms_analytical_std

        sspe.reset()
        assert sspe.sample_count() == 0


def test_sspe_validation_and_burg_ar_stability_and_crosscheck() -> None:
    """Validate parameter refusals, Burg AR stability (|k_m| < 1), and SSPE cross-check."""
    with pytest.raises(ValueError, match="sample_rate_hz"):
        fluctara_engine.RustSspeForecaster(0.5, 0.2)
    with pytest.raises(ValueError, match="center_hz"):
        fluctara_engine.RustSspeForecaster(256.0, 130.0)
    with pytest.raises(ValueError, match="order"):
        fluctara_engine.RustBurgArPredictor(25, 64)

    fs = 256.0
    f0 = 6.0
    signal = [math.cos(2.0 * math.pi * f0 * n / fs) for n in range(256)]

    sspe = fluctara_engine.RustSspeForecaster(fs, f0, 0.998, 1.0e-4, 0.01, 1.0, False)
    est = sspe.update_batch(signal)
    assert sspe.sample_count() == 256
    assert est["phase_variance_rad2"] < DEFAULT_MAX_PHASE_VARIANCE_RAD2

    with pytest.raises(ValueError, match="sample"):
        sspe.update(float("nan"))
    with pytest.raises(ValueError, match="horizon_s"):
        sspe.predict_horizon(-0.01)

    burg = fluctara_engine.RustBurgArPredictor(12, 192)
    assert not burg.is_fitted()
    with pytest.raises(ValueError, match="insufficient samples"):
        burg.fit()
    burg.push_batch(signal)
    assert burg.buffered_len() == 192
    err_var = burg.fit()
    assert burg.is_fitted()
    assert err_var == burg.prediction_error_variance()
    assert err_var < 1.0e-6
    assert len(burg.coefficients()) == 12
    assert all(abs(k) < 1.0 for k in burg.reflection_coefficients())

    future = burg.forecast(8)
    for idx, val in enumerate(future):
        expected = math.cos(2.0 * math.pi * f0 * (256 + idx) / fs)
        assert abs(val - expected) < 1.0e-3

    sspe_pred = sspe.predict_horizon(0.035)
    burg_phi = burg.forecast_phase_rad(fs, f0, 0.035)
    assert abs(_signed_angle_diff(sspe_pred["predicted_phase_rad"], burg_phi)) < 0.15

    burg.reset()
    assert burg.buffered_len() == 0
    assert not burg.is_fitted()
    burg.push_sample(0.25)
    assert burg.buffered_len() == 1


def test_control_trust_gate_holds_pure_noise_and_admits_clean_sspe() -> None:
    """ControlTrustGate transitions to HOLD on elevated SSPE posterior phase variance."""
    with pytest.raises(ValueError, match="max_phase_variance_rad2"):
        TrustPolicy(max_phase_variance_rad2=0.0)
    with pytest.raises(ValueError, match="max_phase_variance_rad2"):
        TrustPolicy(max_phase_variance_rad2=float("nan"))

    gate = ControlTrustGate(policy=TrustPolicy(max_phase_variance_rad2=0.25))
    factory, monitor = _make_observer()

    # One fixed default narrowband (adaptive_rms=True) forecaster must hold pure Gaussian noise
    # and admit clean oscillations identically at microvolt (50 uV) and volt (5e-5 V) scales.
    rng = random.Random(2026)
    base_noise = [rng.gauss(0.0, 1.0) for _ in range(512)]
    seq = 1
    for scale in (50.0, 50.0e-6):
        sspe = fluctara_engine.RustSspeForecaster(256.0, 6.0)
        noise_holds = 0
        for step, raw in enumerate(base_noise):
            sspe.update(raw * scale)
            if step >= 128:
                pred = sspe.predict_horizon(0.035)
                decision = gate.evaluate(
                    _contiguous_obs(factory, monitor, sequence=seq, arrival_ns=seq * 4_000_000),
                    phase_variance_rad2=pred["phase_variance_rad2"],
                )
                seq += 1
                if decision.admission is ControlAdmission.HOLD:
                    assert decision.reason == "phase_uncertainty_exceeded"
                    noise_holds += 1
        assert noise_holds / (len(base_noise) - 128) > 0.95

        # Same default forecaster config admits a clean 6 Hz oscillation at both 50 uV and 50e-6 V.
        clean_sspe = fluctara_engine.RustSspeForecaster(256.0, 6.0)
        clean_sspe.update_batch(
            [scale * math.cos(2.0 * math.pi * 6.0 * n / 256.0) for n in range(512)]
        )
        assert clean_sspe.current_rms_scale() > 0.0
        clean_pred = clean_sspe.predict_horizon(0.035)
        assert clean_pred["phase_variance_rad2"] < 0.25
        recovered = gate.evaluate(
            _contiguous_obs(factory, monitor, sequence=seq, arrival_ns=seq * 4_000_000),
            phase_variance_rad2=clean_pred["phase_variance_rad2"],
        )
        seq += 1
        assert recovered.admission is ControlAdmission.ADMIT
        assert recovered.reason == "contiguous"

    # Non-finite or negative variance also fails closed into HOLD.
    for bad_var in (float("nan"), float("inf"), -0.1):
        dec = gate.evaluate(
            _contiguous_obs(factory, monitor, sequence=seq, arrival_ns=seq * 4_000_000),
            phase_variance_rad2=bad_var,
        )
        seq += 1
        assert dec.admission is ControlAdmission.HOLD
        assert dec.reason == "phase_uncertainty_exceeded"

    # Default ceiling applies when TrustPolicy.max_phase_variance_rad2 is None.
    default_gate = ControlTrustGate()
    f2, m2 = _make_observer()
    assert (
        default_gate.evaluate(
            _contiguous_obs(f2, m2, sequence=1, arrival_ns=10_000_000),
            phase_variance_rad2=DEFAULT_MAX_PHASE_VARIANCE_RAD2 + 0.05,
        ).admission
        is ControlAdmission.HOLD
    )
    assert (
        default_gate.evaluate(
            _contiguous_obs(f2, m2, sequence=2, arrival_ns=20_000_000),
            phase_variance_rad2=0.05,
        ).admission
        is ControlAdmission.ADMIT
    )

    # Latched OFF always dominates even when posterior phase variance is tiny.
    gate.report_ring_overflow(1, seq * 4_000_000)
    latched = gate.evaluate(
        _contiguous_obs(factory, monitor, sequence=seq, arrival_ns=(seq + 1) * 4_000_000),
        phase_variance_rad2=0.001,
    )
    assert latched.admission is ControlAdmission.OFF
    assert latched.reason == "latched_off"


def test_pyo3_and_wasm32_sspe_and_burg_parity(tmp_path: Path) -> None:
    """Verify bit-exact / IEEE-754 parity between PyO3 (x86_64) and compiled wasm32 bindings."""
    node_bin = shutil.which("node")
    assert node_bin is not None, (
        "Node.js >= 18 is required on PATH to verify PyO3-vs-wasm32 SSPE/Burg parity"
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

    # Copy the ESM glue to a .mjs path so Node 18/20/22/24 all parse ESM cleanly without
    # requiring a surrounding package.json {"type": "module"}.
    wasm_mjs = tmp_path / "fluctara_wasm.mjs"
    shutil.copy2(wasm_js, wasm_mjs)

    fs = 256.0
    f0 = 6.0
    samples = [
        50.0 * math.cos(2.0 * math.pi * f0 * n / fs) + 7.5 * math.sin(2.0 * math.pi * 1.7 * n / fs)
        for n in range(256)
    ]

    py_sspe_adapt = fluctara_engine.RustSspeForecaster(fs, f0, 0.996, 1.0e-3, 2.0, 1.0, True)
    py_sspe_adapt.update_batch(samples)
    py_pred_adapt = py_sspe_adapt.predict_horizon(0.035)

    py_sspe_fixed = fluctara_engine.RustSspeForecaster(fs, f0, 0.996, 1.0e-3, 25.0, 100.0, False)
    py_sspe_fixed.update_batch(samples)
    py_pred_fixed = py_sspe_fixed.predict_horizon(0.035)

    py_burg = fluctara_engine.RustBurgArPredictor(10, 192)
    py_burg.push_batch(samples)
    py_err = py_burg.fit()
    py_fc = py_burg.forecast(8)
    py_coeffs = py_burg.coefficients()
    py_refl = py_burg.reflection_coefficients()
    py_bphi = py_burg.forecast_phase_rad(fs, f0, 0.035)

    runner_mjs = tmp_path / "parity_runner.mjs"
    runner_mjs.write_text(
        """import fs from "node:fs";
import { pathToFileURL } from "node:url";

const mod = await import(pathToFileURL(process.argv[2]).href);
const wasmBytes = fs.readFileSync(process.argv[3]);
await mod.default({ module_or_path: wasmBytes });
const samples = Float64Array.from(JSON.parse(process.argv[4]));

const sspeAdapt = new mod.WasmSspeForecaster(256.0, 6.0, 0.996, 1.0e-3, 2.0, 1.0, true);
sspeAdapt.update_batch(samples);
const predAdapt = Array.from(sspeAdapt.predict_horizon(0.035));

const sspeFixed = new mod.WasmSspeForecaster(256.0, 6.0, 0.996, 1.0e-3, 25.0, 100.0, false);
sspeFixed.update_batch(samples);
const predFixed = Array.from(sspeFixed.predict_horizon(0.035));

const burg = new mod.WasmBurgArPredictor(10, 192);
burg.push_batch(samples);
const err = burg.fit();
const fc = Array.from(burg.forecast(8));
const coeffs = Array.from(burg.coefficients());
const refl = Array.from(burg.reflection_coefficients());
const bphi = burg.forecast_phase_rad(256.0, 6.0, 0.035);
console.log(JSON.stringify({ predAdapt, predFixed, err, fc, coeffs, refl, bphi }));
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [node_bin, str(runner_mjs), str(wasm_mjs), str(wasm_bin), json.dumps(samples)],
        check=True,
        capture_output=True,
        text=True,
    )
    wasm_out = json.loads(proc.stdout)

    for py_pred, wasm_vec in (
        (py_pred_adapt, wasm_out["predAdapt"]),
        (py_pred_fixed, wasm_out["predFixed"]),
    ):
        py_vec = [
            py_pred["horizon_s"],
            py_pred["predicted_phase_rad"],
            py_pred["predicted_amplitude"],
            py_pred["resultant_length"],
            py_pred["circular_variance"],
            py_pred["phase_std_rad"],
            py_pred["phase_variance_rad2"],
            py_pred["tangential_variance"],
            py_pred["state_mean"][0],
            py_pred["state_mean"][1],
            py_pred["state_cov"][0][0],
            py_pred["state_cov"][0][1],
            py_pred["state_cov"][1][1],
        ]
        for a_val, b_val in zip(py_vec, wasm_vec, strict=True):
            assert math.isclose(a_val, b_val, rel_tol=1e-12, abs_tol=1e-12), f"{a_val} != {b_val}"

    assert math.isclose(py_err, wasm_out["err"], rel_tol=1e-12, abs_tol=1e-12)
    assert math.isclose(py_bphi, wasm_out["bphi"], rel_tol=0.0, abs_tol=1e-13)
    for a_val, b_val in zip(py_fc, wasm_out["fc"], strict=True):
        assert math.isclose(a_val, b_val, rel_tol=1e-12, abs_tol=1e-12)
    for a_val, b_val in zip(py_coeffs, wasm_out["coeffs"], strict=True):
        assert math.isclose(a_val, b_val, rel_tol=0.0, abs_tol=1e-13)
    for a_val, b_val in zip(py_refl, wasm_out["refl"], strict=True):
        assert math.isclose(a_val, b_val, rel_tol=0.0, abs_tol=1e-13)


def test_sspe_disconnect_noise_floor_and_burg_horizon_guards_in_pyo3() -> None:
    """PyO3 bindings enforce SSPE disconnect floor and Burg full-cycle / out-of-span guards."""
    sspe = fluctara_engine.RustSspeForecaster(256.0, 6.0)
    sspe.update_batch([1.0e-12 * math.cos(2.0 * math.pi * 6.0 * n / 256.0) for n in range(512)])
    pred = sspe.predict_horizon(0.035)
    assert pred["phase_variance_rad2"] > DEFAULT_MAX_PHASE_VARIANCE_RAD2

    # Full-cycle 0.85 Hz slow-wave quadrature at 250 Hz has < 1 deg phase error.
    burg_sws = fluctara_engine.RustBurgArPredictor(8, 384)
    burg_sws.push_batch([math.cos(2.0 * math.pi * 0.85 * n / 250.0 + 0.6) for n in range(400)])
    est_phi = burg_sws.forecast_phase_rad(250.0, 0.85, 10.0 / 250.0)
    true_phi = (2.0 * math.pi * 0.85 * 409.0 / 250.0 + 0.6) % (2.0 * math.pi)
    assert abs(math.degrees(_signed_angle_diff(est_phi, true_phi))) < 1.0

    # Out-of-span and huge finite horizons fail closed with ValueError.
    with pytest.raises(ValueError, match="horizon_s"):
        burg_sws.forecast_phase_rad(250.0, 0.85, 10.0)
    with pytest.raises(ValueError, match="horizon_s"):
        burg_sws.forecast_phase_rad(250.0, 0.85, 1.0e20)
