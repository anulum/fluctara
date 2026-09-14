# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Streamed ZIP archive tests
"""Archives streamed by :mod:`fluctara.audio.zip_stream` are exact, deterministic ZIP files.

Real ZIP64 archives need more than 4 GiB of data; the ZIP64 tests lower the module's
thresholds so small entries take the same code paths, while the field markers readers
look for stay at their real values.
"""

from __future__ import annotations

import io
import struct
import zipfile
from collections.abc import Callable

import pytest

from fluctara.audio import zip_stream
from fluctara.audio.zip_stream import ArchiveEntry, ArchiveEntryError, StoredZipStream

_PAYLOADS = [b"", b"x", bytes(range(256)) * 4, b"\x00\xff" * 35_000]


def _halves(payload: bytes) -> Callable[[], tuple[bytes, bytes]]:
    """Return a factory producing ``payload`` in two chunks."""

    def chunks() -> tuple[bytes, bytes]:
        """Return both halves of the payload."""
        return payload[: len(payload) // 2], payload[len(payload) // 2 :]

    return chunks


def _entries() -> list[ArchiveEntry]:
    """Return stems of several sizes, each produced in two chunks, and a manifest."""
    entries = [
        ArchiveEntry(f"stem_{index}.wav", len(payload), _halves(payload))
        for index, payload in enumerate(_PAYLOADS)
    ]
    entries.append(ArchiveEntry("manifest.json", 2, lambda: (b"{}",)))
    return entries


def _archive(entries: list[ArchiveEntry]) -> bytes:
    """Stream an archive and check its declared length."""
    stream = StoredZipStream(entries)
    data = b"".join(stream.iter_bytes())
    assert len(data) == stream.content_length
    return data


def _read(data: bytes) -> dict[str, bytes]:
    """Return every member of an archive after the reader's CRC checks."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.testzip() is None
        assert all(info.compress_type == zipfile.ZIP_STORED for info in archive.infolist())
        return {info.filename: archive.read(info) for info in archive.infolist()}


def test_small_archive_is_plain_zip_with_every_entry_in_order() -> None:
    """Entries keep their order and bytes, and no ZIP64 record is written."""
    data = _archive(_entries())
    members = _read(data)
    assert list(members) == [f"stem_{index}.wav" for index in range(4)] + ["manifest.json"]
    assert [members[f"stem_{index}.wav"] for index in range(4)] == _PAYLOADS
    assert struct.pack("<I", 0x06064B50) not in data


def test_the_same_entries_give_the_same_bytes() -> None:
    """Fixed timestamps and attributes make the archive reproducible."""
    assert _archive(_entries()) == _archive(_entries())
    with zipfile.ZipFile(io.BytesIO(_archive(_entries()))) as archive:
        assert {info.date_time for info in archive.infolist()} == {(1980, 1, 1, 0, 0, 0)}


def test_empty_archive_is_valid() -> None:
    """An archive without entries is just an end record."""
    assert _read(_archive([])) == {}


def test_large_sizes_offsets_and_counts_use_zip64_records(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sizes, offsets and entry counts beyond the thresholds move to ZIP64 records."""
    monkeypatch.setattr(zip_stream, "_LIMIT_32", 500)
    monkeypatch.setattr(zip_stream, "_LIMIT_16", 3)
    data = _archive(_entries())
    assert struct.pack("<I", 0x06064B50) in data
    assert struct.pack("<I", 0x07064B50) in data
    members = _read(data)
    assert [members[f"stem_{index}.wav"] for index in range(4)] == _PAYLOADS
    assert members["manifest.json"] == b"{}"


def test_a_directory_beyond_the_threshold_alone_switches_the_end_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Entries that fit stay plain while a central directory offset beyond the limit is ZIP64."""
    entries = [ArchiveEntry("a", 1, lambda: (b"a",)), ArchiveEntry("b", 300, lambda: (b"b" * 300,))]
    # Entry "b" starts at byte 48 and the directory at byte 395.
    monkeypatch.setattr(zip_stream, "_LIMIT_32", 301)
    data = _archive(entries)
    locals_ = [index for index in range(len(data) - 3) if data[index : index + 4] == b"PK\x03\x04"]
    assert locals_ == [0, 48]
    assert all(struct.unpack("<H", data[index + 4 : index + 6])[0] == 20 for index in locals_)
    assert struct.pack("<I", 0x06064B50) in data
    assert _read(data) == {"a": b"a", "b": b"b" * 300}


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ([ArchiveEntry("a", 0, tuple), ArchiveEntry("a", 0, tuple)], "must be unique"),
        ([ArchiveEntry("", 0, tuple)], "not a relative path"),
        ([ArchiveEntry("/etc/passwd", 0, tuple)], "not a relative path"),
        ([ArchiveEntry("stems/../../x", 0, tuple)], "not a relative path"),
        ([ArchiveEntry("a", -1, tuple)], "non-negative"),
    ],
)
def test_invalid_entries_are_refused(entries: list[ArchiveEntry], message: str) -> None:
    """Names must be unique relative paths and sizes non-negative."""
    with pytest.raises(ValueError, match=message):
        StoredZipStream(entries)


def test_an_entry_that_breaks_its_declared_size_stops_the_archive() -> None:
    """A renderer defect is an error, never a truncated or padded member."""
    stream = StoredZipStream([ArchiveEntry("short.wav", 3, lambda: (b"ab",))])
    with pytest.raises(ArchiveEntryError, match="produced 2 bytes, declared 3"):
        b"".join(stream.iter_bytes())
