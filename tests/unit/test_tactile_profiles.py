# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Vibroacoustic Transducer Calibration Profiles & Rust/WASM Parity Tests
"""Verification of primary-source tactile transducer calibration profiles,
ISO 2631-1 / ISO 5349-1 vibration-dose tapering, bone-conduction routing,
actuation contract invariants, and 0-ULP x86_64/PyO3 == wasm32 parity.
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
from pydantic import ValidationError

from fluctara.contracts.actuation import (
    ISO_2631_ELV_A8_M_S2,
    ISO_5349_ELV_A8_M_S2,
    TACTILE_CEILING_DBFS,
    TACTILE_CEILING_GAIN,
    TACTILE_MAX_HZ,
    TACTILE_MIN_HZ,
    TACTILE_TRANSDUCER_PROFILES,
    BoneConductionRouteSpec,
    LimitCertainty,
    ProvenanceScalarSpec,
    SomaticScreenAttestation,
    SpecProvenance,
    TactileTransducerProfileSpec,
    VibrationDoseEnvelopeSpec,
    VibrationWeighting,
    get_tactile_transducer_profile,
    list_tactile_transducer_profiles,
    validate_tactile_actuation_request,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WASM_DIR = REPO_ROOT / "src" / "fluctara" / "static" / "wasm"

COMPLETE_SCREEN = SomaticScreenAttestation(
    no_pacemaker_or_implant=True,
    no_acute_thrombosis=True,
    not_pregnant=True,
    intact_contact_skin=True,
)


def test_python_and_rust_transducer_catalogues_are_identical_and_provenance_honest() -> None:
    """Every profile in actuation.py matches Rust tactile_profiles.rs field-for-field."""
    py_profiles = list_tactile_transducer_profiles()
    rust_profiles = json.loads(fluctara_engine.py_list_tactile_profiles_json())
    assert len(py_profiles) == 17
    assert len(rust_profiles) == 17

    expected_ids = {
        "generic_bounded_25_80hz",
        "woojer_strap_4",
        "woojer_vest_4",
        "woojer_mat",
        "subpac_x1",
        "dayton_bst_1",
        "dayton_tt25_8",
        "dayton_tt25_16",
        "clark_tst209",
        "clark_tst239",
        "clark_tst429",
        "buttkicker_lfe",
        "buttkicker_mini_lfe",
        "buttkicker_gamer_plus",
        "sensiks_pod",
        "razer_freyja",
        "shokz_openrun_pro_2",
    }
    assert set(TACTILE_TRANSDUCER_PROFILES.keys()) == expected_ids

    for py_p, rust_p in zip(py_profiles, rust_profiles, strict=True):
        assert py_p.profile_id == rust_p["profile_id"]
        assert get_tactile_transducer_profile(py_p.profile_id.upper()) == py_p
        single_rust = json.loads(fluctara_engine.py_get_tactile_profile_json(py_p.profile_id))
        assert single_rust == rust_p
        assert py_p.manufacturer == rust_p["manufacturer"]
        assert py_p.model == rust_p["model"]
        assert py_p.modality_id == rust_p["modality_id"]
        assert py_p.default_weighting.value == rust_p["default_weighting"]
        assert py_p.supports_air_bone_routing == rust_p["supports_air_bone_routing"]
        assert py_p.single_safety_scale_point is True
        assert py_p.effective_min_hz == rust_p["effective_min_hz"] >= TACTILE_MIN_HZ
        assert py_p.effective_max_hz == rust_p["effective_max_hz"] <= TACTILE_MAX_HZ
        assert py_p.resonance_notch_hz == rust_p["resonance_notch_hz"]
        assert py_p.resonance_notch_gain_db == rust_p["resonance_notch_gain_db"] <= 0.0
        assert py_p.ceiling_dbfs == rust_p["ceiling_dbfs"] <= TACTILE_CEILING_DBFS
        assert py_p.primary_source == rust_p["primary_source"]

        for field_name in (
            "published_min_hz",
            "published_max_hz",
            "resonance_hz",
            "resonance_q",
            "impedance_ohm",
            "continuous_power_w",
            "transducer_count",
            "excursion_limit_mm",
            "sensitivity_m_s2_per_fs",
            "air_sensitivity_db",
            "bone_sensitivity_db",
            "air_bone_delay_delta_ms",
        ):
            py_scalar = getattr(py_p, field_name)
            rust_scalar = rust_p[field_name]
            assert py_scalar.value == rust_scalar["value"]
            assert py_scalar.unit == rust_scalar["unit"]
            assert py_scalar.provenance.value == rust_scalar["provenance"]
            assert py_scalar.source == rust_scalar["source"]

    # Unpublished vendor parameters stay explicitly unknown (never estimated).
    sensiks = get_tactile_transducer_profile("sensiks_pod")
    assert sensiks.published_min_hz.provenance is SpecProvenance.UNKNOWN
    assert sensiks.published_min_hz.value is None
    assert sensiks.effective_min_hz == 25.0
    assert sensiks.effective_max_hz == 80.0

    freyja = get_tactile_transducer_profile("razer_freyja")
    assert freyja.transducer_count.value == 6.0
    assert freyja.published_min_hz.provenance is SpecProvenance.UNKNOWN
    assert freyja.resonance_hz.provenance is SpecProvenance.UNKNOWN

    # Dayton in-band resonances get passive notches; ButtKicker LFE 9 Hz is below 25 Hz.
    assert get_tactile_transducer_profile("dayton_bst_1").resonance_notch_hz == 30.0
    assert get_tactile_transducer_profile("dayton_tt25_8").resonance_notch_hz == 40.0
    assert get_tactile_transducer_profile("buttkicker_lfe").resonance_hz.value == 9.0
    assert get_tactile_transducer_profile("buttkicker_lfe").resonance_notch_hz is None


def test_python_actuation_tactile_contracts_fail_closed_on_every_violation() -> None:
    """Every safety, provenance, screening, dose, and bone-routing invariant fails closed."""
    # Provenance scalar violations.
    with pytest.raises(ValidationError, match="unknown provenance"):
        ProvenanceScalarSpec(
            value=40.0,
            unit="Hz",
            provenance=SpecProvenance.UNKNOWN,
            source="unpublished_by_manufacturer",
        )
    with pytest.raises(ValidationError, match="unknown provenance"):
        ProvenanceScalarSpec(
            value=None,
            unit="Hz",
            provenance=SpecProvenance.UNKNOWN,
            source="fabricated",
        )
    with pytest.raises(ValidationError, match="finite numeric value"):
        ProvenanceScalarSpec(
            value=None,
            unit="Hz",
            provenance=SpecProvenance.MANUFACTURER_PUBLISHED,
            source="vendor datasheet",
        )
    with pytest.raises(ValidationError, match="finite numeric value"):
        ProvenanceScalarSpec(
            value=math.nan,
            unit="Hz",
            provenance=SpecProvenance.MANUFACTURER_PUBLISHED,
            source="vendor datasheet",
        )
    with pytest.raises(ValidationError, match="explicit primary source"):
        ProvenanceScalarSpec(
            value=40.0,
            unit="Hz",
            provenance=SpecProvenance.MANUFACTURER_PUBLISHED,
            source="unpublished_by_manufacturer",
        )

    # Somatic 4-item screen refusal (every single missing item fails closed).
    for missing in (
        "no_pacemaker_or_implant",
        "no_acute_thrombosis",
        "not_pregnant",
        "intact_contact_skin",
    ):
        incomplete = COMPLETE_SCREEN.model_copy(update={missing: False})
        assert incomplete.is_complete() is False
        with pytest.raises(ValueError, match="all four somatic"):
            incomplete.require_complete()

    # Vibration dose envelope refusals.
    with pytest.raises(ValidationError, match="0 < eav_a8_m_s2 < elv_a8_m_s2"):
        VibrationDoseEnvelopeSpec(
            weighting=VibrationWeighting.ISO_2631_WK,
            eav_a8_m_s2=1.0,
            elv_a8_m_s2=0.5,
        )
    with pytest.raises(ValidationError, match="normative EU Directive 2002/44/EC ELV"):
        VibrationDoseEnvelopeSpec(
            weighting=VibrationWeighting.ISO_2631_WK,
            eav_a8_m_s2=0.5,
            elv_a8_m_s2=ISO_2631_ELV_A8_M_S2 + 0.1,
        )
    with pytest.raises(ValidationError, match="normative EU Directive 2002/44/EC ELV"):
        VibrationDoseEnvelopeSpec(
            weighting=VibrationWeighting.ISO_5349_WH,
            eav_a8_m_s2=2.5,
            elv_a8_m_s2=ISO_5349_ELV_A8_M_S2 + 0.1,
        )
    with pytest.raises(ValidationError, match="calibration_m_s2_per_fs"):
        VibrationDoseEnvelopeSpec(
            weighting=VibrationWeighting.ISO_2631_WK,
            eav_a8_m_s2=0.5,
            elv_a8_m_s2=1.15,
            calibration_m_s2_per_fs=0.0,
        )
    ok_env = VibrationDoseEnvelopeSpec(
        weighting=VibrationWeighting.ISO_2631_WK,
        eav_a8_m_s2=0.5,
        elv_a8_m_s2=1.15,
        calibration_m_s2_per_fs=12.5,
    )
    assert ok_env.calibration_m_s2_per_fs == 12.5

    # Bone-conduction routing refusals.
    with pytest.raises(ValidationError, match="disjoint pairs"):
        BoneConductionRouteSpec(air_channels=(0, 1), bone_channels=(1, 2))
    with pytest.raises(ValidationError, match="bone_delay_ms"):
        BoneConductionRouteSpec(bone_delay_ms=25.0)
    with pytest.raises(ValidationError, match="bone_trim_db"):
        BoneConductionRouteSpec(bone_trim_db=0.5)

    # Profile model safety refusals.
    base_data = get_tactile_transducer_profile("dayton_bst_1").model_dump(by_alias=True)
    with pytest.raises(ValidationError, match="modality_id"):
        TactileTransducerProfileSpec.model_validate({**base_data, "modality_id": "optical_emitter"})
    with pytest.raises(ValidationError, match=r"\[25\.0, 80\.0\] Hz"):
        TactileTransducerProfileSpec.model_validate({**base_data, "effective_min_hz": 10.0})
    with pytest.raises(ValidationError, match="-12.0 dBFS"):
        TactileTransducerProfileSpec.model_validate({**base_data, "ceiling_dbfs": -6.0})
    with pytest.raises(ValidationError, match="passive"):
        TactileTransducerProfileSpec.model_validate({**base_data, "resonance_notch_gain_db": 3.0})
    with pytest.raises(ValidationError, match="manufacturer-published resonance"):
        TactileTransducerProfileSpec.model_validate({**base_data, "resonance_notch_hz": 95.0})

    # Request validation helper refusals and admissions.
    with pytest.raises(ValueError, match="unknown tactile transducer profile"):
        get_tactile_transducer_profile("nonexistent_shaker")
    with pytest.raises(ValueError, match="safety_scale"):
        validate_tactile_actuation_request("dayton_bst_1", COMPLETE_SCREEN, 1.2)
    with pytest.raises(ValueError, match="safety_scale"):
        validate_tactile_actuation_request("dayton_bst_1", COMPLETE_SCREEN, math.nan)
    route = BoneConductionRouteSpec(
        bone_delay_ms=1.5,
        bone_trim_db=-3.0,
        delay_certainty=LimitCertainty.EMPIRICAL_LOCAL_BOUND,
    )
    with pytest.raises(ValueError, match="air\\+bone"):
        validate_tactile_actuation_request("dayton_bst_1", COMPLETE_SCREEN, 0.8, bone_route=route)

    admitted_shokz = validate_tactile_actuation_request(
        "shokz_openrun_pro_2", COMPLETE_SCREEN, 0.75, bone_route=route
    )
    assert admitted_shokz.profile_id == "shokz_openrun_pro_2"
    admitted_dayton = validate_tactile_actuation_request("dayton_bst_1", COMPLETE_SCREEN, 0.5)
    assert admitted_dayton.profile_id == "dayton_bst_1"


def test_iso_weighting_reference_magnitudes_via_pyo3() -> None:
    """PyO3 exposes exact ISO 2631-1 W_k/W_d and ISO 5349-1 W_h reference responses."""
    wk_40 = fluctara_engine.py_iso_vibration_weighting_magnitude("iso_2631_wk", 48_000, 40.0)
    assert abs(wk_40 - 0.314) / 0.314 < 0.02
    wd_2 = fluctara_engine.py_iso_vibration_weighting_magnitude("iso_2631_wd", 48_000, 2.0)
    assert abs(wd_2 - 0.890) / 0.890 < 0.02
    wh_40 = fluctara_engine.py_iso_vibration_weighting_magnitude("iso_5349_wh", 48_000, 39.811)
    assert abs(wh_40 - 0.411) / 0.411 < 0.02
    with pytest.raises(ValueError, match="unknown vibration weighting"):
        fluctara_engine.py_iso_vibration_weighting_magnitude("invalid", 48_000, 40.0)


def test_x86_64_pyo3_equals_wasm32_zero_ulp_parity_for_tactile_shaper_and_bone_router() -> None:
    """Verify exact 0-ULP x86_64/PyO3 == wasm32 parity in real Node ESM execution."""
    node = shutil.which("node")
    assert node is not None, "node >= 18 required for x86_64 == wasm32 parity check"

    sr = 48_000
    frames = 4_096
    t = np.arange(frames, dtype=np.float64) / float(sr)
    # Multi-component tactile drive (10 Hz infrasonic, 30 Hz resonance, 50 Hz in-band, 200 Hz out)
    drive = (
        0.5 * np.sin(2.0 * np.pi * 10.0 * t)
        + 0.7 * np.sin(2.0 * np.pi * 30.0 * t)
        + 0.8 * np.sin(2.0 * np.pi * 50.0 * t)
        + 0.6 * np.sin(2.0 * np.pi * 200.0 * t)
    ).astype(np.float32)

    # PyO3 reference: Dayton BST-1 with accelerated proxy taper bounds so tapering engages cleanly.
    shaper = fluctara_engine.RustTactileProfileShaper("dayton_bst_1", sr, True, True, True, True)
    shaper.configure_dose(None, 0.00003, 0.00012)
    shaper.set_user_level(0.95)
    shaper.set_safety_scale(0.8)
    py_block1 = np.asarray(shaper.process_block(drive.tolist()), dtype=np.float32)
    shaper.set_safety_scale(0.5)
    py_block2 = np.asarray(shaper.process_block(drive.tolist()), dtype=np.float32)
    py_snap = json.loads(shaper.dose_snapshot_json())

    # Safety ceiling & taper assertions on native output.
    assert float(np.max(np.abs(py_block1))) <= TACTILE_CEILING_GAIN + 1e-6
    assert float(np.max(np.abs(py_block2))) <= TACTILE_CEILING_GAIN + 1e-6
    assert py_snap["estimated_a8_m_s2"] is None
    assert py_snap["dose_taper_gain"] < 1.0

    # PyO3 reference: Shokz bone-conduction air+bone phase router.
    air_l = (0.35 * np.sin(2.0 * np.pi * 200.0 * t)).astype(np.float32)
    air_r = (0.35 * np.sin(2.0 * np.pi * 210.0 * t)).astype(np.float32)
    bone_l = py_block1
    bone_r = py_block1
    router = fluctara_engine.RustShokzBoneConductionRouter(sr, 1.25, -3.0, True)
    router.set_safety_scale(0.75)
    py_al, py_ar, py_bl, py_br = router.process_four_channel(
        air_l.tolist(), air_r.tolist(), bone_l.tolist(), bone_r.tolist()
    )
    np.testing.assert_array_equal(np.asarray(py_al, dtype=np.float32), air_l)
    np.testing.assert_array_equal(np.asarray(py_ar, dtype=np.float32), air_r)

    payload = {
        "drive": drive.tolist(),
        "air_l": air_l.tolist(),
        "air_r": air_r.tolist(),
    }
    script = f"""
