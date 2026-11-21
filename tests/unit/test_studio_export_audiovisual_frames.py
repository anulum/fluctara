# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Original frame reconstruction and decoded screening qualification
"""Verify real scene transitions and reject incomplete or corrupted decoded frames."""

import hashlib
from collections.abc import Iterable, Sequence
from math import pi

import numpy as np
import pytest

from fluctara.audiovisual.programme_video_visuals import RgbFrame
from fluctara.contracts.studio_audiovisual import StudioVideoSettings, VideoSceneCue
from fluctara.cymatics.fields import FieldPair
from fluctara.studio import export_audiovisual_frames as owner
from fluctara.studio.export_audiovisual_frames import DecodedVideoFrames, StudioVideoFrames
from fluctara.studio.export_codec import StudioExportRenderError


def feed(decoder: DecodedVideoFrames, chunks: Iterable[bytes]) -> None:
    """Feed actual RGB frames in bounded fragments, as the production process pipe does."""
    for raw in chunks:
        for offset in range(0, len(raw), 65536):
            decoder.consume(raw[offset : offset + 65536])


def test_actual_scene_frames_reconstruct_after_seeks_and_decode_exactly() -> None:
    """Real fields retain original first, transition and last frames after arbitrary seeks."""
    plan = StudioVideoSettings(
        width=640,
        height=360,
        scenes=[
            VideoSceneCue(),
            VideoSceneCue(start_audio_frame=1470, figure="spiral-left", seed=2**31),
        ],
    )
    frames = StudioVideoFrames(plan, 4410, 44100)
    original = [frames.frame(index).tobytes() for index in range(frames.frame_count)]
    assert frames.frame_count == 3 and len(set(original)) == 3
    assert frames.frame(2).tobytes() == original[2]
    assert frames.frame(0).tobytes() == original[0]
    assert list(frames.chunks(lambda: None)) == original
    for exact in (True, False):
        decoded = DecodedVideoFrames(frames, 640, 360, compare_exact=exact)
        feed(decoded, original)
        envelope, digest = decoded.finish()
        assert envelope.passed is True and envelope.frames_scanned == 3
        assert digest == hashlib.sha256(b"".join(original)).hexdigest()
    prefix = DecodedVideoFrames(frames, 640, 360, frame_count=1)
    feed(prefix, original[:1])
    assert prefix.finish()[0].frames_scanned == 1


def test_actual_large_luma_transition_is_refused_without_relaxing_screening() -> None:
    """Individually deliverable fields can still form a disallowed abrupt actual transition."""
    frames = StudioVideoFrames(
        StudioVideoSettings(
            width=640,
            height=360,
            scenes=[
                VideoSceneCue(),
                VideoSceneCue(start_audio_frame=1470, figure="membrane", seed=2**31),
            ],
        ),
        4410,
        44100,
    )
    decoded = DecodedVideoFrames(frames, 640, 360)
    feed(decoded, frames.chunks(lambda: None))
    with pytest.raises(StudioExportRenderError, match="existing visual envelope"):
        decoded.finish()


@pytest.mark.parametrize("fault", ["pixels", "compressed", "partial", "missing", "extra", "chunk"])
def test_decoder_refuses_corrupted_or_incomplete_actual_frames(fault: str) -> None:
    """A valid original plan never makes changed, truncated or excess bytes acceptable."""
    frames = StudioVideoFrames(StudioVideoSettings(width=640, height=360), 1000, 44100)
    raw = frames.frame(0).tobytes()
    decoded = DecodedVideoFrames(frames, 640, 360, compare_exact=fault != "compressed")
    with pytest.raises(StudioExportRenderError):
        if fault == "pixels":
            feed(decoded, [bytes([raw[0] ^ 1]) + raw[1:]])
        elif fault == "compressed":
            feed(decoded, [b"\xff" * len(raw)])
        elif fault == "partial":
            feed(decoded, [raw[:-1]])
        elif fault == "extra":
            feed(decoded, [raw, raw])
        elif fault == "chunk":
            decoded.consume(b"x" * 65537)
        decoded.finish()
    if fault == "extra":
        with pytest.raises(StudioExportRenderError, match="incomplete"):
            decoded.finish()


