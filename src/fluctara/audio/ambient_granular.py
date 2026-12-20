# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stateless granular render of recorded ambient material
"""Build ambience out of real recordings without ever repeating and without state.

The procedural generator this replaces was a weighted sum of value noise at three
lattice rates. It never repeated, which was proved, and it never sounded like
rain, which was heard. Timbre is not derivable; it has to come from a recording.

Granular synthesis takes it from one. The output is a continuous overlap of short
fragments — grains — each cut from a different place in a library of field
recordings. Because the fragments are real, the result carries real droplets,
real crackle and real bird calls. Because *which* fragment is cut, and from
where, is a pure function of the seed and the grain number, the result stays
exactly as reproducible as the noise sum it replaces.

**How a frame knows which grains it belongs to.** Grains are laid on a fixed
lattice: grain `k` starts at `k · hop`, every grain is `grain_frames` long, and
`hop = grain_frames / overlap`. The grains covering an output frame are therefore
an arithmetic range computed from that frame alone — no scan from the beginning
of the session, no carried state, and frame two billion costs what frame zero
costs. This is the property everything downstream rests on, and it is why the
lattice is fixed rather than jittered.

**Why the window is a sine.** Grains cut from unrelated places in a recording are
mutually incoherent, so their *powers* add, not their amplitudes. The right
condition is therefore that the squared window tiles to a constant, and for
`w(x) = sin(πx)` it does exactly: `Σ_k sin²(π(x − k/D)) = D/2` for every integer
`D ≥ 2` and every `x`, since the cosine terms of the double-angle expansion sum
to zero over a full cycle. Scaling by `√(2/D)` therefore leaves the material's
level untouched, and there is no residual ripple at the grain rate — which is
what a listener would hear as breathing, and the single most common defect in a
granular bed.

Boundaries. This module reads a library and returns samples. It does not decide
which library a source uses, does not enforce a use window, and does not judge
whether the result sounds like the thing it is named after — the last of which is
a question only a listener answers, and the reason 1.0.0 was withdrawn from
production use.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

import numpy as np
import numpy.typing as npt

from fluctara.audio.ambient_draw import hash_unit_series
from fluctara.audio.ambient_grains import GrainLibrary

#: Lane on which a grain's clip is drawn.
CLIP_LANE: Final = 0

#: Lane on which a grain's read offset within that clip is drawn.
OFFSET_LANE: Final = 1

#: Shortest grain, in seconds.
#:
#: Below roughly twenty milliseconds the grain rate enters the audible band and
#: the window itself becomes a tone rather than an envelope.
MIN_GRAIN_SECONDS: Final = 0.02

#: Longest grain, in seconds.
#:
#: A grain is a verbatim fragment of a recording, so a long grain is a long
#: literal quotation; past a few seconds the listener hears the source material
#: rather than a texture made from it.
MAX_GRAIN_SECONDS: Final = 8.0

#: Fewest simultaneous grains.
#:
#: Two is where the squared-window identity begins to hold; one grain at a time
#: is not an overlap and would leave a gap at every grain boundary.
MIN_OVERLAP: Final = 2

#: Most simultaneous grains, bounding the work one output frame can cost.
MAX_OVERLAP: Final = 16

#: Modulation rates a listener hears as roughness rather than as movement, in Hz.
#:
#: Standard psychoacoustics, not a measurement made here: amplitude modulation
#: below roughly 15 Hz is heard as movement, which a bed wants, and between 15
#: and 70 Hz as roughness or buzz, which no bed wants.
#:
#: The grain rate — one over the hop — is the rate at which any residual
#: coherence between overlapping grains would show up. The squared window tiles
#: exactly, so *perfectly* incoherent material carries no such modulation at all,
#: and real recordings are only approximately incoherent at short lags.
#:
#: Nothing here is enforced and no residue has been demonstrated. A rain library
#: was measured across eight schedules and seven seeds on 2026-09-07: the ratio
#: of the envelope spectrum at the grain rate to its own median ran from 0.97 to
#: 2.08 in the mean, with standard deviations between 0.33 and 0.98 — differences
#: well inside the spread, so the measurement supports no claim either way.
#: `grain_rate_hz` exists so a schedule can be placed against the band knowingly
#: rather than by accident.
ROUGHNESS_BAND_HZ: Final = (15.0, 70.0)


class GranularError(Exception):
    """A granular render that may not be performed, stated without native detail."""


@dataclass(frozen=True)
class GrainSchedule:
    """How long grains are and how many sound at once.

    Attributes
    ----------
    grain_frames : int
        Length of every grain. Divisible by `overlap`, so the hop is exact and
        the squared window tiles without a remainder.
    overlap : int
        How many grains sound simultaneously. Higher values smooth the texture
        and dilute individual events; lower values keep events intact and let
        the material's own rhythm show.
    """

    grain_frames: int
    overlap: int

    def __post_init__(self) -> None:
        """Reject a schedule that cannot tile.

        Raises
        ------
        GranularError
            If the overlap is outside its bounds, the grain is not positive, or
            the grain length is not a whole number of hops.
        """
        if not MIN_OVERLAP <= self.overlap <= MAX_OVERLAP:
            raise GranularError("overlap is outside the permitted range")
        if self.grain_frames < 1:
            raise GranularError("grain length must be at least one frame")
        if self.grain_frames % self.overlap != 0:
            raise GranularError("grain length is not a whole number of hops")

    @property
    def hop_frames(self) -> int:
        """Return the distance between consecutive grain onsets.

        Returns
        -------
        int
            `grain_frames` divided by `overlap`, exactly.
        """
        return self.grain_frames // self.overlap

    def grain_rate_hz(self, sample_rate_hz: int) -> float:
        """Return how often a grain starts, in hertz.

        Parameters
        ----------
        sample_rate_hz : int
            Rate the render will run at.

        Returns
        -------
        float
            One over the hop, in seconds. Compare it against
            `ROUGHNESS_BAND_HZ` before choosing a schedule: a rate inside that
            band turns any residual coherence between overlapping grains into
            audible buzz, and the material decides how much residue there is.

        Raises
        ------
        GranularError
            If the rate is not positive.
        """
        if sample_rate_hz < 1:
            raise GranularError("sample rate must be positive")
        return sample_rate_hz / self.hop_frames


def schedule_for(sample_rate_hz: int, grain_seconds: float, overlap: int) -> GrainSchedule:
    """Build a schedule from a duration, rounding the grain up to a whole hop.

    Parameters
    ----------
    sample_rate_hz : int
        Rate the render will run at.
    grain_seconds : float
        Desired grain length.
    overlap : int
        How many grains should sound at once.

    Returns
    -------
    GrainSchedule
        A schedule whose grain length is the smallest multiple of the hop at or
        above the requested duration.

    Raises
    ------
    GranularError
        If the rate is not positive or the duration is outside its bounds.
    """
    if sample_rate_hz < 1:
        raise GranularError("sample rate must be positive")
    if not MIN_GRAIN_SECONDS <= grain_seconds <= MAX_GRAIN_SECONDS:
        raise GranularError("grain length is outside the permitted range")
    if not MIN_OVERLAP <= overlap <= MAX_OVERLAP:
        raise GranularError("overlap is outside the permitted range")
    requested = max(1, int(round(grain_seconds * sample_rate_hz)))
    hop = max(1, -(-requested // overlap))
    return GrainSchedule(grain_frames=hop * overlap, overlap=overlap)


def grain_window(grain_frames: int) -> npt.NDArray[np.float64]:
    """Return the amplitude envelope applied to every grain.

    Parameters
    ----------
    grain_frames : int
        Grain length.

    Returns
    -------
    npt.NDArray[np.float64]
        `sin(π (p + ½) / L)` for `p` in `[0, L)`. The half-frame offset keeps the
        envelope symmetric and away from zero at both ends, so no sample of a
        grain is wasted, and it is what makes the squared-window sum exact at
        every output frame rather than only away from the boundaries.
    """
    positions = np.arange(grain_frames, dtype=np.float64)
    return np.sin(np.pi * (positions + 0.5) / grain_frames)


def active_grains(schedule: GrainSchedule, start_frame: int, frame_count: int) -> range:
    """Return the grain numbers that reach into a span.

    Parameters
    ----------
    schedule : GrainSchedule
        The grain lattice.
    start_frame : int
        First frame of the span, absolute within the session.
    frame_count : int
        Number of frames in the span.

    Returns
    -------
    range
        Every grain number whose extent intersects the span, computed from the
        span alone. Grain numbers start at zero, so a span at the very beginning
        of a session simply has fewer grains covering it.

    Raises
    ------
    GranularError
        If the span is not renderable.
    """
    if start_frame < 0:
        raise GranularError("start_frame must be non-negative")
    if frame_count < 1:
        raise GranularError("frame_count must be at least one frame")
    hop = schedule.hop_frames
    first = max(0, (start_frame - schedule.grain_frames) // hop + 1)
    last = (start_frame + frame_count - 1) // hop
    return range(first, last + 1)


def admissible_offsets(library: GrainLibrary, grain_frames: int) -> npt.NDArray[np.int64]:
    """Return how many distinct grains each clip can supply.

    Parameters
    ----------
    library : GrainLibrary
        The material.
    grain_frames : int
        Grain length.

    Returns
    -------
    npt.NDArray[np.int64]
        One count per clip: the number of read offsets at which a whole grain
        fits inside that clip. Clips shorter than a grain contribute nothing
        rather than being read across their boundary into the next clip's
        recording, which would splice two unrelated places together.

    Raises
    ------
    GranularError
        If no clip in the library is long enough to supply a grain.
    """
    counts = np.array(
        [max(0, clip.frame_count - grain_frames + 1) for clip in library.clips], dtype=np.int64
    )
    if int(counts.sum()) < 1:
        raise GranularError("no clip is long enough for a grain of this length")
    return counts


def grain_reads(
    library: GrainLibrary, schedule: GrainSchedule, seed: int, grains: range
) -> npt.NDArray[np.int64]:
    """Return the frame each grain starts reading the library at.

    Two draws are made per grain, on separate lanes so they are uncorrelated:
    which clip, weighted by how many distinct grains that clip can supply, and
    where within it. Weighting by admissible offsets rather than by clip count
    means the material is sampled evenly across its length — a two-minute
    recording contributes twice as many grains as a one-minute one, which is
    what a listener expects from a library described as that material.

    Parameters
    ----------
    library : GrainLibrary
        The material.
    schedule : GrainSchedule
        Grain length and overlap.
    seed : int
        Source seed.
    grains : range
        The grain numbers to place, as returned by `active_grains`.

    Returns
    -------
    npt.NDArray[np.int64]
        One read offset per grain, each far enough inside its clip that the
        whole grain fits: no grain ever crosses from one recording into the
        next, which would splice two unrelated places together at full level.

    Notes
    -----
    ``GranularError`` — If the library cannot supply grains of this length.
    """
    counts = admissible_offsets(library, schedule.grain_frames)
    cumulative = np.cumsum(counts)
    numbers = np.arange(grains.start, grains.stop, dtype=np.uint64)
    chosen = np.searchsorted(
        cumulative, hash_unit_series(seed, numbers, CLIP_LANE) * int(cumulative[-1]), side="right"
    )
    within = np.floor(hash_unit_series(seed, numbers, OFFSET_LANE) * counts[chosen]).astype(
        np.int64
    )
    starts = np.array([clip.start_frame for clip in library.clips], dtype=np.int64)
    return np.asarray(starts[chosen] + within, dtype=np.int64)


def render_grains(
    library: GrainLibrary,
    schedule: GrainSchedule,
    seed: int,
    start_frame: int,
    frame_count: int,
) -> npt.NDArray[np.float32]:
    """Render a span of ambience from a library, as a function of seed and frame.

    Parameters
    ----------
    library : GrainLibrary
        The material to draw grains from.
    schedule : GrainSchedule
        Grain length and overlap.
    seed : int
        Source seed, which together with the library digest identifies the audio.
    start_frame : int
        First frame of the span, absolute within the session.
    frame_count : int
        Number of frames to render.

    Returns
    -------
    npt.NDArray[np.float32]
        Mono float32 samples. Rendering a span whole and rendering it in pieces
        give identical samples, because every grain's identity and position come
        from its own number and nothing else.

    Notes
    -----
    ``GranularError`` — If the span is not renderable or the library cannot supply
    grains of this length.
    """
    grains = active_grains(schedule, start_frame, frame_count)
    read_starts = grain_reads(library, schedule, seed, grains)
    window = grain_window(schedule.grain_frames)
    samples = library.samples
    rendered = np.zeros(frame_count, dtype=np.float64)
    for index, number in enumerate(grains):
        onset = number * schedule.hop_frames
        low = max(start_frame, onset)
        high = min(start_frame + frame_count, onset + schedule.grain_frames)
        first = low - onset
        last = high - onset
        read = int(read_starts[index])
        rendered[low - start_frame : high - start_frame] += (
            window[first:last] * samples[read + first : read + last]
        )
    rendered *= np.sqrt(2.0 / schedule.overlap)
    return rendered.astype(np.float32)
