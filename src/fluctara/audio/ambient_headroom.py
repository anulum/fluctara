# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Server-side bed admission against the carrier's own headroom
"""Decide a bed's level from the declared carrier, never from a client's claim.

The application already reaches this verdict in ``headroom.ts``, and the mix it
schedules is the one that verdict describes. That is enough for an honest client
and nothing for any other: the peak ceiling is a property of the audio, so it has
to hold whatever code asked for the bytes.

This module is the same policy on the side that hands out the audio. It reads the
carrier the request declares, derives the worst case that schedule can reach, and
answers with the level a bed may occupy underneath it — clamping where the ask is
merely too loud and refusing where no bed fits at all. It never lowers the
carrier to make a bed fit; the carrier is the session and the bed is the guest.

Exactness. Every scheduled gain is a curve *table* that Web Audio interpolates
linearly, so the summed envelope is piecewise linear and its maximum can only sit
on a table knot. Evaluating the sum at the union of all knots is therefore exact
for the schedule rather than a sampling of it.

Agreement with the client. Both sides run the same arithmetic on IEEE-754
doubles, so they agree except possibly in the last unit in the last place of a
transcendental. That cannot turn an admission into a refusal: the client sends
the level its *plan* asks for, not the level it concluded it may have, and a
ceiling a hair lower here comes back as a slightly deeper clamp rather than a
rejection. The client applies the number this returns.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Final, Literal

import numpy as np

from fluctara.contracts.ambient_playback import MIN_BED_GAIN_DB, AmbientCarrier, CarrierScene
from fluctara.contracts.ambient_scene import (
    BinauralBody,
    IsochronicBody,
    NoiseBody,
    SolfeggioBody,
    TransitionCurve,
    scene_peak,
)

#: The curves a boundary can actually schedule.
#:
#: "hold" is absent by construction rather than by omission: :func:`audible_curve`
#: substitutes the linear pair for it before any curve is evaluated, so a shape
#: reading a held boundary would be unreachable code pretending to be a case.
#: "equal-gain" is the C1-smooth Hann pair selected automatically by
#: :func:`boundary_curve` when an authored raised-cosine boundary joins two
#: phase-correlated tonal scenes.
AudibleCurve = Literal["linear", "logarithmic", "raised-cosine", "equal-gain"]

#: Carrier-frequency tolerance in hertz within which two phase-continuous tonal
#: scenes remain phase-correlated across a crossfade boundary.
CORRELATED_CARRIER_TOLERANCE_HZ = 0.5

#: Ceiling for the summed peak of carrier and bed, in dBFS.
#:
#: Named in dBTP by AUD-009, but ``qualify_ambient_interval`` compares a *sample*
#: peak against it and so does this module. Neither models inter-sample peaks,
#: and neither claims to.
PEAK_SUM_CEILING_DBFS = -1.0

#: :data:`PEAK_SUM_CEILING_DBFS` as a linear amplitude.
PEAK_SUM_CEILING_LINEAR = 10 ** (PEAK_SUM_CEILING_DBFS / 20)

#: Upper bound on a bed chunk's sample peak, per full-scale float32.
#:
#: The catalogue declares no peak for a source and the chunk render path gates
#: repetition, adjacent delta and safety flags but *not* amplitude. Full scale is
#: the only bound the wire contract guarantees, so a worst case may not assume
#: better.
BED_SAMPLE_PEAK_BOUND = 1.0

#: Shortest fade a scene boundary may schedule, in seconds. Mirrors ``MIN_FADE_S``
#: in the application's ``crossfade.ts``; anything reconstructing the scheduled
#: envelope has to apply the same floor to agree with it.
MIN_FADE_S = 0.02

#: Steps in a scheduled fade curve table, mirroring ``fadeCurveTable``'s default.
FADE_TABLE_STEPS = 64

#: Floor of the logarithmic fade, in decibels, below which it reads as silence.
#:
#: Part of the curve's definition rather than a guard: the mapping
#: ``(dB - FLOOR) / -FLOOR`` is negative for anything quieter, and a negative gain
#: inverts polarity instead of fading. No table step reaches it at 64 steps — the
#: finest is 1/64, about -36 dB — but the floor is what keeps that true if the
#: step count ever rises.
LOGARITHMIC_FADE_FLOOR_DB = -40.0

#: Scene bodies a bed may play under.
#:
#: Binaural and isochronic are the named starting scope. Solfeggio joins them
#: because the engine has no pure-tone route and renders it as a binaural pair,
#: so it already is one of the two. Noise has no oscillator rates at all, and
#: carrying a neighbouring scene's rates through it would be a claim about
#: frequencies that are not sounding.
BED_QUALIFIABLE_TYPES = ("binaural", "isochronic", "solfeggio")

#: Contract schema for bed-to-carrier RMS balance derivations.
BED_CARRIER_BALANCE_SCHEMA: Final = "fluctara.ambient-bed-balance.v1"

#: Explicit authority boundary preventing analytical crest derivations from replacing safety bounds.
BED_CARRIER_BALANCE_AUTHORITY: Final = "analytical_ratio_from_declared_crest_not_session_peak_bound"

#: Reference bed-to-carrier RMS balance target in decibels.
REFERENCE_BED_TO_CARRIER_RATIO_DB: Final = -13.0

#: Reference balance step size in decibels.
BED_TO_CARRIER_RATIO_STEP_DB: Final = 3.0

#: Reference six-step bed-to-carrier balance ladder in decibels (`-22` to `-7` dB).
BED_TO_CARRIER_RATIO_STEPS_DB: Final = (-22.0, -19.0, -16.0, -13.0, -10.0, -7.0)

#: Minimum permitted bed-to-carrier RMS balance ratio in decibels.
MIN_BED_TO_CARRIER_RATIO_DB: Final = -60.0

#: Maximum permitted bed-to-carrier RMS balance ratio in decibels.
MAX_BED_TO_CARRIER_RATIO_DB: Final = 0.0

#: Policy governing how carrier amplitude interacts with a target bed-to-carrier ratio.
CarrierBalancePolicy = Literal["derive_carrier_scale", "fixed_carrier"]


def _clamp01(value: float) -> float:
    """Clamp a fade ratio to [0, 1].

    The application's ``clamp01`` also maps non-finite input to a full fade. Every
    ratio here is ``step / FADE_TABLE_STEPS`` over a bounded integer range, so
    there is no non-finite input to map and no branch is carried for one.
    """
    if value <= 0:
        return 0.0
    if value >= 1:
        return 1.0
    return value


def _fade_gain(curve: AudibleCurve, progress: float) -> float:
    """Return the incoming gain for a curve at ``progress``."""
    ratio = _clamp01(progress)
    if curve == "linear":
        return ratio
    if curve == "equal-gain":
        return 0.5 * (1.0 - math.cos(math.pi * ratio))
    if curve == "logarithmic":
        # 20·log10(p) mapped into [0, 1] against the floor below.
        if ratio == 0:
            return 0.0
        decibels = 20 * math.log10(ratio)
        if decibels <= LOGARITHMIC_FADE_FLOOR_DB:
            return 0.0
        return (decibels - LOGARITHMIC_FADE_FLOOR_DB) / -LOGARITHMIC_FADE_FLOOR_DB
    return math.sin((math.pi * ratio) / 2)


def _complementary_fade_gain(curve: AudibleCurve, progress: float) -> float:
    """Return the outgoing gain that complements :func:`_fade_gain` for a curve."""
    ratio = _clamp01(progress)
    if curve == "linear":
        return 1 - ratio
    if curve == "equal-gain":
        return 0.5 * (1.0 + math.cos(math.pi * ratio))
    if curve == "logarithmic":
        return _fade_gain("logarithmic", 1 - ratio)
    return math.cos((math.pi * ratio) / 2)


def fade_curve_table(curve: AudibleCurve, *, outgoing: bool) -> list[float]:
    """Sample a fade curve into ``FADE_TABLE_STEPS + 1`` gains across p ∈ [0, 1].

    Each entry is rounded to float32, because the table is what is handed to Web
    Audio's ``setValueCurveAtTime`` and that takes a ``Float32Array``. The
    scheduled envelope therefore *is* single precision, and computing it in
    double here would model an envelope the browser never plays. Left in double,
    this module disagreed with the client by around 1e-8 on a summed peak —
    small, but a hundred million times the last-place difference the two are
    otherwise entitled to, and enough to move which instant is reported as the
    worst case. The interpolation between entries stays in double, as reading a
    ``Float32Array`` element in JavaScript promotes it.

    Parameters
    ----------
    curve : AudibleCurve
        Actual audible curve; callers map authored hold through ``audible_curve``.
    outgoing : bool
        True for the complementary outgoing boundary, False for fade-in.

    Returns
    -------
    list[float]
        Sixty-five float32-rounded gains represented as Python floats, sampled
        from zero to one inclusive for linear Web Audio interpolation.
    """
    side = _complementary_fade_gain if outgoing else _fade_gain
    return [
        float(np.float32(side(curve, step / FADE_TABLE_STEPS)))
        for step in range(FADE_TABLE_STEPS + 1)
    ]


def audible_curve(curve: TransitionCurve) -> AudibleCurve:
    """Map a requested curve to the one a boundary actually schedules.

    "hold" means "do not fade in", which is honest at a session's start but at a
    boundary between two running scenes it is a step, and a step clicks. Boundary
    scheduling therefore substitutes the linear pair.

    Parameters
    ----------
    curve : TransitionCurve
        The curve the scene was authored with.

    Returns
    -------
    AudibleCurve
        The curve the boundary schedules.
    """
    return "linear" if curve == "hold" else curve


def _tonal_carriers(
    body: BinauralBody | IsochronicBody | SolfeggioBody | NoiseBody,
) -> tuple[float, float] | None:
    """Return stereo carrier frequencies ``(left_hz, right_hz)`` for tonal bodies."""
    if isinstance(body, BinauralBody):
        return body.carrier_hz, body.carrier_hz + body.beat_hz
    if isinstance(body, IsochronicBody):
        return body.carrier_hz, body.carrier_hz
    if isinstance(body, SolfeggioBody):
        return body.frequency_hz, body.frequency_hz + 0.1
    return None


def scenes_are_correlated(
    outgoing: BinauralBody | IsochronicBody | SolfeggioBody | NoiseBody,
    incoming: BinauralBody | IsochronicBody | SolfeggioBody | NoiseBody,
) -> bool:
    """Return True when two adjacent scenes share a phase-correlated carrier channel.

    Tonal scenes inherit continuous oscillator phase across scene boundaries. When
    either stereo channel stays within :data:`CORRELATED_CARRIER_TOLERANCE_HZ`,
    summing both scenes with an equal-power ``sin``/``cos`` crossfade adds coherently
    and produces up to a +3 dB midpoint level bump. Noise scenes carry independent
    xorshift32 seeds and are always uncorrelated.

    Parameters
    ----------
    outgoing : BinauralBody | IsochronicBody | SolfeggioBody | NoiseBody
        The scene fading out across the boundary.
    incoming : BinauralBody | IsochronicBody | SolfeggioBody | NoiseBody
        The scene fading in across the boundary.

    Returns
    -------
    bool
        True when an equal-gain crossfade is required to hold peak level flat.
    """
    out_carriers = _tonal_carriers(outgoing)
    in_carriers = _tonal_carriers(incoming)
    if out_carriers is None or in_carriers is None:
        return False
    return (
        abs(out_carriers[0] - in_carriers[0]) <= CORRELATED_CARRIER_TOLERANCE_HZ
        or abs(out_carriers[1] - in_carriers[1]) <= CORRELATED_CARRIER_TOLERANCE_HZ
    )


def boundary_curve(curve: TransitionCurve, *, correlated: bool = False) -> AudibleCurve:
    """Select the scheduled crossfade curve for a boundary, accounting for correlation.

    Authored ``"raised-cosine"`` boundaries stay equal-power (``sin``/``cos``) for
    uncorrelated adjacent scenes and switch to the C1-smooth ``"equal-gain"`` Hann
    pair (``0.5 * (1 ∓ cos(π·p))``, whose weights sum identically to unity) when
    adjacent scenes share a phase-correlated carrier channel.

    Parameters
    ----------
    curve : TransitionCurve
        The curve the incoming scene was authored with.
    correlated : bool
        Whether the outgoing and incoming scenes are phase-correlated.
        Defaults to ``False``.

    Returns
    -------
    AudibleCurve
        The curve both sides of the boundary schedule.
    """
    base = audible_curve(curve)
    if correlated and base == "raised-cosine":
        return "equal-gain"
    return base


@dataclass(frozen=True)
class _Occurrence:
    """One scheduled occurrence of a scene, mirroring what ``armScene`` schedules."""

    peak: float
    start_s: float
    boundary_s: float
    stop_at_s: float
    fade_in_s: float
    fade_out_s: float
    fade_in: tuple[float, ...]
    fade_out: tuple[float, ...] | None


def _table_at(table: tuple[float, ...], progress: float) -> float:
    """Read a fade table at a fractional progress, as Web Audio interpolates it."""
    steps = len(table) - 1
    position = min(steps, max(0.0, progress * steps))
    lower = math.floor(position)
    upper = min(steps, lower + 1)
    return table[lower] + (table[upper] - table[lower]) * (position - lower)


def _gain_at(occurrence: _Occurrence, moment: float) -> float:
    """Return the gain of one occurrence at ``moment``.

    ``armScene`` writes three phases: the fade-in curve, a hold at 1 until the
    scene's boundary, then either the fade-out curve or a step to 0. They abut
    exactly whenever the entry transition fits inside the scene, which the
    contract enforces — but the 20 ms fade floor can still stretch a fade past a
    shorter scene, so where phases overlap this takes the larger. Overstating a
    gain can only refuse a bed that would have fitted; understating one would
    admit a bed that does not, and only the second is a safety failure.
    """
    if moment < occurrence.start_s or moment > occurrence.stop_at_s:
        return 0.0
    gain = 0.0
    if moment <= occurrence.start_s + occurrence.fade_in_s:
        gain = _table_at(occurrence.fade_in, (moment - occurrence.start_s) / occurrence.fade_in_s)
    if occurrence.start_s + occurrence.fade_in_s <= moment <= occurrence.boundary_s:
        gain = max(gain, 1.0)
    if occurrence.fade_out is not None and moment >= occurrence.boundary_s:
        gain = max(
            gain,
            _table_at(
                occurrence.fade_out, (moment - occurrence.boundary_s) / occurrence.fade_out_s
            ),
        )
    return gain


def _cycle_occurrences(
    carrier: AmbientCarrier, cycle_start_s: float, cycle_index: int = 0
) -> list[_Occurrence]:
    """Build the occurrences one cycle of the carrier schedules, at ``cycle_start_s``."""
    occurrences: list[_Occurrence] = []
    offset_ms = 0
    scenes: list[CarrierScene] = carrier.scenes
    for index, scene in enumerate(scenes):
        start_s = cycle_start_s + offset_ms / 1_000
        offset_ms += scene.duration_ms
        boundary_s = start_s + scene.duration_ms / 1_000
        has_prev = index > 0 or (carrier.loop and cycle_index > 0)
        previous = scenes[(index - 1) % len(scenes)]
        in_correlated = has_prev and scenes_are_correlated(previous.body, scene.body)
        has_next = index + 1 < len(scenes) or carrier.loop
        following = scenes[(index + 1) % len(scenes)]
        out_correlated = has_next and scenes_are_correlated(scene.body, following.body)
        fade_in_s = max(MIN_FADE_S, scene.transition_in_ms / 1_000)
        fade_out_s = max(MIN_FADE_S, following.transition_in_ms / 1_000)
        occurrences.append(
            _Occurrence(
                peak=scene_peak(scene.body),
                start_s=start_s,
                boundary_s=boundary_s,
                stop_at_s=boundary_s + fade_out_s if has_next else boundary_s,
                fade_in_s=fade_in_s,
                fade_out_s=fade_out_s,
                fade_in=tuple(
                    fade_curve_table(
                        boundary_curve(scene.transition_curve, correlated=in_correlated),
                        outgoing=False,
                    )
                ),
                fade_out=(
                    tuple(
                        fade_curve_table(
                            boundary_curve(following.transition_curve, correlated=out_correlated),
                            outgoing=True,
                        )
                    )
                    if has_next
                    else None
                ),
            )
        )
    return occurrences


@dataclass(frozen=True)
class CarrierPeak:
    """Where the carrier's own peak lands, and what is overlapping when it does."""

    #: Worst-case summed sample peak of the carrier alone, per channel.
    linear: float
    #: Earliest offset from the session's audio start at which that peak occurs.
    #: Several knots can reach the same maximum; the first is reported.
    at_seconds: float
    #: How many scene occurrences are audible at that instant.
    overlapping_scenes: int


