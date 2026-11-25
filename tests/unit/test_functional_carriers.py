# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for functional carriers, mastering, and acoustic dose
"""Verify Rust/Python parity, claim-policy firewall, and IEC 61672-1 dose metering."""

from __future__ import annotations

import math
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import numpy as np
import pytest

from fluctara.audio.functional_carriers import (
    DEFAULT_CEILING_DBTP,
    DEFAULT_TARGET_LUFS,
    EIGHT_HOUR_SECONDS,
    TUNING_PROFILES,
    AcousticDoseTracker,
    TuningName,
    VoicingName,
    assert_non_clinical_carrier_claim,
    functional_carrier_catalogue,
    generate_harmonic_triad,
    generate_velvet_pink_carrier,
    normalise_lufs_dbtp,
    project_acoustic_dose,
)
from fluctara.billing.listening_store import ListeningStore
from fluctara.claims.contracts import ClaimEvidenceStage, ClaimIntendedUse, ClaimOrigin
from fluctara.claims.policy import ClaimPolicyViolation
from fluctara.platform.membership import Tier


def test_claim_firewall_governs_all_tunings_and_blocks_clinical_promotion() -> None:
    catalogue = functional_carrier_catalogue()
    assert catalogue["schema_version"] == "fluctara.functional-carriers.v1"
    stages = {item["profile_id"]: item["claim_stage"] for item in catalogue["tunings"]}
    assert stages == {
        "standard_440": "exploratory",
        "verdi_432": "cultural",
        "cosmic_octave_136_10": "cultural",
        "schumann_harmonic_7_83": "exploratory",
        "golden_lattice_phi": "cultural",
    }
    assert catalogue["velvet_pink"]["claim_stage"] == "exploratory"

    with pytest.raises(ClaimPolicyViolation):
        assert_non_clinical_carrier_claim(
            ClaimOrigin.CULTURAL_RECORD,
            ClaimIntendedUse.HEALTH_RECOMMENDATION,
            ClaimEvidenceStage.CULTURAL,
        )
    with pytest.raises(ClaimPolicyViolation):
        assert_non_clinical_carrier_claim(
            ClaimOrigin.CULTURAL_RECORD,
            ClaimIntendedUse.PRODUCT_CLAIM,
            ClaimEvidenceStage.PRODUCT_SUPPORTED,
        )
    with pytest.raises(ClaimPolicyViolation):
        assert_non_clinical_carrier_claim(
            ClaimOrigin.EVIDENCE_REVIEW,
            ClaimIntendedUse.PRODUCT_CLAIM,
            ClaimEvidenceStage.SPECULATIVE,
        )


def test_velvet_pink_rust_and_python_parity_and_validation() -> None:
    pytest.importorskip("fluctara_engine")
    for alpha in (0.0, 1.0, 2.0):
        l_rs, r_rs = generate_velvet_pink_carrier(
            48_000,
            12_000,
            alpha=alpha,
            center_hz=240.0,
            q_factor=5.0,
            velvet_density_hz=1_600.0,
            velvet_mix=0.4,
            modulation_hz=8.0,
            modulation_depth=0.7,
            interaural_phase_offset_rad=0.5,
            amplitude=0.3,
            seed=123456,
            use_native=True,
        )
        l_py, r_py = generate_velvet_pink_carrier(
            48_000,
            12_000,
            alpha=alpha,
            center_hz=240.0,
            q_factor=5.0,
            velvet_density_hz=1_600.0,
            velvet_mix=0.4,
            modulation_hz=8.0,
            modulation_depth=0.7,
            interaural_phase_offset_rad=0.5,
            amplitude=0.3,
            seed=123456,
            use_native=False,
        )
        np.testing.assert_allclose(l_rs, l_py, rtol=1e-5, atol=1e-6)
        np.testing.assert_allclose(r_rs, r_py, rtol=1e-5, atol=1e-6)

    with pytest.raises(ValueError, match="sample_rate_hz"):
        generate_velvet_pink_carrier(4_000, 1_000, use_native=False)
    with pytest.raises(ValueError, match="num_samples"):
        generate_velvet_pink_carrier(48_000, 0, use_native=False)
    with pytest.raises(ValueError, match="alpha"):
        generate_velvet_pink_carrier(48_000, 1_000, alpha=2.5, use_native=False)
    with pytest.raises(ValueError, match="center_hz"):
        generate_velvet_pink_carrier(8_000, 1_000, center_hz=4_000.0, use_native=False)
    with pytest.raises(ValueError, match="q_factor"):
        generate_velvet_pink_carrier(48_000, 1_000, q_factor=0.1, use_native=False)
    with pytest.raises(ValueError, match="velvet_density_hz"):
        generate_velvet_pink_carrier(48_000, 1_000, velvet_density_hz=20.0, use_native=False)
    with pytest.raises(ValueError, match="velvet_mix"):
        generate_velvet_pink_carrier(48_000, 1_000, velvet_mix=1.5, use_native=False)
    with pytest.raises(ValueError, match="modulation_hz"):
        generate_velvet_pink_carrier(48_000, 1_000, modulation_hz=0.01, use_native=False)
    with pytest.raises(ValueError, match="modulation_depth"):
        generate_velvet_pink_carrier(48_000, 1_000, modulation_depth=-0.1, use_native=False)
    with pytest.raises(ValueError, match="interaural_phase_offset_rad"):
        generate_velvet_pink_carrier(
            48_000, 1_000, interaural_phase_offset_rad=4.0, use_native=False
        )
    with pytest.raises(ValueError, match="amplitude"):
        generate_velvet_pink_carrier(48_000, 1_000, amplitude=0.0, use_native=False)
    with pytest.raises(ValueError, match="seed"):
        generate_velvet_pink_carrier(48_000, 1_000, seed=-1, use_native=False)


