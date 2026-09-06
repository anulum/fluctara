# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Semantically checked plan-window capture contract
"""Bind what a captured window actually played, not only the bytes it produced.

`AmbientWindowRequest` binds a capture by two digests and a caller-declared list
of probes. That proves the bytes were not swapped; it does not prove the probes
describe the plan those bytes came from, because nothing reads the capture's
plan. A caller can declare any probe and the aggregate observation will be run
against it.

This contract reads the plan. It carries the scene occurrences a window claims
to contain — their active and tail spans, their bodies, their phase anchors —
and refuses a window whose declared frames do not follow from its own declared
milliseconds, whose occurrences do not tile the window, or whose seek origin
does not agree with the first occurrence. It then *derives* the observable
probes from the scene bodies, so a probe becomes a consequence of the plan
rather than an independent assertion.

Boundaries. This is an attestation contract, not a permit: it says a window is
internally coherent and says what should be observable in it. It grants no
runtime admission, makes no masking claim, and does not interpret audio. The
capture schema is pinned to one exact version and anything else is refused
rather than read on a best-effort basis.
"""

from __future__ import annotations

import hashlib
import math
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.contracts.ambient_playback import Digest, SafeFrame
from fluctara.contracts.ambient_qualification import AmbientWindowProbe

#: The one browser capture schema this contract can read. A capture announcing
#: any other version is refused: reading an unknown layout on a best-effort
#: basis is how a stale field silently becomes a wrong attestation.
SUPPORTED_CAPTURE_SCHEMA = "fluctara.browser-plan-capture.v1"

#: Rates the tonal engine and the ambient chunk route both support.
SUPPORTED_RATES = (44_100, 48_000)

#: The fixed beat a solfeggio scene is rendered with, mirroring
#: `SOLFEGGIO_BEAT_HZ` in the application's `scene-render.ts`. A solfeggio scene
#: is not a single tone in the engine: `ratesForBody` gives it a left carrier at
#: its stated frequency and a right carrier that much above, so it has an
#: observable cycle like any binaural scene. Treating it as cycle-free would
#: under-declare a target the capture genuinely contains.
SOLFEGGIO_BEAT_HZ = 0.1

#: Crossfade curves the player can schedule at a scene boundary.
#:
#: These are exactly the members of ``CrossfadeCurve`` in the application's
#: ``crossfade.ts``, which is the only producer of the value this field carries.
#: The set was previously written from the prose above those curves rather than
#: from the union itself: "equal-power" is how that file *describes* the
#: raised-cosine pair, not a curve anything can request, while "logarithmic" and
#: "hold" — two curves a scene may genuinely be authored with — were missing. A
#: window carrying either was refused as malformed, and a window carrying a
#: curve no producer can emit was accepted.
TransitionCurve = Literal["linear", "logarithmic", "raised-cosine", "hold"]

Radians = Annotated[float, Field(ge=-math.tau, le=math.tau, allow_inf_nan=False)]
Hertz = Annotated[float, Field(ge=0, le=20_000, allow_inf_nan=False)]
Amplitude = Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]
Milliseconds = Annotated[int, Field(ge=0, le=6 * 60 * 60 * 1_000)]


def quantise_frames(milliseconds: float, sample_rate_hz: int) -> int:
    """Convert milliseconds to frames exactly as the player does.

    The player uses JavaScript `Math.round`, which rounds a half away from zero
    toward positive infinity. Python's built-in `round` rounds a half to even, so
    the two disagree on every exact half-frame — 2.5 frames becomes 3 in the
    browser and 2 here. Using the built-in would make this contract reject
    captures that are correct, at exactly the boundaries a plan is most likely to
    be authored on.

    Parameters
    ----------
    milliseconds:
        Duration in milliseconds, as the plan declares it.
    sample_rate_hz:
        Context sample rate the window was captured at.

    Returns
    -------
    int
        Frame count the player would schedule for that duration.
    """
    return math.floor(milliseconds * sample_rate_hz / 1_000 + 0.5)


class BinauralBody(BaseModel):
    """Two carriers whose difference is the perceived beat."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["binaural"]
    carrier_hz: float = Field(ge=20, le=20_000, allow_inf_nan=False)
    beat_hz: float = Field(ge=0.1, le=100, allow_inf_nan=False)
    amplitude: Amplitude


class IsochronicBody(BaseModel):
    """One carrier gated by a pulse at a fixed duty."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["isochronic"]
    carrier_hz: float = Field(ge=20, le=20_000, allow_inf_nan=False)
    pulse_hz: float = Field(ge=0.1, le=100, allow_inf_nan=False)
    amplitude: Amplitude
    duty_cycle: float = Field(gt=0, lt=1, allow_inf_nan=False)


