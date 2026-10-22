# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audiovisual probe refusal and exact packet qualification
"""Reject malformed measured declarations and incomplete rational packet clocks."""

import json
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

import pytest

from fluctara.contracts.studio_audiovisual import VideoFrameRate
from fluctara.contracts.studio_export import StudioExportManifest
from fluctara.studio.export_audiovisual_probe import VideoPacketTimestamps, probe_studio_video
from fluctara.studio.export_codec import StudioExportRenderError
from tests.unit.test_studio_export_contract import manifest_payload


def test_reordered_fragmented_packet_pts_preserve_the_exact_original_frame_map() -> None:
    """Packets may reorder while every original presentation timestamp occurs exactly once."""
    clock = VideoPacketTimestamps(
        VideoFrameRate(numerator=30000, denominator=1001), Fraction(1, 60000), 3
    )
    for chunk in (b"400", b"4\n0", b"\n2002\n"):
        clock.consume(chunk)
    clock.finish()


@pytest.mark.parametrize(
    ("time_base", "count"),
    [
        (Fraction(0), 1),
        (Fraction(-1), 1),
        (Fraction(1, 60000), 0),
        (Fraction(1, 60000), 21600 * 60 + 1),
        (Fraction(1, 60000), True),
    ],
)
def test_invalid_packet_declaration_cannot_start_an_unbounded_timestamp_set(
    time_base: Fraction, count: int
) -> None:
    """Actual measured timebase and planned count must remain positive and finite."""
    with pytest.raises(ValueError, match="timestamp declaration"):
        VideoPacketTimestamps(VideoFrameRate(), time_base, count)


@pytest.mark.parametrize(
    "chunk",
    [b"0\n0\n", b"-2002\n", b"6006\n", b"1\n", b"not-a-pts\n", b"\n", b"1" * 65, b"0" * 65537],
)
def test_malformed_duplicate_or_off_clock_packet_refuses(chunk: bytes) -> None:
    """No duplicate, partial overflow, missing time or fractional frame can qualify a video."""
    clock = VideoPacketTimestamps(
        VideoFrameRate(numerator=30000, denominator=1001), Fraction(1, 60000), 3
    )
    with pytest.raises(StudioExportRenderError):
        clock.consume(chunk)


@pytest.mark.parametrize("chunk", [b"", b"0\n", b"0\n2002\n4004"])
def test_missing_or_unterminated_packet_stream_refuses_finish(chunk: bytes) -> None:
    """An apparently successful probe exit does not substitute for every complete PTS line."""
    clock = VideoPacketTimestamps(
        VideoFrameRate(numerator=30000, denominator=1001), Fraction(1, 60000), 3
    )
    clock.consume(chunk)
    with pytest.raises(StudioExportRenderError, match="incomplete"):
        clock.finish()


@pytest.mark.parametrize(
    "fault",
    [
        "not-json",
        "array",
        "no-streams",
        "one-stream",
        "nonrecord",
        "no-video",
        "video-codec",
        "width",
        "height",
        "fps",
        "audio-codec",
        "rate",
        "channels",
        "pixels",
        "matrix",
        "primaries",
        "transfer",
        "audio-start",
        "audio-timebase",
        "audio-duration",
        "video-duration",
        "overflow",
    ],
)
def test_malformed_probe_declarations_refuse_before_timestamp_acceptance(
    tmp_path: Path, fault: str
) -> None:
    """Invalid metadata refuses; actual positive media belongs to the integration tests."""
    value: object = json.loads(
        (Path(__file__).parents[1] / "fixtures/studio-audiovisual-vectors.json").read_text()
    )
    assert isinstance(value, dict)
    frozen = StudioExportManifest.model_validate(value["manifest"])
    video: dict[str, object] = {
        "codec_type": "video",
        "codec_name": "h264",
        "width": 640,
        "height": 360,
        "r_frame_rate": "30000/1001",
        "pix_fmt": "yuv420p",
        "color_space": "bt709",
        "color_primaries": "bt709",
        "color_transfer": "bt709",
        "time_base": "1/30000",
        "duration_ts": 3003,
    }
    audio: dict[str, object] = {
        "codec_type": "audio",
        "codec_name": "aac",
        "sample_rate": "44100",
        "channels": 2,
        "start_pts": 0,
        "time_base": "1/44100",
        "duration_ts": 4410,
    }
    changes: dict[str, tuple[dict[str, object], str, object]] = {
        "no-video": (video, "codec_type", "audio"),
        "video-codec": (video, "codec_name", "mpeg4"),
        "width": (video, "width", 642),
        "height": (video, "height", 362),
        "fps": (video, "r_frame_rate", "30/1"),
        "audio-codec": (audio, "codec_name", "mp3"),
        "rate": (audio, "sample_rate", "48000"),
        "channels": (audio, "channels", 1),
        "pixels": (video, "pix_fmt", "rgb24"),
        "matrix": (video, "color_space", "bt601"),
        "primaries": (video, "color_primaries", "bt601"),
        "transfer": (video, "color_transfer", "bt601"),
        "audio-start": (audio, "start_pts", 1),
        "audio-timebase": (audio, "time_base", "1/48000"),
        "audio-duration": (audio, "duration_ts", 4411),
        "video-duration": (video, "duration_ts", 3004),
    }
    if fault in changes:
        record, key, invalid = changes[fault]
        record[key] = invalid
    metadata: object = {"streams": [video, audio]}
    if fault == "array":
        metadata = []
    elif fault == "no-streams":
        metadata = {"streams": None}
    elif fault == "one-stream":
        metadata = {"streams": [video]}
    elif fault == "nonrecord":
        metadata = {"streams": [video, None]}
    raw = b"not-json" if fault == "not-json" else json.dumps(metadata).encode()

    def corrupted(command: list[str], name: str, consume: Callable[[bytes], None] | None) -> None:
        """Inject only deliberately invalid probe output; no positive execution is replaced."""
        assert "-show_streams" in command and name.endswith("-probe")
        assert consume is not None
        if fault == "overflow":
            for _ in range(17):
                consume(b"x" * 65536)
        else:
            consume(raw)

    with pytest.raises(StudioExportRenderError):
        probe_studio_video(
            tmp_path / "not-an-executed-file",
            frozen,
            ffprobe="ffprobe",
            role="upload",
            frame_count=3,
            lossless=False,
            run=corrupted,
        )


def test_standalone_audio_cannot_be_relabelled_as_a_video_probe(tmp_path: Path) -> None:
    """A video inspector refuses the original standalone audio schema before launching work."""

    def forbidden(command: list[str], name: str, consume: Callable[[bytes], None] | None) -> None:
        """No probe process is permitted after incompatible frozen input."""
        raise AssertionError("The original audio must not start a video probe")

    with pytest.raises(ValueError, match="explicit audiovisual manifest"):
        probe_studio_video(
            tmp_path / "audio.wav",
            StudioExportManifest.model_validate(manifest_payload(timeline=False)),
            ffprobe="ffprobe",
            role="upload",
            frame_count=3,
            lossless=False,
            run=forbidden,
        )
