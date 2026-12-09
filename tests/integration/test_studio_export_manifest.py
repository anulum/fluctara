# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Saved Studio revision export admission
"""Freeze real encrypted SQL revisions through the public export domain entry point."""

import uuid
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.contracts.studio_export import (
    ExportRendererIdentity,
    ExportSettings,
    SubmitStudioExport,
)
from fluctara.contracts.studio_project import (
    CreateStudioProject,
    Generator,
    StudioDocument,
    StudioProjectContent,
)
from fluctara.contracts.studio_timeline import StudioTimelineContent
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.studio.export_manifest import freeze_studio_export
from fluctara.studio.store import StudioConflict, StudioRevision, StudioStore

SavedRevision = Callable[[StudioDocument], StudioRevision]


@pytest.fixture
def save_revision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SavedRevision]:
    """Persist each input with actual encrypted custody and the owning normalization."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-export-manifest")
    engine = create_engine(sqlite_url_for_path(tmp_path / "studio.db"))
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)

    def save(content: StudioDocument) -> StudioRevision:
        """Create then read back the exact stored revision in separate SQL sessions."""
        with Session(engine) as db:
            observed = StudioStore(db).create(
                "export-manifest-owner",
                CreateStudioProject(idempotency_key=uuid.uuid4().hex, content=content),
            )
        with Session(engine) as db:
            return StudioStore(db).get(
                "export-manifest-owner", observed.project_id, revision=observed.revision
            )

    try:
        yield save
    finally:
        engine.dispose()


def generator_content(
    *, generator: Generator = "binaural", rate: int = 44100, duration: float = 0.1
) -> StudioProjectContent:
    """Use actual supported request metadata; the store supplies authoritative defaults."""
    return StudioProjectContent.model_validate(
        {
            "title": "Frozen original",
            "settings": {
                "generator": generator,
                "parameters": {"sample_rate": rate, "duration_s": duration},
            },
        }
    )


def request_for(revision: StudioRevision, **quality: object) -> SubmitStudioExport:
    """Name the original immutable revision and an explicit output quality."""
    return SubmitStudioExport(
        idempotency_key="original-export",
        project_id=revision.project_id,
        revision=revision.revision,
        content_sha256=revision.sha256,
        settings=ExportSettings.model_validate(quality),
    )


def renderer() -> ExportRendererIdentity:
    """Supply a bounded identity fixture; no native-render qualification is claimed here."""
    return ExportRendererIdentity(
        source_sha256="a" * 64,
        dependency_sha256="b" * 64,
        toolchain={"python": "3.12.14"},
    )


@pytest.mark.parametrize(
    "generator", ["binaural", "isochronic", "noise", "chaos", "binaural/chaos", "isochronic/chaos"]
)
@pytest.mark.parametrize("rate", [44100, 48000, 192000])
def test_all_saved_generator_owners_freeze_original_effective_settings(
    save_revision: SavedRevision, generator: Generator, rate: int
) -> None:
    """No export substitutes defaults or reduces a supported saved generator's rate."""
    revision = save_revision(generator_content(generator=generator, rate=rate))
    manifest = freeze_studio_export(
        revision,
        request_for(revision),
        renderer(),
        max_duration_s=300,
        max_master_bytes=128 * 1024 * 1024,
    )
    assert manifest.portable.content() == revision.content
    assert manifest.portable.sha256 == revision.sha256
    assert (manifest.sample_rate_hz, manifest.frame_count) == (rate, int(rate * 0.1))


def test_timeline_freezing_preserves_authored_frame_domain(save_revision: SavedRevision) -> None:
    """A real v2 stored composition retains scenes, automation, phases and annotations as input."""
    content = StudioTimelineContent.model_validate_json(
        (Path(__file__).parents[1] / "fixtures/studio-timeline.json").read_text()
    )
    revision = save_revision(content)
    manifest = freeze_studio_export(
        revision, request_for(revision), renderer(), max_duration_s=300, max_master_bytes=1048576
    )
    assert manifest.portable.content() == content
    assert manifest.frame_count == sum(scene.duration_frames for scene in content.scenes)


@pytest.mark.parametrize(
    "duration_bound,byte_bound",
    [(True, 1048576), (0, 1048576), (21601, 1048576), (300, True), (300, 43)],
)
def test_invalid_operator_policy_cannot_admit_work(
    save_revision: SavedRevision, duration_bound: int, byte_bound: int
) -> None:
    """Ambiguous or unsupported execution policy refuses without editing the revision."""
    revision = save_revision(generator_content())
    with pytest.raises(ValueError, match="policy"):
        freeze_studio_export(
            revision,
            request_for(revision),
            renderer(),
            max_duration_s=duration_bound,
            max_master_bytes=byte_bound,
        )


@pytest.mark.parametrize("field", ["project_id", "revision", "sha256"])
def test_changed_saved_identity_conflicts_before_admission(
    save_revision: SavedRevision, field: str
) -> None:
    """A stale lookup result cannot render under a different requested revision or digest."""
    revision = save_revision(generator_content())
    changed = (
        replace(revision, project_id="studio-" + "f" * 32)
        if field == "project_id"
        else replace(revision, revision=2)
        if field == "revision"
        else replace(revision, sha256="0" * 64)
    )
    with pytest.raises(StudioConflict):
        freeze_studio_export(
            changed, request_for(revision), renderer(), max_duration_s=300, max_master_bytes=1048576
        )


@pytest.mark.parametrize("refusal", ["duration", "bytes", "riff", "mp3-rate"])
def test_actual_output_boundaries_refuse_before_resource_reservation(
    save_revision: SavedRevision, refusal: str
) -> None:
    """A real saved revision cannot evade duration, RIFF, byte or no-resampling limits."""
    rate = 192000 if refusal == "riff" else 44321 if refusal == "mp3-rate" else 44100
    duration = 3600.0 if refusal == "riff" else 2.0 if refusal == "duration" else 0.1
    revision = save_revision(generator_content(rate=rate, duration=duration))
    request = request_for(revision, format="mp3" if refusal == "mp3-rate" else "wav", bit_depth=32)
    with pytest.raises(ValueError):
        freeze_studio_export(
            revision,
            request,
            renderer(),
            max_duration_s=1 if refusal == "duration" else 21600,
            max_master_bytes=44 if refusal == "bytes" else 10 * 1024**3,
        )


def test_changed_defaults_and_mismatched_portable_content_fail_closed(
    save_revision: SavedRevision,
) -> None:
    """Version drift and bad content custody cannot receive a new manifest blessing."""
    revision = save_revision(generator_content())
    assert isinstance(revision.content, StudioProjectContent)
    data = revision.content.model_dump(mode="json")
    del data["settings"]["parameters"]["amplitude"]
    unnormalized = replace(revision, content=StudioProjectContent.model_validate(data))
    with pytest.raises(ValueError, match="current renderer"):
        freeze_studio_export(
            unnormalized,
            request_for(revision),
            renderer(),
            max_duration_s=300,
            max_master_bytes=1048576,
        )
    wrong_digest = replace(revision, sha256="0" * 64)
    with pytest.raises(StudioConflict, match="portable content"):
        freeze_studio_export(
            wrong_digest,
            request_for(wrong_digest),
            renderer(),
            max_duration_s=300,
            max_master_bytes=1048576,
        )