def carrier_worst_case_peak(carrier: AmbientCarrier) -> CarrierPeak:
    """Return the worst-case summed sample peak of the carrier, over its whole schedule.

    A looping carrier is walked for three cycles so the wrap from the last scene
    into the next cycle's first is surrounded on both sides. Every instant
    evaluated is one a real session actually schedules, so the maximum is the
    true one rather than an inflated one.

    Parameters
    ----------
    carrier : AmbientCarrier
        The declared carrier schedule.

    Returns
    -------
    CarrierPeak
        The peak, when it occurs, and how many scenes are sounding then.
    """
    passes = 3 if carrier.loop else 1
    cycle_s = sum(scene.duration_ms for scene in carrier.scenes) / 1_000
    occurrences: list[_Occurrence] = []
    for cycle in range(passes):
        occurrences.extend(_cycle_occurrences(carrier, cycle * cycle_s, cycle))
    knots: set[float] = set()
    for occurrence in occurrences:
        in_steps = len(occurrence.fade_in) - 1
        for step in range(in_steps + 1):
            knots.add(occurrence.start_s + (step / in_steps) * occurrence.fade_in_s)
        knots.add(occurrence.boundary_s)
        if occurrence.fade_out is not None:
            out_steps = len(occurrence.fade_out) - 1
            for step in range(out_steps + 1):
                knots.add(occurrence.boundary_s + (step / out_steps) * occurrence.fade_out_s)
    linear = 0.0
    at_seconds = 0.0
    overlapping_scenes = 0
    # Sorted so a tie is resolved by the earliest instant rather than by set
    # iteration order, which would make the reported location implementation-defined.
    for moment in sorted(knots):
        total = 0.0
        overlapping = 0
        for occurrence in occurrences:
            gain = _gain_at(occurrence, moment)
            if gain > 0:
                overlapping += 1
            total += occurrence.peak * gain
        if total > linear:
            linear = total
            at_seconds = moment
            overlapping_scenes = overlapping
    return CarrierPeak(linear=linear, at_seconds=at_seconds, overlapping_scenes=overlapping_scenes)


