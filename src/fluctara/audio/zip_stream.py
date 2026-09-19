# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Streamed ZIP archives
"""Stored (uncompressed) ZIP archives written entry by entry with a known total size.

Each entry declares its exact size and a factory of its byte chunks, so an archive of
several long audio stems can be streamed without holding any stem in memory and its
``Content-Length`` is known before the first byte. The CRC-32 of an entry is computed
while it streams and written in a data descriptor after the entry, as the ZIP
specification allows (general purpose flag bit 3). Entries and the archive switch to
ZIP64 records only where a size or offset does not fit 32 bits, so small archives stay
plain ZIP. Timestamps are fixed at 1980-01-01 00:00 and file names are UTF-8, so the
same entries always give the same bytes.
"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass

_LOCAL_SIGNATURE = 0x04034B50
_CENTRAL_SIGNATURE = 0x02014B50
_DESCRIPTOR_SIGNATURE = 0x08074B50
_END_SIGNATURE = 0x06054B50
_ZIP64_END_SIGNATURE = 0x06064B50
_ZIP64_LOCATOR_SIGNATURE = 0x07064B50
_ZIP64_EXTRA_ID = 0x0001
#: Values that no longer fit a 32-bit or 16-bit field move to ZIP64 records.
_LIMIT_32 = 0xFFFF_FFFF
_LIMIT_16 = 0xFFFF
#: Field values that tell a reader to take the real value from a ZIP64 record.
_MARKER_32 = 0xFFFF_FFFF
_MARKER_16 = 0xFFFF
#: Data descriptor (bit 3) and UTF-8 names (bit 11).
_FLAGS = 0x0808
#: 1980-01-01 00:00:00 in MS-DOS date and time fields.
_DOS_TIME = 0
_DOS_DATE = (0 << 9) | (1 << 5) | 1
_VERSION_PLAIN = 20
_VERSION_ZIP64 = 45


class ArchiveEntryError(ValueError):
    """An entry produced a different number of bytes than it declared."""


@dataclass(frozen=True)
class ArchiveEntry:
    """One stored file: its name, exact size and a factory of fresh byte-chunk iterators."""

    name: str
    size: int
    chunks: Callable[[], Iterable[bytes]]


def _zip64_entry(entry: ArchiveEntry, offset: int) -> bool:
    """Return whether an entry's size or local-header offset needs ZIP64 fields."""
    return entry.size >= _LIMIT_32 or offset >= _LIMIT_32


def _local_header(name: bytes, zip64: bool) -> bytes:
    """Return the local file header; sizes and CRC follow in the data descriptor."""
    extra = struct.pack("<HHQQ", _ZIP64_EXTRA_ID, 16, 0, 0) if zip64 else b""
    return (
        struct.pack(
            "<IHHHHHIIIHH",
            _LOCAL_SIGNATURE,
            _VERSION_ZIP64 if zip64 else _VERSION_PLAIN,
            _FLAGS,
            0,
            _DOS_TIME,
            _DOS_DATE,
            0,
            _MARKER_32 if zip64 else 0,
            _MARKER_32 if zip64 else 0,
            len(name),
            len(extra),
        )
        + name
        + extra
    )


def _descriptor(crc: int, size: int, zip64: bool) -> bytes:
    """Return the data descriptor that carries an entry's CRC-32 and sizes."""
    if zip64:
        return struct.pack("<IIQQ", _DESCRIPTOR_SIGNATURE, crc, size, size)
    return struct.pack("<IIII", _DESCRIPTOR_SIGNATURE, crc, size, size)


def _central_header(name: bytes, crc: int, size: int, offset: int, zip64: bool) -> bytes:
    """Return an entry's central directory record."""
    fields: list[int] = []
    if size >= _LIMIT_32:
        fields.extend((size, size))
    if offset >= _LIMIT_32:
        fields.append(offset)
    extra = (
        struct.pack("<HH", _ZIP64_EXTRA_ID, 8 * len(fields))
        + struct.pack(f"<{len(fields)}Q", *fields)
        if fields
        else b""
    )
    stored_size = _MARKER_32 if size >= _LIMIT_32 else size
    return (
        struct.pack(
            "<IHHHHHHIIIHHHHHII",
            _CENTRAL_SIGNATURE,
            _VERSION_ZIP64 if zip64 else _VERSION_PLAIN,
            _VERSION_ZIP64 if zip64 else _VERSION_PLAIN,
            _FLAGS,
            0,
            _DOS_TIME,
            _DOS_DATE,
            crc,
            stored_size,
            stored_size,
            len(name),
            len(extra),
            0,
            0,
            0,
            0o100644 << 16,
            _MARKER_32 if offset >= _LIMIT_32 else offset,
        )
        + name
        + extra
    )


