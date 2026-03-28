# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Profile export/import — portable profile snapshots with integrity check."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ExportFormat(StrEnum):
    JSON = "json"
    PORTABLE = "portable"


class ImportMode(StrEnum):
    REPLACE = "replace"
    MERGE = "merge"


@dataclass
class ExportResult:
    format: ExportFormat
    data: str
    checksum: str
    sections: list[str]


@dataclass
class ImportResult:
    success: bool
    mode: ImportMode
    sections_imported: list[str]
    warnings: list[str] = field(default_factory=list)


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
    warnings = []
    try:
        if fmt == ExportFormat.PORTABLE:
            compressed = base64.urlsafe_b64decode(data)
            raw = gzip.decompress(compressed).decode()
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
