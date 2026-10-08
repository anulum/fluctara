# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frozen Studio export contract qualification
"""Exercise public frozen-input/output contracts with actual saved-project shapes."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fluctara.contracts.programme_passport import BuildOutput
from fluctara.contracts.studio_export import (
    ExportMasteringObservation,
    ExportRendererIdentity,
    ExportSettings,
    StudioExportJob,
    StudioExportManifest,
    StudioExportReceipt,
    SubmitStudioExport,
    studio_export_manifest_digest,
    studio_export_manifest_json,
)
from fluctara.contracts.studio_project import (
    StudioDocument,
    StudioProjectContent,
    portable_studio_document,
)
from fluctara.contracts.studio_timeline import StudioTimelineContent

PROJECT = "studio-" + "a" * 32
OPERATION = "b" * 32


def manifest_payload(*, timeline: bool = True) -> dict[str, Any]:
    """Freeze a real supported project under an explicit actual-output declaration."""
    content: StudioDocument
    if timeline:
        content = StudioTimelineContent.model_validate_json(
            (Path(__file__).parents[1] / "fixtures/studio-timeline.json").read_text()
        )
        rate = content.sample_rate_hz
        frames = sum(scene.duration_frames for scene in content.scenes)
    else:
        content = StudioProjectContent.model_validate(
            {
                "title": "Original generator",
                "settings": {
                    "generator": "binaural",
                    "parameters": {"sample_rate": 44100, "duration_s": 0.1},
                },
            }
        )
        rate, frames = 44100, 4410
    return {
        "project_id": PROJECT,
        "revision": 1,
        "portable": portable_studio_document(content).model_dump(mode="json"),
        "settings": {"format": "wav", "bit_depth": 24, "cycles": 1},
        "renderer": {
            "source_sha256": "c" * 64,
            "dependency_sha256": "d" * 64,
            "toolchain": {"python": "3.12.14"},
        },
        "sample_rate_hz": rate,
        "frame_count": frames,
    }


def completed_job(manifest: StudioExportManifest) -> StudioExportJob:
    """Build one completion using the existing programme-passport output contract."""
    digest = studio_export_manifest_digest(manifest)
    receipt = StudioExportReceipt(
        manifest_sha256=digest,
        canonical_pcm_sha256="e" * 64,
        artifact=BuildOutput(
            asset_id=OPERATION,
            filename=OPERATION + ".wav",
            artifact_sha256="f" * 64,
            byte_length=manifest.frame_count * 6 + 44,
        ),
        media_type="audio/wav",
        sample_rate_hz=manifest.sample_rate_hz,
        frame_count=manifest.frame_count,
        master_bit_depth=manifest.settings.bit_depth,
        codec="pcm_s24le",
        mastering=ExportMasteringObservation(sample_peak=0.25, clipped_samples=0),
    )
    return StudioExportJob(
        operation_id=OPERATION,
        state="succeeded",
        cancellation_requested=False,
        manifest=manifest,
        manifest_sha256=digest,
        receipt=receipt,
    )


@pytest.mark.parametrize("timeline", [False, True])
def test_revision_manifest_round_trip_and_quality_changes_are_digest_bound(timeline: bool) -> None:
    """A restart preserves exact portable content; changed output quality changes identity."""
    manifest = StudioExportManifest.model_validate(manifest_payload(timeline=timeline))
    canonical = studio_export_manifest_json(manifest)
    restored = StudioExportManifest.model_validate_json(canonical)
    assert restored == manifest
    assert (
        manifest.portable.sha256
        == hashlib.sha256(manifest.portable.content_json.encode()).hexdigest()
    )
    assert studio_export_manifest_digest(restored) == hashlib.sha256(canonical.encode()).hexdigest()
    changed = manifest.model_dump(mode="json")
    changed["settings"]["bit_depth"] = 16
    assert studio_export_manifest_digest(StudioExportManifest.model_validate(changed)) != (
        studio_export_manifest_digest(manifest)
    )
    assert completed_job(manifest).receipt is not None
    submit = SubmitStudioExport(
        idempotency_key="export-original",
        project_id=manifest.project_id,
        revision=manifest.revision,
        content_sha256=manifest.portable.sha256,
    )
    assert submit.settings == ExportSettings()


@pytest.mark.parametrize(
    "changes",
    [
        {"sample_rate_hz": 48000},
        {"frame_count": 1},
        {"channels": 1},
        {"channels": 2.0},
        {"owner_id": "foreign"},
        {"schema_version": "fluctara.studio-audio-export.v2"},
    ],
)
def test_manifest_refuses_mismatched_revision_declarations(changes: dict[str, object]) -> None:
    """No caller can relabel rate, frames, ownership or version while keeping old content."""
    with pytest.raises(ValidationError):
        StudioExportManifest.model_validate({**manifest_payload(), **changes})


@pytest.mark.parametrize("timeline", [False, True])
def test_unqualified_repetition_is_refused(timeline: bool) -> None:
    """Repeating generator audio or a non-looping timeline cannot change authored duration."""
    value = manifest_payload(timeline=timeline)
    if timeline:
        content = json.loads(value["portable"]["content_json"])
        content["loop"] = False
        value["portable"] = portable_studio_document(
            StudioTimelineContent.model_validate(content)
        ).model_dump(mode="json")
    value["settings"]["cycles"] = 2
    value["frame_count"] *= 2
    with pytest.raises(ValidationError):
        StudioExportManifest.model_validate(value)


def test_bounded_authored_loop_is_explicit_in_manifest() -> None:
    """Two explicitly requested cycles keep the same portable looping revision."""
    value = manifest_payload()
    content = json.loads(value["portable"]["content_json"])
    content["loop"] = True
    value["portable"] = portable_studio_document(
        StudioTimelineContent.model_validate(content)
    ).model_dump(mode="json")
    value["settings"]["cycles"] = 2
    value["frame_count"] *= 2
    manifest = StudioExportManifest.model_validate(value)
    assert manifest.settings.cycles == 2


def test_nonascii_generator_content_cannot_exceed_the_export_byte_budget() -> None:
    """A valid Unicode portable envelope cannot bypass bounded worker manifest custody."""
    value = manifest_payload(timeline=False)
    content = json.loads(value["portable"]["content_json"])
    content["settings"]["parameters"].update({f"{'p' * 120}-{i}": "😀" * 256 for i in range(62)})
    value["portable"] = portable_studio_document(
        StudioProjectContent.model_validate(content)
    ).model_dump(mode="json")
    with pytest.raises(ValidationError, match="UTF-8 byte bound"):
        StudioExportManifest.model_validate(value)


@pytest.mark.parametrize(
    "field,value", [("sample_rate", "44100"), ("duration_s", "0.1"), ("duration_s", 0)]
)
def test_generator_manifest_requires_effective_numeric_settings(field: str, value: object) -> None:
    """Missing or textual renderer metadata cannot be used as an output declaration."""
    row = manifest_payload(timeline=False)
    content = json.loads(row["portable"]["content_json"])
    content["settings"]["parameters"][field] = value
    row["portable"] = portable_studio_document(
        StudioProjectContent.model_validate(content)
    ).model_dump(mode="json")
    with pytest.raises(ValidationError):
        StudioExportManifest.model_validate(row)


@pytest.mark.parametrize(
    "settings",
    [
        {"format": "flac", "bit_depth": 32},
        {"format": "aac"},
        {"cycles": 0},
        {"cycles": True},
        {"bit_depth": 24.0},
        {"stems": True},
    ],
)
def test_format_and_scope_refusals_leave_input_unchanged(settings: dict[str, object]) -> None:
    """Unknown codecs, float FLAC and unqualified stems cannot enter job admission."""
    original = dict(settings)
    with pytest.raises(ValidationError):
        ExportSettings.model_validate(settings)
    assert settings == original


@pytest.mark.parametrize(
    "name,value",
    [
        ("", "1"),
        ("x" * 65, "1"),
        ("python", ""),
        ("python", "x" * 257),
        ("python", "secret\nvalue"),
    ],
)
def test_unbounded_toolchain_metadata_is_refused(name: str, value: str) -> None:
    """Source provenance cannot carry empty, multiline or unbounded version metadata."""
    with pytest.raises(ValidationError):
        ExportRendererIdentity(
            source_sha256="c" * 64,
            dependency_sha256="d" * 64,
            toolchain={name: value},
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"manifest_sha256": "0" * 64},
        {"state": "queued"},
        {"receipt": None},
        {"failure": "Reported failure"},
    ],
)
def test_completion_cannot_contradict_ledger_projection(changes: dict[str, object]) -> None:
    """A completed receipt cannot appear under a queued, failed or altered job."""
    job = completed_job(StudioExportManifest.model_validate(manifest_payload()))
    with pytest.raises(ValidationError):
        StudioExportJob.model_validate({**job.model_dump(mode="json"), **changes})


@pytest.mark.parametrize(
    "field,value",
    [
        ("manifest_sha256", "0" * 64),
        ("frame_count", 1),
        ("sample_rate_hz", 48000),
        ("master_bit_depth", 16),
        ("media_type", "audio/flac"),
    ],
)
def test_foreign_receipt_metadata_cannot_relabel_output(field: str, value: object) -> None:
    """An otherwise valid output must still match the exact job revision and quality."""
    job = completed_job(StudioExportManifest.model_validate(manifest_payload()))
    data = job.model_dump(mode="json")
    data["receipt"][field] = value
    with pytest.raises(ValidationError):
        StudioExportJob.model_validate(data)


def test_foreign_asset_and_noncompleted_states_are_distinguished() -> None:
    """Queued/running/cancelled jobs hold no output; only a failed job holds its reason."""
    job = completed_job(StudioExportManifest.model_validate(manifest_payload()))
    data = job.model_dump(mode="json")
    data["receipt"]["artifact"]["asset_id"] = "another-export"
    with pytest.raises(ValidationError):
        StudioExportJob.model_validate(data)
    for state in ("queued", "running", "cancelled", "failed"):
        pending = job.model_dump(mode="json")
        pending.update(
            state=state, receipt=None, failure="Encoder unavailable" if state == "failed" else None
        )
        assert StudioExportJob.model_validate(pending).state == state
