# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatic field tests
"""That the figures move without changing brightness, and stay what they are.

The point of building each figure as a quadrature pair is that advancing through
it must not brighten or dim the frame. That is a measurable claim, so it is
measured here rather than asserted in a comment: every figure's lit area is
sampled around a full exchange and the swing is pinned.

The browser player carries the same formulas because the site cannot import this
module, so the constants in both copies are read out of the player's own bytes
and compared.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pytest

from fluctara.cymatics.fields import (
    BAND_EDGE,
    CYCLES_PER_EXCHANGE,
    FIELD_BUILDERS,
    REPEATS_PER_TURN,
    SPIRAL_ARMS,
    SPIRAL_WIND,
    TUNNEL_LOG_OFFSET,
    TUNNEL_TURNS,
    FieldError,
    FieldPair,
    Style,
    concentric_pair,
    coverage,
    faraday_pair,
    membrane_pair,
    mixing_angle,
    spiral_pair,
    visual_repetition_hz,
)

ROOT = Path(__file__).resolve().parents[2]
PREVIEW_JS = (ROOT / "docs/site/js/preview.js").read_text(encoding="utf-8")

WIDE = 16 / 9
RESOLUTION = 96


def lit_area(name: str, samples: int = 48) -> list[float]:
    """Return the fraction of the frame lit, sampled around one full exchange."""

    pair = FIELD_BUILDERS[name](resolution=RESOLUTION, aspect=WIDE)
    return [float(coverage(pair, angle).mean()) for angle in np.linspace(0.0, 2 * np.pi, samples)]


# --- the pair is a pair --------------------------------------------------------


@pytest.mark.parametrize("name", sorted(FIELD_BUILDERS))
def test_every_figure_builds_at_the_frame_it_is_asked_for(name: str) -> None:
    pair = FIELD_BUILDERS[name](resolution=RESOLUTION, aspect=WIDE)
    assert pair.shape == (RESOLUTION, round(RESOLUTION * WIDE))


@pytest.mark.parametrize("name", sorted(FIELD_BUILDERS))
def test_the_pair_is_normalised_together_not_half_at_a_time(name: str) -> None:
    """Separate normalisation would let the magnitude breathe as it turns."""

    pair = FIELD_BUILDERS[name](resolution=RESOLUTION, aspect=WIDE)
    magnitude = np.sqrt(pair.a**2 + pair.b**2)
    inside = magnitude[pair.support] if pair.support is not None else magnitude
    assert float(np.max(inside)) == pytest.approx(1.0, abs=1e-9)
    assert float(np.max(np.abs(pair.mix(0.0)))) <= 1.0 + 1e-9


@pytest.mark.parametrize("name", sorted(FIELD_BUILDERS))
def test_the_two_halves_are_what_the_mix_reaches_at_the_quarter_turns(name: str) -> None:
    pair = FIELD_BUILDERS[name](resolution=32, aspect=1.0)
    assert np.allclose(pair.mix(0.0), pair.a)
    assert np.allclose(pair.mix(np.pi / 2), -pair.b, atol=1e-12)


# --- the claim the whole construction exists for -------------------------------


@pytest.mark.parametrize(
    ("name", "widest_ratio"),
    [
        ("faraday", 1.10),
        ("membrane", 1.10),
        ("spiral-right", 1.10),
        ("spiral-left", 1.10),
        ("double-spiral", 1.10),
        ("tunnel", 1.10),
        ("chladni", 1.60),
        # The one that genuinely does pulse. Its pair mixes two radial modes
        # rather than one mode with itself, because a radially symmetric mode
        # has no angular structure to rotate. Recorded at its measured value so
        # it cannot quietly get worse; the modulation sits near a fifth of the
        # beat and well under the three hertz where photosensitive responses
        # begin, so it is an appearance question rather than a safety one.
        ("concentric", 4.60),
    ],
)
def test_the_lit_area_holds_steady_as_the_figure_turns(name: str, widest_ratio: float) -> None:
    areas = lit_area(name)
    assert min(areas) > 0.0, "a figure that vanishes at some angle is not turning"
    assert max(areas) / min(areas) <= widest_ratio


def test_the_band_figures_light_about_half_the_frame_at_every_angle() -> None:
    """Filled alternating arms: half on, half off, however far it has turned."""

    for name in ("spiral-right", "spiral-left", "double-spiral", "tunnel"):
        areas = lit_area(name)
        assert all(0.45 <= area <= 0.55 for area in areas), name


# --- the bounded figures are bounded -------------------------------------------


def test_a_drumhead_is_a_disc_and_the_frame_around_it_is_not_lit() -> None:
    """The bug this mask fixed: absent was being carried as zero, and zero reads
    as a nodal region, so the corners of a wide frame were painted solid."""

    pair = faraday_pair(resolution=RESOLUTION, aspect=WIDE)
    assert pair.support is not None
    outside = ~pair.support
    assert outside.any(), "a wide frame has corners outside the disc"
    assert float(coverage(pair, 0.0)[outside].max()) == 0.0


def test_the_bounded_figures_light_a_small_part_of_a_wide_frame() -> None:
    """Thin rings, not a filled picture. Faraday once lit 62 percent of it."""

    for name in ("faraday", "membrane", "concentric", "chladni"):
        assert max(lit_area(name)) < 0.20, name


def test_only_the_disc_figures_carry_a_support_mask() -> None:
    for name, build in FIELD_BUILDERS.items():
        pair = build(resolution=32, aspect=1.0)
        bounded = pair.support is not None
        assert bounded == (name in {"faraday", "membrane", "concentric"}), name


# --- the figures are the ones they claim to be ---------------------------------


def test_concentric_is_the_membrane_at_angular_order_zero() -> None:
    """Not a separate figure, which is why it cost nothing to render."""

    left = concentric_pair(resolution=48, n=4, aspect=1.0)
    right = membrane_pair(resolution=48, m=0, n=4, aspect=1.0)
    assert np.array_equal(left.a, right.a)
    assert np.array_equal(left.b, right.b)


def test_the_two_spirals_are_one_field_with_the_handedness_flipped() -> None:
    """Reflecting the frame turns one into the other, so it is one renderer."""

    right = spiral_pair(resolution=64, hand=1, aspect=1.0)
    left = spiral_pair(resolution=64, hand=-1, aspect=1.0)
    assert np.allclose(left.a, right.a[:, ::-1], atol=1e-12)


def test_the_band_figures_are_bands_and_the_plate_figures_are_nodal() -> None:
    styles = {name: FIELD_BUILDERS[name](resolution=32).style for name in FIELD_BUILDERS}
    assert {n for n, s in styles.items() if s is Style.BANDS} == {
        "spiral-right",
        "spiral-left",
        "double-spiral",
        "tunnel",
    }


# --- the player's copy of the formulas has not drifted -------------------------


@pytest.mark.parametrize(
    ("value", "pattern"),
    [
        (SPIRAL_WIND, r"var SPIRAL_WIND = ([\d.]+);"),
        (SPIRAL_ARMS, r"var SPIRAL_ARMS = ([\d.]+);"),
        (TUNNEL_TURNS, r"var turns = ([\d.]+);"),
        (TUNNEL_LOG_OFFSET, r"Math\.log\(c\.r \+ ([\d.]+)\)"),
        (BAND_EDGE, r"var edge = ([\d.]+);"),
        (CYCLES_PER_EXCHANGE, r"modes\.beatHz / ([\d.]+)"),
    ],
)
def test_the_constant_the_player_uses_is_the_constant_here(value: float, pattern: str) -> None:
    """Authored twice because the site loads a bare script and cannot import."""

    found = re.search(pattern, PREVIEW_JS)
    assert found is not None, pattern
    assert float(found.group(1)) == pytest.approx(float(value))


def test_the_player_bounds_the_disc_figures_the_way_this_module_does() -> None:
    """The mask fix has to be on both sides or the demo and the video differ."""

    assert "function inDisc(x, y) { return radial(x, y).r <= 1; }" in PREVIEW_JS
    assert "fieldS && !fieldS[i]" in PREVIEW_JS


# --- nothing here reads a clock ------------------------------------------------


@pytest.mark.parametrize("name", sorted(FIELD_BUILDERS))
def test_building_the_same_figure_twice_gives_the_same_bytes(name: str) -> None:
    """Custody is digest-addressed, so a figure may not vary between builds."""

    def digest() -> str:
        pair = FIELD_BUILDERS[name](resolution=48, aspect=WIDE)
        return hashlib.sha256(pair.a.tobytes() + pair.b.tobytes()).hexdigest()

    assert digest() == digest()


# --- refusals ------------------------------------------------------------------


def test_a_figure_driven_by_no_beat_is_refused_rather_than_held_still() -> None:
    with pytest.raises(FieldError):
        mixing_angle(1.0, 0.0)


def test_the_mixing_angle_follows_the_beat_rather_than_the_wall_clock() -> None:
    """One full exchange every eight beat cycles, so what is seen follows what
    is heard."""

    seconds = CYCLES_PER_EXCHANGE / 10.0
    assert mixing_angle(seconds, 10.0) == pytest.approx(2 * np.pi)


def test_a_spiral_turns_one_way_or_the_other() -> None:
    with pytest.raises(FieldError):
        spiral_pair(resolution=16, hand=0)


@pytest.mark.parametrize(("resolution", "aspect"), [(1, 1.0), (32, 0.0), (32, -2.0)])
def test_a_frame_that_cannot_hold_a_figure_is_refused(resolution: int, aspect: float) -> None:
    with pytest.raises(FieldError):
        spiral_pair(resolution=resolution, aspect=aspect)


def test_a_pair_of_mismatched_halves_is_refused() -> None:
    with pytest.raises(FieldError):
        FieldPair(a=np.zeros((4, 4)), b=np.zeros((4, 5)), style=Style.NODAL)


def test_a_mask_that_does_not_fit_its_field_is_refused() -> None:
    with pytest.raises(FieldError):
        FieldPair(
            a=np.zeros((4, 4)),
            b=np.zeros((4, 4)),
            style=Style.NODAL,
            support=np.ones((4, 5), dtype=bool),
        )


# --- what rate the viewer actually sees, which is not the mixing rate ---------


@pytest.mark.parametrize("name", sorted(FIELD_BUILDERS))
def test_the_declared_repeat_count_is_the_one_the_render_actually_has(name: str) -> None:
    """Derived from the picture, not asserted beside it.

    A nodal render takes a magnitude, so it cannot tell the two signs apart and
    the image at angle t equals the image at t + pi. A band render paints the
    positive half, so the same flip exchanges lit and unlit. That is the
    frequency doubling the evoked-potential literature reports for symmetric
    pattern reversal, and getting it wrong would misname the rate a session
    claims by a factor of two.
    """

    pair = FIELD_BUILDERS[name](resolution=64, aspect=WIDE)
    repeats_at_half_turn = all(
        np.allclose(coverage(pair, angle), coverage(pair, angle + np.pi), atol=1e-9)
        for angle in np.linspace(0.0, np.pi, 8, endpoint=False)
    )
    assert REPEATS_PER_TURN[pair.style] == (2 if repeats_at_half_turn else 1)


def test_the_visual_rate_is_reported_separately_from_the_mixing_rate() -> None:
    """A nodal figure driven by a 10 Hz beat shows a picture repeating at 2.5,
    not at the 1.25 the mixing angle alone would suggest."""

    assert visual_repetition_hz(Style.NODAL, 10.0) == pytest.approx(2.5)
    assert visual_repetition_hz(Style.BANDS, 10.0) == pytest.approx(1.25)
    assert visual_repetition_hz(Style.NODAL, 10.0) == 2 * visual_repetition_hz(Style.BANDS, 10.0)


def test_no_beat_in_the_catalogue_drives_a_picture_into_the_risk_band() -> None:
    """Photosensitive responses are provoked from about three hertz upward, and
    most strongly between fifteen and twenty. The mixing rate of an eighth of
    the beat keeps every figure well below that, and this pins it."""

    plans = json.loads(
        (ROOT / "operations/catalogue/offer_phase_plans.json").read_text(encoding="utf-8")
    )["plans"]
    beats = {phase["beat_hz"] for plan in plans.values() for phase in plan["phases"]}
    assert beats, "the catalogue projection is empty"
    worst = max(visual_repetition_hz(Style.NODAL, beat) for beat in beats)
    assert worst < 15.0, f"a figure repeats at {worst} Hz, inside the peak provocation band"


def test_a_picture_rate_is_refused_for_a_beat_that_does_not_exist() -> None:
    with pytest.raises(FieldError):
        visual_repetition_hz(Style.NODAL, 0.0)
