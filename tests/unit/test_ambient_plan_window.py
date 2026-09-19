# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Plan-window attestation contract
"""Prove the window contract refuses what a digest alone would accept."""

from __future__ import annotations

import hashlib
import importlib
import json
import math
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fluctara.contracts.ambient_plan_window import (
    SOLFEGGIO_BEAT_HZ,
    SUPPORTED_CAPTURE_SCHEMA,
    AmbientPlanWindow,
    ChannelRouteApplication,
    PhaseAnchor,
    PlanWindowScene,
    SceneOccurrence,
    SeekOrigin,
    StartOrigin,
    attestation_refusal,
    quantise_frames,
    unattested_probes,
)
from fluctara.contracts.ambient_qualification import AmbientWindowProbe
from fluctara.contracts.ambient_scene import (
    BinauralBody,
    IsochronicBody,
    NoiseBody,
    SolfeggioBody,
)

DIGEST = "0" * 64
RATE = 48_000
#: The carrier the retained browser captures were taken at, so the derived
#: probes in these tests are comparable with the recorded evidence rather than
#: invented for the test.
CARRIER_HZ = 237.25
BEAT_HZ = 1.6

SILENT_PHASE = PhaseAnchor(
    left_rad=0.0, right_rad=0.0, pulse_rad=0.0, left_hz=0.0, right_hz=0.0, pulse_hz=0.0
)


def binaural_scene(**overrides: Any) -> PlanWindowScene:
    """Build the one-second binaural scene the happy paths are drawn from."""
    fields: dict[str, Any] = {
        "scene_id": "calm-entry",
        "duration_ms": 1_000,
        "transition_in_ms": 100,
        "transition_curve": "raised-cosine",
        "body": BinauralBody(
            type="binaural", carrier_hz=CARRIER_HZ, beat_hz=BEAT_HZ, amplitude=0.31
        ),
    }
    fields.update(overrides)
    return PlanWindowScene(**fields)


def occurrence(**overrides: Any) -> SceneOccurrence:
    """Build an occurrence that fills a one-second window."""
    fields: dict[str, Any] = {
        "scene_index": 0,
        "cycle": 0,
        "window_start_frame": 0,
        "active_frames": RATE,
        "tail_frames": 0,
        "content_start_frame": 0,
        "phase": SILENT_PHASE,
    }
    fields.update(overrides)
    return SceneOccurrence(**fields)


def identity_route(**overrides: Any) -> ChannelRouteApplication:
    """Build a channel route that preserves stereo identity."""
    fields: dict[str, Any] = {
        "mode": "stereo-identity",
        "pan": 0.0,
        "matrix": ((1.0, 0.0), (0.0, 1.0)),
        "transport_epoch": 0,
    }
    fields.update(overrides)
    return ChannelRouteApplication(**fields)


def window(**overrides: Any) -> AmbientPlanWindow:
    """Build a coherent one-scene, one-second window."""
    fields: dict[str, Any] = {
        "schema_version": "fluctara.ambient-plan-window.v1",
        "capture_schema_version": SUPPORTED_CAPTURE_SCHEMA,
        "plan_id": "instant-calm",
        "sample_rate_hz": RATE,
        "context_start_frame": 1_024,
        "frame_count": RATE,
        "master_volume": 0.7,
        "worklet_identity": "fluctara-tonal-worklet@1",
        "scenes": (binaural_scene(),),
        "occurrences": (occurrence(),),
        "route": identity_route(),
        "origin": StartOrigin(kind="start"),
        "pcm_sha256": DIGEST,
        "capture_metadata_sha256": DIGEST,
    }
    fields.update(overrides)
    return AmbientPlanWindow(**fields)


def refusal(**overrides: Any) -> str:
    """Return the message raised when the given window is refused."""
    with pytest.raises(ValidationError) as raised:
        window(**overrides)
    return str(raised.value)


