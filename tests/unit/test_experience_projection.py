# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experience project redaction qualification
"""Exercise portable projections against actual generator and timeline contracts."""

from pathlib import Path
from typing import cast

import pytest

from fluctara.contracts.experience_bundle import BundleProjection
from fluctara.contracts.studio_project import (
    Generator,
    StudioProjectContent,
    StudioSettings,
    portable_studio_document,
)
from fluctara.contracts.studio_timeline import StudioTimelineContent
from fluctara.contracts.workspace_reference import WorkspaceReference
from fluctara.studio.experience_projection import project_for_experience_bundle
from fluctara.studio.validation import normalize_studio_settings


@pytest.mark.parametrize(
    "generator", ["binaural", "isochronic", "noise", "chaos", "binaural/chaos", "isochronic/chaos"]
)
def test_generator_projection_preserves_effective_settings_and_private_original(
    generator: Generator,
) -> None:
    """Keep the real generator request parameters while replacing private project text."""
    content = StudioProjectContent(
        title="Súkromná poznámka 私密 user@example.test",
        settings=normalize_studio_settings(
            StudioSettings(generator=generator, parameters={"duration_s": 0.2})
        ),
    )
    original = portable_studio_document(content)
    private = project_for_experience_bundle(content, "private")
    assert private == original
    teaching = project_for_experience_bundle(content, "teaching")
    assert teaching.sha256 != original.sha256
    assert "user@example.test" not in teaching.content_json
    projected = teaching.content()
    assert isinstance(projected, StudioProjectContent)
    assert projected.title == "Teaching experience"
    assert projected.settings == content.settings
    assert portable_studio_document(content) == original


def test_timeline_projection_removes_all_labels_and_ids_without_changing_frame_schedule() -> None:
    """Redact every free-text timeline location without mutating the original composition."""
    value = StudioTimelineContent.model_validate_json(
        (Path(__file__).parents[1] / "fixtures/studio-timeline.json").read_text()
    )
    content = value.model_copy(
        update={
            "title": "Private health note 私密",
            "scenes": [
                scene.model_copy(update={"id": f"private_scene_{i}", "label": "Private scene"})
                for i, scene in enumerate(value.scenes)
            ],
            "markers": [
                marker.model_copy(update={"id": f"private_marker_{i}", "label": "Private marker"})
                for i, marker in enumerate(value.markers)
            ],
        }
    )
    original = portable_studio_document(content)
    assert project_for_experience_bundle(content, "private") == original
    teaching = project_for_experience_bundle(content, "teaching")
    assert "Private" not in teaching.content_json
    assert "private_" not in teaching.content_json
    assert "私密" not in teaching.content_json
    projected = teaching.content()
    assert isinstance(projected, StudioTimelineContent)
    assert projected.sample_rate_hz == content.sample_rate_hz
    assert projected.master_volume == content.master_volume
    assert projected.loop == content.loop
    assert len(projected.scenes) == len(content.scenes)
    assert len(projected.markers) == len(content.markers)
    for i, (before, after) in enumerate(zip(content.scenes, projected.scenes, strict=True), 1):
        assert after.id == f"scene-{i}" and after.label == f"Scene {i}"
        assert before.model_dump(exclude={"id", "label"}) == after.model_dump(
            exclude={"id", "label"}
        )
    for i, (original_marker, projected_marker) in enumerate(
        zip(content.markers, projected.markers, strict=True), 1
    ):
        assert projected_marker.id == f"marker-{i}" and projected_marker.label == f"Marker {i}"
        assert original_marker.frame == projected_marker.frame
    assert portable_studio_document(content) == original


def test_linked_provenance_is_retained_privately_and_never_silently_stripped() -> None:
    """Refuse teaching export of a source-linked project without creating a false original."""
    content = StudioProjectContent(
        title="Private linked project",
        settings=normalize_studio_settings(
            StudioSettings(generator="binaural", parameters={"duration_s": 0.2})
        ),
        source_refs=(
            WorkspaceReference(
                schema_version="fluctara.workspace-reference.v1",
                authority="cosmic-lab",
                kind="project",
                id="private-lab-project",
                version="1",
                sha256="a" * 64,
            ),
        ),
    )
    assert project_for_experience_bundle(content, "private") == portable_studio_document(content)
    with pytest.raises(ValueError, match="Linked source provenance"):
        project_for_experience_bundle(content, "teaching")


def test_unknown_projection_and_unresolved_generator_settings_refuse() -> None:
    """Reject unsupported selection, unstated defaults and arbitrary parameter text."""
    content = StudioProjectContent(
        title="Incomplete generator request",
        settings=StudioSettings(generator="binaural", parameters={"duration_s": 0.2}),
    )
    with pytest.raises(ValueError, match="Unsupported experience"):
        project_for_experience_bundle(content, cast(BundleProjection, "unknown"))
    with pytest.raises(ValueError, match="Saved settings differ"):
        project_for_experience_bundle(content, "private")
    content = StudioProjectContent(
        title="Unknown private parameter",
        settings=StudioSettings(generator="binaural", parameters={"secret_token": "private"}),
    )
    with pytest.raises(ValueError, match="unknown generator parameters"):
        project_for_experience_bundle(content, "teaching")


def test_generator_numeric_spelling_cannot_change_the_imported_project_digest() -> None:
    """Equal Python numbers must not conceal a different canonical saved-project identity."""
    effective = normalize_studio_settings(
        StudioSettings(generator="binaural", parameters={"duration_s": 0.2, "amplitude": 1})
    )
    original = StudioProjectContent(title="Exact normalized project", settings=effective)
    altered = StudioProjectContent(
        title=original.title,
        settings=StudioSettings(
            generator="binaural", parameters={**effective.parameters, "amplitude": 1}
        ),
    )
    assert altered.settings == effective
    assert portable_studio_document(altered).sha256 != portable_studio_document(original).sha256
    with pytest.raises(ValueError, match="Saved settings differ"):
        project_for_experience_bundle(altered, "private")