def test_harmonic_triad_rust_and_python_parity_and_validation() -> None:
    pytest.importorskip("fluctara_engine")
    tunings: tuple[TuningName, ...] = tuple(TUNING_PROFILES.keys())
    voicings: tuple[VoicingName, ...] = (
        "major_just",
        "minor_just",
        "perfect_fifth_octave",
        "golden_phi",
        "schumann_modes",
    )
    for tuning in tunings:
        for voicing in voicings:
            l_rs, r_rs = generate_harmonic_triad(
                48_000,
                2_400,
                tuning=tuning,
                voicing=voicing,
                beat_hz=7.83,
                envelope_depth=0.25,
                amplitude=0.45,
                use_native=True,
            )
            l_py, r_py = generate_harmonic_triad(
                48_000,
                2_400,
                tuning=tuning,
                voicing=voicing,
                beat_hz=7.83,
                envelope_depth=0.25,
                amplitude=0.45,
                use_native=False,
            )
            np.testing.assert_allclose(l_rs, l_py, rtol=1e-5, atol=1e-6)
            np.testing.assert_allclose(r_rs, r_py, rtol=1e-5, atol=1e-6)

    # Very short frame count exercises fade == 0 edge branch cleanly.
    short_l, short_r = generate_harmonic_triad(8_000, 3, envelope_depth=0.0, use_native=False)
    assert short_l.size == 3 and short_r.size == 3

    with pytest.raises(ValueError, match="unsupported_tuning_profile"):
        generate_harmonic_triad(48_000, 1_000, tuning=cast(TuningName, "unknown"))
    with pytest.raises(ValueError, match="unsupported_chord_voicing"):
        generate_harmonic_triad(48_000, 1_000, voicing=cast(VoicingName, "unknown"))
    with pytest.raises(ValueError, match="sample_rate_hz"):
        generate_harmonic_triad(4_000, 1_000, use_native=False)
    with pytest.raises(ValueError, match="num_samples"):
        generate_harmonic_triad(48_000, 0, use_native=False)
    with pytest.raises(ValueError, match="root_hz"):
        generate_harmonic_triad(48_000, 1_000, root_hz=20.0, use_native=False)
    with pytest.raises(ValueError, match="beat_hz"):
        generate_harmonic_triad(48_000, 1_000, beat_hz=0.01, use_native=False)
    with pytest.raises(ValueError, match="envelope_depth"):
        generate_harmonic_triad(48_000, 1_000, envelope_depth=1.5, use_native=False)
    with pytest.raises(ValueError, match="amplitude"):
        generate_harmonic_triad(48_000, 1_000, amplitude=0.0, use_native=False)
    with pytest.raises(ValueError, match="below 20 Hz"):
        generate_harmonic_triad(48_000, 1_000, root_hz=55.0, beat_hz=100.0, use_native=False)
    with pytest.raises(ValueError, match="Nyquist"):
        generate_harmonic_triad(
            8_000,
            1_000,
            root_hz=1_600.0,
            voicing="schumann_modes",
            beat_hz=100.0,
            use_native=False,
        )


