# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Delivered file metadata
"""What a delivered audio or video file says about itself, and in what form.

A file that leaves this system is expected to be identifiable years later by
somebody holding only the file. That means the parameters it was built from and
the digest of the build that produced it travel inside it, not in an email.

**Every tag here is derived from the session, never from the clock.** Delivered
files are addressed by digest — custody stores them under it, and two buyers who
configure the same session share one render because of it — so a build time in
the tags would give the same session a different file on every build and break
both. `release_date` comes from the programme version, which is authored, not
from today.

**The licence travels with the file.** A buyer keeps the file long after the
page that sold it, so the permission is written into the copyright field of
every container rather than left in an email. An individually marked copy also
carries its own reference — and, because the reference reaches the tags and the
tags reach the digest, such a copy is a different file from every other and does
not deduplicate. That is the cost of being able to identify one.

The same values are written into every container so a listener comparing an MP3
against the WAV sees one description rather than three:

* MP3 carries them as ID3v2.4 text frames.
* FLAC carries them as Vorbis comments.
* WAV carries them as a RIFF ``LIST``/``INFO`` chunk, written by this package
  because this package writes the RIFF.
* MP4 carries them through the encoder's own metadata mapping.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass

from fluctara.licensing.personal_use import (
    LICENCE_NAME,
    LICENCE_URL,
    LICENCE_VERSION,
    CopyMark,
    short_notice,
)

#: The one artist string. Files are attributed to the institute rather than to
#: a per-programme name, because the programme is the title.
ARTIST = "Fluctara"

#: Stated in every delivered file. A file outlives the page it was bought from.
BOUNDARY_NOTICE = (
    "Structured audio generated from named parameters. Not a medical device. "
    "Does not diagnose, treat, cure, or prevent any condition."
)

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")


class TagError(ValueError):
    """A tag set that would misdescribe the file it is written into."""


@dataclass(frozen=True)
class SessionTags:
    """The description a delivered session file carries inside it."""

    title: str
    programme_id: str
    programme_version: str
    band: str
    beat_hz: float
    carrier_hz: float
    duration_minutes: int
    #: Digest of the build that produced the audio. This is what makes the file
    #: checkable against a published record rather than merely labelled.
    build_sha256: str
    #: Authored with the programme version, never taken from the clock.
    release_date: str
    #: Set only on a copy issued to one buyer. Leaving it unset yields the shared
    #: master, which is what deduplication addresses.
    copy: CopyMark | None = None

    def __post_init__(self) -> None:
        """Refuse a tag set that cannot describe a real delivered file."""

        if self.copy is not None and not isinstance(self.copy, CopyMark):
            raise TagError("copy must be a CopyMark")
        for name in ("title", "programme_id", "programme_version", "band"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise TagError(f"{name} must be a non-empty string")
        if not _DIGEST.match(self.build_sha256):
            raise TagError("build_sha256 must be a lower-case sha256 digest")
        if not _ISO_DATE.match(self.release_date):
            raise TagError("release_date must be an ISO calendar date")
        for name in ("beat_hz", "carrier_hz"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
                raise TagError(f"{name} must be a positive number")
        if self.carrier_hz <= self.beat_hz:
            raise TagError("carrier must sit above the beat")
        if not isinstance(self.duration_minutes, int) or self.duration_minutes < 1:
            raise TagError("duration_minutes must be a positive integer")

    @property
    def comment(self) -> str:
        """Return the human-readable parameter line carried by every format."""

        copy_notice = f" {self.copy.notice}" if self.copy is not None else ""
        return (
            f"{self.band.title()} band. "
            f"{self.beat_hz:g} Hz beat on a {self.carrier_hz:g} Hz carrier. "
            f"{self.duration_minutes} minutes. "
            f"Build {self.build_sha256}. {BOUNDARY_NOTICE}{copy_notice}"
        )

    def as_mapping(self) -> dict[str, str]:
        """Return the container-independent tag set, ordered for determinism."""

        return {
            "title": self.title,
            "artist": ARTIST,
            "album_artist": ARTIST,
            "album": f"{self.programme_id} {self.programme_version}",
            "date": self.release_date,
            "genre": "Structured audio",
            "comment": self.comment,
            "copyright": short_notice(),
        }

    def extra_fields(self) -> tuple[tuple[str, str], ...]:
        """Return the fields with no standard tag name, in a fixed order.

        FLAC and the encoder both take arbitrary names; RIFF does not, which is
        why the same facts also appear inside the comment.
        """

        fields: list[tuple[str, str]] = [
            ("FLUCTARA_BUILD_SHA256", self.build_sha256),
            ("FLUCTARA_BEAT_HZ", f"{self.beat_hz:g}"),
            ("FLUCTARA_CARRIER_HZ", f"{self.carrier_hz:g}"),
            ("FLUCTARA_LICENCE", LICENCE_NAME),
            ("FLUCTARA_LICENCE_VERSION", LICENCE_VERSION),
            ("FLUCTARA_LICENCE_URL", LICENCE_URL),
        ]
        if self.copy is not None:
            fields.append(("FLUCTARA_COPY", self.copy.reference))
        return tuple(fields)


#: RIFF INFO is a fixed four-character vocabulary, so only the fields with a
#: standard identifier are written; the rest live in the comment.
_RIFF_INFO_IDS = (
    ("INAM", "title"),
    ("IART", "artist"),
    ("IPRD", "album"),
    ("ICRD", "date"),
    ("IGNR", "genre"),
    ("ICMT", "comment"),
    ("ICOP", "copyright"),
    ("ISFT", "software"),
)


def riff_info_chunk(tags: SessionTags, *, software: str) -> bytes:
    """Return a complete RIFF ``LIST``/``INFO`` chunk for these tags.

    Word-aligned with a NUL pad, as RIFF requires, and byte-identical for equal
    inputs — the WAV is hashed, so this cannot vary between builds.
    """

    values = dict(tags.as_mapping())
    values["software"] = software
    body = bytearray(b"INFO")
    for identifier, key in _RIFF_INFO_IDS:
        text = values.get(key)
        if not text:
            continue
        payload = text.encode("utf-8") + b"\x00"
        if len(payload) % 2:
            payload += b"\x00"
        body += identifier.encode("ascii") + struct.pack("<I", len(payload)) + payload
    if len(body) <= 4:
        return b""
    return b"LIST" + struct.pack("<I", len(body)) + bytes(body)


def vorbis_comments(tags: SessionTags) -> tuple[str, ...]:
    """Return FLAC Vorbis comments as ``FIELD=value`` strings."""

    mapping = tags.as_mapping()
    fields = (
        ("TITLE", mapping["title"]),
        ("ARTIST", mapping["artist"]),
        ("ALBUMARTIST", mapping["album_artist"]),
        ("ALBUM", mapping["album"]),
        ("DATE", mapping["date"]),
        ("GENRE", mapping["genre"]),
        ("DESCRIPTION", mapping["comment"]),
        ("COPYRIGHT", mapping["copyright"]),
        *tags.extra_fields(),
    )
    return tuple(f"{name}={value}" for name, value in fields)


def ffmpeg_metadata_arguments(tags: SessionTags) -> tuple[str, ...]:
    """Return ``-metadata`` arguments for the encoder, in a fixed order.

    Used for MP3, FLAC and MP4 alike. The order is fixed because the encoded
    file is hashed and a reordered tag block is a different file.
    """

    arguments: list[str] = []
    for key, value in tags.as_mapping().items():
        arguments += ["-metadata", f"{key}={value}"]
    for key, value in tags.extra_fields():
        arguments += ["-metadata", f"{key}={value}"]
    return tuple(arguments)


def parse_riff_info(payload: bytes) -> dict[str, str]:
    """Return the INFO fields of a RIFF file, for verifying what was written."""

    if payload[:4] != b"RIFF" or payload[8:12] != b"WAVE":
        raise TagError("not a RIFF/WAVE payload")
    found: dict[str, str] = {}
    offset = 12
    while offset + 8 <= len(payload):
        identifier = payload[offset : offset + 4]
        (size,) = struct.unpack("<I", payload[offset + 4 : offset + 8])
        body = payload[offset + 8 : offset + 8 + size]
        if identifier == b"LIST" and body[:4] == b"INFO":
            inner = 4
            while inner + 8 <= len(body):
                key = body[inner : inner + 4].decode("ascii", "replace")
                (length,) = struct.unpack("<I", body[inner + 4 : inner + 8])
                text = body[inner + 8 : inner + 8 + length]
                found[key] = text.split(b"\x00", 1)[0].decode("utf-8", "replace")
                inner += 8 + length + (length % 2)
        offset += 8 + size + (size % 2)
    return found


__all__ = [
    "ARTIST",
    "BOUNDARY_NOTICE",
    "SessionTags",
    "TagError",
    "ffmpeg_metadata_arguments",
    "parse_riff_info",
    "riff_info_chunk",
    "vorbis_comments",
]