def _end_records(count: int, directory_size: int, directory_offset: int) -> bytes:
    """Return the end-of-central-directory records, with ZIP64 records when needed."""
    zip64 = count >= _LIMIT_16 or directory_size >= _LIMIT_32 or directory_offset >= _LIMIT_32
    records = b""
    if zip64:
        zip64_end_offset = directory_offset + directory_size
        records += struct.pack(
            "<IQHHIIQQQQ",
            _ZIP64_END_SIGNATURE,
            44,
            _VERSION_ZIP64,
            _VERSION_ZIP64,
            0,
            0,
            count,
            count,
            directory_size,
            directory_offset,
        )
        records += struct.pack("<IIQI", _ZIP64_LOCATOR_SIGNATURE, 0, zip64_end_offset, 1)
    records += struct.pack(
        "<IHHHHIIH",
        _END_SIGNATURE,
        0,
        0,
        _MARKER_16 if count >= _LIMIT_16 else count,
        _MARKER_16 if count >= _LIMIT_16 else count,
        _MARKER_32 if directory_size >= _LIMIT_32 else directory_size,
        _MARKER_32 if directory_offset >= _LIMIT_32 else directory_offset,
        0,
    )
    return records


def _layout(entries: Sequence[ArchiveEntry]) -> tuple[list[int], int]:
    """Return each entry's local-header offset and the central directory's offset."""
    offsets: list[int] = []
    position = 0
    for entry in entries:
        offsets.append(position)
        zip64 = _zip64_entry(entry, position)
        position += len(_local_header(entry.name.encode(), zip64)) + entry.size
        position += len(_descriptor(0, entry.size, zip64))
    return offsets, position


class StoredZipStream:
    """A stored ZIP archive of ``entries`` whose bytes are produced on iteration."""

    def __init__(self, entries: Sequence[ArchiveEntry]) -> None:
        """Validate entry names and sizes and lay out the archive."""
        names = [entry.name for entry in entries]
        if len(set(names)) != len(names):
            raise ValueError("archive entry names must be unique")
        for entry in entries:
            if not entry.name or entry.name.startswith("/") or ".." in entry.name.split("/"):
                raise ValueError(f"archive entry name {entry.name!r} is not a relative path")
            if entry.size < 0:
                raise ValueError("archive entry size must be non-negative")
        self.entries = tuple(entries)
        self._offsets, self._directory_offset = _layout(self.entries)

    @property
    def content_length(self) -> int:
        """Return the exact size of the archive in bytes."""
        directory = sum(
            len(
                _central_header(
                    entry.name.encode(), 0, entry.size, offset, _zip64_entry(entry, offset)
                )
            )
            for entry, offset in zip(self.entries, self._offsets, strict=True)
        )
        return (
            self._directory_offset
            + directory
            + len(_end_records(len(self.entries), directory, self._directory_offset))
        )

    def iter_bytes(self) -> Iterator[bytes]:
        """Yield every entry with its header and descriptor, then the central directory."""
        central: list[bytes] = []
        for entry, offset in zip(self.entries, self._offsets, strict=True):
            name = entry.name.encode()
            zip64 = _zip64_entry(entry, offset)
            yield _local_header(name, zip64)
            crc = 0
            written = 0
            for chunk in entry.chunks():
                crc = zlib.crc32(chunk, crc)
                written += len(chunk)
                yield chunk
            if written != entry.size:
                raise ArchiveEntryError(
                    f"archive entry {entry.name!r} produced {written} bytes, declared {entry.size}"
                )
            yield _descriptor(crc, entry.size, zip64)
            central.append(_central_header(name, crc, entry.size, offset, zip64))
        directory = b"".join(central)
        yield directory
        yield _end_records(len(self.entries), len(directory), self._directory_offset)


__all__ = ["ArchiveEntry", "ArchiveEntryError", "StoredZipStream"]
