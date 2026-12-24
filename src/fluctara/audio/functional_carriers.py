# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Functional harmonic carriers, velvet-pink envelopes, and acoustic dose
"""Governed functional carriers, `-16 LUFS` / `-1 dBTP` mastering, and `LAeq` dose tracking.

All non-standard tuning profiles (`432 Hz`, `136.10 Hz`, `7.83 Hz`, golden-ratio
`phi`) and narrowband `1/f^alpha` velvet-pink carriers are registered against
:mod:`fluctara.claims.policy` at import time and on every render call so they
remain explicitly classified as cultural context or exploratory hypotheses rather
than clinical or medical claims.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

from fluctara.audio.carrier_mix import GOLDEN_ANGLE, relative_loudness_gains
from fluctara.claims.contracts import ClaimEvidenceStage, ClaimIntendedUse, ClaimOrigin
from fluctara.claims.policy import ClaimPolicyViolation, validate_initial_claim

TuningName = Literal[
    "standard_440",
    "verdi_432",
    "cosmic_octave_136_10",
    "schumann_harmonic_7_83",
    "golden_lattice_phi",
]
VoicingName = Literal[
    "major_just",
    "minor_just",
    "perfect_fifth_octave",
    "golden_phi",
    "schumann_modes",
]
DoseStatusName = Literal["nominal", "caution", "exceeded"]
StereoPair = tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]

FUNCTIONAL_CARRIER_SCHEMA = "fluctara.functional-carriers.v1"
MAX_FUNCTIONAL_SAMPLES = 2_000_000
DEFAULT_TARGET_LUFS = -16.0
DEFAULT_CEILING_DBTP = -1.0
DEFAULT_REFERENCE_SPL_DBA = 94.0
EIGHT_HOUR_SECONDS = 28_800.0
DAILY_DOSE_REFERENCE_DBA = 80.0

_PHI = 0.5 * (1.0 + math.sqrt(5.0))
_KASDIN_ORDER = 16
_KASDIN_POLE_RADIUS = 0.995
_MAX_LINEAR_MAKEUP_GAIN = 10.0 ** (24.0 / 20.0)

_TRUE_PEAK_FIR: tuple[tuple[float, ...], ...] = (
    (
        0.001708984375,
        0.010986328125,
        -0.0196533203125,
        0.033203125,
        -0.0594482421875,
        0.1373291015625,
        0.97216796875,
        -0.102294921875,
        0.047607421875,
        -0.026611328125,
        0.014892578125,
        -0.00830078125,
    ),
    (
        -0.0291748046875,
        0.029296875,
        -0.0517578125,
        0.089111328125,
        -0.16650390625,
        0.465087890625,
        0.77978515625,
        -0.2003173828125,
        0.1015625,
        -0.0582275390625,
        0.0330810546875,
        -0.0189208984375,
    ),
    (
        -0.0189208984375,
        0.0330810546875,
        -0.0582275390625,
        0.1015625,
        -0.2003173828125,
        0.77978515625,
        0.465087890625,
        -0.16650390625,
        0.089111328125,
        -0.0517578125,
        0.029296875,
        -0.0291748046875,
    ),
    (
        -0.00830078125,
        0.014892578125,
        -0.026611328125,
        0.047607421875,
        -0.102294921875,
        0.97216796875,
        0.1373291015625,
        -0.0594482421875,
        0.033203125,
        -0.0196533203125,
        0.010986328125,
        0.001708984375,
    ),
)


@dataclass(frozen=True)
class TuningGovernanceProfile:
    """Immutable claim-governed metadata for one functional carrier profile."""

    profile_id: str
    title: str
    reference_hz: float
    default_root_hz: float
    origin: ClaimOrigin
    intended_use: ClaimIntendedUse
    stage: ClaimEvidenceStage
    evidence_boundary: str

    def public_dict(self) -> dict[str, Any]:
        """Return serialisable metadata including explicit claim-firewall state."""
        assert_non_clinical_carrier_claim(self.origin, self.intended_use, self.stage)
        return {
            "profile_id": self.profile_id,
            "title": self.title,
            "reference_hz": self.reference_hz,
            "default_root_hz": self.default_root_hz,
            "claim_origin": self.origin.value,
            "claim_intended_use": self.intended_use.value,
            "claim_stage": self.stage.value,
            "evidence_boundary": self.evidence_boundary,
        }


@dataclass(frozen=True)
class LoudnessMasterSummary:
    """Linear `-16 LUFS` / `-1 dBTP` normalisation outcome for stereo PCM."""

    left: npt.NDArray[np.float32]
    right: npt.NDArray[np.float32]
    input_lufs: float
    output_lufs: float
    output_true_peak_dbtp: float
    applied_gain_db: float
    ceiling_clamped: bool
    gated: bool


@dataclass(frozen=True)
class AcousticDoseObservation:
    """Cumulative IEC 61672-1 A-weighted exposure estimate."""

    sample_rate_hz: int
    frames_processed: int
    elapsed_seconds: float
    reference_spl_dba: float
    laeq_dbfs: float | None
    estimated_laeq_dba: float | None
    lex_8h_dba: float | None
    dose_percent_80dba_8h: float
    status: DoseStatusName
    authority: str

    def public_dict(self) -> dict[str, Any]:
        """Return JSON-serialisable dose observation fields."""
        return {
            "sample_rate_hz": self.sample_rate_hz,
            "frames_processed": self.frames_processed,
            "elapsed_seconds": self.elapsed_seconds,
            "reference_spl_dba": self.reference_spl_dba,
            "laeq_dbfs": self.laeq_dbfs,
            "estimated_laeq_dba": self.estimated_laeq_dba,
            "lex_8h_dba": self.lex_8h_dba,
            "dose_percent_80dba_8h": self.dose_percent_80dba_8h,
            "status": self.status,
            "authority": self.authority,
        }


def assert_non_clinical_carrier_claim(
    origin: ClaimOrigin,
    intended_use: ClaimIntendedUse,
    stage: ClaimEvidenceStage,
) -> None:
    """Enforce :mod:`fluctara.claims.policy` and forbid clinical/product promotion."""
    validate_initial_claim(origin, intended_use, stage)
    if origin not in (ClaimOrigin.CULTURAL_RECORD, ClaimOrigin.EXPERIMENTAL_LAB):
        raise ClaimPolicyViolation(
            "functional carrier tunings must remain cultural context or exploratory hypotheses"
        )


TUNING_PROFILES: dict[TuningName, TuningGovernanceProfile] = {
    "standard_440": TuningGovernanceProfile(
        profile_id="standard_440",
        title="ISO 16 Concert Pitch (440 Hz)",
        reference_hz=440.0,
        default_root_hz=220.0,
        origin=ClaimOrigin.EXPERIMENTAL_LAB,
        intended_use=ClaimIntendedUse.EXPLORATORY_HYPOTHESIS,
        stage=ClaimEvidenceStage.EXPLORATORY,
        evidence_boundary=(
            "Standard acoustic reference pitch; dichotic beat perception is an "
            "exploratory sensory hypothesis, not a clinical treatment."
        ),
    ),
    "verdi_432": TuningGovernanceProfile(
        profile_id="verdi_432",
        title="Historical Scientific / Verdi Pitch (432 Hz)",
        reference_hz=432.0,
        default_root_hz=216.0,
        origin=ClaimOrigin.CULTURAL_RECORD,
        intended_use=ClaimIntendedUse.CULTURAL_CONTEXT,
        stage=ClaimEvidenceStage.CULTURAL,
        evidence_boundary=(
            "Historical concert tuning preference; no verified physiological or "
            "clinical advantage over 440 Hz."
        ),
    ),
    "cosmic_octave_136_10": TuningGovernanceProfile(
        profile_id="cosmic_octave_136_10",
        title="Earth-Year 32nd Octave C# (136.10 Hz)",
        reference_hz=136.10,
        default_root_hz=136.10,
        origin=ClaimOrigin.CULTURAL_RECORD,
        intended_use=ClaimIntendedUse.CULTURAL_CONTEXT,
        stage=ClaimEvidenceStage.CULTURAL,
        evidence_boundary=(
            "Symbolic astronomical-octave convention used in contemplative music; "
            "cultural context only, not a biological resonance claim."
        ),
    ),
    "schumann_harmonic_7_83": TuningGovernanceProfile(
        profile_id="schumann_harmonic_7_83",
        title="Schumann Octave Harmonic (7.83 Hz / 250.56 Hz)",
        reference_hz=7.83,
        default_root_hz=250.56,
        origin=ClaimOrigin.EXPERIMENTAL_LAB,
        intended_use=ClaimIntendedUse.EXPLORATORY_HYPOTHESIS,
        stage=ClaimEvidenceStage.EXPLORATORY,
        evidence_boundary=(
            "Earth-ionosphere cavity fundamental mapped to audible octaves; "
            "exploratory rhythmic hypothesis, not electromagnetic coupling."
        ),
    ),
    "golden_lattice_phi": TuningGovernanceProfile(
        profile_id="golden_lattice_phi",
        title="Golden-Ratio Interval & Phase Lattice (phi)",
        reference_hz=216.0 * _PHI,
        default_root_hz=216.0,
        origin=ClaimOrigin.CULTURAL_RECORD,
        intended_use=ClaimIntendedUse.CULTURAL_CONTEXT,
        stage=ClaimEvidenceStage.CULTURAL,
        evidence_boundary=(
            "Irrational interval spacing reducing low-order harmonic coincidence; "
            "aesthetic and cultural context only."
        ),
    ),
}

VELVET_PINK_GOVERNANCE = TuningGovernanceProfile(
    profile_id="velvet_pink",
    title="Narrowband 1/f^alpha Velvet-Pink Neural Envelope",
    reference_hz=220.0,
    default_root_hz=220.0,
    origin=ClaimOrigin.EXPERIMENTAL_LAB,
    intended_use=ClaimIntendedUse.EXPLORATORY_HYPOTHESIS,
    stage=ClaimEvidenceStage.EXPLORATORY,
    evidence_boundary=(
        "Filtered stochastic velvet-pink texture with amplitude modulation; "
        "exploratory acoustic comfort carrier without clinical claims."
    ),
)

TONNETZ_HARMONY_GOVERNANCE = TuningGovernanceProfile(
    profile_id="tonnetz_5limit_ji",
    title="Neo-Riemannian 5-Limit Just-Intonation Tonnetz Harmony",
    reference_hz=440.0,
    default_root_hz=220.0,
    origin=ClaimOrigin.EXPERIMENTAL_LAB,
    intended_use=ClaimIntendedUse.EXPLORATORY_HYPOTHESIS,
    stage=ClaimEvidenceStage.EXPLORATORY,
    evidence_boundary=(
        "Procedural Neo-Riemannian (P, L, R, N, S) 5-limit Just-Intonation harmony bed "
        "anchored to a bounded tonic lattice (zero 81/80 syntonic-comma drift); exploratory "
        "acoustic comfort layer without clinical claims."
    ),
)

CANONICAL_5LIMIT_RATIOS: tuple[tuple[int, int], ...] = (
    (1, 1),
    (16, 15),
    (9, 8),
    (6, 5),
    (5, 4),
    (4, 3),
    (45, 32),
    (3, 2),
    (8, 5),
    (5, 3),
    (9, 5),
    (15, 8),
)

for _profile in (*TUNING_PROFILES.values(), VELVET_PINK_GOVERNANCE, TONNETZ_HARMONY_GOVERNANCE):
    assert_non_clinical_carrier_claim(_profile.origin, _profile.intended_use, _profile.stage)

_VOICING_RATIOS: dict[VoicingName, tuple[float, float, float]] = {
    "major_just": (1.0, 1.25, 1.5),
    "minor_just": (1.0, 1.2, 1.5),
    "perfect_fifth_octave": (1.0, 1.5, 2.0),
    "golden_phi": (1.0, math.sqrt(_PHI), _PHI),
    "schumann_modes": (1.0, 1.5, 2.0),
}
_VOICING_BEATS: dict[VoicingName, tuple[float, float, float]] = {
    "major_just": (1.0, 1.0, 1.0),
    "minor_just": (1.0, 1.0, 1.0),
    "perfect_fifth_octave": (1.0, 1.0, 1.0),
    "golden_phi": (1.0, 1.0, 1.0),
    "schumann_modes": (1.0, 14.3 / 7.83, 20.8 / 7.83),
}


def functional_carrier_catalogue() -> dict[str, Any]:
    """Return claim-governed tuning profiles, chord voicings, and mastering bounds."""
    return {
        "schema_version": FUNCTIONAL_CARRIER_SCHEMA,
        "mastering": {
            "default_target_lufs": DEFAULT_TARGET_LUFS,
            "default_ceiling_dbtp": DEFAULT_CEILING_DBTP,
            "default_reference_spl_dba": DEFAULT_REFERENCE_SPL_DBA,
            "daily_dose_reference_dba": DAILY_DOSE_REFERENCE_DBA,
            "eight_hour_seconds": EIGHT_HOUR_SECONDS,
        },
        "tunings": [profile.public_dict() for profile in TUNING_PROFILES.values()],
        "velvet_pink": VELVET_PINK_GOVERNANCE.public_dict(),
        "tonnetz_harmony": TONNETZ_HARMONY_GOVERNANCE.public_dict(),
        "voicings": [
            {
                "voicing_id": name,
                "ratios": list(ratios),
                "beat_multipliers": list(_VOICING_BEATS[name]),
            }
            for name, ratios in _VOICING_RATIOS.items()
        ],
    }


def generate_velvet_pink_carrier(
    sample_rate_hz: int = 48_000,
    num_samples: int = 48_000,
    *,
    alpha: float = 1.0,
    center_hz: float = 220.0,
    q_factor: float = 4.0,
    velvet_density_hz: float = 1_800.0,
    velvet_mix: float = 0.35,
    modulation_hz: float = 10.0,
    modulation_depth: float = 0.65,
    interaural_phase_offset_rad: float = 0.0,
    amplitude: float = 0.35,
    seed: int = 0x5F3759DF,
    use_native: bool = True,
) -> StereoPair:
    """Synthesize a stereo narrowband `1/f^alpha` velvet-pink envelope carrier."""
    assert_non_clinical_carrier_claim(
        VELVET_PINK_GOVERNANCE.origin,
        VELVET_PINK_GOVERNANCE.intended_use,
        VELVET_PINK_GOVERNANCE.stage,
    )
    _validate_velvet_params(
        sample_rate_hz=sample_rate_hz,
        num_samples=num_samples,
        alpha=alpha,
        center_hz=center_hz,
        q_factor=q_factor,
        velvet_density_hz=velvet_density_hz,
        velvet_mix=velvet_mix,
        modulation_hz=modulation_hz,
        modulation_depth=modulation_depth,
        interaural_phase_offset_rad=interaural_phase_offset_rad,
        amplitude=amplitude,
        seed=seed,
    )
    if use_native:
        try:
            from fluctara_engine import py_velvet_pink_carrier

            left_list, right_list = py_velvet_pink_carrier(
                sample_rate_hz,
                num_samples,
                alpha,
                center_hz,
                q_factor,
                velvet_density_hz,
                velvet_mix,
                modulation_hz,
                modulation_depth,
                interaural_phase_offset_rad,
                amplitude,
                seed,
            )
            return np.asarray(left_list, dtype=np.float32), np.asarray(right_list, dtype=np.float32)
        except ImportError:
            pass
    seed_l = seed & 0xFFFF_FFFF
    seed_r = seed_l ^ 0x9E37_79B9
    left = _render_velvet_channel(
        sample_rate_hz,
        num_samples,
        alpha,
        center_hz,
        q_factor,
        velvet_density_hz,
        velvet_mix,
        modulation_hz,
        modulation_depth,
        0.0,
        amplitude,
        seed_l,
    )
    right = _render_velvet_channel(
        sample_rate_hz,
        num_samples,
        alpha,
        center_hz,
        q_factor,
        velvet_density_hz,
        velvet_mix,
        modulation_hz,
        modulation_depth,
        interaural_phase_offset_rad,
        amplitude,
        seed_r,
    )
    return left, right


def generate_harmonic_triad(
    sample_rate_hz: int = 48_000,
    num_samples: int = 48_000,
    *,
    tuning: TuningName = "standard_440",
    voicing: VoicingName = "major_just",
    beat_hz: float = 7.83,
    root_hz: float | None = None,
    envelope_depth: float = 0.0,
    amplitude: float = 0.45,
    use_native: bool = True,
) -> StereoPair:
    """Synthesize a three-voice harmonic chord-voiced dichotic binaural triad."""
    if tuning not in TUNING_PROFILES:
        raise ValueError(f"unsupported_tuning_profile:{tuning}")
    if voicing not in _VOICING_RATIOS:
        raise ValueError(f"unsupported_chord_voicing:{voicing}")
    governance = TUNING_PROFILES[tuning]
    assert_non_clinical_carrier_claim(governance.origin, governance.intended_use, governance.stage)

    effective_root = governance.default_root_hz if root_hz is None else float(root_hz)
    _validate_triad_params(
        sample_rate_hz=sample_rate_hz,
        num_samples=num_samples,
        root_hz=effective_root,
        voicing=voicing,
        beat_hz=beat_hz,
        envelope_depth=envelope_depth,
        amplitude=amplitude,
    )
    if use_native:
        try:
            from fluctara_engine import py_harmonic_triad_carrier

            left_list, right_list = py_harmonic_triad_carrier(
                sample_rate_hz,
                num_samples,
                tuning,
                voicing,
                beat_hz,
                root_hz,
                envelope_depth,
                amplitude,
            )
            return np.asarray(left_list, dtype=np.float32), np.asarray(right_list, dtype=np.float32)
        except ImportError:
            pass

    ratios = _VOICING_RATIOS[voicing]
    beat_mults = _VOICING_BEATS[voicing]
    voice_freqs = [effective_root * r for r in ratios]
    voice_beats = [beat_hz * bm for bm in beat_mults]
    iso_gains = relative_loudness_gains(voice_freqs)
    gain_sum = max(sum(iso_gains), 1e-12)
    weights = [g / gain_sum for g in iso_gains]

    t = np.arange(num_samples, dtype=np.float64) / float(sample_rate_hz)
    left_sum = np.zeros(num_samples, dtype=np.float64)
    right_sum = np.zeros(num_samples, dtype=np.float64)
    tau = 2.0 * math.pi
    for idx in range(3):
        phi0 = idx * GOLDEN_ANGLE
        left_sum += weights[idx] * np.sin(
            phi0 + tau * (voice_freqs[idx] - 0.5 * voice_beats[idx]) * t
        )
        right_sum += weights[idx] * np.sin(
            phi0 + tau * (voice_freqs[idx] + 0.5 * voice_beats[idx]) * t
        )

    if envelope_depth > 0.0:
        env = 1.0 - envelope_depth + envelope_depth * 0.5 * (1.0 - np.cos(tau * beat_hz * t))
        left_sum *= env
        right_sum *= env

    edge = _edge_envelope_array(num_samples, sample_rate_hz)
    left_sum *= edge
    right_sum *= edge
    peak = max(float(np.max(np.abs(left_sum))), float(np.max(np.abs(right_sum))))
    scale = (float(amplitude) / peak) if peak > 1e-12 else 0.0
    return (left_sum * scale).astype(np.float32), (right_sum * scale).astype(np.float32)


def normalise_lufs_dbtp(
    left: npt.NDArray[np.floating[Any]],
    right: npt.NDArray[np.floating[Any]],
    sample_rate_hz: int = 48_000,
    *,
    target_lufs: float = DEFAULT_TARGET_LUFS,
    ceiling_dbtp: float = DEFAULT_CEILING_DBTP,
    use_native: bool = True,
) -> LoudnessMasterSummary:
    """Apply linear scalar `-16 LUFS` / `-1 dBTP` stereo normalisation."""
    l_arr = np.asarray(left, dtype=np.float32)
    r_arr = np.asarray(right, dtype=np.float32)
    if sample_rate_hz not in (44_100, 48_000, 88_200, 96_000, 192_000):
        raise ValueError("loudness normalisation requires 44100, 48000, 88200, 96000, or 192000 Hz")
    if l_arr.ndim != 1 or r_arr.ndim != 1 or l_arr.size == 0 or l_arr.size != r_arr.size:
        raise ValueError("left and right channels must be non-empty 1D arrays of equal length")
    if not (np.isfinite(l_arr).all() and np.isfinite(r_arr).all()):
        raise ValueError("samples must be finite")
    if not math.isfinite(target_lufs) or not -36.0 <= target_lufs <= -6.0:
        raise ValueError("target_lufs must lie in -36.0..=-6.0")
    if not math.isfinite(ceiling_dbtp) or not -12.0 <= ceiling_dbtp <= -0.1:
        raise ValueError("ceiling_dbtp must lie in -12.0..=-0.1")

    if use_native:
        try:
            from fluctara_engine import py_normalise_lufs_dbtp

            res = py_normalise_lufs_dbtp(
                l_arr.tolist(),
                r_arr.tolist(),
                sample_rate_hz,
                target_lufs,
                ceiling_dbtp,
            )
            return LoudnessMasterSummary(
                left=np.asarray(res["left"], dtype=np.float32),
                right=np.asarray(res["right"], dtype=np.float32),
                input_lufs=float(res["input_lufs"]),
                output_lufs=float(res["output_lufs"]),
                output_true_peak_dbtp=float(res["output_true_peak_dbtp"]),
                applied_gain_db=float(res["applied_gain_db"]),
                ceiling_clamped=bool(res["ceiling_clamped"]),
                gated=bool(res["gated"]),
            )
        except ImportError:
            pass

    input_lufs, gated = _bs1770_loudness(l_arr, r_arr, sample_rate_hz)
    tp_linear = max(
        _true_peak_linear_at_rate(l_arr, sample_rate_hz),
        _true_peak_linear_at_rate(r_arr, sample_rate_hz),
    )
    if input_lufs is None or tp_linear <= 0.0:
        raise ValueError("cannot normalise silent audio")

    desired_gain = 10.0 ** ((target_lufs - input_lufs) / 20.0)
    max_tp_gain = (10.0 ** (ceiling_dbtp / 20.0)) / tp_linear
    ceiling_clamped = max_tp_gain < desired_gain
    gain = min(desired_gain, max_tp_gain, _MAX_LINEAR_MAKEUP_GAIN)
    applied_gain_db = 20.0 * math.log10(gain)

    out_l = (l_arr.astype(np.float64) * gain).astype(np.float32)
    out_r = (r_arr.astype(np.float64) * gain).astype(np.float32)
    out_tp = max(
        _true_peak_linear_at_rate(out_l, sample_rate_hz),
        _true_peak_linear_at_rate(out_r, sample_rate_hz),
    )
    out_lufs_opt, _ = _bs1770_loudness(out_l, out_r, sample_rate_hz)
    out_lufs = out_lufs_opt if out_lufs_opt is not None else (input_lufs + applied_gain_db)
    return LoudnessMasterSummary(
        left=out_l,
        right=out_r,
        input_lufs=input_lufs,
        output_lufs=out_lufs,
        output_true_peak_dbtp=20.0 * math.log10(max(out_tp, 1e-18)),
        applied_gain_db=applied_gain_db,
        ceiling_clamped=ceiling_clamped,
        gated=gated,
    )


def project_acoustic_dose(
    estimated_laeq_dba: float,
    elapsed_seconds: float,
    *,
    sample_rate_hz: int = 48_000,
    reference_spl_dba: float = DEFAULT_REFERENCE_SPL_DBA,
) -> AcousticDoseObservation:
    """Compute analytical `LEX,8h` and daily `80 dBA` 8-hour dose for a known `LAeq`."""
    if not 8_000 <= sample_rate_hz <= 192_000:
        raise ValueError("sample_rate_hz must lie in 8000..=192000")
    if not math.isfinite(reference_spl_dba) or not 60.0 <= reference_spl_dba <= 120.0:
        raise ValueError("reference_spl_dba must lie in 60.0..=120.0")
    if not math.isfinite(estimated_laeq_dba) or not 0.0 <= estimated_laeq_dba <= 140.0:
        raise ValueError("estimated_laeq_dba must lie in 0.0..=140.0")
    if not math.isfinite(elapsed_seconds) or not 0.0 < elapsed_seconds <= EIGHT_HOUR_SECONDS * 3.0:
        raise ValueError("elapsed_seconds must lie in (0.0, 86400.0]")

    frames = int(round(elapsed_seconds * sample_rate_hz))
    laeq_dbfs = estimated_laeq_dba - reference_spl_dba
    lex_8h = estimated_laeq_dba + 10.0 * math.log10(elapsed_seconds / EIGHT_HOUR_SECONDS)
    dose_pct = (
        100.0
        * (elapsed_seconds / EIGHT_HOUR_SECONDS)
        * (10.0 ** ((estimated_laeq_dba - DAILY_DOSE_REFERENCE_DBA) / 10.0))
    )
    status: DoseStatusName
    if dose_pct >= 100.0 or estimated_laeq_dba > 85.0:
        status = "exceeded"
    elif dose_pct >= 50.0 or estimated_laeq_dba > 80.0:
        status = "caution"
    else:
        status = "nominal"
    return AcousticDoseObservation(
        sample_rate_hz=sample_rate_hz,
        frames_processed=frames,
        elapsed_seconds=elapsed_seconds,
        reference_spl_dba=reference_spl_dba,
        laeq_dbfs=laeq_dbfs,
        estimated_laeq_dba=estimated_laeq_dba,
        lex_8h_dba=lex_8h,
        dose_percent_80dba_8h=dose_pct,
        status=status,
        authority="digital_iec61672_a_weighting_with_nominal_spl_offset_not_calibrated_dosimeter",
    )


class AcousticDoseTracker:
    """Stateful IEC 61672-1 A-weighted cumulative `LAeq` / `LEX,8h` exposure tracker."""

    def __init__(
        self,
        sample_rate_hz: int = 48_000,
        reference_spl_dba: float = DEFAULT_REFERENCE_SPL_DBA,
        *,
        use_native: bool = True,
    ) -> None:
        """Prepare the weighting filter and cumulative sound exposure state."""
        if not 8_000 <= sample_rate_hz <= 192_000:
            raise ValueError("sample_rate_hz must lie in 8000..=192000")
        if not math.isfinite(reference_spl_dba) or not 60.0 <= reference_spl_dba <= 120.0:
            raise ValueError("reference_spl_dba must lie in 60.0..=120.0")
        self._sample_rate_hz = sample_rate_hz
        self._reference_spl_dba = float(reference_spl_dba)
        self._native: Any = None
        if use_native:
            try:
                from fluctara_engine import RustAcousticDoseTracker

                self._native = RustAcousticDoseTracker(sample_rate_hz, reference_spl_dba)
            except ImportError:
                self._native = None
        self._oversample_2x = sample_rate_hz < 88_200
        filter_rate = sample_rate_hz * 2 if self._oversample_2x else sample_rate_hz
        self._sections_template = _design_a_weighting_sections(filter_rate, self._oversample_2x)
        self._left_state = [[0.0, 0.0] for _ in range(3)]
        self._right_state = [[0.0, 0.0] for _ in range(3)]
        self._left_hist = [0.0] * 12
        self._right_hist = [0.0] * 12
        self._frames_processed = 0
        self._weighted_square_sum = 0.0
        self._weighted_samples = 0

    def reset(self) -> None:
        """Clear accumulated dose and filter state."""
        if self._native is not None:
            self._native.reset()
            return
        self._left_state = [[0.0, 0.0] for _ in range(3)]
        self._right_state = [[0.0, 0.0] for _ in range(3)]
        self._left_hist = [0.0] * 12
        self._right_hist = [0.0] * 12
        self._frames_processed = 0
        self._weighted_square_sum = 0.0
        self._weighted_samples = 0

    def ingest_stereo(
        self,
        left: npt.NDArray[np.floating[Any]],
        right: npt.NDArray[np.floating[Any]],
    ) -> AcousticDoseObservation:
        """Observe one stereo PCM block and return the updated cumulative dose."""
        l_arr = np.asarray(left, dtype=np.float32)
        r_arr = np.asarray(right, dtype=np.float32)
        if l_arr.ndim != 1 or r_arr.ndim != 1 or l_arr.size != r_arr.size:
            raise ValueError("left and right channels must have identical frame counts")
        if not (np.isfinite(l_arr).all() and np.isfinite(r_arr).all()):
            raise ValueError("acoustic dose samples must be finite")
        if self._native is not None:
            raw = self._native.ingest_stereo(l_arr.tolist(), r_arr.tolist())
            return _dict_to_dose_observation(raw)

        taps0 = _TRUE_PEAK_FIR[0]
        taps2 = _TRUE_PEAK_FIR[2]
        for l_val, r_val in zip(l_arr.astype(np.float64), r_arr.astype(np.float64), strict=True):
            lf = float(l_val)
            rf = float(r_val)
            if self._oversample_2x:
                self._left_hist = [lf, *self._left_hist[:11]]
                self._right_hist = [rf, *self._right_hist[:11]]
                for taps in (taps0, taps2):
                    up_l = sum(s * c for s, c in zip(self._left_hist, taps, strict=True))
                    up_r = sum(s * c for s, c in zip(self._right_hist, taps, strict=True))
                    wl = _step_cascade(self._sections_template, self._left_state, up_l)
                    wr = _step_cascade(self._sections_template, self._right_state, up_r)
                    self._weighted_square_sum += 0.5 * (wl * wl + wr * wr)
                    self._weighted_samples += 1
            else:
                wl = _step_cascade(self._sections_template, self._left_state, lf)
                wr = _step_cascade(self._sections_template, self._right_state, rf)
                self._weighted_square_sum += 0.5 * (wl * wl + wr * wr)
                self._weighted_samples += 1
            self._frames_processed += 1
        return self.snapshot()

    def snapshot(self) -> AcousticDoseObservation:
        """Return the current cumulative dose observation."""
        if self._native is not None:
            return _dict_to_dose_observation(self._native.snapshot())
        elapsed = self._frames_processed / float(self._sample_rate_hz)
        mean_sq = (
            self._weighted_square_sum / float(self._weighted_samples)
            if self._weighted_samples > 0
            else 0.0
        )
        laeq_dbfs = 10.0 * math.log10(mean_sq) if mean_sq > 1e-24 else None
        est_dba = (laeq_dbfs + self._reference_spl_dba) if laeq_dbfs is not None else None
        if est_dba is not None and elapsed > 0.0:
            lex_8h: float | None = est_dba + 10.0 * math.log10(elapsed / EIGHT_HOUR_SECONDS)
            dose_pct = (
                100.0
                * (elapsed / EIGHT_HOUR_SECONDS)
                * (10.0 ** ((est_dba - DAILY_DOSE_REFERENCE_DBA) / 10.0))
            )
        else:
            lex_8h = None
            dose_pct = 0.0
        status: DoseStatusName
        if est_dba is not None and (dose_pct >= 100.0 or est_dba > 85.0):
            status = "exceeded"
        elif est_dba is not None and (dose_pct >= 50.0 or est_dba > 80.0):
            status = "caution"
        else:
            status = "nominal"
        return AcousticDoseObservation(
            sample_rate_hz=self._sample_rate_hz,
            frames_processed=self._frames_processed,
            elapsed_seconds=elapsed,
            reference_spl_dba=self._reference_spl_dba,
            laeq_dbfs=laeq_dbfs,
            estimated_laeq_dba=est_dba,
            lex_8h_dba=lex_8h,
            dose_percent_80dba_8h=dose_pct,
            status=status,
            authority="digital_iec61672_a_weighting_with_nominal_spl_offset_not_calibrated_dosimeter",
        )


def _dict_to_dose_observation(payload: dict[str, Any]) -> AcousticDoseObservation:
    """Convert the dose payload into a typed observation with a normalised status."""
    raw_status = str(payload["status"])
    status: DoseStatusName = (
        "exceeded"
        if raw_status == "exceeded"
        else ("caution" if raw_status == "caution" else "nominal")
    )
    return AcousticDoseObservation(
        sample_rate_hz=int(payload["sample_rate_hz"]),
        frames_processed=int(payload["frames_processed"]),
        elapsed_seconds=float(payload["elapsed_seconds"]),
        reference_spl_dba=float(payload["reference_spl_dba"]),
        laeq_dbfs=float(payload["laeq_dbfs"]) if payload["laeq_dbfs"] is not None else None,
        estimated_laeq_dba=(
            float(payload["estimated_laeq_dba"])
            if payload["estimated_laeq_dba"] is not None
            else None
        ),
        lex_8h_dba=float(payload["lex_8h_dba"]) if payload["lex_8h_dba"] is not None else None,
        dose_percent_80dba_8h=float(payload["dose_percent_80dba_8h"]),
        status=status,
        authority=str(payload["authority"]),
    )


def _mulberry32_next(state: int) -> tuple[int, int]:
    """Advance the 32-bit Mulberry32 state and return it with the generated word."""
    state = (state + 0x6D2B_79F5) & 0xFFFF_FFFF
    z = state
    z = ((z ^ (z >> 15)) * (z | 1)) & 0xFFFF_FFFF
    z ^= (z + (((z ^ (z >> 7)) * (z | 61)) & 0xFFFF_FFFF)) & 0xFFFF_FFFF
    out = (z ^ (z >> 14)) & 0xFFFF_FFFF
    return state, out


def _kasdin_ar_coeffs(alpha: float) -> list[float]:
    """Compute Kasdin autoregressive coefficients with pole-radius damping."""
    coeffs: list[float] = []
    prev = 1.0
    radius_pow = 1.0
    for idx in range(_KASDIN_ORDER):
        k = float(idx + 1)
        prev = (k - 1.0 - 0.5 * alpha) * prev / k
        radius_pow *= _KASDIN_POLE_RADIUS
        coeffs.append(prev * radius_pow)
    return coeffs


def _edge_envelope_array(num_samples: int, sample_rate_hz: int) -> npt.NDArray[np.float64]:
    """Build symmetric cosine ramps of up to 20 ms and at most a quarter of the signal."""
    fade = min(int(round(0.02 * sample_rate_hz)), num_samples // 4)
    env = np.ones(num_samples, dtype=np.float64)
    if fade <= 0:
        return env
    idx = np.arange(fade, dtype=np.float64)
    ramp = 0.5 * (1.0 - np.cos(math.pi * idx / float(fade)))
    env[:fade] = ramp
    env[num_samples - fade :] = ramp[::-1]
    return env


def _render_velvet_channel(
    sample_rate_hz: int,
    num_samples: int,
    alpha: float,
    center_hz: float,
    q_factor: float,
    velvet_density_hz: float,
    velvet_mix: float,
    modulation_hz: float,
    modulation_depth: float,
    phase_offset: float,
    amplitude: float,
    seed: int,
) -> npt.NDArray[np.float32]:
    """Render a seeded velvet noise channel with edge fades and bounded float32 samples."""
    white_rng = (seed ^ 0xA5A5_5A5A) & 0xFFFF_FFFF
    velvet_rng = (seed ^ 0x3C6E_F35F) & 0xFFFF_FFFF
    ar = _kasdin_ar_coeffs(alpha)
    ar_hist = [0.0] * _KASDIN_ORDER

    omega = 2.0 * math.pi * center_hz / float(sample_rate_hz)
    bp_alpha = math.sin(omega) / (2.0 * q_factor)
    a0 = 1.0 + bp_alpha
    b0, b1, b2 = bp_alpha / a0, 0.0, -bp_alpha / a0
    a1, a2 = (-2.0 * math.cos(omega)) / a0, (1.0 - bp_alpha) / a0
    z1 = 0.0
    z2 = 0.0

    grid = max(1, int(round(float(sample_rate_hz) / velvet_density_hz)))
    velvet_scale = math.sqrt(float(grid))
    white_scale = math.sqrt(3.0)
    raw = np.empty(num_samples, dtype=np.float64)
    cell_offset = 0
    cell_sign = 1.0

    for n in range(num_samples):
        in_cell = n % grid
        if in_cell == 0:
            velvet_rng, raw_pos = _mulberry32_next(velvet_rng)
            velvet_rng, sign_bits = _mulberry32_next(velvet_rng)
            u_pos = float(raw_pos) / 4_294_967_296.0
            cell_offset = min(int(round(u_pos * max(0, grid - 1))), grid - 1)
            cell_sign = velvet_scale if (sign_bits & 1) == 0 else -velvet_scale
        velvet_sample = cell_sign if in_cell == cell_offset else 0.0
        white_rng, raw_white = _mulberry32_next(white_rng)
        white_sample = (2.0 * (float(raw_white) / 4_294_967_296.0) - 1.0) * white_scale
        excitation = (1.0 - velvet_mix) * white_sample + velvet_mix * velvet_sample

        frac = excitation - sum(c * p for c, p in zip(ar, ar_hist, strict=True))
        ar_hist = [frac, *ar_hist[:-1]]

        shaped = b0 * frac + z1
        z1 = b1 * frac - a1 * shaped + z2
        z2 = b2 * frac - a2 * shaped
        raw[n] = shaped

    rms = max(float(np.sqrt(np.mean(raw * raw))), 1e-12)
    norm = float(amplitude) / rms
    t = np.arange(num_samples, dtype=np.float64) / float(sample_rate_hz)
    env = (
        1.0
        - modulation_depth
        + modulation_depth * 0.5 * (1.0 - np.cos(2.0 * math.pi * modulation_hz * t + phase_offset))
    )
    edge = _edge_envelope_array(num_samples, sample_rate_hz)
    return np.clip(raw * norm * env * edge, -0.9999, 0.9999).astype(np.float32)


def _validate_velvet_params(
    *,
    sample_rate_hz: int,
    num_samples: int,
    alpha: float,
    center_hz: float,
    q_factor: float,
    velvet_density_hz: float,
    velvet_mix: float,
    modulation_hz: float,
    modulation_depth: float,
    interaural_phase_offset_rad: float,
    amplitude: float,
    seed: int,
) -> None:
    """Check velvet noise render parameters and the unsigned 64-bit seed range."""
    if not 8_000 <= sample_rate_hz <= 192_000:
        raise ValueError("sample_rate_hz must lie in 8000..=192000")
    if not 1 <= num_samples <= MAX_FUNCTIONAL_SAMPLES:
        raise ValueError("num_samples must lie in 1..=2000000")
    if not math.isfinite(alpha) or not 0.0 <= alpha <= 2.0:
        raise ValueError("alpha must lie in 0.0..=2.0")
    max_center = min(8_000.0, 0.45 * sample_rate_hz)
    if not math.isfinite(center_hz) or not 40.0 <= center_hz <= max_center:
        raise ValueError("center_hz must lie in 40.0..=min(8000.0, 0.45 * sample_rate_hz)")
    if not math.isfinite(q_factor) or not 0.5 <= q_factor <= 24.0:
        raise ValueError("q_factor must lie in 0.5..=24.0")
    if not math.isfinite(velvet_density_hz) or not 100.0 <= velvet_density_hz <= min(
        8_000.0, float(sample_rate_hz)
    ):
        raise ValueError("velvet_density_hz must lie in 100.0..=min(8000.0, sample_rate_hz)")
    if not math.isfinite(velvet_mix) or not 0.0 <= velvet_mix <= 1.0:
        raise ValueError("velvet_mix must lie in 0.0..=1.0")
    if not math.isfinite(modulation_hz) or not 0.1 <= modulation_hz <= 100.0:
        raise ValueError("modulation_hz must lie in 0.1..=100.0")
    if not math.isfinite(modulation_depth) or not 0.0 <= modulation_depth <= 1.0:
        raise ValueError("modulation_depth must lie in 0.0..=1.0")
    if (
        not math.isfinite(interaural_phase_offset_rad)
        or not -math.pi <= interaural_phase_offset_rad <= math.pi
    ):
        raise ValueError("interaural_phase_offset_rad must lie in -pi..=pi")
    if not math.isfinite(amplitude) or not 0.0 < amplitude <= 1.0:
        raise ValueError("amplitude must lie in (0.0, 1.0]")
    if seed < 0 or seed > 0xFFFF_FFFF_FFFF_FFFF:
        raise ValueError("seed must lie in 0..=2^64-1")


def _validate_triad_params(
    *,
    sample_rate_hz: int,
    num_samples: int,
    root_hz: float,
    voicing: VoicingName,
    beat_hz: float,
    envelope_depth: float,
    amplitude: float,
) -> None:
    """Validate the triad settings and reject voice frequencies too close to Nyquist."""
    if not 8_000 <= sample_rate_hz <= 192_000:
        raise ValueError("sample_rate_hz must lie in 8000..=192000")
    if not 1 <= num_samples <= MAX_FUNCTIONAL_SAMPLES:
        raise ValueError("num_samples must lie in 1..=2000000")
    if not math.isfinite(root_hz) or not 55.0 <= root_hz <= 1_600.0:
        raise ValueError("root_hz must lie in 55.0..=1600.0")
    if not math.isfinite(beat_hz) or not 0.1 <= beat_hz <= 100.0:
        raise ValueError("beat_hz must lie in 0.1..=100.0")
    if not math.isfinite(envelope_depth) or not 0.0 <= envelope_depth <= 1.0:
        raise ValueError("envelope_depth must lie in 0.0..=1.0")
    if not math.isfinite(amplitude) or not 0.0 < amplitude <= 1.0:
        raise ValueError("amplitude must lie in (0.0, 1.0]")
    nyquist = 0.5 * sample_rate_hz
    for ratio, beat_mult in zip(_VOICING_RATIOS[voicing], _VOICING_BEATS[voicing], strict=True):
        if root_hz * ratio - 0.5 * beat_hz * beat_mult < 20.0:
            raise ValueError("harmonic triad lower voice falls below 20 Hz")
        if root_hz * ratio + 0.5 * beat_hz * beat_mult >= nyquist * 0.80:
            raise ValueError("harmonic triad voice frequency approaches or exceeds Nyquist")


def _bs1770_filter_channel(
    samples: npt.NDArray[np.float32],
    sample_rate_hz: int,
) -> npt.NDArray[np.float64]:
    """Apply the two BS.1770 K-weighting stages to one channel."""
    f0 = 1_681.974_450_955_533
    gain_db = 3.999_843_853_973_347
    q0 = 0.707_175_236_955_419_6
    k0 = math.tan(math.pi * f0 / sample_rate_hz)
    vh = 10.0 ** (gain_db / 20.0)
    vb = vh**0.499_666_774_154_541_6
    d0 = 1.0 + k0 / q0 + k0 * k0
    pre_b = (
        (vh + vb * k0 / q0 + k0 * k0) / d0,
        2.0 * (k0 * k0 - vh) / d0,
        (vh - vb * k0 / q0 + k0 * k0) / d0,
    )
    pre_a = (1.0, 2.0 * (k0 * k0 - 1.0) / d0, (1.0 - k0 / q0 + k0 * k0) / d0)

    f1 = 38.135_470_876_024_44
    q1 = 0.500_327_037_323_877_3
    k1 = math.tan(math.pi * f1 / sample_rate_hz)
    d1 = 1.0 + k1 / q1 + k1 * k1
    if sample_rate_hz == 48_000:
        hp_scale = 1.0
    else:
        ref_k1 = math.tan(math.pi * f1 / 48_000.0)
        ref_d1 = 1.0 + ref_k1 / q1 + ref_k1 * ref_k1
        hp_scale = ref_d1 / d1
    hp_b = (hp_scale, -2.0 * hp_scale, hp_scale)
    hp_a = (1.0, 2.0 * (k1 * k1 - 1.0) / d1, (1.0 - k1 / q1 + k1 * k1) / d1)

    sections = [
        (pre_b[0], pre_b[1], pre_b[2], pre_a[1], pre_a[2]),
        (hp_b[0], hp_b[1], hp_b[2], hp_a[1], hp_a[2]),
    ]
    state = [[0.0, 0.0], [0.0, 0.0]]
    out = np.empty(samples.size, dtype=np.float64)
    for idx, s in enumerate(samples.astype(np.float64)):
        out[idx] = _step_cascade(sections, state, float(s))
    return out


def _bs1770_loudness(
    left: npt.NDArray[np.float32],
    right: npt.NDArray[np.float32],
    sample_rate_hz: int,
) -> tuple[float | None, bool]:
    """Return stereo loudness and whether the block gates supplied the result."""
    wl = _bs1770_filter_channel(left, sample_rate_hz)
    wr = _bs1770_filter_channel(right, sample_rate_hz)
    power = wl * wl + wr * wr
    block = max(1, int(round(0.4 * sample_rate_hz)))
    hop = max(1, int(round(0.1 * sample_rate_hz)))
    if power.size >= block:
        csum = np.concatenate(([0.0], np.cumsum(power)))
        starts = np.arange(0, power.size - block + 1, hop)
        energies = (csum[starts + block] - csum[starts]) / float(block)
        abs_gated = [
            float(e)
            for e in energies
            if e > 0.0 and (-0.691 + 10.0 * math.log10(float(e))) >= -70.0
        ]
        if abs_gated:
            mean_abs = sum(abs_gated) / len(abs_gated)
            rel_gate = -0.691 + 10.0 * math.log10(mean_abs) - 10.0
            gated = [e for e in abs_gated if (-0.691 + 10.0 * math.log10(e)) >= rel_gate]
            return -0.691 + 10.0 * math.log10(sum(gated) / len(gated)), True
    mean_power = float(np.mean(power))
    return (-0.691 + 10.0 * math.log10(mean_power), False) if mean_power > 0.0 else (None, False)


_TRUE_PEAK_FIR_2X = np.array(
    [
        -0.004_843_869_890_06,
        0.016_329_486_995_672,
        -0.039_836_273_402_2,
        0.085_150_469_560_678,
        -0.184_445_325_535_391,
        0.627_645_512_271_302,
        0.627_645_512_271_302,
        -0.184_445_325_535_391,
        0.085_150_469_560_678,
        -0.039_836_273_402_2,
        0.016_329_486_995_672,
        -0.004_843_869_890_06,
    ],
    dtype=np.float64,
)


def _true_peak_linear(samples: npt.NDArray[np.float32]) -> float:
    """Measure the largest absolute amplitude across samples and interpolated phases."""
    x = samples.astype(np.float64)
    peak = float(np.max(np.abs(x))) if x.size > 0 else 0.0
    for phase in _TRUE_PEAK_FIR:
        conv = np.convolve(x, np.asarray(phase, dtype=np.float64), mode="full")
        peak = max(peak, float(np.max(np.abs(conv))))
    return peak


def _true_peak_linear_at_rate(samples: npt.NDArray[np.float32], sample_rate_hz: int) -> float:
    """Select true-peak interpolation by rate and retain the original sample peak."""
    if sample_rate_hz in (44_100, 48_000):
        return _true_peak_linear(samples)
    x = samples.astype(np.float64)
    peak = float(np.max(np.abs(x))) if x.size > 0 else 0.0
    if sample_rate_hz in (88_200, 96_000):
        conv = np.convolve(x, _TRUE_PEAK_FIR_2X, mode="full")
        peak = max(peak, float(np.max(np.abs(conv))))
    return peak


def _biquad_mag(section: tuple[float, float, float, float, float], omega: float) -> float:
    """Compute the magnitude response of a biquad at the supplied angular frequency."""
    b0, b1, b2, a1, a2 = section
    c1, s1 = math.cos(omega), math.sin(-omega)
    c2, s2 = math.cos(2.0 * omega), math.sin(-2.0 * omega)
    nr = b0 + b1 * c1 + b2 * c2
    ni = b1 * s1 + b2 * s2
    dr = 1.0 + a1 * c1 + a2 * c2
    di = a1 * s1 + a2 * s2
    return math.sqrt((nr * nr + ni * ni) / (dr * dr + di * di))


def _fir_2x_rms_gain_at_1khz(base_rate_hz: int) -> float:
    """Measure the RMS gain of the two interpolation phases at 1 kHz."""
    omega = 2.0 * math.pi * 1_000.0 / float(base_rate_hz)
    power_sum = 0.0
    for phase in (_TRUE_PEAK_FIR[0], _TRUE_PEAK_FIR[2]):
        re = sum(coeff * math.cos(-tap * omega) for tap, coeff in enumerate(phase))
        im = sum(coeff * math.sin(-tap * omega) for tap, coeff in enumerate(phase))
        power_sum += re * re + im * im
    return math.sqrt(0.5 * power_sum)


def _design_a_weighting_sections(
    filter_rate_hz: int,
    oversampled_2x: bool,
) -> list[tuple[float, float, float, float, float]]:
    """Design three A-weighting sections and normalise their combined response."""
    tau = 2.0 * math.pi
    w1 = tau * 20.598_997
    w2 = tau * 107.652_65
    w3 = tau * 737.862_23
    w4 = tau * 12_194.217
    c = 2.0 * float(filter_rate_hz)

    d1 = (c + w1) ** 2
    s1 = (
        (c * c) / d1,
        (-2.0 * c * c) / d1,
        (c * c) / d1,
        2.0 * (w1 * w1 - c * c) / d1,
        ((c - w1) ** 2) / d1,
    )
    d2 = (c + w2) * (c + w3)
    s2 = (
        (c * c) / d2,
        (-2.0 * c * c) / d2,
        (c * c) / d2,
        2.0 * (w2 * w3 - c * c) / d2,
        ((c - w2) * (c - w3)) / d2,
    )
    d3 = (c + w4) ** 2
    s3 = (
        (w4 * w4) / d3,
        (2.0 * w4 * w4) / d3,
        (w4 * w4) / d3,
        2.0 * (w4 * w4 - c * c) / d3,
        ((c - w4) ** 2) / d3,
    )

    omega_1k = tau * 1_000.0 / float(filter_rate_hz)
    cascade_1k = _biquad_mag(s1, omega_1k) * _biquad_mag(s2, omega_1k) * _biquad_mag(s3, omega_1k)
    interp_1k = _fir_2x_rms_gain_at_1khz(filter_rate_hz // 2) if oversampled_2x else 1.0
    norm = 1.0 / (cascade_1k * interp_1k)
    s1_norm = (s1[0] * norm, s1[1] * norm, s1[2] * norm, s1[3], s1[4])
    return [s1_norm, s2, s3]


def _step_cascade(
    sections: list[tuple[float, float, float, float, float]],
    states: list[list[float]],
    sample: float,
) -> float:
    """Filter one sample through the biquad cascade and advance each section’s state."""
    x = sample
    for (b0, b1, b2, a1, a2), st in zip(sections, states, strict=True):
        out = b0 * x + st[0]
        st[0] = b1 * x - a1 * out + st[1]
        st[1] = b2 * x - a2 * out
        x = out
    return x


def generate_tonnetz_harmony_bed(
    sample_rate_hz: int = 48_000,
    num_samples: int = 48_000,
    *,
    tuning: TuningName = "standard_440",
    anchor_hz: float | None = None,
    beat_hz: float = 6.0,
    entrainment_mode: Literal[
        "binaural_dichotic", "amplitude_modulated", "hybrid"
    ] = "binaural_dichotic",
    am_depth: float = 0.35,
    chord_duration_s: float = 6.0,
    transition_s: float = 0.35,
    harmonic_warmth: float = 0.45,
    gain: float = 0.25,
    seed: int = 42,
    master_lufs: float | None = DEFAULT_TARGET_LUFS,
    ceiling_dbtp: float = DEFAULT_CEILING_DBTP,
) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32], dict[str, Any]]:
    """Synthesize a claim-governed Neo-Riemannian 5-limit Just-Intonation Tonnetz harmony bed.

    Uses the compiled Rust :class:`fluctara_engine.RustTonnetzHarmonyEngine` with a bounded
    5-limit tonic lattice guaranteeing zero cumulative ``81/80`` syntonic-comma pitch drift
    over arbitrarily long sessions, optionally mastered to ``-16 LUFS`` / ``-1 dBTP``.

    Parameters
    ----------
    sample_rate_hz : int
        Audio sample rate in Hz (``44100``, ``48000``, ``88200``, ``96000``, or ``192000`` when
        mastering is enabled).
    num_samples : int
        Number of stereo frames to render (``1..=MAX_FUNCTIONAL_SAMPLES``).
    tuning : TuningName
        Claim-governed tuning anchor profile name.
    anchor_hz : float | None
        Optional explicit tonic frequency in Hz (defaults to the chosen tuning's default root).
    beat_hz : float
        Entrainment beat or AM frequency in Hz (``0.0..=45.0``).
    entrainment_mode : Literal['binaural_dichotic', 'amplitude_modulated', 'hybrid']
        ``"binaural_dichotic"``, ``"amplitude_modulated"``, or ``"hybrid"``.
    am_depth : float
        Amplitude-modulation depth in ``[0.0, 0.85]``.
    chord_duration_s : float
        Hold duration per chord in seconds (``0.5..=120.0``).
    transition_s : float
        Voice-leading glide duration in seconds (``0.05..=chord_duration_s``).
    harmonic_warmth : float
        Warm overtone richness in ``[0.0, 1.0]``.
    gain : float
        Pre-mastering nominal linear gain in ``[0.01, 0.8]``.
    seed : int
        Deterministic 64-bit seed controlling procedural ``P/L/R/N/S`` progression.
    master_lufs : float | None
        Optional ITU-R BS.1770-5 integrated loudness target in LUFS (pass ``None`` for raw PCM).
    ceiling_dbtp : float
        True-peak ceiling in dBTP when ``master_lufs`` is set.

    Returns
    -------
    npt.NDArray[np.float32]
        Left harmony channel.
    npt.NDArray[np.float32]
        Right harmony channel.
    dict[str, Any]
        Final Tonnetz snapshot, governance record and optional mastering telemetry.

    Raises
    ------
    ValueError
        The tuning profile or harmony parameters are invalid.
    """
    profile = TUNING_PROFILES.get(tuning)
    if profile is None:
        raise ValueError(f"unsupported tuning profile: {tuning}")
    assert_non_clinical_carrier_claim(profile.origin, profile.intended_use, profile.stage)
    assert_non_clinical_carrier_claim(
        TONNETZ_HARMONY_GOVERNANCE.origin,
        TONNETZ_HARMONY_GOVERNANCE.intended_use,
        TONNETZ_HARMONY_GOVERNANCE.stage,
    )
    if num_samples < 1 or num_samples > MAX_FUNCTIONAL_SAMPLES:
        raise ValueError(f"num_samples must lie in 1..={MAX_FUNCTIONAL_SAMPLES}")

    import fluctara_engine

    options: dict[str, Any] = {
        "tuning_profile": tuning,
        "entrainment_mode": entrainment_mode,
        "am_depth": am_depth,
        "chord_duration_s": chord_duration_s,
        "transition_s": transition_s,
        "harmonic_warmth": harmonic_warmth,
        "gain": gain,
    }
    if anchor_hz is not None:
        options["anchor_hz"] = anchor_hz

    engine = fluctara_engine.RustTonnetzHarmonyEngine(
        sample_rate_hz,
        beat_hz,
        seed,
        options,
    )
    mastering_meta: dict[str, Any] | None = None
    if master_lufs is not None:
        mastered = engine.render_mastered_stereo(num_samples, master_lufs, ceiling_dbtp)
        left = np.asarray(mastered["left"], dtype=np.float32)
        right = np.asarray(mastered["right"], dtype=np.float32)
        mastering_meta = {
            "input_lufs": float(mastered["input_lufs"]),
            "output_lufs": float(mastered["output_lufs"]),
            "output_true_peak_dbtp": float(mastered["output_true_peak_dbtp"]),
            "applied_gain_db": float(mastered["applied_gain_db"]),
            "ceiling_clamped": bool(mastered["ceiling_clamped"]),
            "gated": bool(mastered["gated"]),
        }
    else:
        raw_l, raw_r = engine.render_stereo(num_samples)
        left = np.asarray(raw_l, dtype=np.float32)
        right = np.asarray(raw_r, dtype=np.float32)

    snap = engine.snapshot()
    meta: dict[str, Any] = {
        "schema_version": FUNCTIONAL_CARRIER_SCHEMA,
        "governance": TONNETZ_HARMONY_GOVERNANCE.public_dict(),
        "tuning": profile.public_dict(),
        "snapshot": dict(snap),
        "mastering": mastering_meta,
    }
    return left, right, meta


__all__ = [
    "CANONICAL_5LIMIT_RATIOS",
    "DAILY_DOSE_REFERENCE_DBA",
    "DEFAULT_CEILING_DBTP",
    "DEFAULT_REFERENCE_SPL_DBA",
    "DEFAULT_TARGET_LUFS",
    "EIGHT_HOUR_SECONDS",
    "FUNCTIONAL_CARRIER_SCHEMA",
    "MAX_FUNCTIONAL_SAMPLES",
    "TONNETZ_HARMONY_GOVERNANCE",
    "TUNING_PROFILES",
    "VELVET_PINK_GOVERNANCE",
    "AcousticDoseObservation",
    "AcousticDoseTracker",
    "DoseStatusName",
    "LoudnessMasterSummary",
    "TuningGovernanceProfile",
    "TuningName",
    "VoicingName",
    "assert_non_clinical_carrier_claim",
    "functional_carrier_catalogue",
    "generate_harmonic_triad",
    "generate_tonnetz_harmony_bed",
    "generate_velvet_pink_carrier",
    "normalise_lufs_dbtp",
    "project_acoustic_dose",
]