class TestQuantisation:
    """The contract must count frames the way the player counts them."""

    @pytest.mark.parametrize(
        ("milliseconds", "rate", "frames"),
        [(1_000, 48_000, 48_000), (1_000, 44_100, 44_100), (0, 48_000, 0), (2_000, 48_000, 96_000)],
    )
    def test_whole_durations_convert_exactly(
        self, milliseconds: float, rate: int, frames: int
    ) -> None:
        """Whole seconds are exact at both supported rates."""
        assert quantise_frames(milliseconds, rate) == frames

    def test_an_exact_half_frame_rounds_up_as_the_browser_does(self) -> None:
        """Round a half away from zero, not to even.

        Python's built-in `round` would return 2 here and the player returns 3.
        Using it would make the contract refuse correct captures at exactly the
        boundaries a plan is most likely to be authored on.
        """
        milliseconds = 2.5 * 1_000 / RATE
        assert quantise_frames(milliseconds, RATE) == 3
        assert round(2.5) == 2


class TestSceneAndRoute:
    """Scene and route parts refuse states the audio graph cannot produce."""

    def test_an_entry_ramp_may_not_outlast_its_scene(self) -> None:
        """A ramp longer than the scene never completes."""
        with pytest.raises(ValidationError, match="entry transition exceeds"):
            binaural_scene(duration_ms=500, transition_in_ms=501)

    def test_a_ramp_exactly_filling_the_scene_is_accepted(self) -> None:
        """The boundary itself is legitimate and is not refused."""
        assert binaural_scene(duration_ms=500, transition_in_ms=500).transition_in_ms == 500

    def test_a_scene_needs_a_duration(self) -> None:
        """A zero-length scene is not a scene."""
        with pytest.raises(ValidationError):
            binaural_scene(duration_ms=0)

    @pytest.mark.parametrize("curve", ["linear", "logarithmic", "raised-cosine", "hold"])
    def test_every_curve_the_player_can_schedule_is_accepted(self, curve: str) -> None:
        """Each member of the application's `CrossfadeCurve` must round-trip.

        Parametrised rather than asserted as a set so a failure names the curve
        that drifted. "logarithmic" and "hold" were refused as malformed for
        four commits, which would have rejected any window captured from a scene
        authored with either.
        """
        assert binaural_scene(transition_curve=curve).transition_curve == curve

    def test_a_curve_no_producer_can_emit_is_refused(self) -> None:
        """The name equal-power describes the raised-cosine pair, not a curve.

        It was accepted here over the same four commits, because the set was
        written from the prose beside those curves rather than from the union
        itself — so a window could name a shape the player has no branch for.
        """
        with pytest.raises(ValidationError):
            binaural_scene(transition_curve="equal-power")

    def test_a_route_may_not_add_gain(self) -> None:
        """Routing attenuates; a coefficient above unity is amplification."""
        with pytest.raises(ValidationError, match="attenuation-only"):
            identity_route(matrix=((1.5, 0.0), (0.0, 1.0)))

    def test_a_route_may_not_carry_a_negative_coefficient(self) -> None:
        """A negative coefficient inverts polarity rather than attenuating."""
        with pytest.raises(ValidationError, match="attenuation-only"):
            identity_route(matrix=((1.0, 0.0), (0.0, -1.0)))

    def test_a_route_matrix_must_be_finite(self) -> None:
        """An infinite coefficient is refused before any range comparison."""
        with pytest.raises(ValidationError, match="must be finite"):
            identity_route(matrix=((math.inf, 0.0), (0.0, 1.0)))

    @pytest.mark.parametrize("matrix", [((1.0, 0.25), (0.0, 1.0)), ((1.0, 0.0), (0.25, 1.0))])
    def test_stereo_identity_may_not_cross_channels(
        self, matrix: tuple[tuple[float, float], tuple[float, float]]
    ) -> None:
        """Crossfeed in either direction contradicts the declared mode."""
        with pytest.raises(ValidationError, match="must not cross channels"):
            identity_route(matrix=matrix)

    def test_mono_dual_may_cross_channels(self) -> None:
        """The other mode exists precisely to sum both inputs into both outputs."""
        route = identity_route(mode="mono-dual", matrix=((0.5, 0.5), (0.5, 0.5)))
        assert route.matrix[0][1] == 0.5


