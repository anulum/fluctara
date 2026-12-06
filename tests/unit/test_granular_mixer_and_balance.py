# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Granular mixer, crest publication, ratio balance, and catalogue tests
"""End-to-end Rust/Python parity and contract tests for granular ambience."""

from __future__ import annotations

import builtins
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import fluctara_engine
import numpy as np
import pytest

from fluctara.audio.ambient_chunks import AmbientChunkError, render_ambient_chunk
from fluctara.audio.ambient_grains import (
    GRAIN_LIBRARY_CREST_AUTHORITY,
    TARGET_CLIP_RMS,
    GrainLibrary,
    GrainLibraryError,
    load_library,
    normalise_clip,
    write_library,
)
from fluctara.audio.ambient_granular import (
    GrainSchedule,
    render_grains,
    schedule_for,
)
from fluctara.audio.ambient_headroom import (
    BED_CARRIER_BALANCE_AUTHORITY,
    BED_CARRIER_BALANCE_SCHEMA,
    BED_SAMPLE_PEAK_BOUND,
    BED_TO_CARRIER_RATIO_STEPS_DB,
    PEAK_SUM_CEILING_LINEAR,
    REFERENCE_BED_TO_CARRIER_RATIO_DB,
    admit_bed,
    solve_bed_carrier_balance,
    solve_carrier_plan_balance,
)
from fluctara.audio.ambient_stream import AmbientSpan, AmbientStreamError, stream_source
from fluctara.audio.soundscape_library import (
    ACTIVE_SOURCE_VERSION,
    EXTENDED_SOURCE_VERSION,
    GRANULAR_GENERATOR_VERSION,
    GRANULAR_REFERENCE_OVERLAP,
    GRANULAR_SOURCE_VERSION,
    SoundscapePackageRequest,
    bind_granular_catalogue_source,
    build_soundscape_package,
    get_soundscape_source,
    list_soundscape_sources,
)
from fluctara.audio.synthesizer import (
    AudioSynthesizer,
    EnvironmentalMixParams,
    EnvironmentalProbeParams,
    EnvironmentalSourceParams,
)
from fluctara.contracts.ambient_playback import AmbientCarrier, AmbientChunkRequest

_GOLDEN_MIX_FIXTURE = Path(__file__).parents[1] / "fixtures" / "environmental_mixer_golden_v1.json"


def _build_temp_library(
    directory: Path,
    *,
    library_id: str = "rain-test",
    sample_rate_hz: int = 48_000,
    seed: int = 101,
    clip_seconds: tuple[float, ...] = (2.0, 1.8),
) -> tuple[GrainLibrary, str]:
    """Create a real verified grain library on disk and return (library, manifest_json)."""
    rng = np.random.default_rng(seed)
    clips: list[tuple[str, np.ndarray[Any, np.dtype[np.float32]]]] = []
    for idx, seconds in enumerate(clip_seconds):
        frames = int(round(seconds * sample_rate_hz))
        raw = rng.uniform(-0.5, 0.5, frames).astype(np.float32)
        clips.append((f"clip_{idx}.wav", normalise_clip(raw)))
    write_library(
        directory,
        library_id=library_id,
        library_version="2026.12.03",
        sample_rate_hz=sample_rate_hz,
        clips=clips,
    )
    loaded = load_library(directory)
    manifest_json = (directory / "manifest.json").read_text(encoding="utf-8")
    return loaded, manifest_json


def _binaural_carrier(
    frames: int,
    *,
    sample_rate_hz: int = 48_000,
    left_hz: float = 200.0,
    right_hz: float = 210.0,
    amplitude: float = 0.7,
    phase: float = 0.0,
) -> list[np.ndarray[Any, np.dtype[np.float32]]]:
    t = np.arange(frames, dtype=np.float64) / float(sample_rate_hz)
    return [
        (amplitude * np.sin(2.0 * np.pi * left_hz * t + phase)).astype(np.float32),
        (amplitude * np.sin(2.0 * np.pi * right_hz * t + phase)).astype(np.float32),
    ]


