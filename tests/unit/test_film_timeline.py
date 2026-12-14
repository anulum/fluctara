# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Channel film timeline tests
"""Exact timing, phase and accessibility contracts for channel-film profiles."""

from __future__ import annotations

from math import pi
from typing import Any, cast

import pytest

from fluctara.audiovisual.film_timeline import (
    CaptionCue,
    FilmProfile,
    TimelineError,
    app_trailer_profile,
    captions_as_srt,
    captions_as_transcript,
    coherence_control,
    four_oscillator_profile,
    order_parameter,
    oscillator_frame,
    srt_timestamp,
)


def test_caption_requires_positive_timing_and_text() -> None:
    """Empty, reversed and negative cues never enter an offline package."""

    for start, end, text in ((-1.0, 1.0, "x"), (1.0, 1.0, "x"), (0.0, 1.0, " ")):
        with pytest.raises(TimelineError):
            CaptionCue(start, end, text)


def test_profile_refuses_invalid_identity_timing_and_orientation() -> None:
    """Every profile field that controls delivery is fail-closed."""

    valid = four_oscillator_profile(width=160, height=90, frame_rate=24, duration_s=2.0)
    invalid_overrides = (
        {"slug": ""},
        {"slug": "two words"},
        {"title": ""},
        {"status_label": ""},
        {"width": 63},
        {"height": 63},
        {"frame_rate": 23},
        {"duration_s": 0.0},
        {"vertical": True},
        {"captions": (CaptionCue(0.0, 3.0, "late"),)},
        {"captions": (CaptionCue(0.0, 1.5, "first"), CaptionCue(1.0, 2.0, "overlap"))},
    )
    for override in invalid_overrides:
        with pytest.raises(TimelineError):
            FilmProfile(**(valid.__dict__ | override))


def test_public_profiles_have_exact_shapes_durations_and_labels() -> None:
    """Long-form and short-form objects remain distinct, descriptive packages."""

    film = four_oscillator_profile()
    trailer = app_trailer_profile()
    short = app_trailer_profile(vertical=True)
    assert (film.width, film.height, film.duration_s, film.frame_count) == (
        1920,
        1080,
        180.0,
        5400,
    )
    assert trailer.slug == "what-fluctara-actually-is"
    assert (trailer.width, trailer.height, trailer.duration_s) == (1920, 1080, 60.0)
    assert short.slug == "what-fluctara-actually-is-short"
    assert (short.width, short.height, short.duration_s) == (1080, 1920, 45.0)
    assert film.status_label == "MATHEMATICAL ILLUSTRATION"
    assert trailer.status_label == "APPLICATION DEMONSTRATION"
    for profile in (film, trailer, short):
        assert all(
            current.end_s <= following.start_s
            for current, following in zip(profile.captions, profile.captions[1:], strict=False)
        )


def test_profiles_refuse_sub_two_second_renders() -> None:
    """The builder never creates zero-content packages through public factories."""

    with pytest.raises(TimelineError):
        four_oscillator_profile(duration_s=1.9)
    with pytest.raises(TimelineError):
        app_trailer_profile(duration_s=1.9)


def test_short_verification_profiles_keep_all_cues_within_duration() -> None:
    """A real two-second render still carries edited boundary and non-speech cues."""

    film = four_oscillator_profile(width=160, height=90, frame_rate=24, duration_s=2.0)
    trailer = app_trailer_profile(duration_s=2.0)
    assert all(0 <= cue.start_s < cue.end_s <= 2.0 for cue in film.captions)
    assert all(0 <= cue.start_s < cue.end_s <= 2.0 for cue in trailer.captions)
    assert any("not EEG" in cue.text for cue in film.captions)
    assert any("Prebuilt programmes" in cue.text for cue in trailer.captions)


def test_coherence_control_covers_hold_ease_and_resolved_sections() -> None:
    """The control is fixed at both ends and monotonic through the eased middle."""

    assert coherence_control(0.0, 100.0) == 0.12
    assert coherence_control(20.0, 100.0) == 0.12
    middle = coherence_control(51.0, 100.0)
    assert 0.12 < middle < 0.92
    assert coherence_control(82.0, 100.0) == 0.92
    assert coherence_control(100.0, 100.0) == 0.92
    with pytest.raises(TimelineError):
        coherence_control(-0.1, 100.0)
    with pytest.raises(TimelineError):
        coherence_control(100.1, 100.0)