def test_lufs_dbtp_normaliser_rust_python_parity_and_bounds() -> None:
    pytest.importorskip("fluctara_engine")
    left, right = generate_harmonic_triad(
        48_000,
        24_000,
        tuning="cosmic_octave_136_10",
        voicing="perfect_fifth_octave",
        beat_hz=7.83,
    )
    m_rs = normalise_lufs_dbtp(left, right, 48_000, use_native=True)
    m_py = normalise_lufs_dbtp(left, right, 48_000, use_native=False)
    assert abs(m_rs.output_lufs - DEFAULT_TARGET_LUFS) < 0.15
    assert abs(m_rs.output_lufs - m_py.output_lufs) < 0.05
    assert abs(m_rs.applied_gain_db - m_py.applied_gain_db) < 0.05
    assert abs(m_rs.output_true_peak_dbtp - m_py.output_true_peak_dbtp) < 0.05
    assert m_rs.output_true_peak_dbtp <= DEFAULT_CEILING_DBTP + 0.05
    np.testing.assert_allclose(m_rs.left, m_py.left, rtol=6e-3, atol=2e-3)

    # Short (< 0.4 s) ungated fallback and high-crest impulse ceiling clamp.
    short_m = normalise_lufs_dbtp(left[:4_800], right[:4_800], 48_000, use_native=False)
    assert short_m.gated is False
    impulse = np.zeros(48_000, dtype=np.float32)
    impulse[1_000] = 0.95
    clamped = normalise_lufs_dbtp(impulse, impulse, 48_000, use_native=False)
    assert clamped.ceiling_clamped is True
    assert clamped.output_true_peak_dbtp <= DEFAULT_CEILING_DBTP + 0.05

    with pytest.raises(ValueError, match="44100, 48000, 88200, 96000, or 192000"):
        normalise_lufs_dbtp(left, right, 32_000, use_native=False)
    with pytest.raises(ValueError, match="equal length"):
        normalise_lufs_dbtp(left[:10], right[:9], 48_000, use_native=False)
    with pytest.raises(ValueError, match="finite"):
        normalise_lufs_dbtp(
            np.array([np.nan], dtype=np.float32),
            np.array([0.1], dtype=np.float32),
            48_000,
            use_native=False,
        )
    with pytest.raises(ValueError, match="target_lufs"):
        normalise_lufs_dbtp(left, right, 48_000, target_lufs=-2.0, use_native=False)
    with pytest.raises(ValueError, match="ceiling_dbtp"):
        normalise_lufs_dbtp(left, right, 48_000, ceiling_dbtp=0.0, use_native=False)
    with pytest.raises(ValueError, match="silent"):
        normalise_lufs_dbtp(
            np.zeros(4_800, dtype=np.float32),
            np.zeros(4_800, dtype=np.float32),
            48_000,
            use_native=False,
        )

    # Sub-threshold (>= 0.4 s, < -70 LUFS) ungated BS.1770 fallback:
    faint = np.full(24_000, 1e-5, dtype=np.float32) * np.sin(
        2.0 * math.pi * 440.0 * np.arange(24_000) / 48_000.0
    ).astype(np.float32)
    faint_m = normalise_lufs_dbtp(faint, faint, 48_000, use_native=False)
    assert faint_m.gated is False


def test_import_error_fallbacks_when_native_extension_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "fluctara_engine", None)
    vl, vr = generate_velvet_pink_carrier(48_000, 2_400, use_native=True)
    hl, hr = generate_harmonic_triad(48_000, 2_400, use_native=True)
    m = normalise_lufs_dbtp(hl, hr, 48_000, use_native=True)
    tr = AcousticDoseTracker(48_000, 94.0, use_native=True)
    snap = tr.ingest_stereo(vl, vr)
    assert m.left.shape == (2_400,)
    assert snap.frames_processed == 2_400


