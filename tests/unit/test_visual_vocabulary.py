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

import dataclasses
import re
from collections.abc import Callable
from pathlib import Path
from typing import Literal, get_args, get_origin

import pytest
from pydantic import ValidationError

from fluctara.api.v1.visual import list_patterns
from fluctara.audio.tagging import SessionTags
from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS, VisualBound
from fluctara.cymatics.fields import (
    DELIVERABLE_SETTINGS,
    FIELD_BUILDERS,
    GATED_FIGURES,
    FieldError,
)
from fluctara.cymatics.generator import CymaticsGenerator, PatternType
from fluctara.licensing import CopyMark
from fluctara.visualization.entrainment import ColorMode, VisualPattern
from fluctara.visualization.vocabulary import (
    FIGURE_NAMES,
    FIGURES,
    MODULATION_NAMES,
    RenderPath,
    SaleState,
    Scheme,
    VocabularyError,
    consent_gated_figures,
    deliverable_figures,
    figure,
    modulation,
    published_modulations,
    scheme,
    selectable_schemes,
    unclosed_implementations,
)

#: Drawn from the playing audio rather than computed on a grid, so they have
#: no field pair to build.
SIGNAL_FIGURES = frozenset({"lissajous", "oscilloscope", "spectrum"})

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


def test_nothing_is_deliverable_that_the_server_cannot_render() -> None:
    """The half of the old claim that is still true, and has to stay true."""

    assert {f.name for f in deliverable_figures()} <= {p.value for p in PatternType}


def test_a_gated_figure_renders_perfectly_well_and_is_still_not_sold() -> None:
    """The distinction the state exists for.

    These are not render gaps. Every one of them draws, and the server can
    produce all three; what keeps them out of a file is that each fails the
    photosensitivity screening for a reason its own construction causes. Reading
    the gate as an unfinished renderer would invite someone to "finish" it.
    """

    gated = {f.name for f in consent_gated_figures()}
    assert gated == set(GATED_FIGURES)
    assert gated <= {p.value for p in PatternType}
    for figure_name in gated:
        assert figure(figure_name).sale_state is not SaleState.RENDER_GAP


def test_the_vocabulary_and_the_renderer_agree_on_what_is_sold() -> None:
    """Two files naming the same set is two chances to drift, so bind them."""

    computed = set(FIELD_BUILDERS)
    assert {f.name for f in deliverable_figures()} & computed == set(DELIVERABLE_SETTINGS)
    assert {f.name for f in consent_gated_figures()} & computed == set(GATED_FIGURES)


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
    """The real preview contains curve dispatches, all resolving to their own vocabulary entries."""
    names = re.findall(r"pattern === '(\w+)'", PREVIEW_JS)
    assert names, "Preview must contain observable curve dispatches"
    for name in names:
        assert modulation(name).name == name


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


def test_no_figure_is_offered_that_no_renderer_can_produce() -> None:
    """The six browser-only figures had renderers written; none may come back.

    They were never six pieces of work — concentric is membrane at angular order
    zero and the two spirals are one field with the handedness flipped — so four
    renderers closed all six.
    """

    assert unclosed_implementations() == ()
    assert [f for f in FIGURES if f.sale_state is SaleState.RENDER_GAP] == []


def test_every_field_figure_has_a_builder_and_every_builder_a_figure() -> None:
    """The eight computed figures. The other three are drawn from the audio."""

    assert set(FIELD_BUILDERS) == {
        f.name
        for f in FIGURES
        if f.render_path is RenderPath.SERVER and f.name not in SIGNAL_FIGURES
    }


def test_the_signal_figures_are_refused_a_field_pair_rather_than_faked() -> None:
    generator = CymaticsGenerator(resolution=32)
    for name in SIGNAL_FIGURES:
        with pytest.raises(FieldError):
            generator.field_pair(name)


# --- an unknown name is refused rather than guessed ---------------------------


@pytest.mark.parametrize(
    ("lookup", "name"),
    [(figure, "scope"), (scheme, "teal"), (modulation, "solid_flash")],
)
def test_a_name_no_layer_defines_is_refused(lookup: Callable[[str], object], name: str) -> None:
    """``scope`` and ``solid_flash`` are the two names this work retired."""

    with pytest.raises(VocabularyError):
        lookup(name)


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


# --- the one figure that flashes has to be answered before it starts ----------


def test_the_flashing_view_is_gated_behind_a_tick_and_not_only_a_warning() -> None:
    """Stating the risk is not the same as being answered about it."""

    assert 'type="checkbox" id="preview-consent"' in INDEX_HTML
    assert "photosensitive epilepsy" in INDEX_HTML
    assert "if (!profile || reduced || !consented()) return;" in PREVIEW_JS


