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
import copy
import gzip
import hashlib
import json
import math
import zlib
from collections.abc import Mapping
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

#: The deepest nesting of objects and arrays a profile document may hold. Deeper documents
#: pass ``json.loads`` but would exhaust the recursion limit when copied or merged.
MAX_PROFILE_DEPTH = 32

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


@dataclass
class ParsedProfile:
    """A readable profile document: its known sections and the warnings about the rest."""

    sections: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


class _DocumentRefused(ValueError):
    """A refusal worded by this module, safe to show to the document's owner.

    The answer quotes :attr:`reason`, the sentence this module wrote, never the exception's
    own rendering, so nothing a decoder or a later caller attaches to it can reach the owner.
    """

    def __init__(self, reason: str) -> None:
        """Keep ``reason``, the sentence shown to the document's owner."""
        super().__init__(reason)
        self.reason = reason


def _refuse_non_finite_constant(name: str) -> float:
    """``json.loads`` hook: a profile holds no ``NaN`` or ``Infinity`` (it could not be served)."""
    raise _DocumentRefused(f"non-finite number {name} is not allowed")


def _finite_float(text: str) -> float:
    """``json.loads`` hook: parse a JSON number, refusing one beyond the float range (``1e999``)."""
    value = float(text)
    if not math.isfinite(value):
        raise _DocumentRefused(f"number {text} is out of range")
    return value


def document_problem(value: Any, max_depth: int = MAX_PROFILE_DEPTH) -> str | None:
    """Say why a parsed document cannot be kept, or ``None`` when it can.

    Walks the objects and arrays with an explicit stack, so a deep document cannot exhaust
    the recursion limit here. Objects and arrays nested more than ``max_depth`` levels (the
    outermost is level 1), or a float that is not finite, are refused.
    """
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, float) and not math.isfinite(item):
            return "holds a non-finite number"
        if isinstance(item, dict | list):
            if depth > max_depth:
                return f"nested deeper than {max_depth} levels"
            children = item.values() if isinstance(item, dict) else item
            stack.extend((child, depth + 1) for child in children)
    return None


def parse_profile_document(data: str, fmt: ExportFormat = ExportFormat.JSON) -> ParsedProfile | str:
    """Read a profile document; its known sections, or the reason it cannot be read.

    A plain document beyond :data:`MAX_PROFILE_BYTES` (UTF-8), a portable one beyond it once
    decompressed, cut short or followed by more bytes, a document holding a non-finite number,
    one nested deeper than :data:`MAX_PROFILE_DEPTH`, one that is not JSON, and one that is not
    an object are refused. Unknown sections are left
    out with a warning.
    """
    try:
        if fmt == ExportFormat.PORTABLE:
            compressed = base64.urlsafe_b64decode(data)
            raw = _inflate_within(compressed, MAX_PROFILE_BYTES).decode()
        else:
            if len(data.encode("utf-8")) > MAX_PROFILE_BYTES:
                raise _DocumentRefused(f"profile is larger than {MAX_PROFILE_BYTES} bytes")
            raw = data
        parsed = json.loads(
            raw, parse_constant=_refuse_non_finite_constant, parse_float=_finite_float
        )
    except _DocumentRefused as refusal:
        return f"Parse error: {refusal.reason}"
    except json.JSONDecodeError as error:
        return f"Parse error: not valid JSON at line {error.lineno}, column {error.colno}"
    except Exception:
        # Whatever a decoder raised is about its own internals; the owner gets a fixed reason.
        return "Parse error: the document cannot be decoded"

    if not isinstance(parsed, dict):
        return "Invalid profile structure"
    problem = document_problem(parsed)
    if problem is not None:
        return f"Parse error: profile {problem}"

    unknown = [k for k in parsed if k not in SECTIONS]
    warnings = [f"Ignored unknown sections: {', '.join(unknown)}"] if unknown else []
    return ParsedProfile({k: v for k, v in parsed.items() if k in SECTIONS}, warnings)


def merge_profile(
    existing: Mapping[str, Any], sections: Mapping[str, Any], mode: ImportMode
) -> dict[str, Any]:
    """Return ``existing`` with ``sections`` imported, as a new dict; neither input changes.

    Merge updates a section key by key when the stored and the imported value are both
    dictionaries, and otherwise sets the imported value. Replace keeps only ``sections``.
    Values are deep-copied, so the result shares nothing mutable with its inputs.
    """
    merged: dict[str, Any] = {} if mode == ImportMode.REPLACE else copy.deepcopy(dict(existing))
    for name, value in sections.items():
        current = merged.get(name)
        if isinstance(current, dict) and isinstance(value, dict):
            current.update(copy.deepcopy(value))
        else:
            merged[name] = copy.deepcopy(value)
    return merged


def import_profile(
    data: str,
    fmt: ExportFormat = ExportFormat.JSON,
    mode: ImportMode = ImportMode.MERGE,
    existing: dict[str, Any] | None = None,
) -> ImportResult:
    """Import a profile document into ``existing``, changed in place when it is given.

    A given ``existing`` (an empty one included) becomes :func:`merge_profile` of itself and
    the document; an omitted one only lets the result list the sections the document carries.
    A document :func:`parse_profile_document` refuses answers ``success=False`` with the
    reason and changes nothing.
    """
    parsed = parse_profile_document(data, fmt)
    if isinstance(parsed, str):
        return ImportResult(False, mode, [], [parsed])
    if existing is not None:
        merged = merge_profile(existing, parsed.sections, mode)
        existing.clear()
        existing.update(merged)
    return ImportResult(True, mode, list(parsed.sections), parsed.warnings)


def _inflate_within(compressed: bytes, limit: int) -> bytes:
    """Decompress one gzip member, refusing output beyond ``limit``, a cut stream or extra bytes.

    Raises ``ValueError`` before more than ``limit + 1`` bytes are ever produced, so a small
    payload cannot expand into memory.
    """
    inflater = zlib.decompressobj(wbits=zlib.MAX_WBITS | 16)
    out = inflater.decompress(compressed, limit + 1)
    if len(out) > limit:
        raise _DocumentRefused(f"portable profile is larger than {limit} bytes once decompressed")
    if not inflater.eof:
        raise _DocumentRefused("portable profile is not a complete gzip stream")
    if inflater.unused_data:
        raise _DocumentRefused("portable profile has data after its gzip stream")
    return out
