# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frozen audiovisual scene contract qualification
"""Qualify rational sample mapping, real figure gates and audio compatibility."""

import json
from dataclasses import replace
from fractions import Fraction
from math import ceil, pi
from pathlib import Path

import pytest
from pydantic import ValidationError

from fluctara.contracts.studio_audiovisual import (
    StudioAudiovisualSettings,
    StudioVideoSettings,
    VideoFrameRate,
    VideoSceneCue,
)
from fluctara.contracts.studio_export import (
    ExportSettings,
    StudioExportManifest,
    studio_export_manifest_digest,
    studio_export_manifest_json,
)
from fluctara.visualization import vocabulary
from tests.unit.test_studio_export_contract import completed_job, manifest_payload


def test_shared_typescript_vectors_keep_original_clock_and_canonical_manifest() -> None:
    """Standalone copies of the Python/TypeScript vectors retain exact input and sample maps."""
    value: object = json.loads(
        (Path(__file__).parents[1] / "fixtures/studio-audiovisual-vectors.json").read_text()
    )
    assert isinstance(value, dict)
    vectors = value["clock_vectors"]
    assert isinstance(vectors, list)
    for vector in vectors:
        assert isinstance(vector, dict)
        plan = StudioVideoSettings.model_validate(vector["settings"])
        frames, rate = vector["audio_frames"], vector["sample_rate_hz"]
        assert isinstance(frames, int) and isinstance(rate, int)
        assert plan.video_frame_count(frames, rate) == vector["video_frames"]
        for position in vector["positions"]:
            index = position["video_frame"]
            assert plan.audio_frame(index, frames, rate) == position["audio_frame"]
            cue, angle = plan.scene_position(index, frames, rate)
            assert cue.model_dump(mode="json") == position["cue"]
            assert angle == position["angle_rad"]
    frozen = StudioExportManifest.model_validate(value["manifest"])
    assert studio_export_manifest_json(frozen) == value["manifest_json"]
    assert studio_export_manifest_digest(frozen) == value["manifest_sha256"]


@pytest.mark.parametrize("sample_rate", [44100, 48000])
@pytest.mark.parametrize("rate", [(24, 1), (30, 1), (30000, 1001), (60000, 1001)])
def test_rational_mapping_preserves_first_last_and_scene_transition(
    sample_rate: int, rate: tuple[int, int]
) -> None:
    """A nonintegral duration and off-grid scene boundary use the original sample clock."""
    count = sample_rate * 2 + 71
    boundary = sample_rate + 13
    plan = StudioVideoSettings(
        frame_rate=VideoFrameRate(numerator=rate[0], denominator=rate[1]),
        scenes=[VideoSceneCue(), VideoSceneCue(start_audio_frame=boundary, seed=2**31)],
    )
    expected_count = ceil(Fraction(count * rate[0], sample_rate * rate[1]))
    assert plan.video_frame_count(count, sample_rate) == expected_count
    mapped = [plan.audio_frame(k, count, sample_rate) for k in range(expected_count)]
    assert mapped == [
        int(Fraction(k * sample_rate * rate[1], rate[0])) for k in range(expected_count)
    ]
    assert mapped[0] == 0 and mapped[-1] < count
    transition = ceil(Fraction(boundary * rate[0], sample_rate * rate[1]))
    before, _ = plan.scene_position(transition - 1, count, sample_rate)
    after, angle = plan.scene_position(transition, count, sample_rate)
    assert before.start_audio_frame == 0 and after.start_audio_frame == boundary
    expected_angle = (
        2 * pi * float(Fraction(1, 2) + Fraction(mapped[transition] - boundary, sample_rate * 16))
    )
    assert angle == expected_angle
    assert plan.scene_position(transition, count, sample_rate) == (after, angle)
    assert plan.scene_position(0, count, sample_rate)[1] == 0


def test_large_frame_clock_does_not_round_integer_boundaries() -> None:
    """The full six-hour declaration keeps exact rational positions near its final frame."""
    count, sample_rate = 96000 * 21600, 96000
    plan = StudioVideoSettings(frame_rate=VideoFrameRate(numerator=60000, denominator=1001))
    total = plan.video_frame_count(count, sample_rate)
    assert total == (count * 60000 + sample_rate * 1001 - 1) // (sample_rate * 1001)
    assert plan.audio_frame(total - 1, count, sample_rate) == (
        (total - 1) * sample_rate * 1001 // 60000
    )


@pytest.mark.parametrize(
    "figure", ["faraday", "membrane", "spiral-right", "spiral-left", "double-spiral"]
)
def test_existing_deliverable_fields_round_trip_with_original_seed(figure: str) -> None:
    """Every accepted server palette is explicit; restored settings retain the exact seed."""
    settings = StudioAudiovisualSettings(
        video=StudioVideoSettings(scenes=[VideoSceneCue(figure=figure, seed=2**32 - 1)])
    )
    restored = StudioAudiovisualSettings.model_validate_json(settings.model_dump_json())
    assert restored == settings and restored.video.scenes[0].seed == 2**32 - 1
    assert settings.bit_depth == 24 and settings.cycles == 1


@pytest.mark.parametrize(
    "figure",
    [
        "chladni",
        "concentric",
        "tunnel",
        "entrainment",
        "lissajous",
        "oscilloscope",
        "spectrum",
        "wave",
        "field",
        "spectrogram",
    ],
)
def test_unqualified_or_nonequivalent_figure_cannot_be_relabelled_as_exportable(
    figure: str,
) -> None:
    """Live consent, shared names and another renderer never grant an export equivalent."""
    with pytest.raises(ValueError):
        VideoSceneCue(figure=figure)