def test_order_parameter_has_exact_aligned_and_cancelled_limits() -> None:
    """The displayed value is the formal mean phase-vector magnitude."""

    assert order_parameter((0.0, 0.0, 0.0, 0.0)) == pytest.approx(1.0)
    assert order_parameter((0.0, pi / 2, pi, 3 * pi / 2)) == pytest.approx(0.0, abs=1e-15)
    with pytest.raises(TimelineError):
        order_parameter(())


def test_oscillator_frame_is_recomputed_from_its_four_phases() -> None:
    """Frame state never substitutes the editorial control for measured R."""

    profile = four_oscillator_profile(width=160, height=90, frame_rate=24, duration_s=2.0)
    first = oscillator_frame(0, profile)
    last = oscillator_frame(profile.frame_count - 1, profile)
    assert first.order_parameter == pytest.approx(order_parameter(first.phases))
    assert last.order_parameter == pytest.approx(order_parameter(last.phases))
    assert last.coherence_control > first.coherence_control
    with pytest.raises(TimelineError):
        oscillator_frame(-1, profile)
    with pytest.raises(TimelineError):
        oscillator_frame(profile.frame_count, profile)


def test_srt_and_transcript_are_clock_free_and_boundary_complete() -> None:
    """Edited companion text carries timing, status, sound and platform limits."""

    profile = four_oscillator_profile(width=160, height=90, frame_rate=24, duration_s=2.0)
    srt = captions_as_srt(profile)
    transcript = captions_as_transcript(profile)
    assert srt.startswith("1\n00:00:00,000 -->")
    assert "[Soft generated tone]" in srt
    assert profile.status_label in transcript
    assert "Platform note:" in transcript
    assert srt_timestamp(3_661.234) == "01:01:01,234"
    with pytest.raises(TimelineError):
        srt_timestamp(-0.001)


def test_strict_finite_and_boolean_timeline_contracts() -> None:
    """Refuse booleans, non-integers, non-finite floats and malformed cues across timeline APIs."""
    for bad_cue in (
        (float("nan"), 1.0, "cue"),
        (0.0, float("nan"), "cue"),
        (0.0, float("inf"), "cue"),
        (False, True, "cue"),
        (cast(Any, "0"), 1.0, "cue"),
        (0.0, 1.0, cast(Any, 123)),
    ):
        with pytest.raises(TimelineError):
            CaptionCue(*bad_cue)

    valid = four_oscillator_profile(width=160, height=90, frame_rate=24, duration_s=2.0)
    strict_overrides: tuple[dict[str, Any], ...] = (
        {"slug": 123},
        {"title": 123},
        {"status_label": 123},
        {"width": True},
        {"width": 160.0},
        {"height": 90.0},
        {"frame_rate": 30.0},
        {"frame_rate": True},
        {"duration_s": float("nan")},
        {"duration_s": float("inf")},
        {"duration_s": True},
        {"vertical": 0},
        {"captions": list(valid.captions)},
        {"captions": ("not-a-cue",)},
    )
    for override in strict_overrides:
        with pytest.raises(TimelineError):
            FilmProfile(**(valid.__dict__ | override))

    for bad_duration in (float("nan"), float("inf"), True):
        with pytest.raises(TimelineError):
            four_oscillator_profile(duration_s=bad_duration)
        with pytest.raises(TimelineError):
            app_trailer_profile(duration_s=bad_duration)
    with pytest.raises(TimelineError):
        app_trailer_profile(vertical=cast(Any, 1))

    for bad_control in (
        (float("nan"), 100.0),
        (10.0, float("nan")),
        (0.0, 0.0),
        (0.0, -5.0),
        (True, 100.0),
    ):
        with pytest.raises(TimelineError):
            coherence_control(*bad_control)

    for bad_phases in ((float("nan"), 0.0, 0.0, 0.0), (float("inf"),), (True, 0.0)):
        with pytest.raises(TimelineError):
            order_parameter(bad_phases)

    with pytest.raises(TimelineError):
        oscillator_frame(True, valid)
    with pytest.raises(TimelineError):
        oscillator_frame(cast(Any, 0.0), valid)

    for bad_ts in (float("nan"), float("inf"), True):
        with pytest.raises(TimelineError):
            srt_timestamp(bad_ts)