class TestWindowCoherence:
    """The window must describe something the player could actually have played."""

    def test_a_coherent_window_is_accepted(self) -> None:
        """The happy path stands, so every refusal below is about its own defect."""
        assert window().frame_count == RATE

    def test_an_unknown_capture_schema_is_refused_rather_than_read(self) -> None:
        """Reading an unrecognised layout is how a stale field becomes a wrong claim."""
        assert "unsupported capture schema" in refusal(
            capture_schema_version="fluctara.browser-plan-capture.v2"
        )

    def test_an_unsupported_rate_is_refused(self) -> None:
        """Only the two rates the tonal engine and chunk route both support."""
        assert "unsupported plan window sample rate" in refusal(sample_rate_hz=96_000)

    def test_a_window_beyond_the_safe_frame_range_is_refused(self) -> None:
        """Frame arithmetic must stay exact in a double."""
        assert "safe frame range" in refusal(context_start_frame=2**53 - 2)

    def test_an_occurrence_naming_a_missing_scene_is_refused(self) -> None:
        """An index the plan cannot resolve attests to nothing."""
        assert "a scene the plan does not have" in refusal(occurrences=(occurrence(scene_index=1),))

    def test_an_occurrence_longer_than_its_scene_is_refused(self) -> None:
        """A scene cannot produce more frames than its own duration."""
        assert "longer than its own scene" in refusal(
            frame_count=RATE + 1, occurrences=(occurrence(active_frames=RATE + 1),)
        )

    def test_a_tail_longer_than_the_scene_can_produce_is_refused(self) -> None:
        """The overlap a scene leaves behind is bounded by what it rendered."""
        assert "tail exceeds what the scene can produce" in refusal(
            frame_count=4 * RATE,
            scenes=(binaural_scene(), binaural_scene(scene_id="second")),
            occurrences=(
                occurrence(active_frames=RATE, tail_frames=3 * RATE),
                occurrence(scene_index=1, window_start_frame=RATE, active_frames=3 * RATE),
            ),
        )

    def test_an_occurrence_leaving_the_window_is_refused(self) -> None:
        """An active span past the capture describes frames nobody has."""
        assert "leaves the window" in refusal(
            frame_count=RATE // 2, occurrences=(occurrence(active_frames=RATE),)
        )

    def test_a_tail_running_past_the_frames_the_window_holds_is_refused(self) -> None:
        """The tail is bounded from the end of the active span, not its start.

        A single frame of ring-out declared by an occurrence that already fills
        the window is one frame nobody captured. Measured from the start of the
        occurrence — as this was written before the player's `armScene` was read
        — the same window passes, because the active span sits between the two
        reference points and makes that test strictly weaker.
        """
        assert "tail leaves the window" in refusal(
            scenes=(binaural_scene(duration_ms=2_000),),
            occurrences=(occurrence(active_frames=RATE, tail_frames=1),),
        )

    def test_a_tail_that_fits_after_the_active_span_is_accepted(self) -> None:
        """The ring-out the capture actually holds is legitimate."""
        accepted = window(
            frame_count=RATE + 500,
            scenes=(binaural_scene(duration_ms=2_000),),
            occurrences=(occurrence(active_frames=RATE + 500, tail_frames=0),),
        )
        assert accepted.occurrences[0].tail_frames == 0

    def test_a_tail_leaving_the_window_is_refused(self) -> None:
        """A tail past the capture is the same defect one field along."""
        assert "tail leaves the window" in refusal(
            scenes=(binaural_scene(duration_ms=2_000),),
            occurrences=(occurrence(active_frames=RATE, tail_frames=RATE + 1),),
        )

    def test_occurrences_out_of_window_order_are_refused(self) -> None:
        """A window is read forwards; an earlier start after a later one is not."""
        assert "not in window order" in refusal(
            frame_count=2 * RATE,
            scenes=(binaural_scene(), binaural_scene(scene_id="second")),
            occurrences=(
                occurrence(window_start_frame=RATE, active_frames=RATE, content_start_frame=0),
                occurrence(scene_index=1, window_start_frame=0, active_frames=RATE),
            ),
        )

    def test_an_overlap_wider_than_the_declared_tail_is_refused(self) -> None:
        """Scenes may overlap only as far as the first one said it would ring on."""
        assert "overlap exceeds the declared tail" in refusal(
            frame_count=2 * RATE,
            scenes=(binaural_scene(), binaural_scene(scene_id="second", duration_ms=2_000)),
            occurrences=(
                occurrence(active_frames=RATE, tail_frames=10),
                occurrence(
                    scene_index=1,
                    window_start_frame=RATE - 500,
                    active_frames=RATE + 500,
                    content_start_frame=0,
                ),
            ),
        )

    def test_an_overlap_within_the_declared_tail_is_accepted(self) -> None:
        """The crossfade the player actually schedules must not be refused."""
        accepted = window(
            frame_count=2 * RATE,
            scenes=(binaural_scene(), binaural_scene(scene_id="second", duration_ms=2_000)),
            occurrences=(
                occurrence(active_frames=RATE, tail_frames=500),
                occurrence(
                    scene_index=1,
                    window_start_frame=RATE - 500,
                    active_frames=RATE + 500,
                    content_start_frame=0,
                ),
            ),
        )
        assert len(accepted.occurrences) == 2

    def test_a_silent_gap_between_occurrences_is_refused(self) -> None:
        """Audio no scene accounts for is audio this contract cannot attest."""
        assert "silent gap" in refusal(
            frame_count=2 * RATE + 100,
            scenes=(binaural_scene(), binaural_scene(scene_id="second")),
            occurrences=(
                occurrence(active_frames=RATE),
                occurrence(
                    scene_index=1,
                    window_start_frame=RATE + 100,
                    active_frames=RATE,
                    content_start_frame=0,
                ),
            ),
        )

    def test_a_window_not_starting_at_its_first_occurrence_is_refused(self) -> None:
        """The capture begins at frame zero or it is not this window."""
        assert "does not start at its first occurrence" in refusal(
            frame_count=RATE + 10,
            occurrences=(occurrence(window_start_frame=10),),
        )

    def test_a_window_outlasting_its_last_occurrence_is_refused(self) -> None:
        """The trailing form of the gap: capture continues, plan does not."""
        assert "outlasts its last occurrence" in refusal(
            frame_count=RATE + 100, occurrences=(occurrence(active_frames=RATE),)
        )


