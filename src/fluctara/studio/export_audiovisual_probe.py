# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audiovisual stream and exact timestamp verification
"""Read actual codec declarations and reject missing, duplicate or off-clock packets."""

from __future__ import annotations

import json
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path
from typing import cast

from fluctara.contracts.studio_audiovisual import StudioAudiovisualSettings, VideoFrameRate
from fluctara.contracts.studio_export import StudioExportManifest
from fluctara.studio.export_codec import StudioExportRenderError

MediaRunner = Callable[[list[str], str, Callable[[bytes], None] | None], None]


class VideoPacketTimestamps:
    """Verify exact rational PTS values while allowing encoded packet reordering."""

    def __init__(self, rate: VideoFrameRate, time_base: Fraction, count: int) -> None:
        """Freeze the original rate and actual container timebase for one bounded stream.

        Parameters
        ----------
        rate : VideoFrameRate
            Original reduced progressive frame rate, in frames per second.
        time_base : Fraction
            Positive seconds per container timestamp tick, measured by ffprobe.
        count : int
            Exact positive original frame count, at most six hours at 60 fps.

        Raises
        ------
        ValueError
            The measured tick or expected frame count is unsupported.
        """
        if time_base <= 0 or type(count) is not int or not 1 <= count <= 21600 * 60:
            raise ValueError("Invalid audiovisual timestamp declaration")
        self._rate = rate
        self._time_base = time_base
        self._count = count
        self._pending = bytearray()
        self._positions: set[int] = set()

    def consume(self, chunk: bytes) -> None:
        """Reject any decoded packet timestamp outside the original rational frame map.

        Parameters
        ----------
        chunk : bytes
            At most 65536 bytes of actual ffprobe decimal PTS lines.

        Raises
        ------
        StudioExportRenderError
            Data is malformed, too large, off-clock, duplicated or out of range.
        """
        if len(chunk) > 65536:
            raise StudioExportRenderError("Video timestamp chunk exceeds its bound")
        self._pending.extend(chunk)
        lines = self._pending.split(b"\n")
        self._pending[:] = lines.pop()
        for line in lines:
            try:
                index = int(line) * self._time_base * self._rate.numerator / self._rate.denominator
            except ValueError as exc:
                raise StudioExportRenderError("Video timestamp is malformed") from exc
            if (
                index.denominator != 1
                or not 0 <= index < self._count
                or int(index) in self._positions
            ):
                raise StudioExportRenderError("Video timestamps differ from their exact frame map")
            self._positions.add(int(index))
        if len(self._pending) > 64:
            raise StudioExportRenderError("Video timestamp exceeds its metadata bound")

    def finish(self) -> None:
        """Require every planned frame exactly once, with no partial final timestamp.

        Raises
        ------
        StudioExportRenderError
            Actual packet timestamps are incomplete or contain an unfinished line.
        """
        if self._pending or len(self._positions) != self._count:
            raise StudioExportRenderError("Video timestamps are incomplete")


def probe_studio_video(
    path: Path,
    manifest: StudioExportManifest,
    *,
    ffprobe: str,
    role: str,
    frame_count: int,
    lossless: bool,
    run: MediaRunner,
) -> list[dict[str, object]]:
    """Verify one real file's streams and every packet's exact rational timestamp.

    Parameters
    ----------
    path : Path
        Complete newly encoded media in private operation custody.
    manifest : StudioExportManifest
        Original audiovisual revision and explicit output declarations.
    ffprobe : str
        Actual qualified local probe executable.
    role : str
        Internal role label used only for owned bounded diagnostic names.
    frame_count : int
        Whole original output or exact prefix length for its short preview.
    lossless : bool
        Require the original FFV1/PCM master; otherwise require H.264/AAC/BT.709.
    run : MediaRunner
        Owned bounded process transport accepting argv, name and an output consumer.

    Returns
    -------
    list[dict[str, object]]
        Actual verified video/audio stream declarations, without filesystem paths.

    Raises
    ------
    ValueError
        The manifest or measured timebase is unsupported.
    StudioExportRenderError
        Probe metadata, codecs, format or exact timestamps do not fulfil the plan.
    """
    settings = manifest.settings
    if not isinstance(settings, StudioAudiovisualSettings):
        raise ValueError("Video inspection needs an explicit audiovisual manifest")
    raw = bytearray()

    def collect(chunk: bytes) -> None:
        """Refuse oversized probe data before extending its bounded metadata buffer."""
        if len(raw) + len(chunk) > 1048576:
            raise StudioExportRenderError("Audiovisual probe exceeds its metadata bound")
        raw.extend(chunk)

    name = role.replace("_", "-")
    run(
        [ffprobe, "-v", "error", "-show_streams", "-of", "json", str(path)],
        name + "-probe",
        collect,
    )
    try:
        probe: object = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise StudioExportRenderError("Audiovisual probe is malformed") from exc
    if not isinstance(probe, dict) or not isinstance(probe.get("streams"), list):
        raise StudioExportRenderError("Audiovisual probe has no stream declarations")
    streams = probe["streams"]
    if len(streams) != 2 or any(not isinstance(stream, dict) for stream in streams):
        raise StudioExportRenderError("Audiovisual file must have exactly two streams")
    typed = cast(list[dict[str, object]], streams)
    videos = [stream for stream in typed if stream.get("codec_type") == "video"]
    audios = [stream for stream in typed if stream.get("codec_type") == "audio"]
    if len(videos) != 1 or len(audios) != 1:
        raise StudioExportRenderError("Audiovisual file must contain video and audio")
    video, audio = videos[0], audios[0]
    rate = settings.video.frame_rate
    pcm = "pcm_f32le" if settings.bit_depth == 32 else f"pcm_s{settings.bit_depth}le"
    if (
        video.get("codec_name") != ("ffv1" if lossless else "h264")
        or video.get("width") != settings.video.width
        or video.get("height") != settings.video.height
        or Fraction(str(video.get("r_frame_rate"))) != Fraction(rate.numerator, rate.denominator)
        or audio.get("codec_name") != (pcm if lossless else "aac")
        or audio.get("sample_rate") != str(manifest.sample_rate_hz)
        or audio.get("channels") != 2
        or video.get("pix_fmt") != ("bgr0" if lossless else "yuv420p")
        or (
            not lossless
            and (
                video.get("color_space") != "bt709"
                or video.get("color_primaries") != "bt709"
                or video.get("color_transfer") != "bt709"
            )
        )
    ):
        raise StudioExportRenderError("Audiovisual streams differ from their frozen declaration")
    expected_audio_frames = (
        min(
            manifest.frame_count,
            frame_count * rate.denominator * manifest.sample_rate_hz // rate.numerator,
        )
        if role == "preview"
        else manifest.frame_count
    )
    if (
        audio.get("start_pts") != 0
        or Fraction(str(audio.get("time_base"))) != Fraction(1, manifest.sample_rate_hz)
        or (
            not lossless
            and (
                audio.get("duration_ts") != expected_audio_frames
                or Fraction(str(video.get("duration_ts"))) * Fraction(str(video.get("time_base")))
                != Fraction(frame_count * rate.denominator, rate.numerator)
            )
        )
    ):
        raise StudioExportRenderError("Audiovisual duration differs from its original sample clock")
    timestamps = VideoPacketTimestamps(rate, Fraction(str(video.get("time_base"))), frame_count)
    run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_packets",
            "-show_entries",
            "packet=pts",
            "-of",
            "csv=p=0",
            str(path),
        ],
        name + "-timestamps",
        timestamps.consume,
    )
    timestamps.finish()
    return typed
