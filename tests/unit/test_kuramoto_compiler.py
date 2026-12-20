# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for KuramotoProtocolCompiler and CompiledKuramotoBridge
"""Verify compilation provenance, mathematical bounds, symmetry rules, and parity."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import fluctara.scpn.bridge as bridge_module
from fluctara.contracts.calibration_passport import (
    BreathResonanceComponent,
    BreathResonanceProvenance,
    CalibrationComponents,
    CalibrationPassportInput,
    HearingComponent,
    HearingThreshold,
    IafComponent,
    IafProvenance,
)
from fluctara.db.models import Base
from fluctara.personalization.calibration_passport import CalibrationPassportService
from fluctara.privacy.registry import notice_version_for
from fluctara.privacy.rights import RightsJobStore
from fluctara.scpn.bridge import CompiledKuramotoBridge
from fluctara.scpn.kuramoto_compiler import (
    COMPILED_KURAMOTO_MODEL_NAME,
    COMPILED_KURAMOTO_MODEL_VERSION,
    COMPILED_KURAMOTO_SCHEMA_V1,
    CONNECTOME_PRIOR_V1_SHA256,
    FREQUENCY_RECIPE_V1,
    AccountCalibrationSnapshot,
    CalibrationInput,
    CompiledKuramotoArtifact,
    CompiledKuramotoRefusalError,
    CustomStructuralPrior,
    EmpiricalConnectivitySummary,
    EstimatorLiteral,
    KuramotoProtocolCompiler,
    ServerCalibrationAttestation,
    compute_program_sha256,
    load_connectome_prior_v1,
    parse_seed_decimal,
    register_calibration_passport_loader,
    resolve_account_calibration,
    resolve_seed_value,
    verify_program_sha256,
)
from fluctara.scpn.kuramoto_reference import ReferenceCompiledKuramotoV1


def test_connectome_prior_v1_integrity_and_illustrative_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify the committed 16-parcel connectome prior checksum, citations, and refusal branches."""
    doc = load_connectome_prior_v1()
    assert doc["illustrative"] is True
    assert doc["provenance_kind"] == "literature_anchored_illustrative_prior"
    assert len(doc["nodes"]) == 16
    assert len(doc["citations"]) >= 4

    import fluctara.scpn.kuramoto_compiler as compiler_mod

    monkeypatch.setattr(compiler_mod, "CONNECTOME_PRIOR_V1_SHA256", "0" * 64)
    with pytest.raises(CompiledKuramotoRefusalError, match="checksum verification failed"):
        load_connectome_prior_v1()
    monkeypatch.undo()

    # Corrupting or omitting a custom prior path refuses cleanly.
    with pytest.raises(CompiledKuramotoRefusalError, match="unavailable"):
        load_connectome_prior_v1(tmp_path / "absent.json")

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{broken", encoding="utf-8")
    with pytest.raises(CompiledKuramotoRefusalError, match="malformed"):
        load_connectome_prior_v1(bad_json)

    wrong_schema = tmp_path / "wrong_schema.json"
    wrong_schema.write_text(json.dumps({"schema": "other.v0"}), encoding="utf-8")
    with pytest.raises(CompiledKuramotoRefusalError, match="schema version"):
        load_connectome_prior_v1(wrong_schema)

    assert len(CONNECTOME_PRIOR_V1_SHA256) == 64


def test_calibration_flags_and_klimesch_frequency_anchors(tmp_path: Path) -> None:
    """Typed anchors emit calibrated=False; server-attested anchors emit calibrated=True."""
    default_art = KuramotoProtocolCompiler.compile(seed=11)
    assert default_art.calibrated is False
    assert default_art.payload["passport_sha256"] is None
    assert default_art.payload["iaf_source_record_id"] is None
    assert default_art.payload["breath_resonance_source_record_id"] is None
    assert default_art.illustrative is True
    assert default_art.payload["frequency_recipe"] == FREQUENCY_RECIPE_V1
    assert default_art.payload["model_name"] == COMPILED_KURAMOTO_MODEL_NAME
    assert default_art.payload["model_version"] == COMPILED_KURAMOTO_MODEL_VERSION
    assert default_art.payload["schema"] == COMPILED_KURAMOTO_SCHEMA_V1
    assert verify_program_sha256(default_art.payload) is True

    # Typed numbers without server attestation never set calibrated=True.
    typed_cal = CalibrationInput(iaf_hz=10.4, respiratory_resonance_hz=0.10)
    assert KuramotoProtocolCompiler.compile(calibration=typed_cal).calibrated is False

    # Attestation with population_estimate provenance or missing respiratory anchor stays False.
    non_measured_att = ServerCalibrationAttestation(
        passport_sha256="a" * 64,
        iaf_provenance="population_estimate",
        iaf_source_record_id="iaf.est.1",
        breath_resonance_provenance="measured_hrv_sweep",
        breath_resonance_source_record_id="hrv.sweep.1",
    )
    partial_cal = CalibrationInput(
        iaf_hz=10.4,
        respiratory_resonance_hz=0.10,
        attestation=non_measured_att,
    )
    assert KuramotoProtocolCompiler.compile(calibration=partial_cal).calibrated is False

    valid_att = ServerCalibrationAttestation(
        passport_sha256="b" * 64,
        iaf_provenance="measured_eeg",
        iaf_source_record_id="eeg.iaf.42",
        breath_resonance_provenance="measured_hrv_sweep",
        breath_resonance_source_record_id="hrv.sweep.7",
    )
    measured_cal = CalibrationInput(
        iaf_hz=10.6,
        smr_hz=13.8,
        gamma_hz=40.0,
        respiratory_resonance_hz=0.045,
        resting_heart_rate_hz=1.05,
        left_ear_sl_gain=1.15,
        right_ear_sl_gain=0.92,
        cluster_focus_hz=42.0,
        attestation=valid_att,
    )
    cal_art = KuramotoProtocolCompiler.compile(calibration=measured_cal, seed=11)
    assert cal_art.calibrated is True
    assert cal_art.payload["passport_sha256"] == "b" * 64
    assert cal_art.payload["iaf_source_record_id"] == "eeg.iaf.42"
    assert cal_art.payload["breath_resonance_source_record_id"] == "hrv.sweep.7"
    assert cal_art.program_sha256 != default_art.program_sha256
    links = cal_art.payload["stimulus_links"]
    assert links[0]["gain_rad_s"] > links[1]["gain_rad_s"]

    # Invalid attestation digests or empty record IDs fail closed.
    with pytest.raises(CompiledKuramotoRefusalError, match="passport_sha256"):
        KuramotoProtocolCompiler.compile(
            calibration=CalibrationInput(
                iaf_hz=10.0,
                respiratory_resonance_hz=0.10,
                attestation=ServerCalibrationAttestation(
                    passport_sha256="bad",
                    iaf_provenance="measured_eeg",
                    iaf_source_record_id="r1",
                    breath_resonance_provenance="measured_hrv_sweep",
                    breath_resonance_source_record_id="r2",
                ),
            )
        )
    with pytest.raises(CompiledKuramotoRefusalError, match="iaf_source_record_id"):
        KuramotoProtocolCompiler.compile(
            calibration=CalibrationInput(
                iaf_hz=10.0,
                respiratory_resonance_hz=0.10,
                attestation=ServerCalibrationAttestation(
                    passport_sha256="c" * 64,
                    iaf_provenance="measured_eeg",
                    iaf_source_record_id="   ",
                    breath_resonance_provenance="measured_hrv_sweep",
                    breath_resonance_source_record_id="r2",
                ),
            )
        )

    # Real CalibrationPassportService + PUR-PERSONALISE USE gate binding.
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    rights = RightsJobStore(str(tmp_path / "rights.db"))
    now = datetime(2026, 11, 19, 8, 30, tzinfo=UTC)
    try:
        with sessionmaker(bind=engine)() as db:
            service = CalibrationPassportService(db)
            # Bilateral hearing thresholds: left -54 dBFS vs right -60 dBFS -> left > 1 > right.
            service.record(
                "alice",
                CalibrationPassportInput(
                    idempotency_key="hear.1",
                    expected_revision=0,
                    components=CalibrationComponents(
                        hearing=HearingComponent(
                            output_device_label="studio headphones",
                            thresholds=[
                                HearingThreshold(
                                    ear="left", frequency_hz=1000.0, threshold_dbfs=-54.0
                                ),
                                HearingThreshold(
                                    ear="right", frequency_hz=1000.0, threshold_dbfs=-60.0
                                ),
                            ],
                            measured_at=now,
                        )
                    ),
                ),
                display_profile_exists=lambda _pid: False,
                now=now,
            )
            passport = service.record_measured(
                "alice",
                iaf=IafComponent(
                    iaf_hz=10.6,
                    provenance=IafProvenance.MEASURED_EEG,
                    measured_at=now,
                    source_record_id="eeg.iaf.101",
                ),
                breath_resonance=BreathResonanceComponent(
                    frequency_hz=0.095,
                    provenance=BreathResonanceProvenance.MEASURED_HRV_SWEEP,
                    measured_at=now,
                    source_record_id="hrv.sweep.202",
                ),
                now=now,
            )

            # Without PUR-PERSONALISE grant, stored passport is NOT read or attested.
            unconsented = resolve_account_calibration("alice", db=db, rights_store=rights)
            assert unconsented.attestation is None
            assert unconsented.iaf_hz is None

            # Personalisation alone permits hearing gains but neither measured frequency.
            rights.record_grant(
                "alice",
                "PUR-PERSONALISE",
                notice_version_for("PUR-PERSONALISE"),
                granted=True,
                decision_code="user.choice",
                policy_region="ch",
                decision_source="user.explicit_choice",
                expires_at="2027-11-19T00:00:00+00:00",
            )
            hearing_only = resolve_account_calibration("alice", db=db, rights_store=rights)
            assert hearing_only.iaf_hz is None
            assert hearing_only.respiratory_resonance_hz is None
            assert hearing_only.attestation is None
            assert hearing_only.left_ear_sl_gain > 1.0 > hearing_only.right_ear_sl_gain
            rights.record_grant(
                "alice",
                "PUR-BIOMETRIC",
                notice_version_for("PUR-BIOMETRIC"),
                granted=True,
                decision_code="user.choice",
            )
            consented = resolve_account_calibration("alice", db=db, rights_store=rights)
            assert consented.attestation is not None
            assert consented.attestation.passport_sha256 == passport.passport_sha256
            assert consented.iaf_hz == pytest.approx(10.6)
            assert consented.respiratory_resonance_hz == pytest.approx(0.095)
            assert consented.left_ear_sl_gain > 1.0 > consented.right_ear_sl_gain

            # Matching typed anchor preserves attestation; differing typed anchor detaches it.
            same_iaf = resolve_account_calibration("alice", db=db, rights_store=rights, iaf_hz=10.6)
            assert same_iaf.attestation is not None
            overridden_iaf = resolve_account_calibration(
                "alice", db=db, rights_store=rights, iaf_hz=9.2
            )
            assert overridden_iaf.iaf_hz == pytest.approx(9.2)
            assert overridden_iaf.attestation is None

            # Account with no passport revision returns clean defaults.
            rights.record_grant(
                "bob",
                "PUR-PERSONALISE",
                notice_version_for("PUR-PERSONALISE"),
                granted=True,
                decision_code="user.choice",
                policy_region="ch",
                decision_source="user.explicit_choice",
                expires_at="2027-11-19T00:00:00+00:00",
            )
            bob_cal = resolve_account_calibration("bob", db=db, rights_store=rights)
            assert bob_cal.attestation is None

            # Unilateral hearing threshold leaves ear gains at 1.0.
            service.record(
                "bob",
                CalibrationPassportInput(
                    idempotency_key="bob.hear.1",
                    expected_revision=0,
                    components=CalibrationComponents(
                        hearing=HearingComponent(
                            output_device_label="mono",
                            thresholds=[
                                HearingThreshold(
                                    ear="left", frequency_hz=1000.0, threshold_dbfs=-50.0
                                )
                            ],
                            measured_at=now,
                        )
                    ),
                ),
                display_profile_exists=lambda _pid: False,
                now=now,
            )
            bob_uni = resolve_account_calibration("bob", db=db, rights_store=rights)
            assert (bob_uni.left_ear_sl_gain, bob_uni.right_ear_sl_gain) == (1.0, 1.0)
    finally:
        rights.close()

    # Custom loader registration and reset.
    register_calibration_passport_loader(
        lambda uid: AccountCalibrationSnapshot(
            passport_sha256="d" * 64,
            iaf_hz=9.8,
            iaf_provenance="measured_eeg",
            iaf_source_record_id=f"{uid}.iaf",
            breath_resonance_hz=0.10,
            breath_resonance_provenance="measured_hrv_sweep",
            breath_resonance_source_record_id=f"{uid}.hrv",
        )
    )
    try:
        with closing(RightsJobStore(str(tmp_path / "hook.db"))) as hook_rights:
            for purpose in ("PUR-PERSONALISE", "PUR-BIOMETRIC"):
                hook_rights.record_grant(
                    "hook-user",
                    purpose,
                    notice_version_for(purpose),
                    granted=True,
                    decision_code="user.choice",
                )
            hook_cal = resolve_account_calibration("hook-user", rights_store=hook_rights)
        assert hook_cal.attestation is not None
        assert hook_cal.attestation.iaf_source_record_id == "hook-user.iaf"
    finally:
        register_calibration_passport_loader(None)

    # Lossless uint64 seed_decimal parsing and agreement checks.
    assert parse_seed_decimal("18446744073709551615") == (1 << 64) - 1
    assert resolve_seed_value(42, "18446744073709551615", seed_explicit=False) == (1 << 64) - 1
    assert resolve_seed_value(99, "99", seed_explicit=True) == 99
    with pytest.raises(CompiledKuramotoRefusalError, match="seed_decimal"):
        parse_seed_decimal("18446744073709551616")
    with pytest.raises(CompiledKuramotoRefusalError, match="seed_decimal"):
        parse_seed_decimal("-5")
    with pytest.raises(CompiledKuramotoRefusalError, match="must agree"):
        resolve_seed_value(7, "8", seed_explicit=True)

    # Tampering with payload invalidates program_sha256.
    tampered = dict(cal_art.payload)
    tampered["seed"] = 999
    assert verify_program_sha256(tampered) is False
    assert verify_program_sha256({"program_sha256": "short"}) is False
    assert compute_program_sha256(cal_art.payload) == cal_art.program_sha256


def test_undirected_wpli_enforces_symmetry_while_psi_allows_directed_coupling() -> None:
    """Undirected wPLI/iCOH require symmetric matrices; PSI permits asymmetric directed flow."""
    custom = CustomStructuralPrior(
        node_names=("a1_left", "a1_right", "v1"),
        band_anchors=("alpha", "alpha", "gamma"),
        prc_kinds=("type_ii", "type_ii", "type_i"),
        weights=(
            (0.0, 0.4, 0.2),
            (0.4, 0.0, 0.2),
            (0.2, 0.2, 0.0),
        ),
        delays_s=(
            (0.0, 0.008, 0.012),
            (0.008, 0.0, 0.012),
            (0.012, 0.012, 0.0),
        ),
        illustrative=False,
    )
    asym_weights = (
        (0.0, 0.8, 0.1),
        (0.2, 0.0, 0.1),
        (0.1, 0.1, 0.0),
    )
    undirected_estimators: tuple[EstimatorLiteral, ...] = ("wpli", "icoh")
    for undirected in undirected_estimators:
        with pytest.raises(CompiledKuramotoRefusalError, match="symmetric connectivity matrix"):
            KuramotoProtocolCompiler.compile(
                custom_prior=custom,
                empirical_summary=EmpiricalConnectivitySummary(
                    estimator=undirected,
                    weights=asym_weights,
                    effective_samples=120.0,
                ),
            )

    sym_weights = (
        (0.0, 0.75, 0.30),
        (0.75, 0.0, 0.30),
        (0.30, 0.30, 0.0),
    )
    sym_art = KuramotoProtocolCompiler.compile(
        custom_prior=custom,
        empirical_summary=EmpiricalConnectivitySummary(
            estimator="wpli",
            weights=sym_weights,
            effective_samples=120.0,
        ),
    )
    assert sym_art.illustrative is False
    edge_map = {(e["src"], e["dst"]): e["coupling_rad_s"] for e in sym_art.payload["edges"]}
    assert edge_map[(0, 1)] == pytest.approx(edge_map[(1, 0)])

    psi_weights = (
        (0.0, 0.85, -0.40),
        (-0.85, 0.0, 0.50),
        (0.40, -0.50, 0.0),
    )
    psi_art = KuramotoProtocolCompiler.compile(
        custom_prior=custom,
        empirical_summary=EmpiricalConnectivitySummary(
            estimator="psi",
            weights=psi_weights,
            effective_samples=180.0,
        ),
    )
    psi_map = {(e["src"], e["dst"]): e["coupling_rad_s"] for e in psi_art.payload["edges"]}
    assert psi_map[(1, 0)] > psi_map[(0, 1)]


def test_cluster_desynchronisation_and_non_clinical_claims_firewall() -> None:
    """Staggered cluster_desynchronisation reduces R_cluster without clinical claims."""
    custom = CustomStructuralPrior(
        node_names=("c0", "c1", "c2", "c3"),
        band_anchors=("cluster", "cluster", "cluster", "cluster"),
        prc_kinds=("type_ii", "type_ii", "type_ii", "type_ii"),
        weights=(
            (0.0, 3.0, 3.0, 3.0),
            (3.0, 0.0, 3.0, 3.0),
            (3.0, 3.0, 0.0, 3.0),
            (3.0, 3.0, 3.0, 0.0),
        ),
        delays_s=((0.0,) * 4,) * 4,
    )
    art = KuramotoProtocolCompiler.compile(
        objective="cluster_desynchronisation",
        dt_s=0.002,
        structural_gain=1.0,
        stimulus_drive=1.0,
        stimulus_gain_rad_s=28.0,
        noise_sigma=0.10,
        plasticity_eta=2.5,
        plasticity_decay=0.4,
        custom_prior=custom,
        target_indices=[0, 1, 2, 3],
        cluster_indices=[0, 1, 2, 3],
        calibration=CalibrationInput(cluster_focus_hz=12.0),
    )
    serialised = art.to_json().lower()
    for banned in ("tinnitus", "cure", "relief", "treatment"):
        assert banned not in serialised

    default_cluster = KuramotoProtocolCompiler.compile(objective="cluster_desynchronisation")
    assert default_cluster.payload["plasticity_enabled"] is True

    ref = ReferenceCompiledKuramotoV1(art.payload)
    before = ref.snapshot()
    assert before["r_cluster"] > 0.99
    assert before["mean_coupling_k"] == pytest.approx(3.0)
    after = ref.step(800)
    assert after["r_cluster"] < 0.25
    assert after["mean_coupling_k"] < 0.50


def test_compiler_and_reference_refusals_cover_boundary_conditions() -> None:
    """Malformed, boolean, non-finite, or out-of-range inputs raise CompiledKuramotoRefusalError."""
    # The refusals below pass values outside the typed signatures on purpose, so those
    # constructors and the compiler are called through untyped views.
    compile_untyped: Callable[..., object] = KuramotoProtocolCompiler.compile
    prior_untyped: Callable[..., CustomStructuralPrior] = CustomStructuralPrior
    summary_untyped: Callable[..., EmpiricalConnectivitySummary] = EmpiricalConnectivitySummary
    with pytest.raises(CompiledKuramotoRefusalError, match="objective"):
        compile_untyped(objective="unknown")
    with pytest.raises(CompiledKuramotoRefusalError, match="dt_s must be within"):
        KuramotoProtocolCompiler.compile(dt_s=0.5)
    with pytest.raises(CompiledKuramotoRefusalError, match="dt_s must be a finite number"):
        KuramotoProtocolCompiler.compile(dt_s=True)
    with pytest.raises(CompiledKuramotoRefusalError, match="finite number"):
        KuramotoProtocolCompiler.compile(dt_s=10**400)
    with pytest.raises(CompiledKuramotoRefusalError, match="finite number"):
        KuramotoProtocolCompiler.compile(noise_sigma=float("nan"))
    with pytest.raises(CompiledKuramotoRefusalError, match="seed must be a non-negative integer"):
        KuramotoProtocolCompiler.compile(seed=-1)
    with pytest.raises(CompiledKuramotoRefusalError, match="metastability_window"):
        KuramotoProtocolCompiler.compile(metastability_window=1)
    with pytest.raises(CompiledKuramotoRefusalError, match="delay ring capacity"):
        KuramotoProtocolCompiler.compile(dt_s=1.0e-5, axon_velocity_m_s=1.0)
    with pytest.raises(CompiledKuramotoRefusalError, match="target_indices"):
        KuramotoProtocolCompiler.compile(target_indices=[])
    with pytest.raises(CompiledKuramotoRefusalError, match="cluster_indices"):
        KuramotoProtocolCompiler.compile(cluster_indices=list(range(20)))
    with pytest.raises(CompiledKuramotoRefusalError, match="cluster_indices length exceeds"):
        KuramotoProtocolCompiler.compile(cluster_indices=[0] * 20)

    # Custom prior refusals.
    with pytest.raises(CompiledKuramotoRefusalError, match="between 2 and 64"):
        KuramotoProtocolCompiler.compile(
            custom_prior=CustomStructuralPrior(
                ["only_one"], ["alpha"], ["type_i"], [[0.0]], [[0.0]]
            )
        )
    with pytest.raises(CompiledKuramotoRefusalError, match="non-empty labels"):
        KuramotoProtocolCompiler.compile(
            custom_prior=CustomStructuralPrior(
                ["", "b"],
                ["alpha", "alpha"],
                ["type_i", "type_i"],
                [[0.0, 0.0], [0.0, 0.0]],
                [[0.0, 0.0], [0.0, 0.0]],
            )
        )
    with pytest.raises(CompiledKuramotoRefusalError, match="match node_names length"):
        KuramotoProtocolCompiler.compile(
            custom_prior=CustomStructuralPrior(
                ["a", "b"],
                ["alpha"],
                ["type_i", "type_i"],
                [[0.0, 0.0], [0.0, 0.0]],
                [[0.0, 0.0], [0.0, 0.0]],
            )
        )
    with pytest.raises(CompiledKuramotoRefusalError, match="unsupported band_anchor"):
        KuramotoProtocolCompiler.compile(
            custom_prior=CustomStructuralPrior(
                ["a", "b"],
                ["invalid", "alpha"],
                ["type_i", "type_i"],
                [[0.0, 0.0], [0.0, 0.0]],
                [[0.0, 0.0], [0.0, 0.0]],
            )
        )
    with pytest.raises(CompiledKuramotoRefusalError, match="prc_kinds"):
        KuramotoProtocolCompiler.compile(
            custom_prior=prior_untyped(
                ["a", "b"],
                ["alpha", "alpha"],
                ["bad", "type_i"],
                [[0.0, 0.0], [0.0, 0.0]],
                [[0.0, 0.0], [0.0, 0.0]],
            )
        )
    with pytest.raises(CompiledKuramotoRefusalError, match="shape n x n"):
        KuramotoProtocolCompiler.compile(
            custom_prior=CustomStructuralPrior(
                ["a", "b"],
                ["alpha", "alpha"],
                ["type_i", "type_i"],
                [[0.0]],
                [[0.0, 0.0], [0.0, 0.0]],
            )
        )
    with pytest.raises(CompiledKuramotoRefusalError, match="shape n x n"):
        KuramotoProtocolCompiler.compile(
            custom_prior=CustomStructuralPrior(
                ["a", "b"],
                ["alpha", "alpha"],
                ["type_i", "type_i"],
                [[0.0], [0.0, 0.0]],
                [[0.0, 0.0], [0.0, 0.0]],
            )
        )
    with pytest.raises(CompiledKuramotoRefusalError, match="diagonal weights must be zero"):
        KuramotoProtocolCompiler.compile(
            custom_prior=CustomStructuralPrior(
                ["a", "b"],
                ["alpha", "alpha"],
                ["type_i", "type_i"],
                [[1.0, 0.0], [0.0, 0.0]],
                [[0.0, 0.0], [0.0, 0.0]],
            )
        )

    # Empirical summary refusals.
    with pytest.raises(CompiledKuramotoRefusalError, match="estimator"):
        KuramotoProtocolCompiler.compile(
            empirical_summary=summary_untyped("bad", [[0.0] * 16] * 16, 10.0)
        )
    with pytest.raises(CompiledKuramotoRefusalError, match="shape n x n"):
        KuramotoProtocolCompiler.compile(
            empirical_summary=EmpiricalConnectivitySummary("wpli", [[0.0]], 10.0)
        )
    diag_emp = [[1.0 if i == j else 0.0 for j in range(16)] for i in range(16)]
    with pytest.raises(CompiledKuramotoRefusalError, match="empirical diagonal"):
        KuramotoProtocolCompiler.compile(
            empirical_summary=EmpiricalConnectivitySummary("wpli", diag_emp, 10.0)
        )

    # Reference solver refusals & wrap_tau negative angle handling.
    with pytest.raises(CompiledKuramotoRefusalError, match="schema"):
        ReferenceCompiledKuramotoV1({"schema": "bad"})
    art = KuramotoProtocolCompiler.compile(phase_frustration_rad=-0.4)
    tampered = dict(art.payload, seed=777)
    with pytest.raises(CompiledKuramotoRefusalError, match="program_sha256"):
        ReferenceCompiledKuramotoV1(tampered)

    ref = ReferenceCompiledKuramotoV1(art.payload)
    with pytest.raises(CompiledKuramotoRefusalError, match="n_steps"):
        ref.step(0)
    ref.set_observations([(0, -1.25, math.tau * 10.0, 0.85, 0.015)])
    snap = ref.step(5)
    assert snap["active_observations"] == 1
    assert snap["metastability"] >= 0.0
    ref.reset()
    assert ref.snapshot()["step_count"] == 0


def test_compiled_kuramoto_bridge_rust_and_python_reference_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify native Rust <-> pure-Python reference trajectory agreement and fallback guards."""
    art = KuramotoProtocolCompiler.compile(
        dt_s=0.001,
        seed=424242,
        noise_sigma=0.25,
        axon_velocity_m_s=7.5,
    )
    py_ref = ReferenceCompiledKuramotoV1(art.payload)
    py_ref.set_observations([(0, 0.6, math.tau * 10.0, 0.9, 0.010)])
    py_snap = py_ref.step(100)

    if bridge_module._HAS_RUST and bridge_module._RustCompiledKuramoto is not None:
        bridge = CompiledKuramotoBridge(art)
        assert bridge.has_rust is True
        assert bridge.backend_name == "rust-compiled-kuramoto-v1"
        assert bridge.artifact == art
        bridge.set_observations([(0, 0.6, math.tau * 10.0, 0.9, 0.010)])
        rust_snap = bridge.step(100)
        for th_r, th_p in zip(rust_snap["theta"], py_snap["theta"], strict=True):
            assert abs(th_r - th_p) < 1.0e-12
        assert abs(rust_snap["r_global"] - py_snap["r_global"]) < 1.0e-12
        assert abs(rust_snap["metastability"] - py_snap["metastability"]) < 1.0e-12
        sec = bridge.evaluate_sec(0.01)
        assert 0.0 <= sec.coherence_score <= 1.0
        mapping = bridge.audio_mapping()
        assert 0.5 <= mapping["beat_hz"] <= 80.0
        with pytest.raises(CompiledKuramotoRefusalError, match="obs_idx"):
            bridge.set_observations([(99, 0.0, 1.0, 0.5, 0.0)])
        with pytest.raises(ValueError, match="between 1 and 100000"):
            bridge.step(100_001)
        bridge.reset()
        assert bridge.step_count == 0

    # Test pure-Python fallback path when _HAS_RUST is False.
    monkeypatch.setattr(bridge_module, "_HAS_RUST", False)
    py_bridge = CompiledKuramotoBridge(art)
    assert py_bridge.has_rust is False
    assert py_bridge.backend_name == "python-reference-compiled-kuramoto-v1"
    py_bridge.set_observations([(0, 0.6, math.tau * 10.0, 0.9, 0.010)])
    fallback_snap = py_bridge.step(100)
    assert fallback_snap["theta"] == pytest.approx(py_snap["theta"], abs=1.0e-15)
    assert py_bridge.r_global == pytest.approx(py_snap["r_global"], abs=1.0e-15)
    assert 0.5 <= py_bridge.audio_mapping()["beat_hz"] <= 80.0
    with pytest.raises(RuntimeError, match="16-node Rust engine"):
        py_bridge.evaluate_sec(0.01)
    py_bridge.reset()
    assert py_bridge.step_count == 0

    # Test fail-closed guard when _HAS_RUST is True but _RustCompiledKuramoto is absent.
    monkeypatch.setattr(bridge_module, "_HAS_RUST", True)
    monkeypatch.setattr(bridge_module, "_RustCompiledKuramoto", None)
    with pytest.raises(RuntimeError, match="RustCompiledKuramoto unavailable"):
        CompiledKuramotoBridge(art)

    # Tampered artifact refuses before instantiation.
    bad_art = CompiledKuramotoArtifact(
        payload=dict(art.payload, seed=1),
        program_sha256=art.program_sha256,
        calibrated=False,
        illustrative=True,
    )
    with pytest.raises(CompiledKuramotoRefusalError, match="program_sha256"):
        CompiledKuramotoBridge(bad_art)


def test_compiled_program_emits_and_validates_named_oscillator_roles() -> None:
    """Default 16-node connectome tags theta, gamma, and respiratory roles; invalid roles refuse."""
    art = KuramotoProtocolCompiler.compile()
    roles = art.payload["node_roles"]
    assert len(roles) == 16
    assert roles[2] == "gamma"
    assert roles[6] == "theta"
    assert roles[15] == "respiratory"
    assert roles[1] is None
    assert roles[3] is None

    ref = ReferenceCompiledKuramotoV1(art.payload)
    assert ref.node_index_for_role("theta") == 6
    assert ref.node_index_for_role("respiratory") == 15
    assert ref.node_index_for_role("gamma") == 2
    assert ref.node_index_for_role("slow_oscillation") is None

    # Custom prior without node_roles stays untagged (empty list).
    untagged = KuramotoProtocolCompiler.compile(
        custom_prior=CustomStructuralPrior(
            node_names=("n0", "n1"),
            band_anchors=("theta", "gamma"),
            prc_kinds=("type_ii", "type_ii"),
            weights=((0.0, 0.5), (0.5, 0.0)),
            delays_s=((0.0, 0.004), (0.004, 0.0)),
        )
    )
    assert untagged.payload["node_roles"] == []
    assert ReferenceCompiledKuramotoV1(untagged.payload).node_index_for_role("theta") is None

    # Custom prior with explicit valid node_roles (including None auxiliary nodes) preserves them.
    tagged = KuramotoProtocolCompiler.compile(
        custom_prior=CustomStructuralPrior(
            node_names=("n0", "n_aux", "n1"),
            band_anchors=("theta", "alpha", "respiratory"),
            prc_kinds=("type_ii", "type_i", "type_i"),
            weights=((0.0, 0.2, 0.5), (0.2, 0.0, 0.2), (0.5, 0.2, 0.0)),
            delays_s=((0.0, 0.004, 0.004), (0.004, 0.0, 0.004), (0.004, 0.004, 0.0)),
            node_roles=("theta", None, "respiratory"),
        )
    )
    assert tagged.payload["node_roles"] == ["theta", None, "respiratory"]
    ref_tagged = ReferenceCompiledKuramotoV1(tagged.payload)
    assert ref_tagged.node_index_for_role("theta") == 0
    assert ref_tagged.node_index_for_role("respiratory") == 2

    # Invalid node_roles length, unknown label, and duplicate roles are refused.
    with pytest.raises(CompiledKuramotoRefusalError, match="node_roles length"):
        KuramotoProtocolCompiler.compile(
            custom_prior=CustomStructuralPrior(
                ("n0", "n1"),
                ("theta", "gamma"),
                ("type_ii", "type_ii"),
                ((0.0, 0.0), (0.0, 0.0)),
                ((0.0, 0.0), (0.0, 0.0)),
                node_roles=("theta",),
            )
        )
    # An unknown role breaks the prior's typed signature on purpose, so it is built untyped.
    prior_untyped: Callable[..., CustomStructuralPrior] = CustomStructuralPrior
    with pytest.raises(CompiledKuramotoRefusalError, match="unsupported oscillator role"):
        KuramotoProtocolCompiler.compile(
            custom_prior=prior_untyped(
                ("n0", "n1"),
                ("theta", "gamma"),
                ("type_ii", "type_ii"),
                ((0.0, 0.0), (0.0, 0.0)),
                ((0.0, 0.0), (0.0, 0.0)),
                node_roles=("alpha_unknown", None),
            )
        )
    with pytest.raises(CompiledKuramotoRefusalError, match="same role to multiple"):
        KuramotoProtocolCompiler.compile(
            custom_prior=CustomStructuralPrior(
                ("n0", "n1"),
                ("theta", "theta"),
                ("type_ii", "type_ii"),
                ((0.0, 0.0), (0.0, 0.0)),
                ((0.0, 0.0), (0.0, 0.0)),
                node_roles=("theta", "theta"),
            )
        )


def test_calibration_choice_scope_and_manual_breathing(tmp_path: Path) -> None:
    """Filter a legacy manual IAF without discarding an independent breathing preference."""
    from fluctara.scpn.calibration_access import CompileChoices
    from fluctara.scpn.consent import ProgrammeWithdrawn
    from fluctara.scpn.kuramoto_compiler import load_authorized_calibration_snapshot

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with (
        closing(RightsJobStore(str(tmp_path / "manual.db"))) as rights,
        sessionmaker(bind=engine)() as db,
    ):
        choices = CompileChoices("alice", rights)
        with pytest.raises(ValueError, match="same account"):
            resolve_account_calibration("bob", choices=choices)
        with pytest.raises(ProgrammeWithdrawn):
            resolve_account_calibration("alice", rights_store=rights, iaf_hz=10.6)
        rights.record_grant(
            "alice",
            "PUR-PERSONALISE",
            notice_version_for("PUR-PERSONALISE"),
            granted=True,
            decision_code="user.choice",
        )
        now = datetime(2026, 1, 1, tzinfo=UTC)
        CalibrationPassportService(db).record(
            "alice",
            CalibrationPassportInput(
                idempotency_key="manual.legacy",
                expected_revision=0,
                components=CalibrationComponents(
                    iaf=IafComponent(
                        iaf_hz=9.5, provenance=IafProvenance.USER_ENTERED, measured_at=now
                    ),
                    breath_resonance=BreathResonanceComponent(
                        frequency_hz=0.08,
                        provenance=BreathResonanceProvenance.USER_ENTERED,
                        measured_at=now,
                    ),
                ),
            ),
            display_profile_exists=lambda _: False,
            now=now,
        )
        snap = load_authorized_calibration_snapshot("alice", db=db, rights_store=rights)
        assert snap is not None and snap.passport_sha256 is None
        assert snap.iaf_hz is None and snap.iaf_provenance is None
        assert snap.breath_resonance_hz == 0.08
        assert snap.breath_resonance_provenance == "user_entered"
