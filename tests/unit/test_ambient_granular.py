# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Granular render tests
"""Hold the granular render to the four properties everything downstream needs.

The squared window must tile exactly, or the bed breathes at the grain rate and
a listener hears the machinery. A span rendered whole must equal the same span
rendered in ragged pieces, or bounded streaming and bit-exact seek stop working
and `pcm_sha256` stops being a function of the request. No grain may cross from
one recording into the next, or two unrelated places are spliced together at
full level. And the material's level must survive, or every library would need
its own compensating gain.

Each is checked as a measurement rather than asserted, and the tiling identity
is checked at exact equality because it is exact: it is a trigonometric identity,
not an approximation that happens to be close.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio.ambient_grains import GrainClip, GrainLibrary
from fluctara.audio.ambient_granular import (
    ROUGHNESS_BAND_HZ,
    GrainSchedule,
    GranularError,
    active_grains,
    admissible_offsets,
    grain_reads,
    grain_window,
    render_grains,
    schedule_for,
)

RATE = 48_000


def library(*lengths: int, seed: int = 5, correlated: bool = False) -> GrainLibrary:
    """Return a library of noise clips of the given lengths.

    Parameters
    ----------
    lengths:
        Frame count of each clip, in payload order.
    seed:
        Generator seed for the material.
    correlated:
        Low-pass the material so successive samples are related, as a field
        recording's are. White noise is perfectly incoherent at every lag, which
        is the assumption the overlap identity is built on, so a test using it
        cannot fail for violating that assumption — and real recordings do
        violate it. Any test about what a listener hears must pass this.

    Returns
    -------
    GrainLibrary
        A library assembled directly, so a test can hold material the builder
        would refuse — a clip too short to supply a grain, for instance.
    """
    rng = np.random.default_rng(seed)
    drawn = rng.uniform(-0.2, 0.2, int(sum(lengths)))
    if correlated:
        weights = np.hanning(129)
        drawn = np.convolve(drawn, weights / weights.sum(), mode="same") * 8.0
    samples = drawn.astype(np.float32)
    clips: list[GrainClip] = []
    start = 0
    for index, length in enumerate(lengths):
        clips.append(
            GrainClip(
                clip_id=f"{index:03d}",
                source_name=f"clip {index}",
                start_frame=start,
                frame_count=length,
                peak=float(np.max(np.abs(samples[start : start + length]))),
            )
        )
        start += length
    return GrainLibrary(
        library_id="rain",
        library_version="2026.09.07",
        sample_rate_hz=RATE,
        samples_sha256="0" * 64,
        clips=tuple(clips),
        samples=samples,
    )


def marked_library(*values: float, length: int = 4_000) -> GrainLibrary:
    """Return a library whose clips are each one constant value.

    Parameters
    ----------
    values:
        The constant carried by each clip.
    length:
        Frames per clip.

    Returns
    -------
    GrainLibrary
        Material in which a grain's origin is readable from its samples.
    """
    samples = np.concatenate([np.full(length, value, dtype=np.float32) for value in values]).astype(
        np.float32
    )
    clips = tuple(
        GrainClip(
            clip_id=f"{index:03d}",
            source_name=f"clip {index}",
            start_frame=index * length,
            frame_count=length,
            peak=abs(value),
        )
        for index, value in enumerate(values)
    )
    return GrainLibrary(
        library_id="marked",
        library_version="2026.09.07",
        sample_rate_hz=RATE,
        samples_sha256="0" * 64,
        clips=clips,
        samples=samples,
    )


@pytest.mark.parametrize("overlap", [2, 3, 4, 8, 16])
def test_the_squared_window_tiles_exactly(overlap: int) -> None:
    """Overlapping grains carry constant power, so the bed cannot breathe."""
    schedule = GrainSchedule(grain_frames=240 * overlap, overlap=overlap)
    window = grain_window(schedule.grain_frames)

    tiled = np.zeros(schedule.grain_frames)
    for step in range(overlap):
        tiled += np.square(np.roll(window, step * schedule.hop_frames))

    np.testing.assert_allclose(tiled, overlap / 2.0, rtol=0.0, atol=1e-12)


def test_a_span_renders_the_same_whole_or_in_ragged_pieces() -> None:
    """Bounded streaming and bit-exact seek both rest on this equality."""
    material = library(200_000, 150_000)
    schedule = schedule_for(RATE, 0.25, 4)
    start = 1_000_000_007

    whole = render_grains(material, schedule, 99, start, 60_000)
    pieces = np.concatenate(
        [
            render_grains(material, schedule, 99, start + offset, count)
            for offset, count in [(0, 7_331), (7_331, 1), (7_332, 40_000), (47_332, 12_668)]
        ]
    )

    assert float(np.max(np.abs(whole - pieces))) == 0.0


def test_the_same_seed_gives_the_same_audio_and_a_different_seed_does_not() -> None:
    """A source's identity is its seed; two sources of one texture must differ."""
    material = library(120_000, 90_000)
    schedule = schedule_for(RATE, 0.2, 4)

    first = render_grains(material, schedule, 11, 0, 48_000)
    again = render_grains(material, schedule, 11, 0, 48_000)
    other = render_grains(material, schedule, 12, 0, 48_000)

    np.testing.assert_array_equal(first, again)
    assert not np.array_equal(first, other)