def unqualifiable_scenes(carrier: AmbientCarrier) -> tuple[int, ...]:
    """Return the indices of scenes no bed can be qualified under.

    Indices rather than the identifiers the application uses: a chunk request
    declares a schedule, not a named plan, and a refusal that echoed client-chosen
    labels would be putting caller-supplied text into a server verdict.

    Parameters
    ----------
    carrier : AmbientCarrier
        The declared carrier schedule.

    Returns
    -------
    tuple[int, ...]
        Positions in ``carrier.scenes`` whose body has no probe.
    """
    return tuple(
        index
        for index, scene in enumerate(carrier.scenes)
        if scene.body.type not in BED_QUALIFIABLE_TYPES
    )


def bed_headroom_linear(carrier: AmbientCarrier) -> float:
    """Return the linear amplitude a bed may occupy under this carrier.

    The master gain scales carrier and bed alike — the bed joins at the master,
    upstream of the route — and is bounded to [0, 1], so this ratio is the same at
    every volume and the worst case is unity.

    Parameters
    ----------
    carrier : AmbientCarrier
        The declared carrier schedule.

    Returns
    -------
    float
        Amplitude left under the ceiling, which may be zero or negative.
    """
    return PEAK_SUM_CEILING_LINEAR - carrier_worst_case_peak(carrier).linear


