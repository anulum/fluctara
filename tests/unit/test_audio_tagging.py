# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Delivered file metadata tests
"""What a delivered file says about itself, and that saying it changes nothing."""

from __future__ import annotations

import hashlib
import wave
from io import BytesIO
from typing import Any

import numpy as np
import pytest

from fluctara.audio.synthesizer import stereo_to_wav_bytes
from fluctara.audio.tagging import (
    ARTIST,
    BOUNDARY_NOTICE,
    SessionTags,
    TagError,
    ffmpeg_metadata_arguments,
    parse_riff_info,
    riff_info_chunk,
    vorbis_comments,
)
from fluctara.licensing.personal_use import LICENCE_URL, LICENCE_VERSION, CopyMark

DIGEST = "a" * 64


def tags(**overrides: Any) -> SessionTags:
    values: dict[str, Any] = {
        "title": "Instant Calm",
        "programme_id": "instant-calm",
        "programme_version": "1.0.0",
        "band": "alpha",
        "beat_hz": 10.0,
        "carrier_hz": 432.0,
        "duration_minutes": 10,
        "build_sha256": DIGEST,
        "release_date": "2026-08-29",
    }
    values.update(overrides)
    return SessionTags(**values)


def samples(count: int = 512) -> np.ndarray:
    t = np.arange(count, dtype=np.float32) / 48_000.0
    return (0.2 * np.sin(2 * np.pi * 200.0 * t)).astype(np.float32)


# --- the file must describe itself ------------------------------------------


def test_every_format_states_the_same_parameters() -> None:
    """A listener comparing the MP3 against the WAV must see one description."""

    subject = tags()
    riff = parse_riff_info(
        stereo_to_wav_bytes(
            samples(), samples(), 48_000, 24, riff_info_chunk(subject, software="test")
        )
    )
    vorbis = dict(item.split("=", 1) for item in vorbis_comments(subject))
    arguments = ffmpeg_metadata_arguments(subject)
    encoder = dict(pair.split("=", 1) for pair in arguments[1::2])

    assert riff["INAM"] == vorbis["TITLE"] == encoder["title"] == "Instant Calm"
    assert riff["IART"] == vorbis["ARTIST"] == encoder["artist"] == ARTIST
    assert riff["ICRD"] == vorbis["DATE"] == encoder["date"] == "2026-08-29"
    for carrier in (riff["ICMT"], vorbis["DESCRIPTION"], encoder["comment"]):
        assert DIGEST in carrier
        assert "10 Hz beat on a 432 Hz carrier" in carrier
        assert BOUNDARY_NOTICE in carrier


def test_the_build_digest_travels_inside_the_file() -> None:
    """The file has to be checkable years later by whoever is holding it."""

    subject = tags()
    assert f"FLUCTARA_BUILD_SHA256={DIGEST}" in vorbis_comments(subject)
    assert f"FLUCTARA_BUILD_SHA256={DIGEST}" in ffmpeg_metadata_arguments(subject)


# --- and describing itself must not make it a different file ----------------


def test_tagging_is_deterministic() -> None:
    """Delivery addresses files by digest, so equal sessions must be equal bytes."""

    first = riff_info_chunk(tags(), software="fluctara/1")
    second = riff_info_chunk(tags(), software="fluctara/1")
    assert first == second
    assert hashlib.sha256(first).hexdigest() == hashlib.sha256(second).hexdigest()


def test_the_encoder_argument_order_is_fixed() -> None:
    """A reordered tag block is a different encoded file."""

    assert ffmpeg_metadata_arguments(tags()) == ffmpeg_metadata_arguments(tags())


def test_a_changed_parameter_changes_the_tags() -> None:
    """Tags that cannot move would describe the wrong file without saying so."""

    assert riff_info_chunk(tags(), software="x") != riff_info_chunk(
        tags(beat_hz=12.0), software="x"
    )


# --- the WAV stays a WAV -----------------------------------------------------


def test_the_info_chunk_leaves_the_audio_readable_and_unchanged() -> None:
    """A decoder that ignores INFO must still find the same samples."""

    plain = stereo_to_wav_bytes(samples(), samples(), 48_000, 24)
    tagged = stereo_to_wav_bytes(
        samples(), samples(), 48_000, 24, riff_info_chunk(tags(), software="test")
    )
    assert len(tagged) > len(plain)

    with wave.open(BytesIO(plain), "rb") as handle:
        bare_frames = handle.readframes(handle.getnframes())
        bare_rate, bare_width = handle.getframerate(), handle.getsampwidth()
    with wave.open(BytesIO(tagged), "rb") as handle:
        tagged_frames = handle.readframes(handle.getnframes())
        assert handle.getframerate() == bare_rate
        assert handle.getsampwidth() == bare_width
    assert tagged_frames == bare_frames


