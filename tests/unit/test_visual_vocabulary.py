# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Visual vocabulary tests
"""That the layers naming figures, colours and curves cannot drift apart again.

The vocabulary is only worth having if something fails when a layer walks away
from it. These tests read the site's own bytes rather than a copy of them, so a
button added to the page without a name behind it, or a name published by the
API that no curve implements, stops the suite.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from fluctara.api.v1.visual import list_patterns
from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.cymatics.generator import PatternType
from fluctara.visualization.entrainment import ColorMode, VisualPattern
from fluctara.visualization.vocabulary import (
    FIGURE_NAMES,
    FIGURES,
    MODULATION_NAMES,
    RenderPath,
    SaleState,
    Scheme,
    VocabularyError,
    deliverable_figures,
    figure,
    modulation,
    published_modulations,
    scheme,
    selectable_schemes,
    unclosed_implementations,
)

ROOT = Path(__file__).resolve().parents[2]
PREVIEW_JS = (ROOT / "docs/site/js/preview.js").read_text(encoding="utf-8")
INDEX_HTML = (ROOT / "docs/site/index.html").read_text(encoding="utf-8")


# --- the server and the vocabulary name the same five figures -----------------


def test_every_server_pattern_is_a_figure_the_vocabulary_knows() -> None:
    """``PatternType`` is the renderer's list; nothing in it may be unnamed."""

    for pattern in PatternType:
        assert figure(pattern.value).render_path is RenderPath.SERVER


def test_every_server_figure_is_a_pattern_the_renderer_can_produce() -> None:
    """And the claim runs both ways, or a figure is sellable with no renderer."""

    server_names = {f.name for f in FIGURES if f.render_path is RenderPath.SERVER}
    assert server_names == {p.value for p in PatternType}


def test_the_deliverable_set_is_exactly_the_server_set() -> None:
    """Nothing the server cannot render may be marked deliverable."""

    assert {f.name for f in deliverable_figures()} == {p.value for p in PatternType}


# --- the site draws what it lists, and lists what it can draw ------------------


def test_the_pages_view_buttons_are_the_vocabulary_in_order() -> None:
    """A button with no name behind it would offer a view nothing draws."""

    buttons = tuple(re.findall(r'data-preview-mode="([^"]+)"', INDEX_HTML))
    assert buttons == FIGURE_NAMES


def test_the_player_dispatches_every_figure_it_is_offered() -> None:
    """Every name reaches a draw call; spectrum is the fallthrough."""

    dispatched = set(re.findall(r"mode === '([^']+)'", PREVIEW_JS))
    assert dispatched | {"spectrum"} == set(FIGURE_NAMES)


def test_the_player_marks_the_audio_derived_figures_and_no_others() -> None:
    """The three drawn from the signal itself are the three named as derived."""

    block = re.search(r"var derived = \{(.*?)\};", PREVIEW_JS, re.S)
    assert block is not None
    derived = {
        name.strip().strip("'")
        for name, value in re.findall(r"'?([\w-]+)'?:\s*(true|false)", block.group(1))
        if value == "true"
    }
    assert derived == {"lissajous", "oscilloscope", "spectrum"}


# --- the colours agree on both sides ------------------------------------------


def test_the_pages_colour_buttons_are_the_selectable_schemes_in_order() -> None:
    buttons = tuple(re.findall(r'data-preview-scheme="([^"]+)"', INDEX_HTML))
    assert buttons == tuple(s.name for s in selectable_schemes())


def test_every_colour_the_player_defines_is_a_scheme_the_vocabulary_names() -> None:
    """Including ``cool``, which no button reaches and a profile still uses."""

    block = re.search(r"var SCHEME_RGB = \{(.*?)\};", PREVIEW_JS, re.S)
    assert block is not None
    for name, r, g, b in re.findall(r"(\w+): \[(\d+), (\d+), (\d+)\]", block.group(1)):
        known = scheme(name)
        if known.rgb is not None:
            assert known.rgb == (int(r), int(g), int(b)), f"{name} disagrees on its colour"


