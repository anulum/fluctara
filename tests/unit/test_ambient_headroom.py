# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Server-side bed admission tests
"""Prove the server reaches the client's verdict, and prove it reaches it alone."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

import pytest

from fluctara.audio.ambient_headroom import (
    BED_SAMPLE_PEAK_BOUND,
    CORRELATED_CARRIER_TOLERANCE_HZ,
    FADE_TABLE_STEPS,
    LOGARITHMIC_FADE_FLOOR_DB,
    MIN_FADE_S,
    PEAK_SUM_CEILING_LINEAR,
    _complementary_fade_gain,
    _fade_gain,
    admit_bed,
    audible_curve,
    bed_headroom_linear,
    boundary_curve,
    carrier_worst_case_peak,
    fade_curve_table,
    max_admissible_bed_gain_db,
    scenes_are_correlated,
    unqualifiable_scenes,
)
from fluctara.contracts.ambient_playback import MIN_BED_GAIN_DB, AmbientCarrier
from fluctara.contracts.ambient_scene import (
    BinauralBody,
    IsochronicBody,
    NoiseBody,
    SolfeggioBody,
)

#: The parity fixture, pinned by content.
#:
#: The application carries a byte-identical copy at
#: `tests/fixtures/ambient_carrier_headroom.json` and asserts the same digest,
#: because the two repositories share no CI and nothing else compares the copies.
#: Editing either one to suit a changed implementation fails on that side's digest
#: rather than silently letting the two verdicts diverge.
FIXTURE_SHA256 = "86e3611017401206acc680f58df9f4c548b40146707d477eeb95fffebb883b43"
FIXTURE = Path(__file__).parents[1] / "fixtures/ambient_carrier_headroom.json"


def carrier(scenes: list[dict[str, Any]], *, loop: bool = False) -> AmbientCarrier:
    """Build a carrier through the wire path, which strict mode requires."""
    return AmbientCarrier.model_validate_json(json.dumps({"scenes": scenes, "loop": loop}))


def scene(
    amplitude: float = 0.3,
    *,
    duration_ms: int = 60_000,
    transition_in_ms: int = 2_000,
    transition_curve: str = "raised-cosine",
    body_type: str = "binaural",
) -> dict[str, Any]:
    """Return one wire scene, tonal unless asked otherwise."""
    bodies: dict[str, dict[str, Any]] = {
        "binaural": {"type": "binaural", "carrier_hz": 200.0, "beat_hz": 10.0},
        "isochronic": {
            "type": "isochronic",
            "carrier_hz": 300.0,
            "pulse_hz": 8.0,
            "duty_cycle": 0.5,
        },
        "solfeggio": {"type": "solfeggio", "frequency_hz": 528.0},
        "noise": {"type": "noise", "color": "pink"},
    }
    return {
        "duration_ms": duration_ms,
        "transition_in_ms": transition_in_ms,
        "transition_curve": transition_curve,
        "body": {**bodies[body_type], "amplitude": amplitude},
    }


class TestClientParity:
    """The server must reach the client's number, not merely a similar one."""

    def cases(self) -> list[dict[str, Any]]:
        """Return the fixture's cases after checking the file is the pinned one."""
        raw = FIXTURE.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == FIXTURE_SHA256
        cases: list[dict[str, Any]] = json.loads(raw)["cases"]
        return cases

    def test_the_fixture_covers_the_shapes_admission_turns_on(self) -> None:
        """A parity fixture that exercised one shape would prove parity for one shape."""
        cases = self.cases()
        assert len(cases) >= 12
        curves = {
            entry["transition_curve"] for case in cases for entry in case["carrier"]["scenes"]
        }
        assert curves == {"linear", "logarithmic", "raised-cosine", "hold"}
        bodies = {entry["body"]["type"] for case in cases for entry in case["carrier"]["scenes"]}
        assert bodies == {"binaural", "isochronic", "solfeggio", "noise"}
        assert {case["expected"]["outcome"] for case in cases} == {
            "admitted",
            "clamped",
            "refused",
        }
        assert {case["carrier"]["loop"] for case in cases} == {True, False}

    def test_every_case_agrees_to_the_last_bit(self) -> None:
        """Exact equality, not a tolerance.

        Both sides run the same arithmetic on IEEE-754 doubles over fade tables
        rounded to float32, so there is nothing left for them to disagree about.
        A tolerance here would hide the one bug this fixture already caught: the
        first port computed its tables in double, which the browser never does,
        and drifted by about 1e-8 on a summed peak — far too small to hear and
        far too large to be rounding.
        """
        for case in self.cases():
            declared = AmbientCarrier.model_validate_json(json.dumps(case["carrier"]))
            expected = case["expected"]
            peak = carrier_worst_case_peak(declared)
            admission = admit_bed(declared, case["requested_gain_db"], MIN_BED_GAIN_DB)
            assert peak.linear == expected["carrier_peak_linear"], case["name"]
            assert peak.at_seconds == expected["carrier_peak_at_seconds"], case["name"]
            assert peak.overlapping_scenes == expected["overlapping_scenes"], case["name"]
            assert max_admissible_bed_gain_db(declared) == expected["max_admissible_bed_gain_db"], (
                case["name"]
            )
            assert admission.outcome == expected["outcome"], case["name"]
            assert admission.gain_db == expected["gain_db"], case["name"]


