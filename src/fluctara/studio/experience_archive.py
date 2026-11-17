# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded portable archive writer and independent reader
"""Bind streamed fixed-role ZIP files to separately trusted exact content and receipts."""

from __future__ import annotations

import hashlib
import struct
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import BinaryIO

from pydantic import TypeAdapter

from fluctara.audio.zip_stream import ArchiveEntry, StoredZipStream
from fluctara.contracts.experience_bundle import (
    MAX_EXPERIENCE_METADATA_BYTES,
    METADATA_FILES,
    BundleFilename,
    ExperienceFile,
    ExperienceManifest,
    ExperienceReceipt,
    ExperienceRights,
    SignedExperienceManifest,
)
from fluctara.contracts.programme_passport import canonical_programme_build_json
from fluctara.contracts.studio_project import PortableStudioDocument
from fluctara.size_limits import MAX_EXPERIENCE_BYTES
from fluctara.studio.experience_content import experience_explanation, verify_experience_content
from fluctara.studio.experience_identity import ExperienceIdentity


@dataclass(frozen=True)
class ExperienceMedia:
    """One verified original media role; fresh chunks retain the caller's stream lifetime."""

    file: BundleFilename
    byte_length: int
    sha256: str
    chunks: Callable[[], Iterable[bytes]]


@dataclass(frozen=True)
class ExperienceArchive:
    """Completely verified metadata; no imported credentials or implied execution grant."""

    portable: PortableStudioDocument
    receipt: ExperienceReceipt
    rights: ExperienceRights
    manifest: SignedExperienceManifest
    explanation: str


def _bytes_chunks(data: bytes) -> tuple[bytes]:
    """Keep a metadata entry's exact original bytes in its stream factory."""
    return (data,)


def build_experience_archive(
    portable: PortableStudioDocument,
    receipt: ExperienceReceipt,
    rights: ExperienceRights,
    media: tuple[ExperienceMedia, ...],
    identity: ExperienceIdentity,
    *,
    issued_at: datetime,
) -> StoredZipStream:
    """Prepare a finite original ZIP stream with a signed complete fixed-role manifest.

    Media factories must yield the separately verified original bytes. This owner
    never renders, copies purchased assets or stores plaintext media. The caller
    owns cancellation and closes every underlying stream on abandonment.
    """
    metadata: dict[BundleFilename, bytes] = {
        "project.json": canonical_programme_build_json(portable).encode(),
        "receipt.json": canonical_programme_build_json(receipt).encode(),
        "rights.json": canonical_programme_build_json(rights).encode(),
        "README.txt": experience_explanation(rights).encode(),
    }
    if any(item.file in METADATA_FILES for item in media):
        raise ValueError("Experience media cannot replace metadata")
    entries = [
        ArchiveEntry(name, len(data), partial(_bytes_chunks, data))
        for name, data in metadata.items()
    ]
    entries.extend(ArchiveEntry(item.file, item.byte_length, item.chunks) for item in media)
    digests = {name: hashlib.sha256(data).hexdigest() for name, data in metadata.items()}
    digests.update({item.file: item.sha256 for item in media})
    files = tuple(
        sorted(
            (
                *(
                    ExperienceFile(file=name, byte_length=len(data), sha256=digests[name])
                    for name, data in metadata.items()
                ),
                *(
                    ExperienceFile(file=item.file, byte_length=item.byte_length, sha256=item.sha256)
                    for item in media
                ),
            ),
            key=lambda item: item.file,
        )
    )
    manifest = ExperienceManifest(
        projection=rights.projection,
        issued_at=issued_at,
        project_sha256=portable.sha256,
        files=files,
    )
    verify_experience_content(portable, receipt, rights, files)
    envelope = identity.sign(manifest)
    data = canonical_programme_build_json(envelope).encode()
    stream = StoredZipStream(
        [
            ArchiveEntry("manifest.json", len(data), lambda: (data,)),
            *sorted(entries, key=lambda item: item.name),
        ]
    )
    if stream.content_length > MAX_EXPERIENCE_BYTES:
        raise ValueError("Experience archive exceeds its whole-file bound")
    return stream


def _take(source: BinaryIO, size: int, checkpoint: Callable[[], None] | None) -> bytes:
    """Read one bounded exact region, refusing truncation without exposing file text."""
    if checkpoint is not None:
        checkpoint()
    data = source.read(size)
    if len(data) != size:
        raise ValueError("Experience archive is truncated")
    return data


