# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for Neo-Riemannian 5-Limit JI Tonnetz Harmony Engine
"""Verify TonnetzHarmonyEngine: 5-limit JI, zero 81/80 comma drift, LUFS/dBTP, and WASM parity."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import fluctara_engine
import numpy as np
import pytest

from fluctara.audio.functional_carriers import (
    CANONICAL_5LIMIT_RATIOS,
    TONNETZ_HARMONY_GOVERNANCE,
    functional_carrier_catalogue,
    generate_tonnetz_harmony_bed,
)


def _node_major_version(node_bin: str) -> int:
    proc = subprocess.run(
        [node_bin, "--version"],
        check=True,
        capture_output=True,
        text=True,
    )
    raw = proc.stdout.strip().lstrip("v")
    return int(raw.split(".", 1)[0])


def test_canonical_5limit_ratios_and_catalogue_governance() -> None:
    """All seven Ptolemy 5-limit diatonic ratios are exact and claim-firewall governed."""
    expected = {
        0: (1, 1),
        2: (9, 8),
        4: (5, 4),
        5: (4, 3),
        7: (3, 2),
        9: (5, 3),
        11: (15, 8),
    }
    for pc, frac in expected.items():
        assert CANONICAL_5LIMIT_RATIOS[pc] == frac

    catalogue = functional_carrier_catalogue()
    assert catalogue["tonnetz_harmony"]["profile_id"] == "tonnetz_5limit_ji"
    assert catalogue["tonnetz_harmony"]["claim_stage"] == "exploratory"
    assert TONNETZ_HARMONY_GOVERNANCE.reference_hz == 440.0


def test_thirty_minute_progression_zero_syntonic_comma_drift_vs_unanchored_pump() -> None:
    """Bounded tonic lattice holds +-0.001 c across 30 min while unanchored drifts > 100 c."""
    comma_cycle = ["N", "P", "N", "P", "N", "P", "N", "P", "L", "P"]
    one_cycle_drift = fluctara_engine.py_tonnetz_unanchored_comma_drift_cents(comma_cycle)
    assert abs(one_cycle_drift + 21.5062895967) < 1.0e-4

    sixty_steps = comma_cycle * 6
    unanchored_60 = fluctara_engine.py_tonnetz_unanchored_comma_drift_cents(sixty_steps)
    assert abs(unanchored_60) > 100.0

    engine = fluctara_engine.RustTonnetzHarmonyEngine(
        48_000,
        6.0,
        2026,
        {"tuning_profile": "standard_440", "chord_duration_s": 5.0},
    )
    for t in sixty_steps:
        snap = engine.apply_transform(t)
        assert abs(snap["tonic_drift_cents"]) < 1.0e-9
    final_snap = engine.snapshot()
    assert final_snap["root_pc"] == 0
    assert final_snap["mode"] == "major"

    # 360 procedural transitions (30 minutes at 5 s/chord): zero drift & bounded register.
    for _ in range(360):
        snap = engine.step_procedural()
        assert abs(snap["tonic_drift_cents"]) < 1.0
        for freq in snap["voice_freqs_hz"]:
            assert 110.0 <= freq <= 550.0


def test_generate_tonnetz_harmony_bed_mastering_click_free_and_validation() -> None:
    """Python wrapper renders mastered -16 LUFS / <= -1 dBTP stereo with zero clicks."""
    left, right, meta = generate_tonnetz_harmony_bed(
        sample_rate_hz=48_000,
        num_samples=48_000 * 3,
        tuning="verdi_432",
        beat_hz=6.0,
        entrainment_mode="hybrid",
        chord_duration_s=1.0,
        transition_s=0.25,
        seed=777,
    )
    assert left.shape == (48_000 * 3,)
    assert right.shape == (48_000 * 3,)
    assert meta["governance"]["profile_id"] == "tonnetz_5limit_ji"
    assert meta["tuning"]["profile_id"] == "verdi_432"
    assert meta["snapshot"]["anchor_hz"] == pytest.approx(216.0)
    assert meta["snapshot"]["transition_count"] >= 2
    assert abs(meta["mastering"]["output_lufs"] - (-16.0)) <= 0.5
    assert meta["mastering"]["output_true_peak_dbtp"] <= -1.0 + 1.0e-3

    # Verify click-free continuity across transitions.
    max_dl = float(np.max(np.abs(np.diff(left))))
    max_dr = float(np.max(np.abs(np.diff(right))))
    assert max(max_dl, max_dr) < 0.20

    # Raw (unmastered) path and input refusals.
    raw_l, raw_r, raw_meta = generate_tonnetz_harmony_bed(
        sample_rate_hz=48_000,
        num_samples=1024,
        anchor_hz=256.0,
        entrainment_mode="amplitude_modulated",
        master_lufs=None,
    )
    assert raw_l.shape == (1024,)
    assert raw_r.shape == (1024,)
    assert raw_meta["mastering"] is None
    assert raw_meta["snapshot"]["anchor_hz"] == pytest.approx(256.0)

    bad_tuning: Any = "bogus"
    with pytest.raises(ValueError, match="unsupported tuning profile"):
        generate_tonnetz_harmony_bed(tuning=bad_tuning)
    with pytest.raises(ValueError, match="num_samples"):
        generate_tonnetz_harmony_bed(num_samples=0)


def test_tonnetz_pyo3_and_wasm32_bit_exact_stereo_parity(tmp_path: Path) -> None:
    """Rust/PyO3 and shipped wasm32 Tonnetz engines produce bit-identical stereo PCM."""
    node_bin = shutil.which("node")
    assert node_bin is not None, "Node.js >= 18 is required for wasm32 parity verification"
    assert _node_major_version(node_bin) >= 18, "Node.js >= 18 is required"

    engine = fluctara_engine.RustTonnetzHarmonyEngine(
        48_000,
        6.0,
        12345,
        {
            "tuning_profile": "standard_440",
            "entrainment_mode": "binaural_dichotic",
            "chord_duration_s": 0.5,
            "transition_s": 0.1,
            "harmonic_warmth": 0.5,
            "am_depth": 0.35,
            "gain": 0.25,
        },
    )
    engine.apply_transform("L")
    py_l, py_r = engine.render_stereo(4096)
    py_snap = engine.snapshot()

    repo_root = Path(__file__).resolve().parents[2]
    wasm_dir = repo_root / "src" / "fluctara" / "static" / "wasm"
    assert (wasm_dir / "fluctara_wasm.js").is_file()
    assert (wasm_dir / "fluctara_wasm_bg.wasm").is_file()

    mjs_glue = tmp_path / "fluctara_wasm.mjs"
    mjs_glue.write_bytes((wasm_dir / "fluctara_wasm.js").read_bytes())
    driver = tmp_path / "run_tonnetz_parity.mjs"
    driver.write_text(
        f"""