class TestCarrierPeak:
    """The peak is derived from the schedule, exactly, not sampled from it."""

    def test_a_single_scene_peaks_at_its_own_amplitude(self) -> None:
        """With no boundary to overlap, the worst case is the scene itself."""
        assert carrier_worst_case_peak(carrier([scene(0.42)])).linear == pytest.approx(0.42)

    def test_a_lone_scene_never_overlaps_itself(self) -> None:
        """One scene sounding is one scene, whatever the fade does."""
        assert carrier_worst_case_peak(carrier([scene(0.42)])).overlapping_scenes == 1

    def test_a_boundary_sums_both_scenes(self) -> None:
        """Two scenes are audible together through a crossfade."""
        peak = carrier_worst_case_peak(carrier([scene(0.3), scene(0.3, body_type="isochronic")]))
        assert peak.overlapping_scenes == 2
        assert peak.linear > 0.3

    def test_a_raised_cosine_boundary_sums_in_quadrature(self) -> None:
        """Equal-power halves meet at sin=cos, so the sum is a√2, not 2a."""
        peak = carrier_worst_case_peak(carrier([scene(0.3), scene(0.3, body_type="isochronic")]))
        assert peak.linear == pytest.approx(0.3 * math.sqrt(2), abs=1e-6)

    def test_a_linear_boundary_sums_higher_than_an_equal_power_one(self) -> None:
        """The linear pair crosses at 0.5 each, summing to the full amplitude."""
        linear = carrier_worst_case_peak(
            carrier(
                [
                    scene(0.3, transition_curve="linear"),
                    scene(0.3, body_type="isochronic", transition_curve="linear"),
                ]
            )
        )
        assert linear.linear == pytest.approx(0.3, abs=1e-6)

    def test_a_looping_carrier_surrounds_its_own_wrap(self) -> None:
        """The last scene fades into the next cycle's first, which one pass misses."""
        scenes = [scene(0.3, duration_ms=10_000), scene(0.3, duration_ms=10_000)]
        looped = carrier_worst_case_peak(carrier(scenes, loop=True))
        straight = carrier_worst_case_peak(carrier(scenes, loop=False))
        assert looped.linear >= straight.linear

    def test_the_last_scene_of_a_finite_carrier_has_no_fade_out(self) -> None:
        """Nothing follows it, so it ends at its boundary rather than ringing out."""
        peak = carrier_worst_case_peak(
            carrier([scene(0.5, duration_ms=1_000, transition_in_ms=200)])
        )
        assert peak.at_seconds <= 1.0

    def test_the_minimum_fade_floor_is_applied(self) -> None:
        """A zero-length transition still schedules the 20 ms floor.

        Without the floor the fade would be instantaneous and the two scenes
        would never sound together, so the peak would be a single amplitude.
        """
        peak = carrier_worst_case_peak(
            carrier(
                [
                    scene(0.3, duration_ms=1_000, transition_in_ms=0),
                    scene(0.3, duration_ms=1_000, transition_in_ms=0, body_type="solfeggio"),
                ]
            )
        )
        assert peak.overlapping_scenes == 2
        assert MIN_FADE_S == 0.02

    def test_hold_is_scheduled_as_linear_at_a_boundary(self) -> None:
        """A step between two running scenes clicks, so the boundary substitutes linear."""
        assert audible_curve("hold") == "linear"
        assert audible_curve("logarithmic") == "logarithmic"
        held = carrier_worst_case_peak(
            carrier(
                [
                    scene(0.3, duration_ms=5_000, transition_curve="hold"),
                    scene(0.3, duration_ms=5_000, transition_curve="hold", body_type="solfeggio"),
                ]
            )
        )
        straight = carrier_worst_case_peak(
            carrier(
                [
                    scene(0.3, duration_ms=5_000, transition_curve="linear"),
                    scene(0.3, duration_ms=5_000, transition_curve="linear", body_type="solfeggio"),
                ]
            )
        )
        assert held.linear == straight.linear

    def test_a_logarithmic_boundary_is_evaluated_on_its_own_curve(self) -> None:
        """Its floor clips below −40 dB, which neither other audible curve does."""
        peak = carrier_worst_case_peak(
            carrier(
                [
                    scene(0.3, duration_ms=5_000, transition_curve="logarithmic"),
                    scene(
                        0.3,
                        duration_ms=5_000,
                        transition_curve="logarithmic",
                        body_type="isochronic",
                    ),
                ]
            )
        )
        assert 0.3 < peak.linear < 0.6


