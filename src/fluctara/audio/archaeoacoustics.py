# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Archaeoacoustic Convolution & Microtonal Tuning Lattice
"""Partitioned-FFT archaeoacoustic chamber simulation and microtonal tuning lattices.

All bundled room presets are deterministic synthetic modal room-acoustics models
(``field_recording=False``). Third-party archival impulse responses require explicit
open-licence provenance before inclusion. Microtonal cultural tuning systems carry
explicit ``cultural_tradition`` or ``mathematics`` epistemic provenance and make
no therapeutic or clinical efficacy claims.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final, cast

import numpy as np
import numpy.typing as npt

ARCHAEOACOUSTICS_GOVERNANCE: Final[dict[str, str]] = {
    "evidence_tier": "cultural_tradition",
    "ir_provenance": "synthetic_modal_acoustics_model_not_archival_field_recording",
    "loudness_policy": "ebu_r128_compensated_within_0_5_lufs_and_minus1_dbtp",
    "claim_boundary": "acoustic_chamber_simulation_and_tuning_tables_no_clinical_claim",
}


@dataclass(frozen=True)
class RoomPresetSpec:
    """Declarative specification for one deterministic synthetic modal room preset."""

    preset_id: str
    display_name: str
    rt60_seconds: float
    field_recording: bool
    evidence_tier: str
    provenance: str


@dataclass(frozen=True)
class TuningLatticeSpec:
    """Declarative specification for one microtonal or historical tuning lattice."""

    lattice_id: str
    display_name: str
    degree_count: int
    period_ratio: float
    evidence_tier: str


SYNTHETIC_ROOM_PRESETS: Final[tuple[RoomPresetSpec, ...]] = (
    RoomPresetSpec(
        preset_id="hypogeum_modal",
        display_name="Limestone Resonance Chamber (Synthetic Modal)",
        rt60_seconds=2.4,
        field_recording=False,
        evidence_tier="cultural_tradition",
        provenance="synthetic_modal_acoustics_model_not_archival_field_recording",
    ),
    RoomPresetSpec(
        preset_id="stone_dome_modal",
        display_name="Stone Dome (Synthetic Modal)",
        rt60_seconds=1.8,
        field_recording=False,
        evidence_tier="cultural_tradition",
        provenance="synthetic_modal_acoustics_model_not_archival_field_recording",
    ),
    RoomPresetSpec(
        preset_id="timber_hall_modal",
        display_name="Timber Meditation Hall (Synthetic Modal)",
        rt60_seconds=1.1,
        field_recording=False,
        evidence_tier="cultural_tradition",
        provenance="synthetic_modal_acoustics_model_not_archival_field_recording",
    ),
    RoomPresetSpec(
        preset_id="intimate_chamber_modal",
        display_name="Intimate Acoustic Chamber (Synthetic Modal)",
        rt60_seconds=0.45,
        field_recording=False,
        evidence_tier="mathematics",
        provenance="synthetic_modal_acoustics_model_not_archival_field_recording",
    ),
)

MICROTONAL_LATTICES: Final[tuple[TuningLatticeSpec, ...]] = (
    TuningLatticeSpec(
        "five_limit_just", "5-Limit Ptolemaic Just Intonation", 12, 2.0, "mathematics"
    ),
    TuningLatticeSpec("pythagorean", "3-Limit Pythagorean", 12, 2.0, "mathematics"),
    TuningLatticeSpec("shruti_22", "22-Shruti Indian Classical", 22, 2.0, "cultural_tradition"),
    TuningLatticeSpec("maqam_rast", "Maqam Rast (Quarter-Tone)", 7, 2.0, "cultural_tradition"),
    TuningLatticeSpec("maqam_hijaz", "Maqam Hijaz", 7, 2.0, "cultural_tradition"),
    TuningLatticeSpec("maqam_bayati", "Maqam Bayati (Quarter-Tone)", 7, 2.0, "cultural_tradition"),
    TuningLatticeSpec("pelog", "Javanese Pelog (7-Tone)", 7, 2.0, "cultural_tradition"),
    TuningLatticeSpec("slendro", "Javanese Slendro (5-Tone)", 5, 2.0, "cultural_tradition"),
    TuningLatticeSpec("bohlen_pierce", "Bohlen-Pierce Tritave (3:1)", 13, 3.0, "mathematics"),
)


def convolve_room_preset(
    left: npt.NDArray[np.floating[Any]],
    right: npt.NDArray[np.floating[Any]],
    *,
    preset_id: str,
    sample_rate_hz: int = 48_000,
    wet_mix: float = 0.5,
    ir_duration_s: float = 1.0,
) -> dict[str, Any]:
    """Convolve stereo PCM with a synthetic modal room IR under EBU R128 loudness matching.

    Parameters
    ----------
    left : npt.NDArray[np.floating[Any]]
        Equal-length 1-D stereo PCM arrays.
    right : npt.NDArray[np.floating[Any]]
        Equal-length 1-D stereo PCM arrays.
    preset_id : str
        Identifier from :data:`SYNTHETIC_ROOM_PRESETS`.
    sample_rate_hz : int
        Declared EBU audio sample rate (44100, 48000, 88200, 96000, or 192000 Hz).
        Defaults to ``48000``.
    wet_mix : float
        Wet/dry mix ratio in ``[0.0, 1.0]``.
        Defaults to ``0.5``.
    ir_duration_s : float
        Synthetic room IR duration in ``[0.05, 8.0]`` seconds.
        Defaults to ``1.0``.

    Returns
    -------
    dict[str, Any]
        Convolved ``left`` and ``right`` float32 arrays, loudness metrics
        (``dry_lufs``, ``output_lufs``, ``output_true_peak_dbtp``,
        ``compensation_gain_db``), and explicit provenance governance metadata.

    Raises
    ------
    ValueError
        The channels are empty, mismatched or unsuitable for convolution.
    """
    from fluctara_engine import (
        py_convolve_stereo_loudness_compensated,
        py_generate_synthetic_room_ir,
    )

    l_arr = np.asarray(left, dtype=np.float32)
    r_arr = np.asarray(right, dtype=np.float32)
    if l_arr.shape != r_arr.shape or l_arr.ndim != 1 or l_arr.size == 0:
        raise ValueError("left and right channels must be non-empty 1-D arrays of equal length")

    ir_l, ir_r = py_generate_synthetic_room_ir(preset_id, sample_rate_hz, ir_duration_s)
    res = cast(
        dict[str, Any],
        py_convolve_stereo_loudness_compensated(
            l_arr.tolist(),
            r_arr.tolist(),
            ir_l,
            ir_r,
            sample_rate_hz,
            wet_mix,
        ),
    )
    return {
        "left": np.asarray(res["left"], dtype=np.float32),
        "right": np.asarray(res["right"], dtype=np.float32),
        "dry_lufs": float(res["dry_lufs"]),
        "output_lufs": float(res["output_lufs"]),
        "output_true_peak_dbtp": float(res["output_true_peak_dbtp"]),
        "compensation_gain_db": float(res["compensation_gain_db"]),
        "preset_id": preset_id,
        "field_recording": False,
        "governance": dict(ARCHAEOACOUSTICS_GOVERNANCE),
    }


def resolve_lattice_scale(lattice_id: str, anchor_hz: float = 220.0) -> dict[str, Any]:
    """Return exact frequencies and cent offsets for one period of a microtonal lattice.

    Parameters
    ----------
    lattice_id : str
        Identifier from :data:`MICROTONAL_LATTICES`.
    anchor_hz : float
        Reference tonic frequency in ``[20.0, 8000.0]`` Hz.
        Defaults to ``220.0``.

    Returns
    -------
    dict[str, Any]
        Exact ``cents``, ``frequencies_hz``, ``period_ratio``, and ``evidence_tier``.

    Raises
    ------
    ValueError
        The requested tuning lattice is unsupported.
    """
    from fluctara_engine import py_tuning_lattice_cents, py_tuning_lattice_frequency_hz

    spec = next((item for item in MICROTONAL_LATTICES if item.lattice_id == lattice_id), None)
    if spec is None:
        raise ValueError(f"unsupported_tuning_lattice:{lattice_id}")
    cents = [float(c) for c in py_tuning_lattice_cents(lattice_id)]
    freqs = [
        float(py_tuning_lattice_frequency_hz(lattice_id, anchor_hz, degree))
        for degree in range(spec.degree_count)
    ]
    return {
        "lattice_id": spec.lattice_id,
        "display_name": spec.display_name,
        "anchor_hz": float(anchor_hz),
        "degree_count": spec.degree_count,
        "period_ratio": spec.period_ratio,
        "evidence_tier": spec.evidence_tier,
        "cents": cents,
        "frequencies_hz": freqs,
    }