class SolfeggioBody(BaseModel):
    """A named frequency, rendered as a binaural pair at the fixed solfeggio beat."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["solfeggio"]
    frequency_hz: float = Field(ge=20, le=20_000, allow_inf_nan=False)
    amplitude: Amplitude


class NoiseBody(BaseModel):
    """Shaped noise, the one body with no carrier or cycle to observe."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["noise"]
    color: Literal["white", "pink", "brown"]
    amplitude: Amplitude


SceneBody = Annotated[
    BinauralBody | IsochronicBody | SolfeggioBody | NoiseBody,
    Field(discriminator="type"),
]


class PlanWindowScene(BaseModel):
    """One scene of the plan the captured window was produced from."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    scene_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    duration_ms: Milliseconds = Field(ge=1)
    transition_in_ms: Milliseconds
    transition_curve: TransitionCurve
    body: SceneBody

    @model_validator(mode="after")
    def validate_scene(self) -> Self:
        """Keep the entry ramp inside the scene it belongs to."""
        if self.transition_in_ms > self.duration_ms:
            raise ValueError("scene entry transition exceeds its own duration")
        return self


class PhaseAnchor(BaseModel):
    """Oscillator phase and rate carried into a scene occurrence."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    left_rad: Radians
    right_rad: Radians
    pulse_rad: Radians
    left_hz: Hertz
    right_hz: Hertz
    pulse_hz: Hertz


class SceneOccurrence(BaseModel):
    """One scene as it actually appeared inside the captured window."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    scene_index: int = Field(ge=0, le=1_023)
    cycle: int = Field(ge=0, le=65_535)
    window_start_frame: SafeFrame
    active_frames: int = Field(ge=1, le=2**31 - 1)
    tail_frames: int = Field(ge=0, le=2**31 - 1)
    content_start_frame: SafeFrame
    phase: PhaseAnchor

    @property
    def window_end_frame(self) -> int:
        """Return the first frame after this occurrence's active span."""
        return self.window_start_frame + self.active_frames


class ChannelRouteApplication(BaseModel):
    """The exact stereo matrix the window was routed through."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    mode: Literal["stereo-identity", "mono-dual"]
    pan: float = Field(ge=-0.95, le=0.95, allow_inf_nan=False)
    matrix: tuple[tuple[float, float], tuple[float, float]]
    transport_epoch: SafeFrame
    applied_at_frame: SafeFrame | None = None

    @model_validator(mode="after")
    def validate_route(self) -> Self:
        """Refuse gain, and refuse a crossfeed the declared mode cannot make."""
        for row in self.matrix:
            for coefficient in row:
                if not math.isfinite(coefficient):
                    raise ValueError("route matrix must be finite")
                if not 0 <= coefficient <= 1:
                    raise ValueError("route matrix is attenuation-only")
        if self.mode == "stereo-identity" and (self.matrix[0][1] or self.matrix[1][0]):
            raise ValueError("stereo-identity route must not cross channels")
        return self


class StartOrigin(BaseModel):
    """The window began at ordinary playback start."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    kind: Literal["start"]