class TestOrigin:
    """A window must agree with the transport action that produced it."""

    def seek(self, **overrides: Any) -> SeekOrigin:
        """Build a seek receipt landing one second into the second scene."""
        fields: dict[str, Any] = {
            "kind": "seek",
            "transport_epoch": 3,
            "requested_ms": 1_100,
            "resolved_plan_ms": 1_100,
            "plan_frame": 52_800,
            "absolute_frame": 52_800,
            "audio_start_frame": 96_000,
            "cycle": 0,
            "scene_index": 0,
            "seek_ramp_frames": 576,
        }
        fields.update(overrides)
        return SeekOrigin(**fields)

    def test_a_start_window_must_begin_at_the_first_content_frame(self) -> None:
        """Ordinary start has no offset to explain."""
        assert "must begin at the first content frame" in refusal(
            occurrences=(occurrence(content_start_frame=52_800),)
        )

    def test_a_seek_window_carries_its_content_offset(self) -> None:
        """The content frame the receipt resolved is where the window begins."""
        accepted = window(origin=self.seek(), occurrences=(occurrence(content_start_frame=52_800),))
        assert isinstance(accepted.origin, SeekOrigin)
        assert accepted.origin.plan_frame == 52_800

    def test_a_seek_naming_another_scene_is_refused(self) -> None:
        """The receipt and the window must agree on what was played."""
        assert "different scenes" in refusal(
            scenes=(binaural_scene(), binaural_scene(scene_id="second")),
            origin=self.seek(scene_index=1),
            occurrences=(occurrence(content_start_frame=52_800),),
        )

    def test_a_seek_naming_another_cycle_is_refused(self) -> None:
        """A looped plan repeats scenes; the cycle is what tells them apart."""
        assert "different cycles" in refusal(
            origin=self.seek(cycle=2), occurrences=(occurrence(content_start_frame=52_800),)
        )

    def test_a_seek_disagreeing_on_the_content_frame_is_refused(self) -> None:
        """This is the defect a digest cannot see: intact bytes, wrong position."""
        assert "disagree on content frame" in refusal(
            origin=self.seek(plan_frame=52_801),
            occurrences=(occurrence(content_start_frame=52_800),),
        )


