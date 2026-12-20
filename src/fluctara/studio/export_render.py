# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded Studio master and codec production
"""Render existing audio owners into private job custody with measured provenance."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import numpy.typing as npt

from fluctara.contracts.programme_passport import BuildOutput
from fluctara.contracts.studio_audiovisual import StudioAudiovisualSettings
from fluctara.contracts.studio_export import (
    ExportMasteringObservation,
    ExportMediaType,
    StudioExportFormat,
    StudioExportManifest,
    StudioExportReceipt,
    studio_export_manifest_digest,
)
from fluctara.contracts.studio_project import StudioProjectContent
from fluctara.studio.export_audiovisual_media import render_studio_audiovisual_media
from fluctara.studio.export_audiovisual_package import build_studio_audiovisual_package
from fluctara.studio.export_codec import (
    StudioExportRenderError as StudioExportRenderError,
)
from fluctara.studio.export_codec import (
    encode_studio_master,
)
from fluctara.studio.export_generator import generator_wav_stream
from fluctara.studio.export_timeline import timeline_wav_stream

MEDIA_TYPES: dict[StudioExportFormat, ExportMediaType] = {
    "wav": "audio/wav",
    "flac": "audio/flac",
    "mp3": "audio/mpeg",
    "audiovisual": "application/zip",
}


@dataclass(frozen=True)
class RenderedStudioExport:
    """One complete private artifact and measured receipt, still awaiting publication."""

    path: Path
    receipt: StudioExportReceipt


def _hash_file(path: Path, checkpoint: Callable[[], None]) -> str:
    """Hash a finished file in bounded chunks while honoring worker cancellation."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(262144), b""):
            checkpoint()
            digest.update(block)
    return digest.hexdigest()


