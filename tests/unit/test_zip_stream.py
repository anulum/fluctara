# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Streamed ZIP archive tests
"""Archives streamed by :mod:`fluctara.audio.zip_stream` are exact, deterministic ZIP files.

ZIP64 tests stream real zero-filled entries to sparse files so the standard reader
checks every byte without materializing several GiB on disk.
"""

from __future__ import annotations

import io
import struct
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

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


def test_zip64_count_with_small_entries() -> None:
    """More than 65535 entries require ZIP64 even in a small archive."""
    count = 1 << 16
    entries = [ArchiveEntry(str(i), 0, tuple) for i in range(count)]
    data = _archive(entries)
    assert data[-98:-94] == b"PK\x06\x06"
    assert data[-42:-38] == b"PK\x06\x07"
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.namelist() == [entry.name for entry in entries]
        assert archive.testzip() is None


def _sparse_archive(path: Path, size: int, *, manifest: bool) -> None:
    """Stream actual zero bytes through CRC calculation, storing full blocks as holes."""
    block = bytes(1024 * 1024)

    def chunks() -> Iterator[bytes]:
        """Produce the requested length in bounded memory."""
        full, tail = divmod(size, len(block))
        for _ in range(full):
            yield block
        if tail:
            yield block[:tail]

    entries = [ArchiveEntry("a", 1, lambda: (b"a",)), ArchiveEntry("b", size, chunks)]
    if manifest:
        entries.append(ArchiveEntry("manifest.json", 2, lambda: (b"{}",)))
    stream = StoredZipStream(entries)
    with path.open("wb") as output:
        for chunk in stream.iter_bytes():
            if chunk is block:
                output.seek(len(chunk), io.SEEK_CUR)
            else:
                output.write(chunk)
    assert path.stat().st_size == stream.content_length
    with path.open("rb") as source:
        source.seek(-98, io.SEEK_END)
        end = source.read()
    assert end[:4] == b"PK\x06\x06"
    assert end[-42:-38] == b"PK\x06\x07"


def test_zip64_entry_size_and_following_offset(tmp_path: Path) -> None:
    """A four GiB entry and the following small manifest need different ZIP64 fields."""
    path = tmp_path / "large.zip"
    size = 1 << 32
    _sparse_archive(path, size, manifest=True)
    with zipfile.ZipFile(path) as archive:
        assert archive.namelist() == ["a", "b", "manifest.json"]
        assert archive.getinfo("b").file_size == size
        assert archive.getinfo("manifest.json").header_offset > size
        assert archive.read("manifest.json") == b"{}"
        assert archive.testzip() is None


def test_a_directory_beyond_the_threshold_alone_switches_the_end_records(tmp_path: Path) -> None:
    """Both local headers fit, but the directory starts exactly at the ZIP64 marker."""
    path = tmp_path / "directory.zip"
    # One-byte names give each plain entry 31 header bytes and a 16-byte descriptor.
    marker = (1 << 32) - 1
    size = marker - 48 - 47
    _sparse_archive(path, size, manifest=False)
    with path.open("rb") as source:
        for offset in (0, 48):
            source.seek(offset)
            assert source.read(6) == b"PK\x03\x04\x14\x00"
        source.seek(marker)
        assert source.read(4) == b"PK\x01\x02"
    with zipfile.ZipFile(path) as archive:
        assert archive.read("a") == b"a"
        assert archive.getinfo("b").file_size == size
        assert archive.testzip() is None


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