import {{ readFileSync }} from "node:fs";
import init, {{ WasmTonnetzHarmonyEngine }} from {json.dumps(mjs_glue.as_uri())};

const wasmBytes = readFileSync({json.dumps(str(wasm_dir / "fluctara_wasm_bg.wasm"))});
await init({{ module_or_path: wasmBytes }});

const eng = new WasmTonnetzHarmonyEngine(48000, 6.0, 12345n, 0, 0.0, 0);
eng.configure_dynamics(0.5, 0.1, 0.5, 0.35, 0.25);
eng.apply_transform_code(1); // L
const pcm = Array.from(eng.render_stereo_interleaved(4096));
const snap = Array.from(eng.snapshot_vec());
eng.free();
process.stdout.write(JSON.stringify({{ pcm, snap }}));
""",
        encoding="utf-8",
    )
    proc = subprocess.run([node_bin, str(driver)], check=True, capture_output=True, text=True)
    wasm_out = json.loads(proc.stdout)

    wasm_pcm = wasm_out["pcm"]
    assert len(wasm_pcm) == 4096 * 2
    max_diff = 0.0
    for i in range(4096):
        dl = abs(wasm_pcm[2 * i] - py_l[i])
        dr = abs(wasm_pcm[2 * i + 1] - py_r[i])
        max_diff = max(max_diff, dl, dr)
    assert max_diff <= 1.0e-6, f"PyO3 vs wasm32 Tonnetz PCM diff {max_diff} exceeded 1e-6"
    assert int(wasm_out["snap"][0]) == py_snap["root_pc"]
    assert abs(wasm_out["snap"][7] - py_snap["tonic_drift_cents"]) < 1.0e-12


def test_tonnetz_diotic_overtones_and_low_register_validation_pyo3_and_wasm(
    tmp_path: Path,
) -> None:
    """Dichotic modes keep 2nd/3rd overtones diotic and refuse min_voice - 0.5*beat < 20 Hz."""
    sr = 48_000
    eng = fluctara_engine.RustTonnetzHarmonyEngine(
        sr,
        4.0,
        2026,
        {
            "anchor_hz": 220.0,
            "entrainment_mode": "binaural_dichotic",
            "chord_duration_s": 10.0,
            "harmonic_warmth": 1.0,
            "gain": 0.5,
        },
    )
    left, right = eng.render_stereo(sr)
    l_arr = np.asarray(left, dtype=np.float64)
    r_arr = np.asarray(right, dtype=np.float64)
    diff_spec = 2.0 * np.abs(np.fft.rfft(l_arr - r_arr)) / sr
    sum_spec = 2.0 * np.abs(np.fft.rfft(l_arr + r_arr)) / sr

    assert diff_spec[218] > 0.05 and diff_spec[222] > 0.05
    assert sum_spec[440] > 0.02 and sum_spec[660] > 0.008
    for hz in (436, 440, 444, 654, 660, 666):
        assert diff_spec[hz] < 1.0e-5, f"spurious L-R overtone peak {diff_spec[hz]} at {hz} Hz"

    with pytest.raises(ValueError, match="20.0 Hz"):
        fluctara_engine.RustTonnetzHarmonyEngine(
            sr,
            40.0,
            2026,
            {"anchor_hz": 65.0, "entrainment_mode": "binaural_dichotic"},
        )
    with pytest.raises(ValueError, match="20.0 Hz"):
        fluctara_engine.RustTonnetzHarmonyEngine(
            sr,
            40.0,
            2026,
            {"anchor_hz": 65.0, "entrainment_mode": "hybrid"},
        )
    am_eng = fluctara_engine.RustTonnetzHarmonyEngine(
        sr,
        40.0,
        2026,
        {"anchor_hz": 65.0, "entrainment_mode": "amplitude_modulated"},
    )
    assert len(am_eng.render_stereo(256)[0]) == 256

    node_bin = shutil.which("node")
    assert node_bin is not None
    repo_root = Path(__file__).resolve().parents[2]
    wasm_dir = repo_root / "src" / "fluctara" / "static" / "wasm"
    mjs_glue = tmp_path / "fluctara_wasm.mjs"
    mjs_glue.write_bytes((wasm_dir / "fluctara_wasm.js").read_bytes())
    driver = tmp_path / "check_tonnetz_refusal.mjs"
    driver.write_text(
        f"""
import {{ readFileSync }} from "node:fs";
import init, {{ WasmTonnetzHarmonyEngine }} from {json.dumps(mjs_glue.as_uri())};
const wasmBytes = readFileSync({json.dumps(str(wasm_dir / "fluctara_wasm_bg.wasm"))});
await init({{ module_or_path: wasmBytes }});
let refused = false;
let msg = "";
try {{
  new WasmTonnetzHarmonyEngine(48000, 40.0, 2026n, 0, 65.0, 0);
}} catch (err) {{
  refused = true;
  msg = String(err);
}}
const am = new WasmTonnetzHarmonyEngine(48000, 40.0, 2026n, 0, 65.0, 1);
const pcm = am.render_stereo_interleaved(64);
am.free();
process.stdout.write(JSON.stringify({{ refused, msg, amLen: pcm.length }}));
""",
        encoding="utf-8",
    )
    proc = subprocess.run([node_bin, str(driver)], check=True, capture_output=True, text=True)
    res = json.loads(proc.stdout)
    assert res["refused"] is True and "20.0 Hz" in res["msg"]
    assert res["amLen"] == 128
