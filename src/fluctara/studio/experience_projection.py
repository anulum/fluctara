# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Private and teaching experience project projections
"""Project portable Studio content without copying account or observation stores."""

from fluctara.contracts.experience_bundle import BundleProjection
from fluctara.contracts.programme_passport import canonical_programme_build_json
from fluctara.contracts.studio_project import (
    PortableStudioDocument,
    StudioDocument,
    StudioProjectContent,
    portable_studio_document,
)
from fluctara.contracts.studio_timeline import StudioTimelineContent
from fluctara.studio.validation import normalize_studio_settings


def project_for_experience_bundle(
    content: StudioDocument, projection: BundleProjection
) -> PortableStudioDocument:
    """Freeze working content or remove identifying text for a teaching project.

    Parameters
    ----------
    content : StudioProjectContent or StudioTimelineContent
        Validated original project. Generator settings must already match the
        effective current renderer defaults; unknown parameters are refused.
    projection : {'private', 'teaching'}
        Private retains project text and metadata-only source references.
        Teaching replaces the title, scene/marker identifiers and labels. Linked
        sources refuse teaching projection rather than silently losing provenance.

    Returns
    -------
    PortableStudioProject or PortableStudioTimeline
        Canonical project envelope. The input is unchanged; numeric render
        settings, frame intervals, gain automation and scene order are preserved.
        Integrity does not grant source rights or establish PCM equality.

    Raises
    ------
    ValueError
        Projection is unsupported, generator settings do not match the current
        renderer, linked sources cannot be redacted, or the portable budget fails.
    """
    if projection not in {"private", "teaching"}:
        raise ValueError("Unsupported experience bundle projection")
    if isinstance(content, StudioProjectContent):
        normalized = normalize_studio_settings(content.settings)
        if canonical_programme_build_json(normalized) != canonical_programme_build_json(
            content.settings
        ):
            raise ValueError("Saved settings differ from the current renderer")
        if projection == "teaching":
            if content.source_refs:
                raise ValueError("Linked source provenance cannot be removed for teaching")
            content = StudioProjectContent(title="Teaching experience", settings=content.settings)
    elif projection == "teaching":
        content = StudioTimelineContent(
            title="Teaching experience",
            sample_rate_hz=content.sample_rate_hz,
            master_volume=content.master_volume,
            loop=content.loop,
            scenes=[
                scene.model_copy(
                    update={"id": f"scene-{index}", "label": f"Scene {index}"}, deep=True
                )
                for index, scene in enumerate(content.scenes, start=1)
            ],
            markers=[
                marker.model_copy(
                    update={"id": f"marker-{index}", "label": f"Marker {index}"}, deep=True
                )
                for index, marker in enumerate(content.markers, start=1)
            ],
        )
    return portable_studio_document(content)