def max_admissible_bed_gain_db(carrier: AmbientCarrier) -> float | None:
    """Return the loudest bed level this carrier admits, or ``None`` when it admits none.

    ``None`` means the carrier alone already reaches the ceiling, so no
    attenuation however deep would fit a bed underneath it.

    Parameters
    ----------
    carrier : AmbientCarrier
        The declared carrier schedule.

    Returns
    -------
    float | None
        Ceiling in decibels, or ``None`` when no bed fits.
    """
    headroom = bed_headroom_linear(carrier)
    if headroom <= 0:
        return None
    return 20 * math.log10(headroom / BED_SAMPLE_PEAK_BOUND)


@dataclass(frozen=True)
class BedAdmission:
    """What the peak policy decided about one request's bed."""

    #: ``admitted`` served at the requested level, ``clamped`` served quieter,
    #: ``refused`` served no bed at all.
    outcome: Literal["admitted", "clamped", "refused"]
    #: Level the bed may play at, or ``None`` when it is refused.
    gain_db: float | None
    #: Stable code for a refusal or a clamp; empty when admitted as asked.
    reason_code: str
    #: Worst-case summed sample peak of the carrier alone.
    carrier_peak_linear: float
    #: Amplitude left under the ceiling for a bed.
    headroom_linear: float