def test_the_tick_is_asked_again_every_time_rather_than_remembered() -> None:
    """A consent carried over from an earlier viewing is not a consent."""

    assert "if (consentBox) consentBox.checked = false;" in PREVIEW_JS
    assert "button.disabled = reduced || !consented();" in PREVIEW_JS


def test_reduced_motion_still_refuses_the_flashing_view_outright() -> None:
    """The tick does not override a system-level request for less motion."""

    assert "reduced" in PREVIEW_JS
    assert "so the flashing views stay off" in PREVIEW_JS


# --- the plate figure is one authored figure, and the page says so -------------


def test_the_player_names_the_same_gated_figures_the_vocabulary_does() -> None:
    """Authored twice because the site loads a bare script, so bind the copies."""

    found = re.search(r"var GATED_FIGURES = \{([^}]*)\}", PREVIEW_JS)
    assert found is not None
    named = set(re.findall(r"(\w+):", found.group(1)))
    assert named == set(GATED_FIGURES)
    assert "not included in a delivered video" in PREVIEW_JS


def test_every_offer_shows_the_same_plate_figure_and_the_player_admits_it() -> None:
    """Fifteen offers carry carriers from 136.1 to 963 Hz and one plate figure.

    A plate's mode numbers are set by its size, material and mounting, not by an
    audio carrier. Deriving ``m`` and ``n`` from the carrier would be inventing a
    mapping and then displaying it beside a real frequency, which reads as a
    measurement. So the figure stays one authored illustration for every offer,
    and the player says which of the two it is.
    """

    pages = sorted((ROOT / "docs/site/programmes").glob("*/index.html"))
    assert len(pages) == 15
    for page in pages:
        markup = page.read_text(encoding="utf-8")
        assert "data-preview-beat-hz=" in markup, page.name
        for authored in ("data-preview-m=", "data-preview-n=", "data-preview-plate-hz="):
            assert authored not in markup, f"{page.name} would vary the plate figure"

    assert "Not measured from this audio, and it does not follow the carrier." in PREVIEW_JS


# --- the two decisions taken on 2026-08-30, held where they can be checked ----


def test_the_delivered_envelope_cannot_be_talked_into_full_field_flicker() -> None:
    """The tick box gates the live player, and it is not a gate on a file.

    A consent tick is a moment: someone is present, has read the warning, and can
    stop. A delivered file has no such moment — it is replayed, forwarded and
    autoplayed to people who were never asked — and EN 301 549 clause 10.2.3.1
    binds the threshold to the document rather than to how it comes to be opened.
    So the envelope stays shut at the type level, where no flag reaches it.
    """

    annotation = VisualBound.model_fields["full_field_flicker"].annotation
    assert get_origin(annotation) is Literal
    assert get_args(annotation) == (False,)

    # The type checker rejects ``VisualBound(full_field_flicker=True)`` outright,
    # which is the guarantee this test is about: the refusal is the declared
    # type of the field, not a runtime check someone can reach around. The
    # untyped mapping below makes the same attempt at runtime and shows it fail
    # there too.
    with pytest.raises(ValidationError):
        VisualBound.model_validate(
            {
                "profiles": ("alpha_relaxation",),
                "width": 1920,
                "height": 1080,
                "frame_rate_hz": 60,
                "maximum_brightness": 0.5,
                "full_field_flicker": True,
            }
        )
    assert figure("entrainment").sale_state is SaleState.CONTRACT_CONFLICT


def test_a_delivered_copy_is_not_marked_and_stays_addressable_by_its_digest() -> None:
    """Marking each copy would trace a leak and end deduplication to do it.

    Two buyers of the same programme receive the same bytes under the same
    digest, so custody stores it once. A per-copy mark makes every sale its own
    object for ever. With nothing sold yet, that trades a property we have for
    forensics against a leak that has not happened, so copies stay unmarked and
    the field stays optional rather than being removed.
    """

    copy_field = next(f for f in dataclasses.fields(SessionTags) if f.name == "copy")
    assert copy_field.default is None, "an unmarked master is what a build produces"
    assert CopyMark is not None, "the marker stays available for the day it is chosen"


@pytest.mark.parametrize(
    ("lookup", "detail"),
    [
        (figure, "Unknown figure: spiral is not a figure this system draws"),
        (scheme, "Unknown colour scheme: spiral is not one this system offers"),
        (modulation, "Unknown brightness curve: spiral is not one this system applies"),
    ],
)
def test_unknown_names_read_plainly(lookup: Callable[[str], object], detail: str) -> None:
    """Refusals name the requested identifier without a Python repr."""
    with pytest.raises(VocabularyError) as refused:
        lookup("spiral")
    assert str(refused.value) == detail