def test_server_path_drift_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A faulty vocabulary promotion cannot sell a palette whose producer is browser-only."""
    original = vocabulary.figure("spiral-right")
    monkeypatch.setattr(
        vocabulary,
        "FIGURES",
        tuple(
            replace(item, render_path=vocabulary.RenderPath.BROWSER) if item == original else item
            for item in vocabulary.FIGURES
        ),
    )
    with pytest.raises(ValidationError, match="no equivalent"):
        VideoSceneCue(figure="spiral-right")


@pytest.mark.parametrize("rate", [(60, 2), (1, 2), (61, 1), (0, 1), (30, 0)])
def test_unreduced_or_unsupported_frame_rates_refuse(rate: tuple[int, int]) -> None:
    """A rational frame clock has one encoding and cannot exceed its renderer bound."""
    with pytest.raises(ValidationError):
        VideoFrameRate(numerator=rate[0], denominator=rate[1])


@pytest.mark.parametrize(
    "width,height", [(641, 360), (640, 361), (128, 72), (638, 360), (640, 358), (640, 1082)]
)
def test_unsupported_dimensions_refuse(width: int, height: int) -> None:
    """No encoder silently pads or rescales a declared unsupported frame size."""
    with pytest.raises(ValidationError):
        StudioVideoSettings(width=width, height=height)


@pytest.mark.parametrize("starts", [[1], [0, 0], [0, 2, 1], []])
def test_ambiguous_scene_cues_refuse(starts: list[int]) -> None:
    """Missing zero origin, duplicate or reversed boundaries cannot choose a hidden winner."""
    with pytest.raises(ValidationError):
        StudioVideoSettings(scenes=[VideoSceneCue(start_audio_frame=k) for k in starts])


@pytest.mark.parametrize("bits", [16.0, True, "24", 8])
def test_precision_is_an_explicit_supported_integer(bits: object) -> None:
    """Float, boolean, textual and unsupported precision cannot change the PCM contract."""
    with pytest.raises(ValidationError):
        StudioAudiovisualSettings.model_validate({"bit_depth": bits})


@pytest.mark.parametrize(
    "count,rate", [(0, 48000), (True, 48000), (2**40, 48000), (1, True), (1, 192000), (1, 16001)]
)
def test_master_declarations_cannot_require_implicit_resampling(count: int, rate: int) -> None:
    """A supported video rate does not grant an unsupported audio codec clock or size."""
    with pytest.raises(ValueError):
        StudioVideoSettings().validate_audio(count, rate)


@pytest.mark.parametrize("frame", [-1, 3, True])
def test_output_frame_bounds_refuse(frame: int) -> None:
    """Seeking past the plan or with a boolean never yields an apparently valid cue."""
    with pytest.raises(ValueError):
        StudioVideoSettings().audio_frame(frame, 4800, 48000)


def test_scene_after_the_original_master_refuses() -> None:
    """A valid ordered plan cannot refer beyond the immutable saved audio revision."""
    plan = StudioVideoSettings(scenes=[VideoSceneCue(), VideoSceneCue(start_audio_frame=4800)])
    with pytest.raises(ValueError):
        plan.video_frame_count(4800, 48000)


@pytest.mark.parametrize("starts", [[0, 4799], [0, 1, 2]])
def test_every_cue_must_reach_an_actual_video_frame(starts: list[int]) -> None:
    """A cue inside the audio cannot silently disappear between two output-frame samples."""
    plan = StudioVideoSettings(scenes=[VideoSceneCue(start_audio_frame=k) for k in starts])
    with pytest.raises(ValueError, match="video frame"):
        plan.validate_audio(4800, 48000)


def test_audio_serialization_stays_unchanged_and_new_video_changes_identity() -> None:
    """Old audio has no new settings fields; audiovisual output has a distinct bound schema."""
    payload = manifest_payload()
    audio = StudioExportManifest.model_validate(payload)
    assert studio_export_manifest_digest(audio) == (
        "cdb794adf9e7003a47cfe9d3a65b767359160885a9d3b1fab698978e8b7ce8cc"
    )
    assert isinstance(audio.settings, ExportSettings)
    assert audio.settings.model_dump() == {"format": "wav", "bit_depth": 24, "cycles": 1}
    assert StudioExportManifest.model_validate_json(studio_export_manifest_json(audio)) == audio
    audiovisual = {
        **payload,
        "schema_version": "fluctara.studio-audiovisual-export.v1",
        "settings": {"format": "audiovisual"},
        "renderer": {
            **payload["renderer"],
            "renderer": "fluctara.studio-audiovisual-renderer.v1",
        },
    }
    video = StudioExportManifest.model_validate(audiovisual)
    assert studio_export_manifest_digest(video) != studio_export_manifest_digest(audio)
    assert isinstance(video.settings, StudioAudiovisualSettings)
    changed = video.model_dump(mode="json")
    changed["settings"]["video"]["scenes"][0]["seed"] = 1
    assert studio_export_manifest_digest(StudioExportManifest.model_validate(changed)) != (
        studio_export_manifest_digest(video)
    )
    with pytest.raises(ValidationError, match="schema"):
        StudioExportManifest.model_validate({**audiovisual, "schema_version": audio.schema_version})
    with pytest.raises(ValidationError, match="schema"):
        StudioExportManifest.model_validate({**payload, "schema_version": video.schema_version})
    with pytest.raises(ValidationError, match="renderer"):
        StudioExportManifest.model_validate({**audiovisual, "renderer": payload["renderer"]})
    with pytest.raises(ValidationError, match="renderer"):
        StudioExportManifest.model_validate({**payload, "renderer": audiovisual["renderer"]})
    completed_job(audio)