def test_acoustic_dose_tracker_iec_curve_rust_python_parity_and_thresholds() -> None:
    pytest.importorskip("fluctara_engine")
    t = np.arange(24_000, dtype=np.float64) / 48_000.0
    wave = (0.1 * np.sin(2.0 * math.pi * 1_000.0 * t)).astype(np.float32)

    tr_rs = AcousticDoseTracker(48_000, 94.0, use_native=True)
    tr_py = AcousticDoseTracker(48_000, 94.0, use_native=False)
    assert tr_rs.snapshot().laeq_dbfs is None
    assert tr_py.snapshot().laeq_dbfs is None

    snap_rs = tr_rs.ingest_stereo(wave, wave)
    snap_py = tr_py.ingest_stereo(wave, wave)
    assert snap_rs.estimated_laeq_dba is not None and snap_py.estimated_laeq_dba is not None
    assert abs(snap_rs.estimated_laeq_dba - snap_py.estimated_laeq_dba) < 0.05
    assert abs(snap_rs.dose_percent_80dba_8h - snap_py.dose_percent_80dba_8h) < 1e-4

    tr_rs.reset()
    tr_py.reset()
    assert tr_rs.snapshot().frames_processed == 0
    assert tr_py.snapshot().frames_processed == 0

    # Non-oversampled >= 88.2 kHz path + caution / exceeded branches.
    tr_96k = AcousticDoseTracker(96_000, 94.0, use_native=False)
    loud = (0.9 * np.sin(2.0 * math.pi * 1_000.0 * np.arange(9_600) / 96_000.0)).astype(np.float32)
    snap_96k = tr_96k.ingest_stereo(loud, loud)
    assert snap_96k.status == "exceeded"

    tr_caution = AcousticDoseTracker(96_000, 94.0, use_native=False)
    mid = (0.35 * np.sin(2.0 * math.pi * 1_000.0 * np.arange(9_600) / 96_000.0)).astype(np.float32)
    assert tr_caution.ingest_stereo(mid, mid).status == "caution"

    proj_100 = project_acoustic_dose(80.0, EIGHT_HOUR_SECONDS)
    assert abs(proj_100.dose_percent_80dba_8h - 100.0) < 1e-6
    assert proj_100.status == "exceeded"
    assert project_acoustic_dose(80.0, EIGHT_HOUR_SECONDS * 0.6).status == "caution"
    assert project_acoustic_dose(74.0, 3_600.0).status == "nominal"
    assert proj_100.public_dict()["status"] == "exceeded"

    with pytest.raises(ValueError, match="sample_rate_hz"):
        AcousticDoseTracker(4_000, 94.0, use_native=False)
    with pytest.raises(ValueError, match="reference_spl_dba"):
        AcousticDoseTracker(48_000, 50.0, use_native=False)
    with pytest.raises(ValueError, match="identical frame counts"):
        tr_py.ingest_stereo(wave[:5], wave[:4])
    with pytest.raises(ValueError, match="finite"):
        tr_py.ingest_stereo(np.array([np.nan], dtype=np.float32), np.array([0.0], dtype=np.float32))
    with pytest.raises(ValueError, match="sample_rate_hz"):
        project_acoustic_dose(80.0, 60.0, sample_rate_hz=4_000)
    with pytest.raises(ValueError, match="reference_spl_dba"):
        project_acoustic_dose(80.0, 60.0, reference_spl_dba=130.0)
    with pytest.raises(ValueError, match="estimated_laeq_dba"):
        project_acoustic_dose(-5.0, 60.0)
    with pytest.raises(ValueError, match="elapsed_seconds"):
        project_acoustic_dose(80.0, 0.0)


def test_listening_store_legacy_migration_and_ambient_chunk_bounds(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_billing.db"
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE listening_admissions (
            admission_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            intent_id TEXT NOT NULL,
            source_key TEXT NOT NULL,
            duration_s REAL NOT NULL CHECK(duration_s > 0),
            tier TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('reserved', 'started', 'cancelled')),
            created_at TEXT NOT NULL,
            week_start TEXT NOT NULL,
            UNIQUE(user_id, intent_id)
        );
        """
    )
    conn.close()

    store = ListeningStore(str(db_file))
    try:
        now = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
        adm = store.admit("user-1", "intent-8h", "plan:sleep-8h", 28_800.0, Tier.ENTERPRISE, now)
        assert store.ambient_seconds_used(adm.admission_id, "user-1") == 0.0
        assert store.ambient_seconds_used(adm.admission_id, "other-user") is None
        assert store.meter_ambient_chunk("", "user-1") is False
        assert store.meter_ambient_chunk(adm.admission_id, "other-user") is False
        assert store.meter_ambient_chunk(adm.admission_id, "user-1", chunk_seconds=12.0) is False

        # Cancel blocks further ambient metering on reserved admissions.
        cancelled = store.admit("user-1", "intent-cancel", "plan:short", 60.0, Tier.PREMIUM, now)
        assert store.cancel(cancelled.admission_id, "user-1") is True
        assert store.meter_ambient_chunk(cancelled.admission_id, "user-1") is False
    finally:
        store.close()
