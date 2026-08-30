# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audiovisual channel production
"""Deterministic local production for Fluctara audiovisual channel films."""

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

__all__ = [
    "FilmProfile",
    "app_trailer_profile",
    "build_app_trailer",
    "build_oscillator_film",
    "enforce_visual_envelope",
    "four_oscillator_profile",
    "verify_film_manifest",
]