def admit_bed(
    carrier: AmbientCarrier,
    requested_gain_db: float,
    min_gain_db: float = MIN_BED_GAIN_DB,
) -> BedAdmission:
    """Decide whether this carrier leaves room for the requested bed.

    Clamping is preferred to refusing: a bed that is merely too loud becomes a
    quieter bed rather than silence. Refusal is for the cases where no bed can
    play — a scene type with no probe to qualify against, the carrier reaching the
    ceiling on its own, and headroom so thin that the admissible level falls below
    the quietest the configuration language can express.

    Reasons are stable codes, not prose. The application renders the sentence a
    listener sees, and it has the plan to name scenes from; a server that returned
    text here would be inventing a second, divergent wording of the same verdict.

    Parameters
    ----------
    carrier : AmbientCarrier
        The declared carrier schedule.
    requested_gain_db : float
        Level the plan asks for, in decibels of attenuation.
    min_gain_db : float
        Quietest level the configuration language can express.

    Returns
    -------
    BedAdmission
        The verdict, the level to play at, and the figures it was derived from.
    """
    peak = carrier_worst_case_peak(carrier)
    headroom_linear = PEAK_SUM_CEILING_LINEAR - peak.linear
    # Scope before level: a bed under a carrier that cannot be qualified is
    # refused however much headroom is going spare.
    if unqualifiable_scenes(carrier):
        return BedAdmission(
            outcome="refused",
            gain_db=None,
            reason_code="ambient_bed_scene_unqualifiable",
            carrier_peak_linear=peak.linear,
            headroom_linear=headroom_linear,
        )
    ceiling = max_admissible_bed_gain_db(carrier)
    if ceiling is None or ceiling < min_gain_db:
        return BedAdmission(
            outcome="refused",
            gain_db=None,
            reason_code="ambient_bed_no_headroom",
            carrier_peak_linear=peak.linear,
            headroom_linear=headroom_linear,
        )
    if requested_gain_db <= ceiling:
        return BedAdmission(
            outcome="admitted",
            gain_db=requested_gain_db,
            reason_code="",
            carrier_peak_linear=peak.linear,
            headroom_linear=headroom_linear,
        )
    return BedAdmission(
        outcome="clamped",
        gain_db=ceiling,
        reason_code="ambient_bed_clamped",
        carrier_peak_linear=peak.linear,
        headroom_linear=headroom_linear,
    )


