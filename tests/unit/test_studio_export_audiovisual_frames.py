# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Original frame reconstruction and decoded screening qualification
"""Verify real scene transitions and reject incomplete or corrupted decoded frames."""

import hashlib
from collections.abc import Iterable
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
