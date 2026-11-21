# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audiovisual channel production
"""Deterministic local production for Fluctara audiovisual channel films."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara.audiovisual.film_manifest import verify_film_manifest
    from fluctara.audiovisual.film_render import (
        build_app_trailer,
        build_oscillator_film,
        enforce_visual_envelope,
    )
    from fluctara.audiovisual.film_timeline import (
        FilmProfile,
        app_trailer_profile,
        four_oscillator_profile,
    )
    from fluctara.audiovisual.programme_video_manifest import verify_video_manifest
    from fluctara.audiovisual.programme_video_media import render_programme_video
    from fluctara.audiovisual.programme_video_plan import (
        ProgrammeVideoPlan,
        VideoPhase,
        build_programme_video_plan,
    )
    from fluctara.audiovisual.programme_video_probe import probe_programme_video

__all__ = [
    "FilmProfile",
    "ProgrammeVideoPlan",
    "VideoPhase",
    "app_trailer_profile",
    "build_app_trailer",
    "build_oscillator_film",
    "enforce_visual_envelope",
    "four_oscillator_profile",
    "build_programme_video_plan",
    "probe_programme_video",
    "render_programme_video",
    "verify_film_manifest",
    "verify_video_manifest",
]

_EXPORTS: dict[str, str] = {
    "FilmProfile": "fluctara.audiovisual.film_timeline",
    "ProgrammeVideoPlan": "fluctara.audiovisual.programme_video_plan",
    "VideoPhase": "fluctara.audiovisual.programme_video_plan",
    "app_trailer_profile": "fluctara.audiovisual.film_timeline",
    "build_app_trailer": "fluctara.audiovisual.film_render",
    "build_oscillator_film": "fluctara.audiovisual.film_render",
    "enforce_visual_envelope": "fluctara.audiovisual.film_render",
    "four_oscillator_profile": "fluctara.audiovisual.film_timeline",
    "build_programme_video_plan": "fluctara.audiovisual.programme_video_plan",
    "probe_programme_video": "fluctara.audiovisual.programme_video_probe",
    "render_programme_video": "fluctara.audiovisual.programme_video_media",
    "verify_film_manifest": "fluctara.audiovisual.film_manifest",
    "verify_video_manifest": "fluctara.audiovisual.programme_video_manifest",
}


def __getattr__(name: str) -> Any:
    """Resolve package-level audiovisual helpers lazily to keep worker startup lean."""
    try:
        module_name = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from exc
    value = getattr(importlib.import_module(module_name), name)
    globals()[name] = value
    return value