def test_cool_is_unselectable_and_still_reachable_through_a_profile() -> None:
    """It was nearly deleted as dead code. A profile names it, so it is not."""

    assert scheme("cool").selectable is False
    assert "scheme: 'cool'" in PREVIEW_JS


# --- the curves agree with what the API publishes -----------------------------


def test_every_contract_curve_is_published_and_every_published_curve_is_one() -> None:
    assert {m.name for m in published_modulations()} == {p.value for p in VisualPattern}


def test_the_patterns_endpoint_reads_the_vocabulary_rather_than_a_copy() -> None:
    """The list used to be written out twice, so one could gain a member alone."""

    body = list_patterns()
    assert [item["id"] for item in body["patterns"]] == [m.name for m in published_modulations()]
    assert [item["id"] for item in body["colour_modes"]] == [mode.value for mode in ColorMode]


def test_every_curve_the_player_applies_is_a_curve_the_vocabulary_names() -> None:
    for name in re.findall(r"pattern === '(\w+)'", PREVIEW_JS):
        modulation(name)


def test_every_profile_names_a_curve_and_a_colour_that_exist() -> None:
    """The eight entrainment profiles are the only place both axes meet."""

    profiles = re.findall(r"pattern: '(\w+)', scheme: '(\w+)'", PREVIEW_JS)
    assert len(profiles) == 8
    for pattern_name, scheme_name in profiles:
        modulation(pattern_name)
        scheme(scheme_name)


def test_gradient_wave_is_recorded_as_implemented_and_unpublished() -> None:
    """A legacy curve kept exactly, reachable by nothing. Recorded, not hidden."""

    assert modulation("gradient_wave").published is False
    assert "pattern === 'gradient_wave'" in PREVIEW_JS


# --- the one conflict the envelope will not resolve ---------------------------


def test_entrainment_is_the_only_contract_conflict_and_says_why() -> None:
    conflicts = [f for f in FIGURES if f.sale_state is SaleState.CONTRACT_CONFLICT]
    assert [f.name for f in conflicts] == ["entrainment"]
    assert "full_field_flicker" in conflicts[0].note


def test_both_sides_cap_brightness_at_the_same_number() -> None:
    """The one thing the four vocabularies already agreed on. Keep it that way."""

    assert MAXIMUM_VISUAL_BRIGHTNESS == 0.8
    assert "var ENTRAINMENT_MAX_BRIGHTNESS = 0.8;" in PREVIEW_JS


# --- what the gap actually costs ----------------------------------------------


def test_the_six_browser_only_figures_need_four_renderers_not_six() -> None:
    """The number a cost decision should see is the smaller one.

    ``concentric`` is ``membrane`` at angular order zero and the two spirals are
    one field with the handedness flipped, so naming the gap per figure overs
    states it by half.
    """

    gaps = [f for f in FIGURES if f.sale_state is SaleState.RENDER_GAP]
    assert len(gaps) == 6
    assert unclosed_implementations() == ("membrane", "spiral", "double-spiral", "tunnel")


# --- an unknown name is refused rather than guessed ---------------------------


@pytest.mark.parametrize(
    ("lookup", "name"),
    [(figure, "scope"), (scheme, "teal"), (modulation, "solid_flash")],
)
def test_a_name_no_layer_defines_is_refused(lookup: object, name: str) -> None:
    """``scope`` and ``solid_flash`` are the two names this work retired."""

    with pytest.raises(VocabularyError):
        lookup(name)  # type: ignore[operator]


def test_scheme_names_are_unique_and_so_are_figure_and_curve_names() -> None:
    assert len(set(FIGURE_NAMES)) == len(FIGURE_NAMES)
    assert len(set(MODULATION_NAMES)) == len(MODULATION_NAMES)
    names = [s.name for s in selectable_schemes()]
    assert len(set(names)) == len(names)


def test_a_scheme_without_a_fixed_colour_says_so_rather_than_guessing() -> None:
    """``brand`` reads the page's accent token; ``spectrum`` cycles through hue."""

    assert scheme("brand").rgb is None
    assert scheme("spectrum").rgb is None
    fixed: list[Scheme] = [s for s in selectable_schemes() if s.rgb is not None]
    assert len(fixed) == 5