def test_no_grain_crosses_from_one_recording_into_the_next() -> None:
    """A grain is a fragment of one recording, never a splice of two."""
    material = library(120_000, 90_000, 60_000)
    schedule = schedule_for(RATE, 0.5, 4)
    grains = active_grains(schedule, 0, 10 * RATE)

    reads = grain_reads(material, schedule, 4, grains)

    bounds = [(clip.start_frame, clip.start_frame + clip.frame_count) for clip in material.clips]
    for read in reads.tolist():
        containing = [low for low, high in bounds if low <= read < high]
        assert len(containing) == 1
        low = containing[0]
        high = next(end for begin, end in bounds if begin == low)
        assert read + schedule.grain_frames <= high


def test_a_clip_too_short_for_a_grain_is_never_read() -> None:
    """Short material is skipped rather than read across its own end."""
    material = library(120_000, 1_000)
    schedule = schedule_for(RATE, 0.5, 4)

    counts = admissible_offsets(material, schedule.grain_frames)
    reads = grain_reads(material, schedule, 8, active_grains(schedule, 0, 5 * RATE))

    assert counts.tolist() == [120_000 - schedule.grain_frames + 1, 0]
    assert int(reads.max()) < 120_000


def test_a_library_with_no_clip_long_enough_is_refused() -> None:
    """A grain longer than every recording cannot be cut from any of them."""
    material = library(1_000, 2_000)
    schedule = schedule_for(RATE, 1.0, 4)

    with pytest.raises(GranularError, match="no clip is long enough"):
        render_grains(material, schedule, 1, 0, 4_800)


def test_the_material_level_survives_the_render() -> None:
    """Power-complementary overlap means no library needs a compensating gain."""
    material = library(400_000, seed=21)
    reference = float(np.sqrt(np.mean(np.square(material.samples, dtype=np.float64))))

    for overlap in (2, 4, 8):
        rendered = render_grains(material, schedule_for(RATE, 0.25, overlap), 3, 0, 20 * RATE)
        level = float(np.sqrt(np.mean(np.square(rendered, dtype=np.float64))))
        assert level == pytest.approx(reference, rel=0.05)