# ---------------------------------------------------------------------------
# Live Rust vs Python bit-exact granular render parity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sample_rate_hz", "grain_seconds", "overlap", "start_frame", "frame_count"),
    [
        (48_000, 1.2, 16, 0, 12_000),
        (48_000, 1.5, 16, 1_000_000_007, 16_384),
        (44_100, 1.2, 16, 54_321, 11_025),
        (48_000, 0.25, 4, 987_654, 8_192),
    ],
)
def test_live_rust_and_python_render_grains_are_bit_exact(
    tmp_path: Path,
    sample_rate_hz: int,
    grain_seconds: float,
    overlap: int,
    start_frame: int,
    frame_count: int,
) -> None:
    """Rust py_render_grains and Python render_grains agree with zero-ULP bit equality."""
    lib, _ = _build_temp_library(
        tmp_path / f"lib_{sample_rate_hz}_{overlap}",
        sample_rate_hz=sample_rate_hz,
        clip_seconds=(2.0, 2.2),
    )
    schedule = schedule_for(sample_rate_hz, grain_seconds, overlap)
    seed = 20260907

    py_pcm = render_grains(lib, schedule, seed, start_frame, frame_count)
    rust_pcm = AudioSynthesizer(sample_rate_hz).render_grains_native(
        lib.samples,
        [(clip.start_frame, clip.frame_count) for clip in lib.clips],
        schedule.grain_frames,
        schedule.overlap,
        seed,
        start_frame,
        frame_count,
    )
    assert py_pcm.dtype == np.float32
    assert rust_pcm.dtype == np.float32
    assert py_pcm.tobytes() == rust_pcm.tobytes()

    # Ragged chunk equivalence holds on the compiled Rust path too.
    split = frame_count // 3
    part_a = AudioSynthesizer(sample_rate_hz).render_grains_native(
        lib.samples,
        [(clip.start_frame, clip.frame_count) for clip in lib.clips],
        schedule.grain_frames,
        schedule.overlap,
        seed,
        start_frame,
        split,
    )
    part_b = AudioSynthesizer(sample_rate_hz).render_grains_native(
        lib.samples,
        [(clip.start_frame, clip.frame_count) for clip in lib.clips],
        schedule.grain_frames,
        schedule.overlap,
        seed,
        start_frame + split,
        frame_count - split,
    )
    assert np.concatenate([part_a, part_b]).tobytes() == rust_pcm.tobytes()


