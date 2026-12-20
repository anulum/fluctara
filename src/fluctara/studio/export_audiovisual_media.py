# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Saved-revision audiovisual codec and decoder qualification
"""Encode exact frame clocks and independently decode the completed media."""

from __future__ import annotations

import copy
import hashlib
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict
from pathlib import Path

from fluctara.contracts.studio_audiovisual import StudioAudiovisualSettings
from fluctara.contracts.studio_export import StudioExportManifest
from fluctara.studio.export_audiovisual_frames import DecodedVideoFrames, StudioVideoFrames
from fluctara.studio.export_audiovisual_probe import probe_studio_video
from fluctara.studio.export_audiovisual_process import run_audiovisual_media
from fluctara.studio.export_codec import StudioExportRenderError


def _copy_verified_preview(source: Path, destination: Path, checkpoint: Callable[[], None]) -> None:
    """Copy a verified full-duration upload MP4 into an exclusive preview file."""
    with source.open("rb") as src, destination.open("xb") as dst:
        for chunk in iter(lambda: src.read(65536), b""):
            checkpoint()
            dst.write(chunk)


def render_studio_audiovisual_media(
    manifest: StudioExportManifest,
    master: Path,
    workspace: Path,
    *,
    canonical_pcm_sha256: str,
    checkpoint: Callable[[], None],
    seconds: int,
    max_file_bytes: int,
    ffmpeg: str,
    ffprobe: str,
    timeout_command: str,
    guard_descriptors: tuple[int, ...] = (),
) -> dict[str, object]:
    """Produce a lossless master, upload derivative, short preview and actual poster.

    Parameters
    ----------
    manifest : StudioExportManifest
        Exact frozen audiovisual input; standalone audio formats refuse.
    master : Path
        Finished original Studio WAV, whose original PCM hash is already measured.
    workspace : Path
        Existing private job directory; all new files use no-overwrite codec mode.
    canonical_pcm_sha256 : str
        Original quantized PCM SHA-256, excluding its WAV header.
    checkpoint : Callable[[], None]
        Raises on worker cancellation or the original job deadline.
    seconds : int
        Remaining positive process budget in seconds.
    max_file_bytes : int
        Positive per-file kernel bound for all codec and probe processes.
    ffmpeg : str
        Actual qualified local executables, never supplied by an HTTP caller.
    ffprobe : str
        Actual qualified local executables, never supplied by an HTTP caller.
    timeout_command : str
        Actual qualified local executables, never supplied by an HTTP caller.
    guard_descriptors : tuple[int, ...]
        Live inherited worker/export leases retained by every subprocess.

    Returns
    -------
    dict[str, object]
        Actual probe, timestamp, decoded RGB/PCM and screening observations by role.

    Raises
    ------
    StudioExportRenderError
        Any codec, decoded media, timestamp, source or screening check fails.
    ValueError
        The manifest or declared execution bounds are unsupported.

    Notes
    -----
    The lossless NUT master preserves a rational video timebase and exact PCM.
    Upload/preview MP4s use AAC and have separately labelled lossy audio. No
    output is published or quota settled by this function.

    ``Exception`` — Cancellation, timeout, storage or inherited custody fails.
    """
    settings = manifest.settings
    if not isinstance(settings, StudioAudiovisualSettings):
        raise ValueError("Audiovisual media needs its explicit frozen settings")
    if type(seconds) is not int or not 1 <= seconds <= 21600:
        raise ValueError("Invalid audiovisual execution budget")
    settings.video.validate_audio(manifest.frame_count, manifest.sample_rate_hz)
    video = settings.video
    rate = video.frame_rate
    frames = StudioVideoFrames(video, manifest.frame_count, manifest.sample_rate_hz)
    preview_count = min(frames.frame_count, (10 * rate.numerator) // rate.denominator)
    preview_audio_frames = min(
        manifest.frame_count,
        preview_count * rate.denominator * manifest.sample_rate_hz // rate.numerator,
    )
    preview_matches_upload = (
        preview_count == frames.frame_count and preview_audio_frames == manifest.frame_count
    )
    deadline = time.monotonic() + seconds
    prefix = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n"]
    threads = ["-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1"]
    bitexact = ["-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact"]

    def run(
        command: list[str],
        name: str,
        consume: Callable[[bytes], None] | None = None,
        *,
        input_chunks: Iterable[bytes] | None = None,
    ) -> None:
        """Keep every process within the same original bounded media budget."""
        checkpoint()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise StudioExportRenderError("Audiovisual media budget elapsed")
        run_audiovisual_media(
            command,
            workspace=workspace,
            name=name,
            checkpoint=checkpoint,
            seconds=max(1, int(remaining)),
            max_file_bytes=max_file_bytes,
            guard_descriptors=guard_descriptors,
            timeout_command=timeout_command,
            input_chunks=input_chunks,
            consume=consume,
        )

    lossless = workspace / "master.nut"
    pcm_codec = "pcm_f32le" if settings.bit_depth == 32 else f"pcm_s{settings.bit_depth}le"
    run(
        [
            *prefix,
            *threads,
            "-f",
            "rawvideo",
            "-pixel_format",
            "rgb24",
            "-video_size",
            f"{video.width}x{video.height}",
            "-framerate",
            f"{rate.numerator}/{rate.denominator}",
            "-i",
            "pipe:0",
            "-i",
            str(master),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "ffv1",
            "-level",
            "3",
            "-g",
            "1",
            "-slicecrc",
            "1",
            "-pix_fmt",
            "bgr0",
            "-fps_mode",
            "passthrough",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "iec61966-2-1",
            "-colorspace",
            "0",
            "-color_range",
            "pc",
            "-c:a",
            pcm_codec,
            "-flags:a",
            "+bitexact",
            *bitexact,
            "-f",
            "nut",
            str(lossless),
        ],
        "lossless-encode",
        input_chunks=frames.chunks(checkpoint),
    )
    encode_roles: tuple[tuple[str, int], ...] = (
        (("upload", frames.frame_count),)
        if preview_matches_upload
        else (("upload", frames.frame_count), ("preview", preview_count))
    )
    for role, count in encode_roles:
        run(
            [
                *prefix,
                *threads,
                "-i",
                str(lossless),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-vf",
                "scale=in_range=full:out_range=tv:out_color_matrix=bt709",
                "-c:v",
                "libx264",
                "-profile:v",
                "high",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "medium",
                "-crf",
                "18",
                "-fps_mode",
                "passthrough",
                "-color_primaries",
                "bt709",
                "-color_trc",
                "bt709",
                "-colorspace",
                "bt709",
                "-color_range",
                "tv",
                "-c:a",
                "aac",
                "-profile:a",
                "aac_low",
                "-b:a",
                "320k",
                "-ar",
                str(manifest.sample_rate_hz),
                "-ac",
                "2",
                "-frames:v",
                str(count),
                *([] if role == "upload" else ["-af", f"atrim=end_sample={preview_audio_frames}"]),
                *bitexact,
                "-flags:a",
                "+bitexact",
                "-movflags",
                "+faststart",
                "-video_track_timescale",
                str(rate.numerator),
                "-movie_timescale",
                str(manifest.sample_rate_hz),
                str(workspace / (role + ".mp4")),
            ],
            role + "-encode",
        )
    run(
        [
            *prefix,
            *threads,
            "-i",
            str(lossless),
            "-map",
            "0:v:0",
            "-frames:v",
            "1",
            "-c:v",
            "png",
            str(workspace / "poster.png"),
        ],
        "poster-encode",
    )

    observations: dict[str, object] = {}
    verify_roles: tuple[tuple[str, Path, int, str], ...] = (
        ("lossless_master", lossless, frames.frame_count, "ffv1"),
        ("upload", workspace / "upload.mp4", frames.frame_count, "h264"),
        *(
            ()
            if preview_matches_upload
            else (("preview", workspace / "preview.mp4", preview_count, "h264"),)
        ),
    )
    for role, path, count, codec in verify_roles:
        typed = probe_studio_video(
            path,
            manifest,
            ffprobe=ffprobe,
            role=role,
            frame_count=count,
            lossless=codec == "ffv1",
            run=run,
        )
        decoded = DecodedVideoFrames(
            frames, video.width, video.height, compare_exact=codec == "ffv1", frame_count=count
        )
        run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                *threads,
                "-i",
                str(path),
                "-map",
                "0:v:0",
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "pipe:1",
            ],
            role.replace("_", "-") + "-decode",
            consume=decoded.consume,
        )
        envelope, rgb_digest = decoded.finish()
        observations[role] = {
            "streams": typed,
            "frame_count": count,
            "rational_pts_verified": True,
            "decoded_rgb_sha256": rgb_digest,
            "rgb_equality": "exact" if codec == "ffv1" else "lossy_checked_error_bounds",
            "visual_envelope": asdict(envelope),
            "audio_frame_count": (
                preview_audio_frames if role == "preview" else manifest.frame_count
            ),
            "duration_verified": True,
        }
    if preview_matches_upload:
        _copy_verified_preview(workspace / "upload.mp4", workspace / "preview.mp4", checkpoint)
        observations["preview"] = copy.deepcopy(observations["upload"])

    pcm = hashlib.sha256()
    pcm_bytes = 0
    expected_bytes = manifest.frame_count * 2 * (settings.bit_depth // 8)

    def audio(chunk: bytes) -> None:
        """Hash the actual decoded lossless PCM, refusing padding or excess output."""
        nonlocal pcm_bytes
        pcm_bytes += len(chunk)
        if pcm_bytes > expected_bytes:
            raise StudioExportRenderError("Decoded audiovisual audio exceeds its original master")
        pcm.update(chunk)

    sample_format = "f32le" if settings.bit_depth == 32 else f"s{settings.bit_depth}le"
    run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            *threads,
            "-i",
            str(lossless),
            "-map",
            "0:a:0",
            "-c:a",
            pcm_codec,
            "-f",
            sample_format,
            "pipe:1",
        ],
        "lossless-audio-decode",
        consume=audio,
    )
    if pcm_bytes != expected_bytes or pcm.hexdigest() != canonical_pcm_sha256:
        raise StudioExportRenderError("Audiovisual PCM differs from the original saved master")
    observations["audio"] = {
        "canonical_pcm_sha256": pcm.hexdigest(),
        "decoded_byte_count": pcm_bytes,
        "frame_count": manifest.frame_count,
        "sample_rate_hz": manifest.sample_rate_hz,
        "lossless_equality": True,
        "mp4_audio": "Lossy AAC derivative; no PCM-equality claim",
    }
    return observations