import fs from "node:fs";
import {{ pathToFileURL }} from "node:url";

const glueUrl = pathToFileURL({json.dumps(str(WASM_DIR / "fluctara_wasm.js"))}).href;
const wasmBytes = fs.readFileSync({json.dumps(str(WASM_DIR / "fluctara_wasm_bg.wasm"))});
const mod = await import(glueUrl);
await mod.default({{ module_or_path: wasmBytes }});

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const drive = new Float32Array(input.drive);
const airL = new Float32Array(input.air_l);
const airR = new Float32Array(input.air_r);

const profilesJson = mod.wasm_tactile_profiles_json();

let incompleteRefused = false;
try {{
  new mod.WasmTactileProfileShaper("dayton_bst_1", {sr}, true, true, false, true);
}} catch {{
  incompleteRefused = true;
}}

const shaper = new mod.WasmTactileProfileShaper("dayton_bst_1", {sr}, true, true, true, true);
shaper.configure_dose(undefined, 0.00003, 0.00012);
shaper.set_user_level(0.95);
shaper.set_safety_scale(0.8);
const b1 = shaper.process_block(drive);
shaper.set_safety_scale(0.5);
const b2 = shaper.process_block(drive);
const snapJson = shaper.dose_snapshot_json();
shaper.free();

const router = new mod.WasmShokzBoneConductionRouter({sr}, 1.25, -3.0, true);
router.set_safety_scale(0.75);
const four = router.process_four_channel_interleaved(airL, airR, b1, b1);
router.free();