@dataclass(frozen=True)
class BedCarrierBalance:
    """Deterministic bed-to-carrier balance solution derived from source crest.

    Mirrors ``fluctara_audio::BedCarrierBalance`` field for field. Neither policy
    modifies ``BED_SAMPLE_PEAK_BOUND`` or weakens the existing ``admit_bed`` gate.
    """

    policy: CarrierBalancePolicy
    requested_ratio_db: float
    achieved_ratio_db: float
    carrier_scale_linear: float
    carrier_gain_db: float
    scaled_carrier_peak_linear: float
    scaled_carrier_rms_dbfs: float
    bed_gain_linear: float
    bed_gain_db: float
    resulting_bed_rms_dbfs: float
    predicted_peak_sum_linear: float
    peak_sum_ceiling_linear: float
    clamped: bool
    authority: str = BED_CARRIER_BALANCE_AUTHORITY

    def document(self) -> dict[str, Any]:
        """Return the balance solution as a JSON-ready contract mapping."""
        return {
            "schema_version": BED_CARRIER_BALANCE_SCHEMA,
            "policy": self.policy,
            "requested_ratio_db": self.requested_ratio_db,
            "achieved_ratio_db": self.achieved_ratio_db,
            "carrier_scale_linear": self.carrier_scale_linear,
            "carrier_gain_db": self.carrier_gain_db,
            "scaled_carrier_peak_linear": self.scaled_carrier_peak_linear,
            "scaled_carrier_rms_dbfs": self.scaled_carrier_rms_dbfs,
            "bed_gain_linear": self.bed_gain_linear,
            "bed_gain_db": self.bed_gain_db,
            "resulting_bed_rms_dbfs": self.resulting_bed_rms_dbfs,
            "predicted_peak_sum_linear": self.predicted_peak_sum_linear,
            "peak_sum_ceiling_linear": self.peak_sum_ceiling_linear,
            "clamped": self.clamped,
            "authority": self.authority,
        }