def test_grains_are_drawn_from_across_the_whole_library() -> None:
    """Weighting by admissible offsets samples material evenly, not clip by clip."""
    length = 200_000
    material = marked_library(0.1, 0.2, 0.3, length=length)
    schedule = schedule_for(RATE, 0.1, 4)
    grains = active_grains(schedule, 0, 120 * RATE)

    reads = grain_reads(material, schedule, 77, grains)
    chosen = np.array([read // length for read in reads.tolist()])

    assert set(chosen.tolist()) == {0, 1, 2}
    for clip in range(3):
        assert abs(float(np.mean(chosen == clip)) - 1 / 3) < 0.02


def test_the_bed_does_not_breathe_at_the_grain_rate() -> None:
    """The envelope of a long render carries no peak where the machinery would show.

    Constant power across the overlap is a statement about the window; whether a
    listener hears the grain rate is a statement about the output. This measures
    the second: the short-term level series of a long render is transformed, and
    the bin at the hop period is required to be ordinary rather than a spike.

    The material is deliberately correlated. An earlier version of this test used
    white noise, which is perfectly incoherent at every lag and therefore cannot
    violate the assumption the overlap identity rests on; a guard whose fixture
    satisfies the assumption by construction tests the fixture, not the code.
    Correlated material is what a field recording is, and the schedule is outside
    `ROUGHNESS_BAND_HZ`, which is where a bed should sit whatever the material.
    """
    material = library(600_000, seed=33, correlated=True)
    schedule = schedule_for(RATE, 0.8, 8)
    step = schedule.hop_frames // 8

    rendered = render_grains(material, schedule, 5, 0, 120 * schedule.grain_frames)
    windows = rendered[: (rendered.size // step) * step].reshape(-1, step)
    envelope = np.sqrt(np.mean(np.square(windows, dtype=np.float64), axis=1))
    spectrum = np.abs(np.fft.rfft(envelope - envelope.mean()))

    grain_bin = envelope.size // 8
    assert spectrum[grain_bin] < 4.0 * float(np.median(spectrum[1:]))


def test_coherent_material_ripples_at_the_grain_rate() -> None:
    """The overlap preserves power, not amplitude, so a library must be broadband.

    Grains cut from unrelated places are incoherent and their powers add, which is
    what the sine window is chosen for. Material that is coherent across the whole
    library — a constant, or a tone far below the hop rate — instead has its
    amplitudes added, and those do ripple at the grain rate by a factor the
    geometric sum of the window phases predicts exactly. This is the boundary of
    the method, checked rather than assumed, and the reason field recordings
    rather than synthesised tones belong in a library.
    """
    overlap = 4
    material = marked_library(0.25, length=200_000)
    schedule = schedule_for(RATE, 0.1, overlap)

    rendered = render_grains(material, schedule, 2, 5_000, 20_000)

    predicted = 0.25 * np.sqrt(2.0 / overlap) * abs(2.0 / (1.0 - np.exp(-1j * np.pi / overlap)))
    assert float(np.ptp(rendered)) > 1e-4
    assert float(np.max(np.abs(rendered))) <= predicted + 1e-6


@pytest.mark.parametrize(
    ("grain_frames", "overlap", "message"),
    [
        (1_000, 1, "overlap is outside"),
        (1_000, 17, "overlap is outside"),
        (0, 4, "at least one frame"),
        (999, 4, "whole number of hops"),
    ],
)
def test_a_schedule_that_cannot_tile_is_refused(
    grain_frames: int, overlap: int, message: str
) -> None:
    """A schedule is rejected where it is built, not where it renders wrongly."""
    with pytest.raises(GranularError, match=message):
        GrainSchedule(grain_frames=grain_frames, overlap=overlap)


@pytest.mark.parametrize(
    ("rate", "seconds", "overlap", "message"),
    [
        (0, 0.25, 4, "sample rate must be positive"),
        (RATE, 0.001, 4, "grain length is outside"),
        (RATE, 20.0, 4, "grain length is outside"),
        (RATE, 0.25, 1, "overlap is outside"),
    ],
)
def test_a_schedule_outside_the_audible_bounds_is_refused(
    rate: int, seconds: float, overlap: int, message: str
) -> None:
    """Grains shorter than an envelope and longer than a quotation are refused."""
    with pytest.raises(GranularError, match=message):
        schedule_for(rate, seconds, overlap)


def test_a_schedule_rounds_the_grain_up_to_a_whole_number_of_hops() -> None:
    """A requested duration becomes the nearest schedule that tiles."""
    schedule = schedule_for(RATE, 0.1, 3)

    assert schedule.grain_frames == 4_800
    assert schedule.hop_frames == 1_600


@pytest.mark.parametrize(
    ("start_frame", "frame_count", "message"),
    [(-1, 10, "non-negative"), (0, 0, "at least one frame")],
)
def test_a_span_that_cannot_be_rendered_is_refused(
    start_frame: int, frame_count: int, message: str
) -> None:
    """The span is checked before any grain is placed or any material read."""
    schedule = schedule_for(RATE, 0.25, 4)

    with pytest.raises(GranularError, match=message):
        active_grains(schedule, start_frame, frame_count)


def test_the_first_span_of_a_session_has_fewer_grains_covering_it() -> None:
    """Grain numbers start at zero, so the opening of a session is not padded."""
    schedule = GrainSchedule(grain_frames=400, overlap=4)

    assert active_grains(schedule, 0, 1) == range(0, 1)
    assert active_grains(schedule, 400, 1) == range(1, 5)


def test_a_render_returns_single_precision_samples() -> None:
    """The transport carries float32; the render hands it exactly that."""
    rendered: npt.NDArray[np.float32] = render_grains(
        library(80_000), schedule_for(RATE, 0.25, 4), 1, 0, 4_800
    )

    assert rendered.dtype == np.float32
    assert rendered.shape == (4_800,)


def test_the_grain_rate_is_reported_so_a_schedule_can_be_checked() -> None:
    """A schedule's grain rate is a number, not a thing to be inferred afterwards."""
    schedule = schedule_for(RATE, 0.8, 8)

    rate = schedule.grain_rate_hz(RATE)

    assert rate == pytest.approx(10.0)
    assert rate < ROUGHNESS_BAND_HZ[0]


def test_a_grain_rate_needs_a_sample_rate() -> None:
    """A rate in hertz is meaningless without the rate the render runs at."""
    with pytest.raises(GranularError, match="sample rate must be positive"):
        schedule_for(RATE, 0.8, 8).grain_rate_hz(0)


def extent(samples: npt.NDArray[np.float32], row: dict[str, int]) -> npt.NDArray[np.float32]:
    """Return the slice of the material one clip row describes.

    Parameters
    ----------
    samples:
        The whole material.
    row:
        A clip row from the parity fixture.

    Returns
    -------
    numpy.ndarray
        That clip's frames.
    """
    return samples[row["start_frame"] : row["start_frame"] + row["frame_count"]]


def test_the_parity_fixture_matches_this_implementation() -> None:
    """One artefact pins Python and Rust to the same samples.

    `fluctara-rs` renders the same three cases from the same fixture and asserts
    the same bit patterns. Storing bit patterns rather than decimal text is
    deliberate: parity is exact or it is not parity, and a decimal round trip
    would hide the last bits where a differing accumulation order shows up.
    """
    fixture = Path(__file__).resolve().parents[1] / "fixtures/ambient_granular_parity_v1.json"
    document = json.loads(fixture.read_text())
    samples = np.array(document["samples_f32_bits"], dtype=np.uint32).view(np.float32)
    clips = tuple(
        GrainClip(
            clip_id=f"{index:03d}",
            source_name=f"clip {index}",
            start_frame=row["start_frame"],
            frame_count=row["frame_count"],
            peak=float(np.max(np.abs(extent(samples, row)))),
        )
        for index, row in enumerate(document["clips"])
    )
    material = GrainLibrary(
        library_id="parity",
        library_version="1",
        sample_rate_hz=document["sample_rate_hz"],
        samples_sha256="0" * 64,
        clips=clips,
        samples=samples,
    )

    for case in document["cases"]:
        rendered = render_grains(
            material,
            GrainSchedule(grain_frames=case["grain_frames"], overlap=case["overlap"]),
            case["seed"],
            case["start_frame"],
            case["frame_count"],
        )
        expected = np.array(case["expected_f32_bits"], dtype=np.uint32).view(np.float32)
        np.testing.assert_array_equal(rendered, expected)
