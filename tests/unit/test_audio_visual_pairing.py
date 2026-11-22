# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio and visual pairing tests
"""That a pairing renders, and that it cannot say more than the evidence allows.

The interesting half of this module is the refusals. Letting the visual channel
run at its own rate is supportable as a rendering decision and not as a claim
about brains, and these tests hold that line where prose would drift across it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fluctara.visualization.pairing import (
    ACCEPTABILITY_MS,
    DETECTABILITY_MS,
    EMISSION_BUDGET_MS,
    MINIMUM_FRAMES_PER_CYCLE,
    PERMITTED_FRAME_RATES,
    STAGE_BUDGET_MS,
    Coupling,
    PairingError,
    alignment_for_phase_error,
    frames_per_cycle,
    nearest_renderable_rate,
    plan,
    renderable_rates,
)

ROOT = Path(__file__).resolve().parents[2]


def catalogue_beats() -> set[float]:
    plans = json.loads(
        (ROOT / "operations/catalogue/offer_phase_plans.json").read_text(encoding="utf-8")
    )["plans"]
    return {phase["beat_hz"] for plan_ in plans.values() for phase in plan_["phases"]}


# --- the transcribed numbers --------------------------------------------------


def test_the_sync_budgets_are_the_ones_the_standards_give() -> None:
    """EBU R 37 and ITU-R BT.1359-1. Audio early is negative throughout."""

    assert STAGE_BUDGET_MS == (-5.0, 15.0)
    assert EMISSION_BUDGET_MS == (-40.0, 60.0)
    assert DETECTABILITY_MS == (-45.0, 125.0)
    assert ACCEPTABILITY_MS == (-90.0, 185.0)


def test_every_budget_is_asymmetric_in_the_forgiving_direction() -> None:
    """Sound arrives after light in the world, so audio lag is tolerated more.
    A budget that lost that asymmetry would have lost the reason for itself."""

    for early, late in (STAGE_BUDGET_MS, EMISSION_BUDGET_MS, DETECTABILITY_MS, ACCEPTABILITY_MS):
        assert late > abs(early)


# --- the alignment arithmetic -------------------------------------------------


def test_the_alignment_budget_tightens_as_the_rate_climbs() -> None:
    """About twenty milliseconds in theta, eight in alpha, two at gamma."""

    assert alignment_for_phase_error(4.0) == pytest.approx(20.8, abs=0.1)
    assert alignment_for_phase_error(10.0) == pytest.approx(8.3, abs=0.1)
    assert alignment_for_phase_error(40.0) == pytest.approx(2.1, abs=0.1)


def test_broadcast_practice_covers_a_slow_rate_and_does_not_cover_gamma() -> None:
    """The standards were calibrated on lip sync, not on carrier phase. Below
    about six hertz they are incidentally tight enough; at forty they are not
    within an order of magnitude."""

    assert alignment_for_phase_error(4.0) > STAGE_BUDGET_MS[1]
    assert alignment_for_phase_error(40.0) < STAGE_BUDGET_MS[1]


@pytest.mark.parametrize("bad", [0.0, -1.0])
def test_a_rate_that_is_not_positive_is_refused(bad: float) -> None:
    with pytest.raises(PairingError):
        alignment_for_phase_error(bad)


def test_a_phase_error_beyond_a_full_turn_is_refused() -> None:
    with pytest.raises(PairingError):
        alignment_for_phase_error(10.0, degrees=400.0)


# --- the frame grid, which is the real argument for an independent rate -------


def test_a_rate_lands_on_the_grid_when_whole_frames_cover_a_cycle() -> None:
    assert frames_per_cycle(10.0, 60).denominator == 1
    assert frames_per_cycle(7.83, 60).denominator != 1


def test_an_unpermitted_frame_rate_is_refused() -> None:
    with pytest.raises(PairingError, match="frame rate"):
        frames_per_cycle(10.0, 48)


@pytest.mark.parametrize("bad", [0.0, -2.5])
def test_frames_per_cycle_refuses_non_positive_rate(bad: float) -> None:
    """A zero or negative visual rate has no cycle duration on any frame grid."""

    with pytest.raises(PairingError, match="positive"):
        frames_per_cycle(bad, 60)


@pytest.mark.parametrize(("low", "high"), [(0.0, 10.0), (-1.0, 10.0), (10.0, 5.0)])
def test_renderable_rates_refuses_invalid_bounds(low: float, high: float) -> None:
    """A search interval must start above zero and not invert its upper bound."""

    with pytest.raises(PairingError, match="upward from something positive"):
        renderable_rates(60, low, high)


def test_nearest_renderable_rate_refuses_target_beyond_grid_capacity() -> None:
    """When no grid-aligned rate falls within four-fold of the target, refuse it."""

    with pytest.raises(PairingError, match="no rate near 1000.0 Hz lands on a 60 Hz grid"):
        nearest_renderable_rate(1000.0, 60)


def test_every_permitted_frame_rate_carries_some_renderable_rate() -> None:
    for rate in PERMITTED_FRAME_RATES:
        assert renderable_rates(rate, 2.0, 20.0), rate


def test_a_renderable_rate_always_has_enough_frames_to_shape_a_cycle() -> None:
    """Two frames per cycle is a bare alternation with no duty cycle and no
    waveform, so it is not treated as renderable."""

    for rate in renderable_rates(60, 2.0, 30.0):
        assert float(frames_per_cycle(rate, 60)) >= MINIMUM_FRAMES_PER_CYCLE


def test_most_of_the_catalogue_needs_an_independent_visual_rate_at_sixty() -> None:
    """The measured reason the hybrid mode exists, stated as a count."""

    beats = catalogue_beats()
    stranded = [beat for beat in beats if frames_per_cycle(beat, 60).denominator != 1]
    assert len(stranded) > len(beats) / 2


def test_a_stranded_beat_has_a_near_neighbour_that_does_render() -> None:
    for beat in catalogue_beats():
        near = nearest_renderable_rate(beat, 60)
        assert frames_per_cycle(near, 60).denominator == 1
        assert abs(near - beat) <= 3.0, beat


# --- what a pairing may and may not say ---------------------------------------


def test_a_matched_pairing_is_named_as_one() -> None:
    pairing = plan(10.0, 10.0, 60)
    assert pairing.coupling is Coupling.MATCHED
    assert pairing.renderable


def test_an_independent_pairing_refuses_the_two_mechanisms_usually_claimed() -> None:
    """A study designed to find cross-modal intermodulation for sustained
    responses found none, and nothing shows two modalities at two rates engage
    coupling between them. Both are refused in every pairing."""

    refused = " ".join(plan(7.83, 7.5, 60).refused_claims)
    assert "combine into a further frequency" in refused
    assert "engages coupling between the two rates" in refused
    assert "more of the brain" in refused


def test_an_independent_pairing_also_refuses_the_cross_modal_benefit() -> None:
    """Enhancement was measured to reach only the component sharing the audio
    rate, so a differently-rated visual channel may not claim it."""

    assert any("only a component sharing" in c for c in plan(7.83, 7.5, 60).refused_claims)
    assert not any("only a component sharing" in c for c in plan(10.0, 10.0, 60).refused_claims)


def test_every_pairing_supports_the_one_thing_that_is_established() -> None:
    """Each modality drives its own response and they do not interfere. That is
    replicated across four independent studies, and it is all that is claimed."""

    for pairing in (plan(10.0, 10.0, 60), plan(7.83, 7.5, 60)):
        supported = " ".join(pairing.supported_claims)
        assert "own sensory response" in supported
        assert "do not compete" in supported


def test_a_rate_that_beats_against_the_frames_may_not_claim_to_render_cleanly() -> None:
    pairing = plan(7.83, 7.83, 60)
    assert not pairing.lands_on_frame_grid
    assert not pairing.renderable
    assert any("renders cleanly" in c for c in pairing.refused_claims)


def test_a_session_with_no_beat_is_refused() -> None:
    with pytest.raises(PairingError):
        plan(0.0, 10.0, 60)
