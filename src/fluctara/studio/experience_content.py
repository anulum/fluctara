# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable experience semantic binding and readable provenance
"""Verify supported project clocks, projection and receipt meaning independently of ZIP bytes."""

from pydantic import TypeAdapter

from fluctara.contracts.experience_bundle import (
    AUDIOVISUAL_FILES,
    METADATA_FILES,
    ExperienceFile,
    ExperienceReceipt,
    ExperienceRights,
)
from fluctara.contracts.studio_audiovisual import StudioAudiovisualSettings
from fluctara.contracts.studio_export import MP3_SAMPLE_RATES
from fluctara.contracts.studio_project import PortableStudioDocument, StudioProjectContent
from fluctara.studio.experience_projection import project_for_experience_bundle


def experience_explanation(rights: ExperienceRights) -> str:
    """Produce readable provenance without embedding old account or delivery metadata."""
    claim_line = (
        ""
        if rights.claim_classification is None
        else f"Claim classification: {rights.claim_classification}\n"
    )
    return (
        "FLUCTARA portable experience v1\n"
        f"Projection: {rights.projection}\n"
        f"{claim_line}"
        "Media: original synthesis; no external source material.\n"
        "Attached references are metadata companions, not mixed audio or an execution grant.\n"
        "Validate schema, hashes and the separately pinned issuer before opening.\n"
        "Dependent references require current online ownership and permission checks.\n"
        "Private working files retain project text; teaching files replace identifying labels.\n"
        "Sharing a downloaded file is deliberate; downloaded copies cannot be recalled.\n"
        "Manual playback only. No hardware, background, clinical or personal "
        "outcome qualification.\n"
        "An authenticated save creates a new project; "
        "retain this file for receipt and companions.\n"
    )


def verify_experience_content(
    portable: PortableStudioDocument,
    receipt: ExperienceReceipt,
    rights: ExperienceRights,
    files: tuple[ExperienceFile, ...],
) -> None:
    """Bind supported render clock, projection, precision and file roles to one project."""
    content = portable.content()
    if (
        portable.sha256 != receipt.project_sha256
        or project_for_experience_bundle(content, rights.projection) != portable
    ):
        raise ValueError("Experience project and receipt projection differ")
    if isinstance(content, StudioProjectContent):
        if content.source_refs:
            raise ValueError("Linked source rendering is unavailable")
        rate = TypeAdapter(int).validate_python(
            content.settings.parameters["sample_rate"], strict=True
        )
        duration: int | float = TypeAdapter(int | float).validate_python(
            content.settings.parameters["duration_s"], strict=True
        )
        frames = max(1, int(rate * duration))
        if receipt.settings.cycles != 1:
            raise ValueError("Experience generator cannot declare multiple cycles")
    else:
        rate = content.sample_rate_hz
        frames = sum(scene.duration_frames for scene in content.scenes) * receipt.settings.cycles
        if receipt.settings.cycles > 1 and not content.loop:
            raise ValueError("Experience timeline is not a loop")
    if receipt.settings.format == "mp3" and receipt.sample_rate_hz not in MP3_SAMPLE_RATES:
        raise ValueError("Experience MP3 cannot preserve its declared quality at this sample rate")
    if isinstance(receipt.settings, StudioAudiovisualSettings):
        receipt.settings.video.validate_audio(receipt.frame_count, receipt.sample_rate_hz)
    media = {item.file for item in files} - METADATA_FILES
    expected = (
        AUDIOVISUAL_FILES
        if receipt.settings.format == "audiovisual"
        else {f"audio.{receipt.settings.format}"}
    )
    if (rate, frames) != (receipt.sample_rate_hz, receipt.frame_count) or media != expected:
        raise ValueError("Experience media or clock differs from its receipt")