def solve_bed_carrier_balance(
    *,
    carrier_peak_linear: float,
    bed_reference_rms_linear: float,
    bed_crest_db: float,
    requested_ratio_db: float = REFERENCE_BED_TO_CARRIER_RATIO_DB,
    carrier_crest_linear: float = math.sqrt(2.0),
    peak_sum_ceiling_linear: float = PEAK_SUM_CEILING_LINEAR,
    policy: CarrierBalancePolicy = "derive_carrier_scale",
) -> BedCarrierBalance:
    """Solve carrier scaling and bed gain for a requested bed-to-carrier RMS balance.

    Parameters
    ----------
    carrier_peak_linear : float
        Declared carrier peak amplitude in ``(0, 1]``.
    bed_reference_rms_linear : float
        Source reference RMS in linear units (for example ``0.02`` for granular libraries).
    bed_crest_db : float
        Published source crest factor in decibels, in ``[0, 60]``.
    requested_ratio_db : float
        Target bed-to-carrier RMS balance in ``[-60, 0]`` dB (default ``-13.0``).
    carrier_crest_linear : float
        Carrier peak-to-RMS ratio (``>= 1.0``, default ``sqrt(2)`` for sinusoidal carriers).
    peak_sum_ceiling_linear : float
        Summed peak ceiling in ``(0, 1]`` (default ``PEAK_SUM_CEILING_LINEAR``).
    policy : CarrierBalancePolicy
        ``"derive_carrier_scale"`` attenuates the carrier (never above unity) to hold
        the exact requested ratio; ``"fixed_carrier"`` holds carrier gain at 0 dB and
        clamps the achieved bed ratio to fit the remaining headroom.

    Returns
    -------
    BedCarrierBalance
        Exact carrier scale, bed gain (positive when required for low-RMS granular
        material), achieved ratio, and predicted peak sum.

    Raises
    ------
    ValueError
        If any input is non-finite or out of range, or if ``policy="fixed_carrier"``
        receives a carrier already at or above ``peak_sum_ceiling_linear``.
    """
    if not math.isfinite(carrier_peak_linear) or not 0.0 < carrier_peak_linear <= 1.0:
        raise ValueError("carrier_peak_linear_out_of_range")
    if not math.isfinite(carrier_crest_linear) or carrier_crest_linear < 1.0:
        raise ValueError("carrier_crest_linear_out_of_range")
    if not math.isfinite(bed_reference_rms_linear) or bed_reference_rms_linear <= 0.0:
        raise ValueError("bed_reference_rms_linear_out_of_range")
    if not math.isfinite(bed_crest_db) or not 0.0 <= bed_crest_db <= 60.0:
        raise ValueError("bed_crest_db_out_of_range")
    if (
        not math.isfinite(requested_ratio_db)
        or not MIN_BED_TO_CARRIER_RATIO_DB <= requested_ratio_db <= MAX_BED_TO_CARRIER_RATIO_DB
    ):
        raise ValueError("bed_to_carrier_ratio_db_out_of_range")
    if not math.isfinite(peak_sum_ceiling_linear) or not 0.0 < peak_sum_ceiling_linear <= 1.0:
        raise ValueError("peak_sum_ceiling_linear_out_of_range")

    carrier_rms_linear = carrier_peak_linear / carrier_crest_linear
    bed_crest_linear = 10.0 ** (bed_crest_db / 20.0)
    requested_ratio_linear = 10.0 ** (requested_ratio_db / 20.0)

    if policy == "derive_carrier_scale":
        unscaled_peak_sum = (
            carrier_peak_linear + carrier_rms_linear * requested_ratio_linear * bed_crest_linear
        )
        carrier_scale_linear = min(1.0, peak_sum_ceiling_linear / unscaled_peak_sum)
        achieved_ratio_linear = requested_ratio_linear
        achieved_ratio_db = requested_ratio_db
        clamped = False
    elif policy == "fixed_carrier":
        headroom = peak_sum_ceiling_linear - carrier_peak_linear
        if headroom <= 0.0:
            raise ValueError("carrier_peak_exceeds_ceiling")
        max_bed_rms = headroom / bed_crest_linear
        max_ratio_linear = max_bed_rms / carrier_rms_linear
        if requested_ratio_linear <= max_ratio_linear:
            achieved_ratio_linear = requested_ratio_linear
            achieved_ratio_db = requested_ratio_db
            clamped = False
        else:
            achieved_ratio_linear = max_ratio_linear
            achieved_ratio_db = 20.0 * math.log10(max_ratio_linear)
            clamped = True
        carrier_scale_linear = 1.0
    else:
        raise ValueError("unsupported_carrier_balance_policy")

    scaled_carrier_peak_linear = carrier_scale_linear * carrier_peak_linear
    scaled_carrier_rms_linear = carrier_scale_linear * carrier_rms_linear
    bed_rms_target = scaled_carrier_rms_linear * achieved_ratio_linear
    bed_gain_linear = bed_rms_target / bed_reference_rms_linear
    bed_gain_db = 20.0 * math.log10(bed_gain_linear)
    carrier_gain_db = (
        0.0
        if abs(carrier_scale_linear - 1.0) <= 2.220446049250313e-16
        else 20.0 * math.log10(carrier_scale_linear)
    )
    predicted_peak_sum_linear = scaled_carrier_peak_linear + bed_rms_target * bed_crest_linear

    return BedCarrierBalance(
        policy=policy,
        requested_ratio_db=requested_ratio_db,
        achieved_ratio_db=achieved_ratio_db,
        carrier_scale_linear=carrier_scale_linear,
        carrier_gain_db=carrier_gain_db,
        scaled_carrier_peak_linear=scaled_carrier_peak_linear,
        scaled_carrier_rms_dbfs=20.0 * math.log10(scaled_carrier_rms_linear),
        bed_gain_linear=bed_gain_linear,
        bed_gain_db=bed_gain_db,
        resulting_bed_rms_dbfs=20.0 * math.log10(bed_rms_target),
        predicted_peak_sum_linear=predicted_peak_sum_linear,
        peak_sum_ceiling_linear=peak_sum_ceiling_linear,
        clamped=clamped,
    )