@pytest.mark.parametrize("fault", ["red", "brightness"])
def test_screening_stops_deliberately_faulted_upstream_pixels(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Pixels matching a faulted renderer must still meet the original digital envelope."""

    def faulty_renderer(pair: FieldPair, figure: str, angle: float) -> RgbFrame:
        """Inject only an unsafe upstream render; no successful path uses this replacement."""
        assert figure == "spiral-right" and pair.shape == (360, 640) and angle < pi
        frame = np.full((360, 640, 3), 200, dtype=np.uint8)
        if fault == "red":
            frame[:] = (255, 0, 0)
        elif angle > 0:
            frame[:40] = 255
        return frame

    monkeypatch.setattr(owner, "render_programme_frame", faulty_renderer)
    frames = StudioVideoFrames(StudioVideoSettings(width=640, height=360), 1471, 44100)
    decoded = DecodedVideoFrames(frames, 640, 360)
    feed(decoded, frames.chunks(lambda: None))
    with pytest.raises(StudioExportRenderError, match="existing visual envelope"):
        decoded.finish()


@pytest.mark.parametrize(
    ("width", "height"),
    [
        (63, 360),
        (640, 63),
        (641, 360),
        (640, 361),
        (1922, 360),
        (640, 1082),
        (True, 360),
        (640, True),
    ],
)
def test_invalid_decoder_dimensions_refuse_before_consuming_bytes(width: int, height: int) -> None:
    """An unsupported decoder shape cannot change the original image interpretation."""
    frames = StudioVideoFrames(StudioVideoSettings(width=640, height=360), 1000, 44100)
    with pytest.raises(ValueError, match="decoder dimensions"):
        DecodedVideoFrames(frames, width, height)


@pytest.mark.parametrize("count", [0, 4, True])
def test_invalid_prefix_cannot_add_or_omit_the_declared_frame_count(count: int) -> None:
    """A prefix must remain a positive whole number within the original plan."""
    frames = StudioVideoFrames(StudioVideoSettings(width=640, height=360), 4410, 44100)
    with pytest.raises(ValueError, match="decoder frame count"):
        DecodedVideoFrames(frames, 640, 360, frame_count=count)


@pytest.mark.parametrize("audio_frames", [88200, 44100 * 4])
def test_repeated_short_and_long_plan_frames_keep_caller_owned_pixel_buffers(
    audio_frames: int,
) -> None:
    """Caller mutation cannot alter original pixels on repeated seeks or later decoder checks."""
    plan = StudioVideoSettings(width=640, height=360, scenes=[VideoSceneCue(seed=42)])
    frames = StudioVideoFrames(plan, audio_frames, 44100)
    original = frames.frame(0)
    expected = StudioVideoFrames(plan, audio_frames, 44100).frame(0).tobytes()
    assert original.tobytes() == expected
    original[:] = 255
    repeated = frames.frame(0)
    assert repeated.tobytes() == expected
    repeated[:] = 0
    assert frames.frame(0).tobytes() == expected
    decoder = DecodedVideoFrames(frames, 640, 360, frame_count=1, compare_exact=True)
    feed(decoder, [expected])
    assert decoder.finish()[1] == hashlib.sha256(expected).hexdigest()


def _reference_screening(raw_frames: Sequence[bytes]) -> tuple[float, float, float]:
    """Compute reference float32 Rec. 709 luma, bright-step and saturated-red screening metrics."""
    means: list[float] = []
    brights: list[float] = []
    max_red = 0.0
    for raw in raw_frames:
        rgb = np.frombuffer(raw, dtype=np.uint8).reshape(360, 640, 3).astype(np.float32) / 255
        luma = 0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1] + 0.0722 * rgb[:, :, 2]
        means.append(float(np.mean(luma)))
        brights.append(float(np.mean(luma >= 0.80)))
        max_red = max(
            max_red,
            float(
                np.mean(
                    (rgb[:, :, 0] >= 0.80)
                    & (rgb[:, :, 0] >= rgb[:, :, 1] * 1.5)
                    & (rgb[:, :, 0] >= rgb[:, :, 2] * 1.5)
                )
            ),
        )
    max_luma_step = max((abs(b - a) for a, b in zip(means, means[1:], strict=False)), default=0.0)
    max_bright_step = max(
        (abs(b - a) for a, b in zip(brights, brights[1:], strict=False)), default=0.0
    )
    return max_luma_step, max_bright_step, max_red


def test_figure_localized_error_and_reference_screening_parity() -> None:
    """Figure-only drift refuses under the whole-frame bound, and screening stays bit-exact."""
    plan = StudioVideoSettings(
        width=640,
        height=360,
        scenes=[VideoSceneCue(start_audio_frame=0, figure="spiral-right", seed=42)],
    )
    frames = StudioVideoFrames(plan, 4410, 44100)
    first = frames.frame(0)
    # Distort only figure pixels enough to exceed the 20-unit figure bound while keeping
    # whole-frame mean error <= 8, exercising the localized figure-error check.
    figure_mask = np.any(first.astype(np.int16) - np.array([5, 12, 16]) > 16, axis=2)
    assert np.any(figure_mask)
    drifted = first.copy()
    drifted[figure_mask] = np.clip(drifted[figure_mask].astype(np.int16) - 25, 0, 255).astype(
        np.uint8
    )
    whole_mean = float(np.mean(np.abs(drifted.astype(np.int16) - first.astype(np.int16))))
    figure_mean = float(
        np.mean(np.abs(drifted[figure_mask].astype(np.int16) - first[figure_mask].astype(np.int16)))
    )
    assert whole_mean <= 8 and figure_mean > 20
    lossy = DecodedVideoFrames(frames, 640, 360, compare_exact=False, frame_count=1)
    with pytest.raises(StudioExportRenderError, match="declared pattern"):
        feed(lossy, [drifted.tobytes()])

    # Verify exact float32 Rec. 709 luma/bright/red screening parity on both the fast path
    # (spiral-right, red < 204) and the saturated-red table path (spiral-left, red >= 204).
    for figure, expects_high_red in (("spiral-right", False), ("spiral-left", True)):
        scene_plan = StudioVideoSettings(
            width=640,
            height=360,
            scenes=[VideoSceneCue(start_audio_frame=0, figure=figure, seed=42)],
        )
        scene_frames = StudioVideoFrames(scene_plan, 4410, 44100)
        exact = DecodedVideoFrames(scene_frames, 640, 360, compare_exact=True)
        raw_frames = list(scene_frames.chunks(lambda: None))
        peak_red = max(
            int(np.frombuffer(raw, dtype=np.uint8).reshape(360, 640, 3)[:, :, 0].max())
            for raw in raw_frames
        )
        assert (peak_red >= 204) is expects_high_red
        joined = b"".join(raw_frames)
        exact.consume(b"")
        for offset in range(0, len(joined), 50000):
            exact.consume(joined[offset : offset + 50000])
        envelope, digest = exact.finish()
        ref_luma, ref_bright, ref_red = _reference_screening(raw_frames)
        assert envelope.maximum_mean_luma_step == ref_luma
        assert envelope.maximum_bright_area_step == ref_bright
        assert envelope.maximum_saturated_red_share == ref_red
        assert digest == hashlib.sha256(joined).hexdigest()

    # Exercise lossy decoding on spiral-left with bounded channel drift crossing both sides of
    # the 1.5x saturated-red boundary so non-zero saturated-red shares match reference arithmetic.
    red_plan = StudioVideoSettings(
        width=640,
        height=360,
        scenes=[VideoSceneCue(start_audio_frame=0, figure="spiral-left", seed=42)],
    )
    red_frames = StudioVideoFrames(red_plan, 4410, 44100)
    lossy_raw: list[bytes] = []
    for index in range(red_frames.frame_count):
        arr = red_frames.frame(index)
        high_red = arr[:, :, 0] >= 204
        assert np.any(high_red)
        # Shift green down by 16 on every eighth row of high-red pixels to span both sides of
        # r >= 1.5 * g while staying within the lossy error and 5 % saturated-red envelope bounds.
        shift_mask = np.zeros_like(high_red)
        shift_mask[::8, :] = high_red[::8, :]
        arr[shift_mask, 1] = np.clip(arr[shift_mask, 1].astype(np.int16) - 16, 0, 255).astype(
            np.uint8
        )
        lossy_raw.append(arr.tobytes())
    lossy_decoder = DecodedVideoFrames(red_frames, 640, 360, compare_exact=False)
    feed(lossy_decoder, lossy_raw)
    lossy_envelope, lossy_digest = lossy_decoder.finish()
    ref_luma, ref_bright, ref_red = _reference_screening(lossy_raw)
    assert ref_red > 0.0
    assert lossy_envelope.maximum_mean_luma_step == ref_luma
    assert lossy_envelope.maximum_bright_area_step == ref_bright
    assert lossy_envelope.maximum_saturated_red_share == ref_red
    assert lossy_digest == hashlib.sha256(b"".join(lossy_raw)).hexdigest()