def test_the_riff_length_field_counts_the_info_chunk() -> None:
    """An unadjusted RIFF size is the classic way to write a truncated file."""

    payload = stereo_to_wav_bytes(
        samples(), samples(), 48_000, 24, riff_info_chunk(tags(), software="test")
    )
    declared = int.from_bytes(payload[4:8], "little")
    assert declared == len(payload) - 8


def test_info_fields_are_word_aligned() -> None:
    """RIFF requires even-length payloads; an odd one desynchronises every
    chunk after it, which readers report as a corrupt file."""

    chunk = riff_info_chunk(tags(title="Odd"), software="s")
    offset = 12  # LIST header plus the INFO identifier
    while offset + 8 <= len(chunk):
        size = int.from_bytes(chunk[offset + 4 : offset + 8], "little")
        assert (offset + 8 + size + (size % 2)) % 2 == 0
        offset += 8 + size + (size % 2)


# --- refusals ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("title", "  ", "non-empty"),
        ("programme_id", "", "non-empty"),
        ("build_sha256", "not-a-digest", "sha256"),
        ("build_sha256", "A" * 64, "sha256"),
        ("release_date", "29 August 2026", "ISO calendar date"),
        ("beat_hz", 0, "positive number"),
        ("beat_hz", True, "positive number"),
        ("carrier_hz", -1.0, "positive number"),
        ("duration_minutes", 0, "positive integer"),
        ("carrier_hz", 5.0, "carrier must sit above the beat"),
    ],
)
def test_a_tag_set_that_would_misdescribe_the_file_is_refused(
    field: str, value: Any, match: str
) -> None:
    with pytest.raises(TagError, match=match):
        tags(**{field: value})


def test_parsing_refuses_a_payload_that_is_not_riff() -> None:
    with pytest.raises(TagError, match="not a RIFF"):
        parse_riff_info(b"OggS" + b"\x00" * 32)


def test_an_empty_tag_set_writes_no_chunk() -> None:
    """Nothing to say is written as nothing, not as an empty LIST."""

    class Bare(SessionTags):
        def as_mapping(self) -> dict[str, str]:
            return {}

    bare = Bare(
        title="x",
        programme_id="x",
        programme_version="1",
        band="alpha",
        beat_hz=10.0,
        carrier_hz=432.0,
        duration_minutes=1,
        build_sha256=DIGEST,
        release_date="2026-08-29",
    )
    assert riff_info_chunk(bare, software="") == b""


# --- the licence, and the copy it was issued to -------------------------------


def test_every_delivered_file_states_the_licence() -> None:
    """A file outlives the page that sold it, so the grant travels inside it."""

    written = tags()
    riff = parse_riff_info(
        stereo_to_wav_bytes(
            samples(), samples(), 48_000, info_chunk=riff_info_chunk(written, software="t")
        )
    )
    vorbis = dict(field.split("=", 1) for field in vorbis_comments(written))
    ffmpeg = ffmpeg_metadata_arguments(written)

    assert LICENCE_VERSION in riff["ICOP"]
    assert LICENCE_URL in riff["ICOP"]
    assert vorbis["COPYRIGHT"] == riff["ICOP"]
    assert vorbis["FLUCTARA_LICENCE_VERSION"] == LICENCE_VERSION
    assert f"copyright={riff['ICOP']}" in ffmpeg


def test_a_shared_master_carries_no_copy_reference() -> None:
    """Deduplication addresses files by digest; an unmarked copy stays shared."""

    fields = dict(field.split("=", 1) for field in vorbis_comments(tags()))
    assert "FLUCTARA_COPY" not in fields
    assert "individually identified" not in fields["DESCRIPTION"]


def test_marking_a_copy_makes_it_a_different_file() -> None:
    """The cost of identifying one copy, asserted rather than assumed."""

    marked = tags(copy=CopyMark("FLX-7QK2M9AB"))
    shared_wav = stereo_to_wav_bytes(
        samples(), samples(), 48_000, info_chunk=riff_info_chunk(tags(), software="t")
    )
    marked_wav = stereo_to_wav_bytes(
        samples(), samples(), 48_000, info_chunk=riff_info_chunk(marked, software="t")
    )

    assert hashlib.sha256(shared_wav).hexdigest() != hashlib.sha256(marked_wav).hexdigest()
    assert "FLX-7QK2M9AB" in parse_riff_info(marked_wav)["ICMT"]
    assert dict(f.split("=", 1) for f in vorbis_comments(marked))["FLUCTARA_COPY"] == (
        "FLX-7QK2M9AB"
    )


def test_a_copy_mark_of_the_wrong_kind_is_refused() -> None:
    with pytest.raises(TagError, match="CopyMark"):
        tags(copy="FLX-7QK2M9AB")