def solve_carrier_plan_balance(
    carrier: AmbientCarrier,
    *,
    bed_reference_rms_linear: float,
    bed_crest_db: float,
    requested_ratio_db: float = REFERENCE_BED_TO_CARRIER_RATIO_DB,
    carrier_crest_linear: float = math.sqrt(2.0),
    peak_sum_ceiling_linear: float = PEAK_SUM_CEILING_LINEAR,
    policy: CarrierBalancePolicy = "derive_carrier_scale",
) -> BedCarrierBalance:
    """Solve bed-to-carrier balance against a declared multi-scene carrier plan.

    Refuses plans containing unqualifiable scenes before computing the worst-case
    carrier peak via :func:`carrier_worst_case_peak`.
    """
    if unqualifiable_scenes(carrier):
        raise ValueError("ambient_bed_scene_unqualifiable")
    peak = carrier_worst_case_peak(carrier)
    return solve_bed_carrier_balance(
        carrier_peak_linear=peak.linear,
        carrier_crest_linear=carrier_crest_linear,
        bed_reference_rms_linear=bed_reference_rms_linear,
        bed_crest_db=bed_crest_db,
        requested_ratio_db=requested_ratio_db,
        peak_sum_ceiling_linear=peak_sum_ceiling_linear,
        policy=policy,
    )