def test_render_grains_native_validation_and_unavailable_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty/non-1D inputs raise ValueError; missing native extension raises RuntimeError."""
    synth = AudioSynthesizer(48_000)
    with pytest.raises(ValueError, match="non-empty one-dimensional"):
        synth.render_grains_native(np.empty(0, dtype=np.float32), [(0, 0)], 16, 4, 1, 0, 16)
    with pytest.raises(ValueError, match="non-empty one-dimensional"):
        synth.render_grains_native(np.zeros((2, 4), dtype=np.float32), [(0, 4)], 4, 2, 1, 0, 4)

    real_import = builtins.__import__

    def _block_engine(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "fluctara_engine":
            raise ImportError("blocked")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _block_engine)
    with pytest.raises(RuntimeError, match="granular renderer unavailable"):
        synth.render_grains_native(np.ones(64, dtype=np.float32), [(0, 64)], 16, 4, 1, 0, 16)


# ---------------------------------------------------------------------------
# Source crest publication (GrainLibrary + GrainClip + Rust observation)
# ---------------------------------------------------------------------------


def test_grain_library_and_clip_publish_crest_and_validate_target_rms(tmp_path: Path) -> None:
    """GrainLibrary and GrainClip publish deterministic and measured crest with guards."""
    lib, _ = _build_temp_library(tmp_path / "crest_lib", seed=77)
    crest = lib.crest()
    doc = crest.document()
    assert doc["authority"] == GRAIN_LIBRARY_CREST_AUTHORITY
    assert math.isclose(crest.target_clip_rms_linear, TARGET_CLIP_RMS, rel_tol=0.0, abs_tol=1e-12)
    assert math.isclose(crest.material_peak_linear, lib.material_peak_linear, abs_tol=1e-12)
    expected_material_ratio = lib.material_peak_linear / TARGET_CLIP_RMS
    assert math.isclose(crest.material_crest_factor_linear, expected_material_ratio, abs_tol=1e-12)
    assert math.isclose(
        crest.material_crest_factor_db,
        20.0 * math.log10(expected_material_ratio),
        abs_tol=1e-12,
    )
    assert math.isclose(crest.measured_rms_linear, lib.measured_rms_linear, abs_tol=1e-12)
    assert math.isclose(
        crest.measured_crest_factor_db,
        20.0 * math.log10(lib.material_peak_linear / lib.measured_rms_linear),
        abs_tol=1e-12,
    )

    clip0 = lib.clips[0]
    assert math.isclose(
        clip0.crest_factor_linear(), clip0.peak / TARGET_CLIP_RMS, rel_tol=0.0, abs_tol=1e-12
    )
    assert math.isclose(
        clip0.crest_factor_db(),
        20.0 * math.log10(clip0.peak / TARGET_CLIP_RMS),
        rel_tol=0.0,
        abs_tol=1e-12,
    )
    assert clip0.crest_factor_linear(0.0) == 0.0
    assert clip0.crest_factor_linear(float("nan")) == 0.0
    assert clip0.crest_factor_db(0.0) == float("-inf")

    # Degenerate library instances (empty / invalid target_clip_rms) cover edge branches.
    degenerate = GrainLibrary(
        library_id="empty",
        library_version="0",
        sample_rate_hz=48_000,
        samples_sha256="0" * 64,
        clips=(),
        samples=np.empty(0, dtype=np.float32),
        target_clip_rms=0.0,
    )
    assert degenerate.material_peak_linear == 0.0
    assert degenerate.material_crest_factor_linear == 0.0
    assert degenerate.material_crest_factor_db == float("-inf")
    assert degenerate.measured_rms_linear == 0.0
    deg_crest = degenerate.crest()
    assert deg_crest.measured_crest_factor_linear == 0.0
    assert deg_crest.measured_crest_factor_db == float("-inf")

    # Rust py_observe_source_crest matches Python's RMS/peak/crest over the rendered bed.
    schedule = schedule_for(48_000, 1.2, 16)
    bed = render_grains(lib, schedule, 20260907, 0, 24_000)
    obs = json.loads(fluctara_engine.py_observe_source_crest(bed.tolist()))
    expected_rms = float(np.sqrt(np.mean(bed.astype(np.float64) ** 2)))
    expected_peak = float(np.max(np.abs(bed)))
    assert math.isclose(obs["rms_linear"], expected_rms, abs_tol=1e-9)
    assert math.isclose(obs["sample_peak_linear"], expected_peak, abs_tol=1e-9)
    assert math.isclose(
        obs["crest_factor_db"], 20.0 * math.log10(expected_peak / expected_rms), abs_tol=1e-6
    )
    assert obs["authority"] == "observed_interval_crest_not_session_peak_bound"

    # Invalid target_clip_rms values in manifest.json are rejected fail-closed.
    manifest_path = tmp_path / "crest_lib" / "manifest.json"
    original = json.loads(manifest_path.read_text(encoding="utf-8"))
    for bad_value in (True, "0.02", 0.0, -0.02, 1.2):
        tampered = {**original, "target_clip_rms": bad_value}
        manifest_path.write_text(json.dumps(tampered), encoding="utf-8")
        with pytest.raises(GrainLibraryError, match="target_clip_rms"):
            load_library(tmp_path / "crest_lib")


# ---------------------------------------------------------------------------
# Bed-to-carrier ratio balance contract & Rust/Python parity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("policy", ["derive_carrier_scale", "fixed_carrier"])
@pytest.mark.parametrize("ratio_db", BED_TO_CARRIER_RATIO_STEPS_DB)
def test_rust_and_python_balance_solvers_agree_across_ladder_and_policies(
    policy: Literal["derive_carrier_scale", "fixed_carrier"],
    ratio_db: float,
) -> None:
    """Rust py_solve_bed_carrier_balance and Python solve_bed_carrier_balance agree to < 1e-12."""
    py_sol = solve_bed_carrier_balance(
        carrier_peak_linear=0.7,
        carrier_crest_linear=math.sqrt(2.0),
        bed_reference_rms_linear=0.0201,
        bed_crest_db=16.0,
        requested_ratio_db=ratio_db,
        peak_sum_ceiling_linear=0.86,
        policy=policy,
    )
    rust_sol = json.loads(
        fluctara_engine.py_solve_bed_carrier_balance(
            0.7,
            math.sqrt(2.0),
            0.0201,
            16.0,
            ratio_db,
            0.86,
            policy,
        )
    )
    doc = py_sol.document()
    assert doc["schema_version"] == BED_CARRIER_BALANCE_SCHEMA
    assert doc["authority"] == BED_CARRIER_BALANCE_AUTHORITY
    assert py_sol.policy == rust_sol["policy"]
    assert py_sol.clamped == rust_sol["clamped"]
    for field in (
        "requested_ratio_db",
        "achieved_ratio_db",
        "carrier_scale_linear",
        "carrier_gain_db",
        "scaled_carrier_peak_linear",
        "scaled_carrier_rms_dbfs",
        "bed_gain_linear",
        "bed_gain_db",
        "resulting_bed_rms_dbfs",
        "predicted_peak_sum_linear",
        "peak_sum_ceiling_linear",
    ):
        assert math.isclose(getattr(py_sol, field), rust_sol[field], rel_tol=0.0, abs_tol=1e-12), (
            f"field {field} drifted for policy={policy} ratio={ratio_db}"
        )


def test_balance_solver_branches_plan_wrapper_and_headroom_invariance() -> None:
    """Cover every balance solver branch, plan helper, and prove BED_SAMPLE_PEAK_BOUND untouched."""
    # Hearing-safety constant BED_SAMPLE_PEAK_BOUND and admit_bed remain untouched.
    assert BED_SAMPLE_PEAK_BOUND == 1.0

    # Quiet ratio under fixed_carrier needs no clamping.
    unclamped = solve_bed_carrier_balance(
        carrier_peak_linear=0.4,
        bed_reference_rms_linear=0.02,
        bed_crest_db=16.0,
        requested_ratio_db=-30.0,
        peak_sum_ceiling_linear=PEAK_SUM_CEILING_LINEAR,
        policy="fixed_carrier",
    )
    assert unclamped.clamped is False
    assert unclamped.carrier_gain_db == 0.0
    assert unclamped.achieved_ratio_db == -30.0

    # Quiet ratio under derive_carrier_scale also needs no carrier attenuation.
    no_atten = solve_bed_carrier_balance(
        carrier_peak_linear=0.3,
        bed_reference_rms_linear=0.02,
        bed_crest_db=12.0,
        requested_ratio_db=-22.0,
        peak_sum_ceiling_linear=PEAK_SUM_CEILING_LINEAR,
        policy="derive_carrier_scale",
    )
    assert no_atten.carrier_scale_linear == 1.0
    assert no_atten.carrier_gain_db == 0.0

    # Validation refusals across all parameters.
    with pytest.raises(ValueError, match="carrier_peak_linear"):
        solve_bed_carrier_balance(
            carrier_peak_linear=0.0, bed_reference_rms_linear=0.02, bed_crest_db=16.0
        )
    with pytest.raises(ValueError, match="carrier_crest_linear"):
        solve_bed_carrier_balance(
            carrier_peak_linear=0.5,
            carrier_crest_linear=0.5,
            bed_reference_rms_linear=0.02,
            bed_crest_db=16.0,
        )
    with pytest.raises(ValueError, match="bed_reference_rms_linear"):
        solve_bed_carrier_balance(
            carrier_peak_linear=0.5, bed_reference_rms_linear=0.0, bed_crest_db=16.0
        )
    with pytest.raises(ValueError, match="bed_crest_db"):
        solve_bed_carrier_balance(
            carrier_peak_linear=0.5, bed_reference_rms_linear=0.02, bed_crest_db=70.0
        )
    with pytest.raises(ValueError, match="bed_to_carrier_ratio_db"):
        solve_bed_carrier_balance(
            carrier_peak_linear=0.5,
            bed_reference_rms_linear=0.02,
            bed_crest_db=16.0,
            requested_ratio_db=1.0,
        )
    with pytest.raises(ValueError, match="peak_sum_ceiling_linear"):
        solve_bed_carrier_balance(
            carrier_peak_linear=0.5,
            bed_reference_rms_linear=0.02,
            bed_crest_db=16.0,
            peak_sum_ceiling_linear=1.2,
        )
    with pytest.raises(ValueError, match="carrier_peak_exceeds_ceiling"):
        solve_bed_carrier_balance(
            carrier_peak_linear=0.9,
            bed_reference_rms_linear=0.02,
            bed_crest_db=16.0,
            peak_sum_ceiling_linear=0.86,
            policy="fixed_carrier",
        )
    # An unknown policy breaks the typed signature on purpose, so it is called untyped.
    solve_untyped: Callable[..., object] = solve_bed_carrier_balance
    with pytest.raises(ValueError, match="unsupported_carrier_balance_policy"):
        solve_untyped(
            carrier_peak_linear=0.5,
            bed_reference_rms_linear=0.02,
            bed_crest_db=16.0,
            policy="other",
        )
    with pytest.raises(ValueError, match="unsupported_carrier_balance_policy"):
        fluctara_engine.py_solve_bed_carrier_balance(
            0.5, math.sqrt(2.0), 0.02, 16.0, -13.0, 0.86, "other"
        )

    # Multi-scene carrier plan wrapper + unqualifiable scene refusal + admit_bed invariance.
    plan = AmbientCarrier.model_validate(
        {
            "loop": False,
            "scenes": [
                {
                    "duration_ms": 60_000,
                    "transition_in_ms": 2_000,
                    "transition_curve": "raised-cosine",
                    "body": {
                        "type": "binaural",
                        "carrier_hz": 200.0,
                        "beat_hz": 10.0,
                        "amplitude": 0.7,
                    },
                }
            ],
        }
    )
    admission = admit_bed(plan, -14.0)
    assert admission.outcome == "clamped"
    assert admission.gain_db is not None and math.isclose(admission.gain_db, -14.3676, abs_tol=0.02)

    plan_sol = solve_carrier_plan_balance(
        plan,
        bed_reference_rms_linear=0.0201,
        bed_crest_db=16.0,
        requested_ratio_db=REFERENCE_BED_TO_CARRIER_RATIO_DB,
        peak_sum_ceiling_linear=0.86,
    )
    assert math.isclose(plan_sol.scaled_carrier_peak_linear, 0.430, abs_tol=0.002)

    noise_plan = AmbientCarrier.model_validate(
        {
            "loop": False,
            "scenes": [
                {
                    "duration_ms": 60_000,
                    "transition_in_ms": 2_000,
                    "transition_curve": "linear",
                    "body": {"type": "noise", "color": "pink", "amplitude": 0.3},
                }
            ],
        }
    )
    with pytest.raises(ValueError, match="ambient_bed_scene_unqualifiable"):
        solve_carrier_plan_balance(
            noise_plan,
            bed_reference_rms_linear=0.02,
            bed_crest_db=16.0,
        )


# ---------------------------------------------------------------------------
# Granular mixer path, v1 byte-identity, and 2.0.0 catalogue
# ---------------------------------------------------------------------------


def test_unset_ratio_preserves_byte_identical_v1_procedural_output_and_hashes() -> None:
    """Leaving bed_to_carrier_ratio_db unset produces exact v1 golden hashes and samples."""
    fixture = json.loads(_GOLDEN_MIX_FIXTURE.read_text(encoding="utf-8"))
    frames = int(fixture["frames"])
    carrier = _binaural_carrier(
        frames, sample_rate_hz=48_000, left_hz=400.0, right_hz=410.0, amplitude=0.2, phase=0.3
    )
    params = EnvironmentalMixParams(
        source=EnvironmentalSourceParams(
            kind="rain",
            source_id="golden-rain",
            source_version="fluctara-procedural-environment-v1",
            seed=42,
        ),
        channel_map=["left_ear", "right_ear"],
        bed_routes=[
            {"source_channel": 0, "output_channel": 0, "gain_db": 0.0},
            {"source_channel": 0, "output_channel": 1, "gain_db": 0.0},
        ],
        probes=[
            EnvironmentalProbeParams(
                probe_id="golden-binaural",
                kind="binaural",
                channels=[0, 1],
                carrier_hz=400.0,
                secondary_carrier_hz=410.0,
                spectral_half_width_hz=2.0,
                min_spectral_margin_db=6.0,
            )
        ],
        start_frame=12_345,
        carrier_gain_db=0.0,
        bed_gain_db=-36.0,
        true_peak_ceiling_dbtp=-1.0,
        bed_to_carrier_ratio_db=None,
    )
    output, environmental, receipt = AudioSynthesizer(48_000).environmental_mix(carrier, params)
    assert len(output) == len(environmental) == 2
    assert "bed_to_carrier_ratio_db" not in receipt
    assert "derived_bed_gain_db" not in receipt
    assert "observed_bed_to_carrier_ratio_db" not in receipt
    assert "source_crest" not in receipt
    assert "granular" not in receipt["source"]
    assert {
        "request_sha256": receipt["request_sha256"],
        "carrier_sha256": receipt["carrier"]["sha256"],
        "environmental_sha256": receipt["environmental"]["sha256"],
        "composite_sha256": receipt["composite"]["sha256"],
        "receipt_sha256": receipt["receipt_sha256"],
    } == fixture["sha256"]


def test_granular_catalogue_entries_leave_1_0_0_untouched_and_drive_end_to_end_mix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.0.0 granular entries fail closed on transport/build and mix end-to-end when bound."""
    # 1.0.0 / 0.9.0 / 1.1.0 untouched.
    active_100 = list_soundscape_sources()
    assert len(active_100) == 7
    assert all(src["version"] == ACTIVE_SOURCE_VERSION for src in active_100)
    assert len(list_soundscape_sources(include_withdrawn=True)) == 8
    assert len(list_soundscape_sources(include_extended=True)) == 14
    assert all(
        src["version"] in {ACTIVE_SOURCE_VERSION, EXTENDED_SOURCE_VERSION}
        for src in list_soundscape_sources(include_extended=True)
    )

    with_granular = list_soundscape_sources(include_granular=True)
    granular_only = [src for src in with_granular if src["version"] == GRANULAR_SOURCE_VERSION]
    assert len(granular_only) == 7
    assert {src["kind"] for src in granular_only} == {
        "rain",
        "forest",
        "stream",
        "ocean",
        "wind",
        "fire",
        "night",
    }
    for src in granular_only:
        assert src["lifecycle"] == "pending_material"
        assert src["source_class"] == "granular_recorded"
        assert src["field_recording"] is True
        assert src["third_party_assets"] is True
        assert src["generator_algorithm"] == GRANULAR_GENERATOR_VERSION
        assert src["granular_schedule"]["overlap"] == GRANULAR_REFERENCE_OVERLAP
        assert src["level_profile"]["reference_bed_to_carrier_ratio_db"] == -13
        assert "published_material_crest_millidb" not in src["level_profile"]

    rain_record = get_soundscape_source("granular-gentle-rain", GRANULAR_SOURCE_VERSION)
    assert rain_record["granular_schedule"]["grain_duration_ms"] == 1_200
    ocean_record = get_soundscape_source("granular-gentle-ocean", GRANULAR_SOURCE_VERSION)
    assert ocean_record["granular_schedule"]["grain_duration_ms"] == 1_500

    # Transport, streaming, and package build ALL fail closed on pending_material.
    with pytest.raises(ValueError, match="pending_material"):
        build_soundscape_package(
            SoundscapePackageRequest(
                source_id="granular-gentle-rain",
                source_version=GRANULAR_SOURCE_VERSION,
                sample_rate_hz=48_000,
                frame_count=48_000,
            )
        )
    chunk_req = AmbientChunkRequest.model_validate(
        {
            "schema_version": "fluctara.ambient-chunk-request.v1",
            "source_id": "granular-gentle-rain",
            "source_version": GRANULAR_SOURCE_VERSION,
            "sample_rate_hz": 48_000,
            "start_frame": 0,
            "frame_count": 48_000,
            "request_id": "req-granular-refuse",
            "playback_epoch": 1,
            "selection_revision": 1,
        }
    )
    with pytest.raises(AmbientChunkError) as chunk_exc:
        render_ambient_chunk(chunk_req)
    assert chunk_exc.value.status == 410
    assert chunk_exc.value.code == "ambient_source_inactive"
    with pytest.raises(AmbientStreamError, match="not active"):
        list(
            stream_source(
                AmbientSpan(
                    source_id="granular-gentle-rain",
                    source_version=GRANULAR_SOURCE_VERSION,
                    sample_rate_hz=48_000,
                    start_frame=0,
                    frame_count=48_000,
                )
            )
        )

    # Binding a verified library publishes material crest and drives granular mixing at -13 dB.
    lib_a, manifest_a = _build_temp_library(
        tmp_path / "lib_a", library_id="rain-clean", sample_rate_hz=48_000, seed=11
    )
    lib_b, manifest_b = _build_temp_library(
        tmp_path / "lib_b", library_id="stream-clean", sample_rate_hz=48_000, seed=22
    )
    bound = bind_granular_catalogue_source("granular-gentle-rain", lib_a)
    assert bound.record["lifecycle"] == "pending_material"
    assert bound.record["level_profile"]["library_samples_sha256"] == lib_a.samples_sha256
    assert bound.record["level_profile"]["published_material_crest_millidb"] > 0
    assert bound.schedule == GrainSchedule(grain_frames=57_600, overlap=16)

    # Binding errors (non-granular record, bad rate).
    with pytest.raises(ValueError, match="catalogue_record_is_not_granular"):
        bind_granular_catalogue_source("procedural-gentle-rain", lib_a, version="1.0.0")
    bad_rate_lib = GrainLibrary(
        library_id="bad-rate",
        library_version="1",
        sample_rate_hz=32_000,
        samples_sha256=lib_a.samples_sha256,
        clips=lib_a.clips,
        samples=lib_a.samples,
    )
    with pytest.raises(ValueError, match="granular_sample_rate_not_supported"):
        bind_granular_catalogue_source("granular-gentle-rain", bad_rate_lib)

    # Solve balance at -13 dB from rendered crest and run guarded granular crossfade mix.
    frames = 48_000
    carrier = _binaural_carrier(frames, left_hz=200.0, right_hz=210.0, amplitude=0.7)
    rendered_bed = render_grains(lib_a, bound.schedule, bound.mixer_source.seed, 0, frames)
    rendered_crest = json.loads(fluctara_engine.py_observe_source_crest(rendered_bed.tolist()))
    balance = solve_bed_carrier_balance(
        carrier_peak_linear=0.7,
        bed_reference_rms_linear=rendered_crest["rms_linear"],
        bed_crest_db=rendered_crest["crest_factor_db"],
        requested_ratio_db=REFERENCE_BED_TO_CARRIER_RATIO_DB,
        peak_sum_ceiling_linear=0.80,
        policy="derive_carrier_scale",
    )
    bound_b = bind_granular_catalogue_source("granular-gentle-stream", lib_b)
    assert bound_b.mixer_source.granular is not None
    params = EnvironmentalMixParams(
        source=bound.mixer_source,
        channel_map=["left_ear", "right_ear"],
        bed_routes=[
            {"source_channel": 0, "output_channel": 0, "gain_db": 0.0},
            {"source_channel": 0, "output_channel": 1, "gain_db": 0.0},
        ],
        probes=[
            EnvironmentalProbeParams(
                probe_id="binaural-granular",
                kind="binaural",
                channels=[0, 1],
                carrier_hz=200.0,
                secondary_carrier_hz=210.0,
                spectral_half_width_hz=1.0,
                min_spectral_margin_db=6.0,
            )
        ],
        carrier_gain_db=balance.carrier_gain_db,
        bed_gain_db=-30.0,
        true_peak_ceiling_dbtp=-1.0,
        bed_to_carrier_ratio_db=REFERENCE_BED_TO_CARRIER_RATIO_DB,
        crossfade={
            "previous_source": {
                "kind": bound_b.mixer_source.kind,
                "source_id": bound_b.mixer_source.source_id,
                "source_version": bound_b.mixer_source.source_version,
                "seed": bound_b.mixer_source.seed,
                "granular": {
                    "library_id": bound_b.mixer_source.granular.library_id,
                    "library_version": bound_b.mixer_source.granular.library_version,
                    "library_samples_sha256": bound_b.mixer_source.granular.library_samples_sha256,
                    "grain_frames": bound_b.mixer_source.granular.grain_frames,
                    "overlap": bound_b.mixer_source.granular.overlap,
                },
            },
            "start_frame": 8_000,
            "frame_count": 16_000,
        },
    )
    synth = AudioSynthesizer(48_000)
    output, env, receipt = synth.granular_environmental_mix(
        carrier,
        params,
        library_manifest_json=manifest_a,
        library_samples=lib_a.samples,
        previous_library_manifest_json=manifest_b,
        previous_library_samples=lib_b.samples,
        ultrasonic_bed_guard=True,
    )
    assert receipt["passed"] is True, receipt["violations"]
    assert len(output) == len(env) == 2
    assert receipt["derived_bed_gain_db"] > 0.0
    assert math.isclose(
        receipt["observed_bed_to_carrier_ratio_db"],
        REFERENCE_BED_TO_CARRIER_RATIO_DB,
        abs_tol=0.05,
    )
    assert receipt["source_crest"]["authority"] == "observed_interval_crest_not_session_peak_bound"
    assert fluctara_engine.py_verify_environmental_mix_receipt(
        json.dumps(receipt, separators=(",", ":"), sort_keys=True)
    )

    # Verify procedural ratio mode through environmental_mix().
    proc_ratio_params = EnvironmentalMixParams(
        source=EnvironmentalSourceParams(
            kind="rain",
            source_id="proc-ratio",
            source_version="fluctara-procedural-environment-v1",
            seed=42,
        ),
        channel_map=["left_ear", "right_ear"],
        bed_routes=[
            {"source_channel": 0, "output_channel": 0, "gain_db": 0.0},
            {"source_channel": 0, "output_channel": 1, "gain_db": 0.0},
        ],
        probes=params.probes,
        carrier_gain_db=-3.0,
        bed_gain_db=-30.0,
        true_peak_ceiling_dbtp=-1.0,
        bed_to_carrier_ratio_db=-16.0,
    )
    _, _, proc_receipt = synth.environmental_mix(carrier, proc_ratio_params)
    assert proc_receipt["passed"] is True
    assert math.isclose(proc_receipt["observed_bed_to_carrier_ratio_db"], -16.0, abs_tol=0.05)

    # Granular mix in attenuation mode (no ratio target).
    plain_granular_params = EnvironmentalMixParams(
        source=bound.mixer_source,
        channel_map=["left_ear", "right_ear"],
        bed_routes=params.bed_routes,
        probes=params.probes,
        carrier_gain_db=0.0,
        bed_gain_db=-18.0,
        true_peak_ceiling_dbtp=-1.0,
    )
    _, _, plain_g_receipt = synth.granular_environmental_mix(
        carrier,
        plain_granular_params,
        library_manifest_json=manifest_a,
        library_samples=lib_a.samples,
    )
    assert plain_g_receipt["passed"] is True
    assert "bed_to_carrier_ratio_db" not in plain_g_receipt

    # Calling environmental_mix with a granular source fails closed (no material supplied).
    with pytest.raises(ValueError, match="granular_material_required"):
        synth.environmental_mix(carrier, plain_granular_params)

    # Boundary validation branches on granular_environmental_mix.
    with pytest.raises(ValueError, match="sample_budget"):
        synth.granular_environmental_mix(
            carrier,
            plain_granular_params,
            library_manifest_json=manifest_a,
            library_samples=lib_a.samples,
            sample_budget=0,
        )
    with pytest.raises(ValueError, match="at least one carrier"):
        synth.granular_environmental_mix(
            [],
            plain_granular_params,
            library_manifest_json=manifest_a,
            library_samples=lib_a.samples,
        )
    with pytest.raises(ValueError, match="non-empty one-dimensional"):
        synth.granular_environmental_mix(
            [np.empty(0, dtype=np.float32)],
            plain_granular_params,
            library_manifest_json=manifest_a,
            library_samples=lib_a.samples,
        )
    with pytest.raises(ValueError, match="identical frame counts"):
        synth.granular_environmental_mix(
            [carrier[0], carrier[1][:100]],
            plain_granular_params,
            library_manifest_json=manifest_a,
            library_samples=lib_a.samples,
        )
    with pytest.raises(ValueError, match="sample budget"):
        synth.granular_environmental_mix(
            carrier,
            plain_granular_params,
            library_manifest_json=manifest_a,
            library_samples=lib_a.samples,
            sample_budget=10,
        )
    bad_carrier = [carrier[0].copy(), carrier[1].copy()]
    bad_carrier[0][0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        synth.granular_environmental_mix(
            bad_carrier,
            plain_granular_params,
            library_manifest_json=manifest_a,
            library_samples=lib_a.samples,
        )
    with pytest.raises(ValueError, match="library_samples"):
        synth.granular_environmental_mix(
            carrier,
            plain_granular_params,
            library_manifest_json=manifest_a,
            library_samples=np.empty(0, dtype=np.float32),
        )
    with pytest.raises(ValueError, match="supplied together"):
        synth.granular_environmental_mix(
            carrier,
            plain_granular_params,
            library_manifest_json=manifest_a,
            library_samples=lib_a.samples,
            previous_library_manifest_json=manifest_b,
        )
    with pytest.raises(ValueError, match="previous_library_samples"):
        synth.granular_environmental_mix(
            carrier,
            plain_granular_params,
            library_manifest_json=manifest_a,
            library_samples=lib_a.samples,
            previous_library_manifest_json=manifest_b,
            previous_library_samples=np.empty(0, dtype=np.float32),
        )
    # Procedural source routed through granular_environmental_mix without granular spec works.
    plain_proc_params = EnvironmentalMixParams(
        source=EnvironmentalSourceParams(
            kind="rain",
            source_id="proc-plain",
            source_version="fluctara-procedural-environment-v1",
            seed=42,
        ),
        channel_map=["left_ear", "right_ear"],
        bed_routes=params.bed_routes,
        probes=params.probes,
        carrier_gain_db=0.0,
        bed_gain_db=-30.0,
        true_peak_ceiling_dbtp=-1.0,
    )
    _, _, pp_receipt = synth.granular_environmental_mix(
        carrier,
        plain_proc_params,
        library_manifest_json=manifest_a,
        library_samples=lib_a.samples,
    )
    assert pp_receipt["passed"] is True

    real_import = builtins.__import__

    def _block_engine(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "fluctara_engine":
            raise ImportError("blocked")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _block_engine)
    with pytest.raises(RuntimeError, match="granular mixer unavailable"):
        synth.granular_environmental_mix(
            carrier,
            plain_granular_params,
            library_manifest_json=manifest_a,
            library_samples=lib_a.samples,
        )