def render_studio_export(
    operation_id: str,
    manifest: StudioExportManifest,
    workspace: Path,
    *,
    checkpoint: Callable[[], None],
    max_master_bytes: int,
    codec_seconds: int,
    guard_descriptors: tuple[int, ...] = (),
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    timeout_command: str = "timeout",
    max_audiovisual_bytes: int = 256 * 2**20,
) -> RenderedStudioExport:
    """Produce an entire private export without publishing or settling its reservation.

    Parameters
    ----------
    operation_id : str
        Ledger-selected identity used only for a safe download filename.
    manifest : StudioExportManifest
        Complete original content, quality and renderer identity from encrypted custody.
    workspace : Path
        New absolute private operation directory on operator-approved export storage.
        Existing directories refuse without overwriting or deleting their files.
    checkpoint : Callable[[], None]
        Raises on cooperative cancellation or deadline refusal.
    max_master_bytes : int
        Configured canonical-master bound, checked before rendering and every write.
    codec_seconds : int
        Positive independently enforced codec subprocess budget in seconds.
    guard_descriptors : tuple[int, ...]
        Actual parent/worker kernel descriptors inherited by encoder processes.
    ffmpeg : str
        Resolved operator-local encoder, audiovisual probe and independent deadline.
    ffprobe : str
        Resolved operator-local encoder, audiovisual probe and independent deadline.
    timeout_command : str
        Resolved operator-local encoder, audiovisual probe and independent deadline.
    max_audiovisual_bytes : int
        Whole review-package and per-codec-file byte ceiling for audiovisual output.

    Returns
    -------
    RenderedStudioExport
        Finished artifact and actual master/encoded digests plus measured peak/clipping.

    Raises
    ------
    StudioExportRenderError
        Output or codec did not fulfill the frozen declaration.
    ValueError
        Identity, path or declared output bound is invalid.

    Notes
    -----
    Failed partials remain in their named private operation directory. The job owner
    records their terminal custody; this function never refunds quota or erases files.

    ``FileExistsError`` — Prior operation custody already occupies the directory.

    ``Exception`` — Cancellation, unavailable native execution, DSP or filesystem
    work failed.
    """
    if len(operation_id) != 32 or any(
        character not in "0123456789abcdef" for character in operation_id
    ):
        raise ValueError("Invalid Studio export operation identity")
    if not workspace.is_absolute() or workspace.is_symlink():
        raise ValueError("Studio export workspace must be an absolute private directory")
    if type(codec_seconds) is not int or not 1 <= codec_seconds <= 21600:
        raise ValueError("Invalid Studio export codec budget")
    expected_bytes = 44 + manifest.frame_count * 2 * (manifest.settings.bit_depth // 8)
    if type(max_master_bytes) is not int or expected_bytes > max_master_bytes:
        raise ValueError("Studio export master exceeds its byte bound")
    audiovisual = isinstance(manifest.settings, StudioAudiovisualSettings)
    if audiovisual and (
        type(max_audiovisual_bytes) is not int or not 1 <= max_audiovisual_bytes <= 2**32 + 65536
    ):
        raise ValueError("Invalid audiovisual package byte bound")
    checkpoint()
    workspace.mkdir(mode=0o700)
    content = manifest.portable.content()
    stream = (
        generator_wav_stream(content.settings, manifest.settings.bit_depth)
        if isinstance(content, StudioProjectContent)
        else timeline_wav_stream(
            content,
            cycles=manifest.settings.cycles,
            bit_depth=manifest.settings.bit_depth,
            checkpoint=checkpoint,
        )
    )
    if stream.content_length != expected_bytes:
        raise StudioExportRenderError("Studio renderer frame declaration changed")
    peak = 0.0
    clipped = 0

    def observed_blocks() -> Iterator[npt.NDArray[np.float64]]:
        """Measure the exact scaled float32 master immediately before writer clamping."""
        nonlocal peak, clipped
        scales = np.asarray(stream.scales, dtype=np.float64)[:, np.newaxis]
        for block in stream.blocks():
            checkpoint()
            scaled = (block * scales).astype(np.float32)
            peak = max(peak, float(np.max(np.abs(scaled))))
            clipped += int(np.count_nonzero(np.abs(scaled) > 1))
            yield block

    master = workspace / "master.wav"
    pcm_digest = hashlib.sha256()
    written = 0
    with master.open("xb") as output:
        for index, block in enumerate(replace(stream, blocks=observed_blocks).iter_bytes()):
            checkpoint()
            if written + len(block) > max_master_bytes:
                raise StudioExportRenderError("Studio master exceeded its declared byte bound")
            output.write(block)
            written += len(block)
            if index:
                pcm_digest.update(block)
        output.flush()
        os.fsync(output.fileno())
    if written != expected_bytes:
        raise StudioExportRenderError("Studio master is incomplete")
    checkpoint()
    artifact = master
    if manifest.settings.format in {"flac", "mp3"}:
        artifact = workspace / ("encoded." + manifest.settings.format)
        encode_studio_master(
            master,
            artifact,
            manifest,
            ffmpeg=ffmpeg,
            timeout_command=timeout_command,
            seconds=codec_seconds,
            guard_descriptors=guard_descriptors,
            max_file_bytes=max_master_bytes + 65536,
        )
        with artifact.open("rb") as completed_artifact:
            os.fsync(completed_artifact.fileno())
    elif audiovisual:
        observations = render_studio_audiovisual_media(
            manifest,
            master,
            workspace,
            canonical_pcm_sha256=pcm_digest.hexdigest(),
            checkpoint=checkpoint,
            seconds=codec_seconds,
            max_file_bytes=max_audiovisual_bytes,
            ffmpeg=ffmpeg,
            ffprobe=ffprobe,
            timeout_command=timeout_command,
            guard_descriptors=guard_descriptors,
        )
        artifact = build_studio_audiovisual_package(
            manifest,
            workspace,
            observations,
            checkpoint=checkpoint,
            max_package_bytes=max_audiovisual_bytes,
        )
    size = artifact.stat().st_size
    if size > (max_audiovisual_bytes if audiovisual else max_master_bytes + 65536):
        raise StudioExportRenderError("Studio encoded artifact exceeds its byte bound")
    digest = _hash_file(artifact, checkpoint)
    codec = (
        "ffv1-pcm+h264-aac-review-package"
        if audiovisual
        else f"pcm_{manifest.settings.bit_depth}bit"
        if manifest.settings.format == "wav"
        else "flac"
        if manifest.settings.format == "flac"
        else "libmp3lame-320k"
    )
    receipt = StudioExportReceipt(
        schema_version=(
            "fluctara.studio-audiovisual-export-receipt.v1"
            if audiovisual
            else "fluctara.studio-audio-export-receipt.v1"
        ),
        manifest_sha256=studio_export_manifest_digest(manifest),
        canonical_pcm_sha256=pcm_digest.hexdigest(),
        artifact=BuildOutput(
            asset_id=operation_id,
            filename=operation_id + (".zip" if audiovisual else "." + manifest.settings.format),
            artifact_sha256=digest,
            byte_length=size,
        ),
        media_type=MEDIA_TYPES[manifest.settings.format],
        sample_rate_hz=manifest.sample_rate_hz,
        frame_count=manifest.frame_count,
        master_bit_depth=manifest.settings.bit_depth,
        codec=codec,
        mastering=ExportMasteringObservation(sample_peak=peak, clipped_samples=clipped),
    )
    return RenderedStudioExport(artifact, receipt)
