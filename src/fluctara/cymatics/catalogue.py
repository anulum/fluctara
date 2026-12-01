# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatic catalogue and palette authority
"""Retain legacy selection IDs while stating mathematical and traditional limits."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from fluctara.cymatics.studies import ColourScheme

Channel = Annotated[int, Field(ge=0, le=255, strict=True)]
Rgb = tuple[Channel, Channel, Channel]
PresetCategory = Literal["brainwave", "solfeggio", "chakra", "special"]
"""Retained legacy grouping; it does not assert a measured brain state."""
PresetBasis = Literal["frequency_example", "cultural_tradition", "nominal_reference"]
"""Explicit provenance class for a frequency selection rather than an efficacy claim."""
PALETTES: dict[ColourScheme, tuple[Rgb, ...]] = {
    ColourScheme.CLASSIC: ((0, 0, 0), (255, 255, 255)),
    ColourScheme.WATER: ((3, 15, 40), (10, 98, 180), (95, 235, 255)),
    ColourScheme.GOLDEN: ((12, 8, 2), (143, 80, 47), (255, 215, 85)),
    ColourScheme.THERMAL: ((5, 10, 70), (50, 125, 200), (199, 97, 93)),
    ColourScheme.CHAKRA: ((80, 0, 110), (0, 80, 190), (20, 165, 75), (240, 180, 0), (187, 89, 88)),
    ColourScheme.SCPN: ((35, 10, 75), (40, 110, 190), (65, 210, 145)),
}
"""Exact RGB stops used both by the catalogue and the actual PNG renderer.

Every stop stays below the ITU-R BT.1702-3 saturated-red ratio (linear
``R / (R + G + B) <= MAX_SAFE_RED_RATIO``). The golden, thermal and chakra reds were
moved there at their own luminance: (153, 75, 8), (245, 45, 20) and (235, 25, 20).
"""


class ColourDefinition(BaseModel):
    """Display palette with exact interpolation stops; no physiological claim."""

    id: ColourScheme
    stops: tuple[Rgb, ...]


class FrequencyPreset(BaseModel):
    """Retained named frequency selection, independent of plate modes or benefit."""

    id: str
    frequency_hz: float
    colour_scheme: ColourScheme
    category: PresetCategory
    basis: PresetBasis


class MediumDefinition(BaseModel):
    """Truthful mapping of a legacy medium label to available mathematical output."""

    id: Literal["chladni", "water", "membrane", "sand", "3d"]
    availability: Literal["mathematical_study", "gallery_only", "unavailable"]
    image_kind: Literal["chladni", "faraday"] | None
    explanation: str


class CymaticsCatalogue(BaseModel):
    """Versioned image choices and retained presets; not a device qualification."""

    schema_version: Literal["fluctara.cymatics-catalogue.v1"] = "fluctara.cymatics-catalogue.v1"
    model_version: Literal["fluctara.cymatics.v2"] = "fluctara.cymatics.v2"
    kinds: tuple[str, ...]
    colours: tuple[ColourDefinition, ...]
    presets: tuple[FrequencyPreset, ...]
    media: tuple[MediumDefinition, ...]
    qualified_visual_output: Literal[False] = False
    preset_note: str


def cymatics_catalogue() -> CymaticsCatalogue:
    """Return all retained choices with explicit source and availability boundaries.

    Returns
    -------
    CymaticsCatalogue
        Six actual study kinds, six implemented palettes, all eleven legacy
        preset IDs/frequencies and five medium labels. Frequency examples do
        not demonstrate EEG entrainment; tradition selections do not establish
        health effects. The nominal Schumann selection is not a live reading.
        Plate and liquid labels describe mathematical studies, not real media.
    """
    rows: tuple[tuple[str, float, ColourScheme, PresetCategory, PresetBasis], ...] = (
        ("delta_deep", 2.5, ColourScheme.SCPN, "brainwave", "frequency_example"),
        ("theta_meditate", 6.0, ColourScheme.SCPN, "brainwave", "frequency_example"),
        ("alpha_relax", 10.0, ColourScheme.SCPN, "brainwave", "frequency_example"),
        ("beta_focus", 18.0, ColourScheme.SCPN, "brainwave", "frequency_example"),
        ("gamma_insight", 40.0, ColourScheme.SCPN, "brainwave", "frequency_example"),
        ("solfeggio_528", 528.0, ColourScheme.GOLDEN, "solfeggio", "cultural_tradition"),
        ("solfeggio_396", 396.0, ColourScheme.GOLDEN, "solfeggio", "cultural_tradition"),
        ("root_chakra", 256.0, ColourScheme.CHAKRA, "chakra", "cultural_tradition"),
        ("heart_chakra", 341.3, ColourScheme.CHAKRA, "chakra", "cultural_tradition"),
        ("third_eye", 426.7, ColourScheme.CHAKRA, "chakra", "cultural_tradition"),
        ("schumann", 7.83, ColourScheme.WATER, "special", "nominal_reference"),
    )
    presets = tuple(
        FrequencyPreset(
            id=identifier,
            frequency_hz=frequency,
            colour_scheme=colour,
            category=category,
            basis=basis,
        )
        for identifier, frequency, colour, category, basis in rows
    )
    return CymaticsCatalogue(
        kinds=("chladni", "faraday", "lissajous", "oscilloscope", "spectrum", "scpn"),
        colours=tuple(
            ColourDefinition(id=identifier, stops=stops) for identifier, stops in PALETTES.items()
        ),
        presets=presets,
        media=(
            MediumDefinition(
                id="chladni",
                availability="mathematical_study",
                image_kind="chladni",
                explanation="Signed modal study; frequency is annotation, not plate dispersion.",
            ),
            MediumDefinition(
                id="water",
                availability="mathematical_study",
                image_kind="faraday",
                explanation="Artistic polar J0 field; no calibrated liquid or material model.",
            ),
            MediumDefinition(
                id="membrane",
                availability="gallery_only",
                image_kind=None,
                explanation=(
                    "The separate visual gallery owns the membrane field-pair renderer "
                    "and its delivery limits."
                ),
            ),
            MediumDefinition(
                id="sand",
                availability="unavailable",
                image_kind=None,
                explanation="No distinct granular or sand-transport solver is implemented.",
            ),
            MediumDefinition(
                id="3d",
                availability="unavailable",
                image_kind=None,
                explanation="No three-dimensional standing-wave solver is implemented.",
            ),
        ),
        preset_note=(
            "Frequency examples, cultural selections and a nominal reference. Names do not "
            "establish benefit, select physical plate modes or represent measured "
            "EEG/geophysical data."
        ),
    )
