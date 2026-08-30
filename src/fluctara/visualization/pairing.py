# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio and visual pairing
"""How a visual rate is chosen against an audio beat, and what may be said of it.

Two questions have to be answered before a session can carry both channels, and
the literature answers them very differently.

**How tightly must they align?** If the claim is only that the light and the
sound feel like one thing, broadcast practice is the reference and it is
generous: EBU R 37 allows audio five milliseconds early to fifteen late at each
stage, forty early to sixty late end to end, and the perception literature is
looser still. If the claim is that the two are entraining *together* at a shared
phase, **no published tolerance exists** — the field's own 2025 review lists
phase offset as future work. What can be stated is arithmetic:
:func:`alignment_for_phase_error` gives the millisecond budget for a chosen phase
error, and it tightens with frequency until, in the gamma band, no broadcast
standard is remotely adequate.

**May the two channels run at different rates?** Mechanically, yes, and this is
well established: presented together at different rates, each modality produces
its own steady-state response, in its own cortex, and the two have been measured
not to compete or facilitate one another. What is *not* established is that the
mismatch is an advantage. The two mechanisms usually invoked for it both have
evidence against them — a study designed to find cross-modal intermodulation for
sustained responses found none, and no work at all shows that driving two
modalities at two rates engages coupling between them. Worse for the marketing
version, the one experiment that separated the components showed cross-modal
enhancement reaching **only** the visual component sharing the sound's rate.

So this module supports an independent visual rate for the reason that actually
holds it up, which is not a claim about brains at all: **a video has a frame
rate, and a visual rate that does not land on the frame grid beats against it.**
Ten of the eighteen beat values in the catalogue do not divide any permitted
frame rate evenly. Letting the visual channel choose its own rate is what makes
those sessions renderable without an artefact, and that is a rendering argument,
stated as one.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction

#: EBU R 37-2007, each stage of the chain, in milliseconds. Negative is audio
#: early; positive is audio late. The asymmetry is the ecological one: sound
#: arrives after light in the world, so audio lag is the forgiving direction.
STAGE_BUDGET_MS = (-5.0, 15.0)

#: EBU R 37-2007, any output intended for emission.
EMISSION_BUDGET_MS = (-40.0, 60.0)

#: ITU-R BT.1359-1, subjective detectability and acceptability thresholds.
DETECTABILITY_MS = (-45.0, 125.0)
ACCEPTABILITY_MS = (-90.0, 185.0)

#: The phase error a co-entrainment claim would have to hold, in degrees. Not
#: from a standard — there is no standard — but a defensible engineering target
#: against which the millisecond budget can be computed.
PHASE_ERROR_TARGET_DEGREES = 30.0

#: Frames per cycle below which a rendered rate has no controlled waveform. Two
#: is the sampling floor and yields a bare alternation with no duty cycle and no
#: shape; four is the least that carries one.
MINIMUM_FRAMES_PER_CYCLE = 4

#: The frame rates a delivered file may declare, from the delivery envelope.
PERMITTED_FRAME_RATES = (24, 25, 30, 50, 60, 120)


class PairingError(ValueError):
    """A pairing that cannot be rendered or cannot be described honestly."""


class Coupling(StrEnum):
    """Where the visual rate comes from."""

    #: Derived from the audio beat, so the two channels share a rate.
    MATCHED = "matched"
    #: Chosen for the visual channel on its own, so the rates differ.
    INDEPENDENT = "independent"


@dataclass(frozen=True)
class Pairing:
    """A visual rate set against an audio beat, and what it supports."""

    beat_hz: float
    visual_rate_hz: float | Fraction
    frame_rate_hz: int
    coupling: Coupling
    frames_per_cycle: float
    lands_on_frame_grid: bool
    alignment_ms: float
    supported_claims: tuple[str, ...]
    refused_claims: tuple[str, ...]

    @property
    def renderable(self) -> bool:
        """Whether the rate can be drawn without beating against the frames."""

        return self.lands_on_frame_grid and self.frames_per_cycle >= MINIMUM_FRAMES_PER_CYCLE


def alignment_for_phase_error(rate_hz: float, degrees: float = PHASE_ERROR_TARGET_DEGREES) -> float:
    """Return the millisecond budget holding phase error to ``degrees``.

    Arithmetic, not a standard. At four hertz it is about twenty milliseconds,
    which broadcast per-stage practice already meets; at forty it is about two,
    which nothing in a consumer playback chain guarantees.
    """

    if rate_hz <= 0:
        raise PairingError("a rate is positive")
    if not 0 < degrees < 360:
        raise PairingError("a phase error is between nothing and a full turn")
    return degrees / (360.0 * rate_hz) * 1000.0


def frames_per_cycle(rate_hz: float | Fraction, frame_rate_hz: int) -> Fraction:
    """Return exactly how many frames one cycle of this rate occupies.

    Exact on purpose. A rate that lands on the grid is one whose frame count is
    a whole number, and rounding a rate to decimals destroys that property: two
    thirds of sixty is 6.666… frames per cycle exactly, and 6.666667 is not.
    Rates that must stay exact are therefore carried as fractions.
    """

    if rate_hz <= 0:
        raise PairingError("a rate is positive")
    if frame_rate_hz not in PERMITTED_FRAME_RATES:
        raise PairingError(f"{frame_rate_hz} is not a frame rate a delivered file may declare")
    exact = rate_hz if isinstance(rate_hz, Fraction) else Fraction(str(rate_hz))
    return Fraction(frame_rate_hz) / exact


def renderable_rates(frame_rate_hz: int, low_hz: float, high_hz: float) -> tuple[Fraction, ...]:
    """Return the rates in that range which land exactly on the frame grid.

    A rate lands when a whole number of frames covers one cycle. Anything else
    drifts against the frame boundaries and shows as a slow wobble in timing and
    amplitude, which is itself an unintended low-frequency modulation.
    """

    if low_hz <= 0 or high_hz < low_hz:
        raise PairingError("a rate range runs upward from something positive")
    rates = []
    for frames in range(MINIMUM_FRAMES_PER_CYCLE, int(frame_rate_hz / low_hz) + 1):
        rate = Fraction(frame_rate_hz, frames)
        if low_hz <= rate <= high_hz:
            rates.append(rate)
    return tuple(sorted(rates))


def nearest_renderable_rate(target_hz: float, frame_rate_hz: int) -> Fraction:
    """Return the closest rate to ``target_hz`` that the frame grid can carry.

    Returned as a fraction, because the whole point is that it is exact.
    """

    candidates = renderable_rates(frame_rate_hz, target_hz / 4.0, target_hz * 4.0)
    if not candidates:
        raise PairingError(f"no rate near {target_hz} Hz lands on a {frame_rate_hz} Hz grid")
    target = Fraction(str(target_hz))
    return min(candidates, key=lambda rate: abs(rate - target))


def plan(
    beat_hz: float,
    visual_rate_hz: float | Fraction,
    frame_rate_hz: int = 60,
) -> Pairing:
    """Describe a pairing, including what it does and does not support saying."""

    if beat_hz <= 0:
        raise PairingError("a session is driven by a positive beat")
    per_cycle = frames_per_cycle(visual_rate_hz, frame_rate_hz)
    matched = abs(float(visual_rate_hz) - beat_hz) < 1e-9
    coupling = Coupling.MATCHED if matched else Coupling.INDEPENDENT
    lands = per_cycle.denominator == 1

    supported = [
        "each channel drives its own sensory response",
        "the two channels do not compete with or suppress one another",
    ]
    refused = [
        "the two rates combine into a further frequency",
        "the pairing engages coupling between the two rates",
        "more of the brain is engaged than by either channel alone",
    ]
    if matched:
        supported.append("the visual rate is the audio rate, so both name one number")
    else:
        refused.append(
            "any cross-modal benefit reaches the visual channel, which has been "
            "measured to reach only a component sharing the audio rate"
        )
    if not lands:
        refused.append(
            f"the visual rate renders cleanly, at {float(per_cycle):.3f} frames per cycle "
            f"on a {frame_rate_hz} hertz grid"
        )

    return Pairing(
        beat_hz=beat_hz,
        visual_rate_hz=visual_rate_hz,
        frame_rate_hz=frame_rate_hz,
        coupling=coupling,
        frames_per_cycle=float(per_cycle),
        lands_on_frame_grid=lands,
        alignment_ms=alignment_for_phase_error(float(visual_rate_hz)),
        supported_claims=tuple(supported),
        refused_claims=tuple(refused),
    )