class TestDerivedProbes:
    """A probe must follow from the plan rather than be asserted beside it."""

    def test_a_binaural_scene_implies_both_carriers(self) -> None:
        """The secondary carrier is the first plus the declared beat."""
        (probe,) = window().observable_probes()
        assert probe.kind == "binaural"
        assert probe.carrier_hz == CARRIER_HZ
        assert probe.secondary_carrier_hz == pytest.approx(CARRIER_HZ + BEAT_HZ)
        assert probe.modulation_hz is None

    def test_an_isochronic_scene_implies_its_pulse(self) -> None:
        """The observable cycle of a gated carrier is its pulse rate."""
        (probe,) = window(
            scenes=(
                binaural_scene(
                    body=IsochronicBody(
                        type="isochronic",
                        carrier_hz=731.5,
                        pulse_hz=1.6,
                        amplitude=0.27,
                        duty_cycle=0.63,
                    )
                ),
            )
        ).observable_probes()
        assert probe.kind == "isochronic"
        assert probe.modulation_hz == 1.6
        assert probe.secondary_carrier_hz is None

    def test_only_noise_implies_no_probe(self) -> None:
        """Noise has no carrier, and inventing a cycle would be a claim, not a reading."""
        body = NoiseBody(type="noise", color="pink", amplitude=0.3)
        assert window(scenes=(binaural_scene(body=body),)).observable_probes() == ()

    def test_a_solfeggio_scene_implies_its_fixed_beat(self) -> None:
        """The engine renders solfeggio as a binaural pair, so it carries a cycle.

        `ratesForBody` in the application gives a solfeggio scene a left carrier
        at its stated frequency and a right carrier `SOLFEGGIO_BEAT_HZ` above,
        and `scene-render.ts` emits it as a binaural body outright. Deriving no
        probe here — as this did until the two languages were compared — would
        under-declare a target the capture genuinely contains.
        """
        (probe,) = window(
            scenes=(
                binaural_scene(
                    body=SolfeggioBody(type="solfeggio", frequency_hz=528.0, amplitude=0.3)
                ),
            )
        ).observable_probes()
        assert probe.kind == "binaural"
        assert probe.carrier_hz == 528.0
        assert probe.secondary_carrier_hz == 528.0 + SOLFEGGIO_BEAT_HZ
        assert probe.cycle_frequency() == Decimal("0.1")

    def test_a_scene_repeated_across_cycles_implies_one_probe(self) -> None:
        """The same scene twice is one observable target, not two."""
        repeated = window(
            frame_count=2 * RATE,
            occurrences=(
                occurrence(active_frames=RATE),
                occurrence(cycle=1, window_start_frame=RATE, active_frames=RATE),
            ),
        )
        assert len(repeated.observable_probes()) == 1

    def test_every_derived_probe_satisfies_the_observation_contract(self) -> None:
        """A derived probe must be usable where a declared one was.

        Exact rather than approximate: the retained captures record 237.25 and
        238.85 Hz, and deriving the secondary carrier by adding the beat must
        reproduce that pair rather than something a tolerance would hide.
        """
        (probe,) = window().observable_probes()
        assert probe.secondary_carrier_hz == 238.85
        assert probe.cycle_frequency() == Decimal("1.60")