class SeekOrigin(BaseModel):
    """The window began after a resolved seek, and carries its receipt."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    kind: Literal["seek"]
    transport_epoch: SafeFrame
    requested_ms: Milliseconds
    resolved_plan_ms: Milliseconds
    plan_frame: SafeFrame
    absolute_frame: SafeFrame
    audio_start_frame: SafeFrame
    cycle: int = Field(ge=0, le=65_535)
    scene_index: int = Field(ge=0, le=1_023)
    seek_ramp_frames: int = Field(ge=0, le=2**31 - 1)


WindowOrigin = Annotated[StartOrigin | SeekOrigin, Field(discriminator="kind")]


class AmbientPlanWindow(BaseModel):
    """A captured window bound to the plan semantics it claims to contain."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal["fluctara.ambient-plan-window.v1"]
    capture_schema_version: str = Field(min_length=1, max_length=80)
    plan_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    sample_rate_hz: int
    context_start_frame: SafeFrame
    frame_count: int = Field(ge=1, le=40 * 48_000)
    master_volume: float = Field(gt=0, le=1, allow_inf_nan=False)
    worklet_identity: str = Field(min_length=1, max_length=120)
    scenes: tuple[PlanWindowScene, ...] = Field(min_length=1, max_length=1_024)
    occurrences: tuple[SceneOccurrence, ...] = Field(min_length=1, max_length=4_096)
    route: ChannelRouteApplication
    origin: WindowOrigin
    pcm_sha256: Digest
    capture_metadata_sha256: Digest

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        """Refuse a window that is not internally coherent.

        Every check here is one a digest cannot make: the bytes can be intact and
        the window still describe scenes that do not fit in it, frames that do
        not follow from the milliseconds they were quantised from, or a seek that
        landed somewhere other than where the first occurrence says it did.
        """
        if self.capture_schema_version != SUPPORTED_CAPTURE_SCHEMA:
            raise ValueError(
                f"unsupported capture schema {self.capture_schema_version!r}; "
                f"this contract reads only {SUPPORTED_CAPTURE_SCHEMA!r}"
            )
        if self.sample_rate_hz not in SUPPORTED_RATES:
            raise ValueError("unsupported plan window sample rate")
        if self.context_start_frame + self.frame_count > 2**53 - 1:
            raise ValueError("plan window exceeds safe frame range")

        previous: SceneOccurrence | None = None
        for occurrence in self.occurrences:
            if occurrence.scene_index >= len(self.scenes):
                raise ValueError("occurrence names a scene the plan does not have")
            scene = self.scenes[occurrence.scene_index]
            expected = quantise_frames(scene.duration_ms, self.sample_rate_hz)
            if occurrence.active_frames > expected:
                raise ValueError("occurrence is longer than its own scene")
            if occurrence.tail_frames > quantise_frames(
                scene.transition_in_ms, self.sample_rate_hz
            ) + quantise_frames(scene.duration_ms, self.sample_rate_hz):
                raise ValueError("occurrence tail exceeds what the scene can produce")
            if occurrence.window_end_frame > self.frame_count:
                raise ValueError("occurrence active span leaves the window")
            # The tail is measured from the END of the active span, because that
            # is where the player's ring-out begins: `armScene` holds the gain at
            # 1 until the scene boundary and only then runs the fade-out curve,
            # whose length is the next scene's entry transition. This bounded the
            # tail from the START of the occurrence until the scheduler was read,
            # which was strictly the weaker test — the active span sits between
            # the two reference points, so it let a window declare ring-out that
            # runs past the frames it holds. A window may only declare what its
            # own capture contains, so a producer whose capture ends mid-ring-out
            # declares the part it caught, not the part the plan scheduled.
            if occurrence.window_end_frame + occurrence.tail_frames > self.frame_count:
                raise ValueError("occurrence tail leaves the window")
            if previous is not None:
                if occurrence.window_start_frame < previous.window_start_frame:
                    raise ValueError("occurrences are not in window order")
                overlap = previous.window_end_frame - occurrence.window_start_frame
                if overlap > 0 and overlap > previous.tail_frames:
                    raise ValueError("occurrence overlap exceeds the declared tail")
                if occurrence.window_start_frame > previous.window_end_frame:
                    raise ValueError("occurrences leave a silent gap in the window")
            previous = occurrence

        first = self.occurrences[0]
        if first.window_start_frame != 0:
            raise ValueError("the window does not start at its first occurrence")
        # A window that outlasts its own occurrences carries audio no scene
        # accounts for, which is the trailing form of the interior gap refused
        # above.
        if self.occurrences[-1].window_end_frame != self.frame_count:
            raise ValueError("the window outlasts its last occurrence")
        if isinstance(self.origin, SeekOrigin):
            if self.origin.scene_index != first.scene_index:
                raise ValueError("seek receipt and first occurrence name different scenes")
            if self.origin.cycle != first.cycle:
                raise ValueError("seek receipt and first occurrence name different cycles")
            if self.origin.plan_frame != first.content_start_frame:
                raise ValueError("seek receipt and first occurrence disagree on content frame")
        elif first.content_start_frame != 0:
            raise ValueError("a start window must begin at the first content frame")
        return self

    def observable_probes(self) -> tuple[AmbientWindowProbe, ...]:
        """Derive the probes this window's own plan implies.

        A probe returned here is a consequence of a scene that the window says it
        contains, at a span it says was active. Only noise yields none: it has no
        carrier, and inventing a cycle so every scene has a probe would be a claim
        about the audio rather than a reading of the plan.

        Solfeggio yields one. The engine renders it as a binaural pair separated
        by `SOLFEGGIO_BEAT_HZ`, so it carries a cycle exactly as a binaural scene
        does; that beat is 0.1 Hz, which the observation contract accepts and
        which needs a forty-second window to show four cycles.

        Returns
        -------
        tuple of AmbientWindowProbe
            One probe per distinct tonal body present, in first-occurrence order.
        """
        probes: list[AmbientWindowProbe] = []
        seen: set[int] = set()
        for occurrence in self.occurrences:
            if occurrence.scene_index in seen:
                continue
            seen.add(occurrence.scene_index)
            body = self.scenes[occurrence.scene_index].body
            probe_id = f"scene-{occurrence.scene_index}"
            if isinstance(body, BinauralBody):
                probes.append(
                    AmbientWindowProbe(
                        probe_id=probe_id,
                        kind="binaural",
                        carrier_hz=body.carrier_hz,
                        secondary_carrier_hz=body.carrier_hz + body.beat_hz,
                    )
                )
            elif isinstance(body, IsochronicBody):
                probes.append(
                    AmbientWindowProbe(
                        probe_id=probe_id,
                        kind="isochronic",
                        carrier_hz=body.carrier_hz,
                        modulation_hz=body.pulse_hz,
                    )
                )
            elif isinstance(body, SolfeggioBody):
                probes.append(
                    AmbientWindowProbe(
                        probe_id=probe_id,
                        kind="binaural",
                        carrier_hz=body.frequency_hz,
                        secondary_carrier_hz=body.frequency_hz + SOLFEGGIO_BEAT_HZ,
                    )
                )
        return tuple(probes)