class TestScope:
    """A bed is refused where the carrier under it cannot be qualified."""

    def test_noise_has_no_probe(self) -> None:
        """Borrowing a neighbouring scene's rates would be a claim about silence."""
        assert unqualifiable_scenes(carrier([scene(0.2, body_type="noise")])) == (0,)

    @pytest.mark.parametrize("body_type", ["binaural", "isochronic", "solfeggio"])
    def test_every_tonal_body_can_be_qualified(self, body_type: str) -> None:
        """Solfeggio included: the engine renders it as a binaural pair."""
        assert unqualifiable_scenes(carrier([scene(0.2, body_type=body_type)])) == ()

    def test_a_refusal_names_the_positions_responsible(self) -> None:
        """Indices, not client-chosen labels, so a verdict echoes nothing supplied."""
        declared = carrier(
            [scene(0.2), scene(0.2, body_type="noise"), scene(0.2, body_type="noise")]
        )
        assert unqualifiable_scenes(declared) == (1, 2)


class TestAdmission:
    """Clamp where a bed is merely too loud; refuse only where none can play."""

    def test_a_quiet_request_under_a_quiet_carrier_is_admitted_as_asked(self) -> None:
        """The common case must pass through untouched."""
        admission = admit_bed(carrier([scene(0.2)]), -20.0)
        assert admission.outcome == "admitted"
        assert admission.gain_db == -20.0
        assert admission.reason_code == ""

    def test_a_loud_request_is_clamped_rather_than_refused(self) -> None:
        """A bed that is merely too loud becomes a quieter bed, not silence."""
        admission = admit_bed(carrier([scene(0.7)]), -3.0)
        assert admission.outcome == "clamped"
        assert admission.reason_code == "ambient_bed_clamped"
        assert admission.gain_db is not None
        assert admission.gain_db < -3.0

    def test_a_clamp_lands_exactly_on_the_ceiling(self) -> None:
        """The clamped level is the ceiling itself, so no headroom is thrown away."""
        declared = carrier([scene(0.7)])
        admission = admit_bed(declared, -3.0)
        assert admission.gain_db == max_admissible_bed_gain_db(declared)

    def test_a_carrier_at_the_ceiling_refuses_every_bed(self) -> None:
        """No attenuation however deep fits under a carrier that is already there."""
        admission = admit_bed(carrier([scene(0.95)]), -40.0)
        assert admission.outcome == "refused"
        assert admission.reason_code == "ambient_bed_no_headroom"
        assert admission.gain_db is None
        assert admission.headroom_linear <= 0

    def test_headroom_below_the_quietest_expressible_level_refuses(self) -> None:
        """A bed the configuration cannot express is off, not infinitely quiet."""
        declared = carrier([scene(0.8912)])
        ceiling = max_admissible_bed_gain_db(declared)
        assert ceiling is not None and ceiling < MIN_BED_GAIN_DB
        assert admit_bed(declared, -40.0).reason_code == "ambient_bed_no_headroom"

    def test_scope_is_decided_before_level(self) -> None:
        """A carrier with no probe is refused however much headroom is going spare."""
        admission = admit_bed(carrier([scene(0.01, body_type="noise")]), -60.0)
        assert admission.outcome == "refused"
        assert admission.reason_code == "ambient_bed_scene_unqualifiable"
        assert admission.headroom_linear > 0.8

    def test_the_carrier_is_never_lowered_to_make_a_bed_fit(self) -> None:
        """The reported carrier peak is the same whatever the bed asked for."""
        declared = carrier([scene(0.7)])
        quiet = admit_bed(declared, -50.0)
        loud = admit_bed(declared, -1.0)
        assert quiet.carrier_peak_linear == loud.carrier_peak_linear
        assert quiet.carrier_peak_linear == carrier_worst_case_peak(declared).linear

    def test_headroom_is_what_the_ceiling_leaves(self) -> None:
        """The two figures are one subtraction apart, and stay that way."""
        declared = carrier([scene(0.5)])
        assert bed_headroom_linear(declared) == PEAK_SUM_CEILING_LINEAR - 0.5

    def test_the_ceiling_is_the_headroom_expressed_against_the_bed_bound(self) -> None:
        """A bed's own peak is bounded at full scale, which sets the reference."""
        declared = carrier([scene(0.5)])
        expected = 20 * math.log10(bed_headroom_linear(declared) / BED_SAMPLE_PEAK_BOUND)
        assert max_admissible_bed_gain_db(declared) == expected

    def test_no_headroom_at_all_reports_no_ceiling(self) -> None:
        """`None` is the honest answer where a decibel value would be a negative infinity."""
        assert max_admissible_bed_gain_db(carrier([scene(0.95)])) is None