class TestAttestation:
    """Comparing declarations against the plan is what makes them evidence."""

    def test_a_probe_the_plan_implies_is_attested(self) -> None:
        """The plan's own probes pass unchanged."""
        subject = window()
        assert unattested_probes(subject, subject.observable_probes()) == ()

    def test_a_probe_the_plan_does_not_imply_is_returned(self) -> None:
        """This is the check the digest cannot make."""
        invented = AmbientWindowProbe(
            probe_id="declared", kind="binaural", carrier_hz=400.0, secondary_carrier_hz=410.0
        )
        assert unattested_probes(window(), (invented,)) == (invented,)

    def test_attestation_ignores_the_caller_supplied_identifier(self) -> None:
        """The label is the caller's; only the observable target is evidence."""
        relabelled = AmbientWindowProbe(
            probe_id="whatever-the-caller-called-it",
            kind="binaural",
            carrier_hz=CARRIER_HZ,
            secondary_carrier_hz=CARRIER_HZ + BEAT_HZ,
        )
        assert unattested_probes(window(), (relabelled,)) == ()

    def test_the_unattested_subset_preserves_the_order_given(self) -> None:
        """A caller reading the result must be able to find the offending entry."""
        subject = window()
        (implied,) = subject.observable_probes()
        first = AmbientWindowProbe(
            probe_id="a", kind="isochronic", carrier_hz=400.0, modulation_hz=10.0
        )
        second = AmbientWindowProbe(
            probe_id="b", kind="binaural", carrier_hz=100.0, secondary_carrier_hz=104.0
        )
        assert unattested_probes(subject, (first, implied, second)) == (first, second)


class TestAttestationGate:
    """The gate refuses a window that cannot speak for the observation."""

    METADATA = b'{"schemaVersion":"fluctara.browser-plan-capture.v1"}'

    def bound_window(self) -> AmbientPlanWindow:
        """Build a window bound to this class's metadata and carrier digests."""
        return window(
            capture_metadata_sha256=hashlib.sha256(self.METADATA).hexdigest(),
            pcm_sha256="1" * 64,
        )

    def test_a_bound_window_attests_its_own_probes(self) -> None:
        """The whole point: a coherent, correctly bound window passes."""
        subject = self.bound_window()
        assert (
            attestation_refusal(
                subject,
                capture_metadata=self.METADATA,
                carrier_pcm_sha256="1" * 64,
                declared=subject.observable_probes(),
            )
            is None
        )

    def test_a_window_describing_other_capture_metadata_is_refused(self) -> None:
        """An attestation of the wrong capture is worse than none at all."""
        subject = self.bound_window()
        assert (
            attestation_refusal(
                subject,
                capture_metadata=b"different bytes entirely",
                carrier_pcm_sha256="1" * 64,
                declared=subject.observable_probes(),
            )
            == "plan window does not bind the supplied capture metadata"
        )

    def test_a_window_describing_other_audio_is_refused(self) -> None:
        """Correct metadata does not license a different carrier."""
        subject = self.bound_window()
        assert (
            attestation_refusal(
                subject,
                capture_metadata=self.METADATA,
                carrier_pcm_sha256="2" * 64,
                declared=subject.observable_probes(),
            )
            == "plan window does not bind the requested carrier"
        )

    def test_an_unattested_probe_is_named_in_the_refusal(self) -> None:
        """The reason must say which target the plan does not imply."""
        reason = attestation_refusal(
            self.bound_window(),
            capture_metadata=self.METADATA,
            carrier_pcm_sha256="1" * 64,
            declared=(
                AmbientWindowProbe(
                    probe_id="declared",
                    kind="binaural",
                    carrier_hz=400.0,
                    secondary_carrier_hz=410.0,
                ),
            ),
        )
        assert reason is not None
        assert "probes not implied by the captured plan" in reason
        assert "binaural@400.0Hz" in reason


