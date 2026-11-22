# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profile Io
"""Profile export/import — portable profile snapshots with integrity check."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import zlib
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ExportFormat(StrEnum):
    """Plain JSON, or ``portable``: the JSON gzipped and URL-safe base64-encoded."""

    JSON = "json"
    PORTABLE = "portable"


class ImportMode(StrEnum):
    """How an import treats the existing profile: replace it, or merge section by section."""

    REPLACE = "replace"
    MERGE = "merge"


@dataclass
class ExportResult:
    """An exported profile: its format, the document, a 16-hex-digit checksum and the sections."""

    format: ExportFormat
    data: str
    checksum: str
    sections: list[str]


@dataclass
class ImportResult:
    """Whether an import succeeded, its mode, the sections taken and the warnings."""

    success: bool
    mode: ImportMode
    sections_imported: list[str]
    warnings: list[str] = field(default_factory=list)


#: The most a portable profile may hold once decompressed: the JSON body limit, so the
#: compressed form carries no more than the plain one may.
MAX_PROFILE_BYTES = 1_048_576

SECTIONS = [
    "identity",
    "preferences",
    "biometric_baseline",
    "session_history",
    "contraindications",
    "goals",
]


def export_profile(
    profile_data: dict[str, Any],
    fmt: ExportFormat = ExportFormat.JSON,
    sections: list[str] | None = None,
) -> ExportResult:
    """Export the entries of ``profile_data`` named in ``sections``.

    An empty or omitted ``sections`` means :data:`SECTIONS`; a given list replaces it rather
    than narrowing it, so a key it names is exported even outside :data:`SECTIONS`. The
    checksum is the first 16 hex digits of the SHA-256 of the sorted JSON.
    """
    included = sections or SECTIONS
    filtered = {k: v for k, v in profile_data.items() if k in included}
    raw = json.dumps(filtered, sort_keys=True, default=str)
    checksum = hashlib.sha256(raw.encode()).hexdigest()[:16]

    if fmt == ExportFormat.PORTABLE:
        compressed = gzip.compress(raw.encode())
        data = base64.urlsafe_b64encode(compressed).decode()
    else:
        data = raw

    return ExportResult(fmt, data, checksum, list(filtered.keys()))


def import_profile(
    data: str,
    fmt: ExportFormat = ExportFormat.JSON,
    mode: ImportMode = ImportMode.MERGE,
    existing: dict[str, Any] | None = None,
) -> ImportResult:
    """Import a profile document into ``existing``, changed in place when it is non-empty.

    An empty or omitted ``existing`` is left as it is (the mode checks test its truthiness);
    the result still lists the sections the document carries. Merge updates dictionary
    sections key by key and sets the others; replace clears ``existing`` first. Unknown
    sections are ignored with a warning. A document that does not parse — or a portable one
    beyond :data:`MAX_PROFILE_BYTES` once decompressed, cut short, or followed by more bytes —
    answers ``success=False`` with the reason.
    """
    warnings = []
    try:
        if fmt == ExportFormat.PORTABLE:
            compressed = base64.urlsafe_b64decode(data)
            raw = _inflate_within(compressed, MAX_PROFILE_BYTES).decode()
        else:
            raw = data
        parsed = json.loads(raw)
    except Exception as e:
        return ImportResult(False, mode, [], [f"Parse error: {e}"])

    if not isinstance(parsed, dict):
        return ImportResult(False, mode, [], ["Invalid profile structure"])

    valid_sections = [k for k in parsed if k in SECTIONS]
    unknown = [k for k in parsed if k not in SECTIONS]
    if unknown:
        warnings.append(f"Ignored unknown sections: {', '.join(unknown)}")

    if mode == ImportMode.MERGE and existing:
        for section in valid_sections:
            if section in existing and isinstance(existing[section], dict):
                existing[section].update(parsed[section])
            else:
                existing[section] = parsed[section]
    elif mode == ImportMode.REPLACE and existing:
        existing.clear()
        existing.update({k: parsed[k] for k in valid_sections})

    return ImportResult(True, mode, valid_sections, warnings)


def _inflate_within(compressed: bytes, limit: int) -> bytes:
    """Decompress one gzip member, refusing output beyond ``limit``, a cut stream or extra bytes.

    Raises ``ValueError`` before more than ``limit + 1`` bytes are ever produced, so a small
    payload cannot expand into memory.
    """
    inflater = zlib.decompressobj(wbits=zlib.MAX_WBITS | 16)
    out = inflater.decompress(compressed, limit + 1)
    if len(out) > limit:
        raise ValueError(f"portable profile is larger than {limit} bytes once decompressed")
    if not inflater.eof:
        raise ValueError("portable profile is not a complete gzip stream")
    if inflater.unused_data:
        raise ValueError("portable profile has data after its gzip stream")
    return out
