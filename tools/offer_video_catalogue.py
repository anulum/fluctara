# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid audiovisual catalogue resolver
"""Resolve offers to reviewed audio, screened figures and source identities."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

from fluctara.audiovisual.film_manifest import sha256_file
from fluctara.audiovisual.programme_video_plan import (
    ProgrammeVideoPlan,
    build_programme_video_plan,
)
from fluctara.cymatics import fields, parameter_space
from fluctara.cymatics.fields import DELIVERABLE_SETTINGS
from fluctara.cymatics.parameter_space import ParameterBinding
from fluctara.protocols.templates import PROTOCOL_TEMPLATES

REPO = Path(__file__).resolve().parents[1]
OFFERS_PATH = REPO / "operations/catalogue/build_offers.json"
AUDIO_MANIFEST_PATH = REPO / "operations/catalogue/offer_releases.json"
SAFETY_REPORT_PATH = REPO / "operations/catalogue/figure_safe_regions.json"
VIDEO_MANIFEST_PATH = REPO / "operations/catalogue/offer_videos.json"
AUDIO_RELEASE_DIR = REPO / "operations/media/release"
VIDEO_RELEASE_DIR = REPO / "operations/media/release/video"

SOURCE_PATHS = (
    "src/fluctara/cymatics/fields.py",
    "src/fluctara/audiovisual/programme_video_plan.py",
    "src/fluctara/audiovisual/programme_video_visuals.py",
    "src/fluctara/audiovisual/programme_video_media.py",
    "src/fluctara/audiovisual/programme_video_probe.py",
    "src/fluctara/audiovisual/programme_video_audio.py",
    "src/fluctara/audiovisual/programme_video_manifest.py",
    "tools/offer_video_catalogue.py",
    "tools/build_offer_videos.py",
)


class OfferVideoError(RuntimeError):
    """A catalogue video that cannot be built or cannot prove its contract."""


def load_mapping(path: Path) -> dict[str, object]:
    """Return one JSON object or refuse a missing, malformed, non-object input."""

    if not path.is_file():
        raise OfferVideoError(f"missing {path.relative_to(REPO)}")
    try:
        decoded = cast(object, json.loads(path.read_text(encoding="utf-8")))
    except json.JSONDecodeError as error:
        raise OfferVideoError(f"invalid JSON in {path.relative_to(REPO)}") from error
    if not isinstance(decoded, dict):
        raise OfferVideoError(f"{path.relative_to(REPO)} must contain an object")
    return cast(dict[str, object], decoded)


def object_list(value: object, field: str) -> list[dict[str, object]]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise OfferVideoError(f"{field} must be a list of objects")
    return [cast(dict[str, object], item) for item in value]


def source_sha256s() -> dict[str, str]:
    """Return the exact renderer-source identities bound into each build."""

    return {path: sha256_file(REPO / path) for path in SOURCE_PATHS}


def _safe_figure(figure: str, report: dict[str, object]) -> None:
    figures = report.get("figures")
    if not isinstance(figures, dict) or not isinstance(figures.get(figure), dict):
        raise OfferVideoError(f"no screening record for {figure}")
    record = cast(dict[str, object], figures[figure])
    points = object_list(record.get("points"), f"figures.{figure}.points")
    settings = dict(DELIVERABLE_SETTINGS[figure])
    spaces = [space for space in parameter_space.FIGURE_PARAMETER_SPACES if space.figure == figure]
    if len(spaces) != 1:
        raise OfferVideoError(f"no unique parameter space for {figure}")
    for axis in spaces[0].axes:
        if axis.binding is ParameterBinding.MODULE_CONSTANT:
            value = getattr(fields, axis.name, None)
            if not isinstance(value, int | float) or isinstance(value, bool):
                raise OfferVideoError(f"{figure}: invalid delivered constant {axis.name}")
            settings[axis.name] = value
    matches = [point for point in points if point.get("parameters") == settings]
    if len(matches) != 1 or matches[0].get("safe_everywhere") is not True:
        raise OfferVideoError(f"{figure} deliverable settings do not clear every geometry")


def plans() -> list[tuple[ProgrammeVideoPlan, dict[str, object]]]:
    """Resolve every offer against the exact audio release it extends."""

    offers = object_list(load_mapping(OFFERS_PATH).get("offers"), "offers")
    releases = object_list(load_mapping(AUDIO_MANIFEST_PATH).get("releases"), "audio releases")
    by_slug = {str(item.get("slug")): item for item in releases}
    report = load_mapping(SAFETY_REPORT_PATH)
    resolved: list[tuple[ProgrammeVideoPlan, dict[str, object]]] = []
    for offer in offers:
        slug = str(offer.get("slug"))
        release = by_slug.get(slug)
        if release is None:
            raise OfferVideoError(f"{slug}: no reviewed audio release")
        template_id = str(release.get("template_id"))
        template = PROTOCOL_TEMPLATES.get(template_id)
        if template is None:
            raise OfferVideoError(f"{slug}: unknown audio template {template_id!r}")
        plan = build_programme_video_plan(
            slug=slug,
            title=str(offer.get("name")),
            minutes=int(str(offer.get("minutes"))),
            template=template,
        )
        _safe_figure(plan.figure, report)
        resolved.append((plan, release))
    if set(by_slug) != {plan.slug for plan, _ in resolved}:
        raise OfferVideoError("audio release manifest and offer catalogue contain different slugs")
    return resolved
