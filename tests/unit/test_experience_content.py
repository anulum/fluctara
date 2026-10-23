# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable project/receipt semantic authority
"""Exercise public content consistency independently of byte framing or media decoder claims."""

from io import BytesIO

import pytest

from fluctara.contracts.experience_bundle import ExperienceFile, ExperienceReceipt, ExperienceRights
from fluctara.contracts.studio_audiovisual import (
    StudioAudiovisualSettings,
    StudioVideoSettings,
    VideoSceneCue,
)
from fluctara.contracts.studio_export import ExportSettings
from fluctara.contracts.studio_project import (
    StudioProjectContent,
    StudioSettings,
    portable_studio_document,
)
from fluctara.contracts.studio_timeline import StudioTimelineContent
from fluctara.contracts.workspace_reference import WorkspaceReference
from fluctara.studio.experience_archive import read_experience_archive
from fluctara.studio.experience_content import verify_experience_content
from fluctara.studio.validation import normalize_studio_settings
from tests.unit.test_experience_archive import archive_case


def test_generator_receipt_clock_projection_cycles_and_roles_are_consistent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A valid file's semantic declarations cannot be reassigned to a different project or codec."""
    case = archive_case(monkeypatch)
    files = read_experience_archive(BytesIO(case.raw), case.identity).manifest.manifest().files
    verify_experience_content(case.portable, case.receipt, case.rights, files)
    wrong = ExperienceReceipt.model_validate(
        case.receipt.model_dump() | {"project_sha256": "f" * 64}
    )
    with pytest.raises(ValueError, match="project and receipt projection"):
        verify_experience_content(case.portable, wrong, case.rights, files)
    with pytest.raises(ValueError, match="project and receipt projection"):
        verify_experience_content(
            case.portable, case.receipt, ExperienceRights(projection="teaching"), files
        )
    repeated = ExperienceReceipt.model_validate(
        case.receipt.model_dump()
        | {"settings": ExportSettings(format="wav", bit_depth=24, cycles=2)}
    )
    with pytest.raises(ValueError, match="generator cannot declare multiple cycles"):
        verify_experience_content(case.portable, repeated, case.rights, files)
    wrong_rate = ExperienceReceipt.model_validate(
        case.receipt.model_dump() | {"sample_rate_hz": 48000}
    )
    with pytest.raises(ValueError, match="media or clock differs"):
        verify_experience_content(case.portable, wrong_rate, case.rights, files)
    media = tuple(
        ExperienceFile(file="audio.flac", byte_length=file.byte_length, sha256=file.sha256)
        if file.file == "audio.wav"
        else file
        for file in files
    )
    with pytest.raises(ValueError, match="media or clock differs"):
        verify_experience_content(case.portable, case.receipt, case.rights, media)


def test_linked_source_project_cannot_claim_original_synthesis_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve the original linked-source refusal and its required provenance."""
    case = archive_case(monkeypatch)
    files = read_experience_archive(BytesIO(case.raw), case.identity).manifest.manifest().files
    original = case.portable.content()
    assert isinstance(original, StudioProjectContent)
    linked = StudioProjectContent(
        title=original.title,
        settings=original.settings,
        source_refs=(
            WorkspaceReference(
                schema_version="fluctara.workspace-reference.v1",
                kind="source",
                authority="soundscape",
                id="procedural-gentle-rain",
                version="1.0.0",
                sha256="a" * 64,
            ),
        ),
    )
    portable = portable_studio_document(linked)
    receipt = ExperienceReceipt.model_validate(
        case.receipt.model_dump() | {"project_sha256": portable.sha256}
    )
    with pytest.raises(ValueError, match="Linked source rendering is unavailable"):
        verify_experience_content(portable, receipt, case.rights, files)


def test_nonloop_timeline_and_out_of_range_video_cues_refuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve original timeline cycles and exact audiovisual cue boundaries."""
    case = archive_case(monkeypatch, "audiovisual", timeline=True)
    files = read_experience_archive(BytesIO(case.raw), case.identity).manifest.manifest().files
    original = case.portable.content()
    assert isinstance(original, StudioTimelineContent)
    nonloop = StudioTimelineContent.model_validate(original.model_dump() | {"loop": False})
    portable = portable_studio_document(nonloop)
    receipt = ExperienceReceipt.model_validate(
        case.receipt.model_dump() | {"project_sha256": portable.sha256}
    )
    with pytest.raises(ValueError, match="timeline is not a loop"):
        verify_experience_content(portable, receipt, case.rights, files)
    settings = StudioAudiovisualSettings(
        video=StudioVideoSettings(
            scenes=[VideoSceneCue(), VideoSceneCue(start_audio_frame=case.receipt.frame_count)]
        ),
        cycles=2,
    )
    invalid_cue = ExperienceReceipt.model_validate(
        case.receipt.model_dump() | {"settings": settings}
    )
    with pytest.raises(ValueError):
        verify_experience_content(case.portable, invalid_cue, case.rights, files)


def test_mp3_cannot_attest_320kbps_at_an_unsupported_saved_rate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reuse the original MP3 rate ceiling rather than silently resampling a portable project."""
    case = archive_case(monkeypatch, "mp3")
    files = read_experience_archive(BytesIO(case.raw), case.identity).manifest.manifest().files
    content = StudioProjectContent(
        title="Low-rate original",
        settings=normalize_studio_settings(
            StudioSettings(
                generator="binaural", parameters={"duration_s": 0.2, "sample_rate": 8000}
            )
        ),
    )
    portable = portable_studio_document(content)
    receipt = ExperienceReceipt.model_validate(
        case.receipt.model_dump()
        | {"project_sha256": portable.sha256, "sample_rate_hz": 8000, "frame_count": 1600}
    )
    with pytest.raises(ValueError, match="MP3 cannot preserve"):
        verify_experience_content(portable, receipt, case.rights, files)