class TestPublishedSchema:
    """The published schema is the artefact other languages validate against."""

    SCHEMA = Path(__file__).parents[2] / "schemas/fluctara.ambient-plan-window.v1.schema.json"
    FIXTURE = Path(__file__).parents[1] / "fixtures/ambient_plan_window_v1.json"

    def validator_factory(self) -> Any:
        """Return the Draft 2020-12 validator class."""
        return importlib.import_module("jsonschema").Draft202012Validator

    def test_the_published_schema_matches_the_runtime_model(self) -> None:
        """A model change without regenerating the schema must fail here.

        Exact equality, not compatibility: the schema is what a TypeScript or
        Rust consumer reads, and a schema that merely resembles the model is how
        a consumer starts accepting shapes the model refuses.
        """
        schema = json.loads(self.SCHEMA.read_text(encoding="utf-8"))
        self.validator_factory().check_schema(schema)
        assert {key: value for key, value in schema.items() if key != "$schema"} == (
            AmbientPlanWindow.model_json_schema()
        )

    def test_the_fixture_is_accepted_by_both_the_schema_and_the_model(self) -> None:
        """The published example must be genuinely publishable."""
        fixture = json.loads(self.FIXTURE.read_text(encoding="utf-8"))
        schema = json.loads(self.SCHEMA.read_text(encoding="utf-8"))
        assert self.validator_factory()(schema).is_valid(fixture["valid"])
        assert AmbientPlanWindow.model_validate_json(json.dumps(fixture["valid"])).plan_id

    def test_the_invalid_fixture_is_refused_by_both(self) -> None:
        """A shape the schema rejects must not be reachable through the model."""
        fixture = json.loads(self.FIXTURE.read_text(encoding="utf-8"))
        schema = json.loads(self.SCHEMA.read_text(encoding="utf-8"))
        assert not self.validator_factory()(schema).is_valid(fixture["invalid"])
        with pytest.raises(ValidationError):
            AmbientPlanWindow.model_validate_json(json.dumps(fixture["invalid"]))

    def test_schema_validity_is_not_semantic_validity(self) -> None:
        """Guard the mistake a published schema invites.

        JSON Schema expresses the shape. Every semantic check in this contract —
        occurrences tiling the window, frames following from milliseconds, a seek
        agreeing with its first occurrence — lives in the model validator and is
        invisible to the schema. A consumer that validates only against the
        schema has checked nothing this contract exists to check, so that gap is
        asserted here rather than left for someone to discover by trusting it.
        """
        fixture = json.loads(self.FIXTURE.read_text(encoding="utf-8"))
        schema = json.loads(self.SCHEMA.read_text(encoding="utf-8"))
        incoherent = {**fixture["valid"], "frame_count": fixture["valid"]["frame_count"] + 480}
        assert self.validator_factory()(schema).is_valid(incoherent)
        with pytest.raises(ValidationError, match="outlasts its last occurrence"):
            AmbientPlanWindow.model_validate_json(json.dumps(incoherent))

    def test_wire_bytes_must_be_validated_as_json_not_as_a_parsed_mapping(self) -> None:
        """Record the strictness a consumer will otherwise hit.

        The contract declares tuples under `strict=True`, matching the existing
        ambient contracts, so a JSON array parsed into a list is refused by
        `model_validate` and accepted by `model_validate_json`. Callers must hand
        it the bytes, which is what the qualification command does.
        """
        fixture = json.loads(self.FIXTURE.read_text(encoding="utf-8"))
        with pytest.raises(ValidationError, match="valid tuple"):
            AmbientPlanWindow.model_validate(fixture["valid"])
        assert AmbientPlanWindow.model_validate_json(json.dumps(fixture["valid"]))