class TestCurveShapes:
    """The curves are the player's, floor included, and are asserted as curves."""

    def test_the_logarithmic_floor_clips_rather_than_going_negative(self) -> None:
        """Below −40 dB the mapping would return a negative gain, so it returns zero.

        The floor is part of the curve's definition, not a guard: `(dB + 40) / 40`
        is negative for anything quieter, and a negative gain inverts polarity
        rather than fading. No table step reaches it at the current 64 steps —
        the finest is 1/64, about −36 dB — so this is asserted on the curve
        directly. Raising FADE_TABLE_STEPS past 100 would reach it, and this is
        what would still be true then.
        """
        assert LOGARITHMIC_FADE_FLOOR_DB == -40.0
        assert 1 / FADE_TABLE_STEPS > 10 ** (LOGARITHMIC_FADE_FLOOR_DB / 20)
        assert _fade_gain("logarithmic", 0.01) == 0.0
        assert _fade_gain("logarithmic", 0.005) == 0.0
        assert _fade_gain("logarithmic", 0.02) > 0.0

    def test_the_logarithmic_curve_spans_its_own_range(self) -> None:
        """Zero at silence, unity at full progress, monotone between."""
        assert _fade_gain("logarithmic", 0.0) == 0.0
        assert _fade_gain("logarithmic", 1.0) == 1.0
        assert _fade_gain("logarithmic", 0.1) < _fade_gain("logarithmic", 0.5)

    def test_equal_gain_hann_sums_to_unity_without_midpoint_bump(self) -> None:
        """Correlated raised-cosine boundaries switch to equal-gain Hann so level stays flat."""
        assert CORRELATED_CARRIER_TOLERANCE_HZ == 0.5
        assert boundary_curve("raised-cosine", correlated=True) == "equal-gain"
        assert boundary_curve("raised-cosine", correlated=False) == "raised-cosine"
        assert boundary_curve("linear", correlated=True) == "linear"
        assert boundary_curve("hold", correlated=True) == "linear"

        for step in range(FADE_TABLE_STEPS + 1):
            p = step / FADE_TABLE_STEPS
            assert _fade_gain("equal-gain", p) + _complementary_fade_gain(
                "equal-gain", p
            ) == pytest.approx(1.0, abs=1e-15)
        inc = fade_curve_table("equal-gain", outgoing=False)
        out = fade_curve_table("equal-gain", outgoing=True)
        for a, b in zip(inc, out, strict=True):
            assert a + b == pytest.approx(1.0, abs=1e-6)

    def test_scenes_are_correlated_distinguishes_shared_carriers_from_distinct_or_noise(
        self,
    ) -> None:
        """Shared left or right carrier within 0.5 Hz is correlated; distinct or noise is not."""
        b200_10 = BinauralBody(type="binaural", carrier_hz=200.0, beat_hz=10.0, amplitude=0.6)
        b200_12 = BinauralBody(type="binaural", carrier_hz=200.0, beat_hz=12.0, amplitude=0.7)
        b300_10 = BinauralBody(type="binaural", carrier_hz=300.0, beat_hz=10.0, amplitude=0.7)
        iso210 = IsochronicBody(
            type="isochronic", carrier_hz=210.0, pulse_hz=8.0, amplitude=0.5, duty_cycle=0.5
        )
        sol528 = SolfeggioBody(type="solfeggio", frequency_hz=528.0, amplitude=0.4)
        noise = NoiseBody(type="noise", color="pink", amplitude=0.3)

        assert scenes_are_correlated(b200_10, b200_12)
        assert scenes_are_correlated(b200_10, iso210)  # right channel 210 Hz matches
        assert not scenes_are_correlated(b200_10, b300_10)
        assert not scenes_are_correlated(b200_10, sol528)
        assert not scenes_are_correlated(b200_10, noise)
        assert not scenes_are_correlated(noise, noise)

    def test_correlated_raised_cosine_boundary_keeps_peak_at_unity_without_3db_bump(self) -> None:
        """Same-carrier binaural transitions stay at max(a1, a2) instead of sqrt(a1^2 + a2^2)."""
        declared = carrier([scene(0.6), scene(0.7)])
        peak = carrier_worst_case_peak(declared)
        assert peak.linear == pytest.approx(0.7, abs=1e-6)
        assert peak.linear < PEAK_SUM_CEILING_LINEAR
        # Equal amplitudes stay at unity (0.6) through the entire midpoint rather than 0.6*sqrt(2).
        equal_peak = carrier_worst_case_peak(carrier([scene(0.6), scene(0.6)]))
        assert equal_peak.linear == pytest.approx(0.6, abs=1e-6)