def unattested_probes(
    window: AmbientPlanWindow, declared: tuple[AmbientWindowProbe, ...]
) -> tuple[AmbientWindowProbe, ...]:
    """Return the declared probes the window's own plan does not imply.

    This is the check the digest cannot make. `AmbientWindowRequest` accepts any
    probe a caller writes down; comparing that list against the plan turns a
    declaration into an attestation, and a non-empty result means the observation
    was about to be run against something the capture never played.

    Comparison is on the observable target — kind, carriers and modulation — not
    on `probe_id`, because the identifier is the caller's label and never
    evidence.

    Parameters
    ----------
    window:
        The plan-bound window the capture came from.
    declared:
        Probes a caller attached to the observation request.

    Returns
    -------
    tuple of AmbientWindowProbe
        The subset of `declared` with no counterpart in the plan, in the order
        given. Empty when every declared probe follows from the plan.
    """

    def target(probe: AmbientWindowProbe) -> tuple[str, float, float | None, float | None]:
        return (probe.kind, probe.carrier_hz, probe.secondary_carrier_hz, probe.modulation_hz)

    implied = {target(probe) for probe in window.observable_probes()}
    return tuple(probe for probe in declared if target(probe) not in implied)


def attestation_refusal(
    window: AmbientPlanWindow,
    *,
    capture_metadata: bytes,
    carrier_pcm_sha256: str,
    declared: tuple[AmbientWindowProbe, ...],
) -> str | None:
    """Return why this window may not attest an observation, or None if it may.

    Three ways an attestation fails, in the order a reader should think about
    them: the window describes a different capture, it describes different audio,
    or it does not imply what the caller declared. Binding both digests first
    matters because an attestation of the wrong capture is worse than none —
    it would lend a coherent plan's authority to bytes it never described.

    Parameters
    ----------
    window:
        The plan-bound window offered as attestation.
    capture_metadata:
        The exact capture metadata bytes the observation was run against.
    carrier_pcm_sha256:
        Digest of the carrier PCM named by the observation request.
    declared:
        Probes the observation request declares.

    Returns
    -------
    str or None
        A refusal reason, or None when the window attests the observation.
    """
    if window.capture_metadata_sha256 != hashlib.sha256(capture_metadata).hexdigest():
        return "plan window does not bind the supplied capture metadata"
    if window.pcm_sha256 != carrier_pcm_sha256:
        return "plan window does not bind the requested carrier"
    unattested = unattested_probes(window, declared)
    if unattested:
        targets = ", ".join(f"{probe.kind}@{probe.carrier_hz}Hz" for probe in unattested)
        return f"probes not implied by the captured plan: {targets}"
    return None
