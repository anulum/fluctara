# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Full-length release builder tests
"""That a sold file describes the session it claims to be, and is reproducible.

These files are what a buyer receives. Two properties matter more than anything
else about them: the description inside the file has to be true, and two builds
of the same programme have to produce the same bytes — delivery is addressed by
digest, so a render that varied between runs would give one session a new
identity every time it was built.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from tools.build_offer_releases import (
    BIT_DEPTH,
    RELEASE_DATE,
    SAMPLE_RATE,
    ReleaseError,
    identity_of,
    load_offers,
    resolve,
    tags_for,
)

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg is required to encode a release"
)

ROOT = Path(__file__).resolve().parents[2]


def one_offer() -> dict[str, object]:
    """Return a single offer to exercise the builder with."""

    return next(offer for offer in load_offers() if offer["slug"] == "instant-calm")


# --- the file has to describe the session it is -------------------------------


def test_the_headline_numbers_are_the_main_phase_not_the_opening() -> None:
    """An offer advertises its main phase, so that is what the tags carry."""

    session = resolve(one_offer())
    assert session.main_phase_name == "Stabilization"
    assert session.main_phase_starts_at_minute > 0
    assert session.beat_hz == 10.0
    assert session.minutes == 10


def test_an_offer_that_has_drifted_from_its_template_is_refused() -> None:
    """A catalogue that disagrees with the engine cannot be pressed into a file."""

    for field, value in (("beat_hz", 9.0), ("carrier_hz", 400.0), ("minutes", 11)):
        drifted = dict(one_offer())
        drifted[field] = value
        with pytest.raises(ReleaseError):
            resolve(drifted)


def test_an_offer_with_no_matching_template_is_refused() -> None:
    unknown = dict(one_offer())
    unknown["name"] = "No Such Programme"
    with pytest.raises(ReleaseError, match="expected one template"):
        resolve(unknown)


def test_the_tags_carry_the_whole_length_not_the_measured_window() -> None:
    """The duration in the file is the session's, not the sixty seconds read back."""

    session = resolve(one_offer())
    tags = tags_for(session)
    assert tags.duration_minutes == session.minutes
    assert tags.title == session.name
    assert tags.release_date == RELEASE_DATE


def test_every_delivered_file_states_the_boundary_and_the_licence() -> None:
    """A file travels away from the page that sold it and has to carry both."""

    tags = tags_for(resolve(one_offer()))
    assert "Not a medical device" in tags.comment
    assert "Build " in tags.comment
    extra = dict(tags.extra_fields())
    assert extra["FLUCTARA_BUILD_SHA256"] == tags.build_sha256
    assert extra["FLUCTARA_LICENCE_URL"].startswith("https://")


def test_a_delivered_master_carries_no_copy_mark() -> None:
    """Decided 2026-08-30: marking a copy ends digest-addressed deduplication."""

    assert tags_for(resolve(one_offer())).copy is None
    assert not any(
        key == "FLUCTARA_COPY" for key, _ in tags_for(resolve(one_offer())).extra_fields()
    )


# --- and it has to be the same file every time --------------------------------


def test_the_identity_is_computed_from_the_render_and_never_from_the_clock() -> None:
    """Two builds of one programme are one file, or custody by digest is a lie."""

    session = resolve(one_offer())
    assert identity_of(session) == identity_of(session)
    assert len(identity_of(session)) == 64


def test_the_identity_changes_when_something_that_changes_a_sample_changes() -> None:
    """A digest that ignored the phases would address two renders as one file."""

    import tools.build_offer_releases as releases

    session = resolve(one_offer())
    before = identity_of(session)
    original = releases.SAMPLE_RATE
    try:
        releases.SAMPLE_RATE = 44_100
        assert identity_of(session) != before
    finally:
        releases.SAMPLE_RATE = original


def test_all_three_formats_share_one_sample_rate_and_depth() -> None:
    """Three formats at one price are three containers, not three quality tiers."""

    assert SAMPLE_RATE == 48_000
    assert BIT_DEPTH == 24


# --- the renderer used is the one the application streams from ----------------


def test_the_release_renderer_is_the_published_one_and_carries_tags() -> None:
    """A second render path is how a sold file stops being the tested file."""

    from fluctara.audio.tagging import parse_riff_info, riff_info_chunk
    from fluctara.protocols.templates import render_protocol_template_wav

    session = resolve(one_offer())
    wav = render_protocol_template_wav(
        session.template_id,
        duration_s=2.0,
        sample_rate=SAMPLE_RATE,
        bit_depth=BIT_DEPTH,
        info_chunk=riff_info_chunk(tags_for(session), software="test"),
    )
    info = parse_riff_info(wav)
    assert info["INAM"] == session.name
    assert "Not a medical device" in info["ICMT"]


def test_the_untagged_render_is_unchanged_by_the_tag_parameter() -> None:
    """The streaming path must not have moved when the sold path was added."""

    from fluctara.protocols.templates import render_protocol_template_wav

    session = resolve(one_offer())
    plain = render_protocol_template_wav(session.template_id, duration_s=1.0)
    again = render_protocol_template_wav(session.template_id, duration_s=1.0, info_chunk=b"")
    assert plain == again