const u32 = (arr) => Array.from(new Uint32Array(arr.buffer, arr.byteOffset, arr.length));
process.stdout.write(JSON.stringify({{
  profilesJson,
  incompleteRefused,
  b1_bits: u32(b1),
  b2_bits: u32(b2),
  snap: JSON.parse(snapJson),
  four_bits: u32(four),
}}));
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=True,
        timeout=120,
    )
    wasm_out = json.loads(proc.stdout)
    assert wasm_out["incompleteRefused"] is True
    assert json.loads(wasm_out["profilesJson"]) == json.loads(
        fluctara_engine.py_list_tactile_profiles_json()
    )

    # Exact 0-ULP IEEE-754 bit equality for both shaper blocks!
    np.testing.assert_array_equal(
        np.asarray(wasm_out["b1_bits"], dtype=np.uint32),
        py_block1.view(np.uint32),
    )
    np.testing.assert_array_equal(
        np.asarray(wasm_out["b2_bits"], dtype=np.uint32),
        py_block2.view(np.uint32),
    )
    assert wasm_out["snap"] == py_snap

    # Exact 0-ULP IEEE-754 bit equality for all 4 air+bone channels!
    py_interleaved = np.empty(frames * 4, dtype=np.float32)
    py_interleaved[0::4] = np.asarray(py_al, dtype=np.float32)
    py_interleaved[1::4] = np.asarray(py_ar, dtype=np.float32)
    py_interleaved[2::4] = np.asarray(py_bl, dtype=np.float32)
    py_interleaved[3::4] = np.asarray(py_br, dtype=np.float32)
    np.testing.assert_array_equal(
        np.asarray(wasm_out["four_bits"], dtype=np.uint32),
        py_interleaved.view(np.uint32),
    )
