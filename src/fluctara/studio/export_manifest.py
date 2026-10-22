# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Saved revision export freezing
"""Freeze original Studio content without inventing renderer defaults or resource rights."""

from typing import cast

from fluctara.audio.block_render import frame_count
from fluctara.audio.pcm_stream import fits_wav, wav_content_length
from fluctara.contracts.studio_audiovisual import StudioAudiovisualSettings
from fluctara.contracts.studio_export import (
    MP3_SAMPLE_RATES,
    ExportRendererIdentity,
    StudioExportManifest,
    SubmitStudioExport,
)
from fluctara.contracts.studio_project import StudioProjectContent, portable_studio_document
from fluctara.studio.store import StudioConflict, StudioRevision
from fluctara.studio.validation import normalize_studio_settings


def freeze_studio_export(
    revision: StudioRevision,
    request: SubmitStudioExport,
    renderer: ExportRendererIdentity,
    *,
    max_duration_s: int,
    max_master_bytes: int,
) -> StudioExportManifest:
    """Validate a saved revision and freeze all render input before ledger admission.

    Parameters
    ----------
    revision : StudioRevision
        Original immutable content obtained by an authenticated owner-scoped lookup.
        This function never performs lookup or treats a content digest as authority.
    request : SubmitStudioExport
        Explicit revision, observed digest, output quality and stable operation key.
    renderer : ExportRendererIdentity
        Actual selected code and toolchain, not supplied by the public API caller.
    max_duration_s : int
        Positive deployment-local execution bound, at most six hours.
    max_master_bytes : int
        Positive deployment-local canonical WAV byte bound. Disk/ciphertext capacity
        and account reservation remain separate checks by their existing owners.

    Returns
    -------
    StudioExportManifest
        Exact portable original settings with derived rate, frame count and quality.

    Raises
    ------
    StudioConflict
        Project/revision/digest differs from the exact requested saved content.
    ValueError
        Output exceeds a bound, requests implicit resampling or repetition, or the
        original generator settings no longer match the current validated renderer.
    """
    if type(max_duration_s) is not int or not 1 <= max_duration_s <= 6 * 3600:
        raise ValueError("Invalid export duration policy")
    if type(max_master_bytes) is not int or max_master_bytes < 44:
        raise ValueError("Invalid export byte policy")
    if (
        revision.project_id != request.project_id
        or revision.revision != request.revision
        or revision.sha256 != request.content_sha256
    ):
        raise StudioConflict("Export must name the original saved revision and digest")
    content = revision.content
    if isinstance(content, StudioProjectContent):
        if content.source_refs:
            raise ValueError("Studio export cannot resolve linked source audio")
        effective = normalize_studio_settings(content.settings)
        if effective != content.settings:
            raise ValueError("Saved generator settings differ from the current renderer")
        # All six actual generator request models declare these numeric fields;
        # normalization has validated them and retained their effective values.
        rate = cast(int, effective.parameters["sample_rate"])
        duration = cast(float, effective.parameters["duration_s"])
        frames = frame_count(duration, rate)
    else:
        rate = content.sample_rate_hz
        frames = sum(scene.duration_frames for scene in content.scenes) * request.settings.cycles
    if frames > rate * max_duration_s:
        raise ValueError("Export exceeds the configured duration bound")
    if not fits_wav(frames, 2, request.settings.bit_depth):
        raise ValueError("Export exceeds the RIFF frame bound")
    if wav_content_length(frames, 2, request.settings.bit_depth) > max_master_bytes:
        raise ValueError("Export exceeds the configured canonical master byte bound")
    if request.settings.format == "mp3" and rate not in MP3_SAMPLE_RATES:
        raise ValueError("MP3 cannot preserve 320 kbps at this revision's sample rate")
    portable = portable_studio_document(content)
    if portable.sha256 != revision.sha256:
        raise StudioConflict("Stored revision digest differs from its portable content")
    return StudioExportManifest(
        schema_version=(
            "fluctara.studio-audiovisual-export.v1"
            if isinstance(request.settings, StudioAudiovisualSettings)
            else "fluctara.studio-audio-export.v1"
        ),
        project_id=revision.project_id,
        revision=revision.revision,
        portable=portable,
        settings=request.settings,
        renderer=renderer,
        sample_rate_hz=rate,
        frame_count=frames,
    )
