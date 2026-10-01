# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatic catalogue provenance
"""Retained frequency selections have exact values and honest availability."""

from __future__ import annotations

from fluctara.cymatics.catalogue import PALETTES, CymaticsCatalogue, cymatics_catalogue
from fluctara.cymatics.studies import ColourScheme


def test_all_retained_presets_have_exact_frequency_and_explicit_basis() -> None:
    """All legacy IDs survive without inheriting physiological or physical-mode claims."""
    catalogue = cymatics_catalogue()
    expected = {
        "delta_deep": 2.5,
        "theta_meditate": 6.0,
        "alpha_relax": 10.0,
        "beta_focus": 18.0,
        "gamma_insight": 40.0,
        "solfeggio_528": 528.0,
        "solfeggio_396": 396.0,
        "root_chakra": 256.0,
        "heart_chakra": 341.3,
        "third_eye": 426.7,
        "schumann": 7.83,
    }
    assert {item.id: item.frequency_hz for item in catalogue.presets} == expected
    for item in catalogue.presets:
        if item.category in {"solfeggio", "chakra"}:
            assert item.basis == "cultural_tradition"
        elif item.category == "brainwave":
            assert item.basis == "frequency_example"
        else:
            assert item.basis == "nominal_reference"
    assert catalogue.qualified_visual_output is False


def test_catalogue_palette_stops_are_the_renderer_authority() -> None:
    """Every selectable palette corresponds to the exact stops used in real image output."""
    catalogue = cymatics_catalogue()
    assert {item.id for item in catalogue.colours} == set(ColourScheme)
    assert {item.id: item.stops for item in catalogue.colours} == PALETTES
    assert all(
        0 <= channel <= 255 for item in catalogue.colours for stop in item.stops for channel in stop
    )


def test_medium_catalogue_does_not_invent_material_or_three_dimensional_solvers() -> None:
    """Only implemented mathematical image kinds are selectable, with existing gallery separate."""
    media = {item.id: item for item in cymatics_catalogue().media}
    assert len(media) == 5
    assert media["chladni"].image_kind == "chladni"
    assert media["water"].image_kind == "faraday"
    assert media["membrane"].availability == "gallery_only"
    for name in ("sand", "3d"):
        assert media[name].availability == "unavailable" and media[name].image_kind is None
    assert all(item.explanation for item in media.values())


def test_catalogue_replays_and_caller_changes_do_not_modify_server_choices() -> None:
    """An independent response cannot mutate the next caller's catalogue."""
    initial = cymatics_catalogue()
    assert CymaticsCatalogue.model_validate_json(initial.model_dump_json()) == initial
    first = cymatics_catalogue()
    first.presets[0].frequency_hz = 100.0
    assert cymatics_catalogue() == initial