def _member(
    source: BinaryIO,
    name: str,
    expected: ExperienceFile,
    checkpoint: Callable[[], None] | None,
) -> tuple[bytes, bytes]:
    """Verify a canonical stored local header, complete SHA/CRC and descriptor."""
    offset = source.tell()
    encoded = name.encode()
    header = (
        struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0x0808, 0, 0, 33, 0, 0, 0, len(encoded), 0)
        + encoded
    )
    if _take(source, len(header), checkpoint) != header:
        raise ValueError("Experience archive local header differs")
    size = expected.byte_length
    metadata = name in METADATA_FILES or name == "manifest.json"
    collected = bytearray()
    digest = hashlib.sha256()
    crc = 0
    remaining = size
    while remaining:
        data = _take(source, min(65536, remaining), checkpoint)
        remaining -= len(data)
        digest.update(data)
        crc = zlib.crc32(data, crc)
        if metadata:
            collected.extend(data)
    if digest.hexdigest() != expected.sha256:
        raise ValueError("Experience member digest differs")
    if _take(source, 16, checkpoint) != struct.pack("<IIII", 0x08074B50, crc, size, size):
        raise ValueError("Experience archive data descriptor differs")
    central = (
        struct.pack(
            "<IHHHHHHIIIHHHHHII",
            0x02014B50,
            20,
            20,
            0x0808,
            0,
            0,
            33,
            crc,
            size,
            size,
            len(encoded),
            0,
            0,
            0,
            0,
            0o100644 << 16,
            offset,
        )
        + encoded
    )
    return bytes(collected), central


def read_experience_archive(
    source: BinaryIO,
    identity: ExperienceIdentity,
    *,
    checkpoint: Callable[[], None] | None = None,
) -> ExperienceArchive:
    """Verify all bytes, strict fixed ZIP layout and original content before import.

    Requires a seekable bounded complete file. No extraction or decompression is
    performed. Duplicate names, hidden bytes, comments, alternate flags, symlinks,
    altered descriptors, noncanonical order and trailing data are refused. Signed
    snapshots are not fresh entitlement evidence; the API separately revalidates.
    An optional caller checkpoint enforces its deadline/cancellation before each
    bounded read and after semantic verification; independent offline readers
    need no server execution budget.
    """
    source.seek(0, 2)
    size = source.tell()
    if size < 22 or size > MAX_EXPERIENCE_BYTES:
        raise ValueError("Experience archive size is unavailable or excessive")
    source.seek(size - 22)
    end = _take(source, 22, checkpoint)
    signature, disk, start_disk, count, total, central_size, central_offset, comment = (
        struct.unpack("<IHHHHIIH", end)
    )
    if (
        signature != 0x06054B50
        or disk
        or start_disk
        or count != total
        or not 6 <= count <= 10
        or comment
        or central_offset + central_size != size - 22
    ):
        raise ValueError("Experience archive directory is unsupported")
    source.seek(central_offset)
    first = _take(source, 46, checkpoint)
    fields = struct.unpack("<IHHHHHHIIIHHHHHII", first)
    manifest_size = fields[9]
    if (
        fields[0] != 0x02014B50
        or fields[10] != 13
        or not 1 <= manifest_size <= MAX_EXPERIENCE_METADATA_BYTES
    ):
        raise ValueError("Experience manifest directory entry is unavailable")
    if _take(source, 13, checkpoint) != b"manifest.json":
        raise ValueError("Experience manifest must be first")
    source.seek(43)
    manifest_bytes = _take(source, manifest_size, checkpoint)
    envelope = SignedExperienceManifest.model_validate_json(manifest_bytes)
    if canonical_programme_build_json(envelope).encode() != manifest_bytes:
        raise ValueError("Experience signed envelope is not canonical")
    manifest = identity.verify(envelope)
    if count != len(manifest.files) + 1:
        raise ValueError("Experience archive has missing or unknown roles")
    manifest_file = ExperienceFile(
        file="project.json",
        byte_length=manifest_size,
        sha256=hashlib.sha256(manifest_bytes).hexdigest(),
    )
    source.seek(0)
    _, central = _member(source, "manifest.json", manifest_file, checkpoint)
    directory = [central]
    metadata: dict[str, bytes] = {}
    for item in manifest.files:
        data, central = _member(
            source,
            item.file,
            item,
            checkpoint,
        )
        directory.append(central)
        if item.file in METADATA_FILES:
            metadata[item.file] = data
    actual_directory = b"".join(directory)
    if (
        source.tell() != central_offset
        or len(actual_directory) != central_size
        or _take(source, central_size, checkpoint) != actual_directory
    ):
        raise ValueError("Experience archive central identity differs")
    portable: PortableStudioDocument = TypeAdapter(PortableStudioDocument).validate_json(
        metadata["project.json"]
    )
    receipt = ExperienceReceipt.model_validate_json(metadata["receipt.json"])
    rights = ExperienceRights.model_validate_json(metadata["rights.json"])
    for name, model in (
        ("project.json", portable),
        ("receipt.json", receipt),
        ("rights.json", rights),
    ):
        if canonical_programme_build_json(model).encode() != metadata[name]:
            raise ValueError("Experience JSON metadata is not canonical")
    if (portable.sha256, rights.projection) != (manifest.project_sha256, manifest.projection):
        raise ValueError("Experience signed project or projection differs")
    explanation = metadata["README.txt"].decode("utf-8")
    if explanation != experience_explanation(rights):
        raise ValueError("Experience readable provenance differs")
    verify_experience_content(portable, receipt, rights, manifest.files)
    if checkpoint is not None:
        checkpoint()
    return ExperienceArchive(portable, receipt, rights, envelope, explanation)
