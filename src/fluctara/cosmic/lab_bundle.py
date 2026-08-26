# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experimental Lab reproducibility bundle
"""Deterministic export packaging for private COSMIC Lab revisions."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from typing import Any, cast

from fluctara.cosmic.lab_contracts import LabExploration
from fluctara.cosmic.sonification import compile_sonification
from fluctara.profiles.codec import canonical_json


def _json_bytes(value: object) -> bytes:
    """Serialize canonical UTF-8 JSON with one terminal newline."""

    return (canonical_json(value) + "\n").encode()


def _zip(entries: dict[str, bytes]) -> bytes:
    """Build byte-stable ZIP data with fixed metadata and entry order."""

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, entries[name])
    return buffer.getvalue()


def build_lab_bundle(revisions: tuple[LabExploration, ...]) -> tuple[bytes, str]:
    """Compile the current revision and export every retained immutable version."""

    current = revisions[-1]
    audition = compile_sonification(current.snapshot.content.sonification_request)
    entries = {
        f"revisions/{revision.revision:04d}.json": _json_bytes(revision) for revision in revisions
    }
    entries["audition_package.zip"] = audition.archive
    entries["README.txt"] = (
        b"FLUCTARA Experimental Lab reproducibility bundle\n"
        b"Evidence label: exploratory_not_validated\n"
        b"This private export is not a product, validated result, efficacy claim or publication.\n"
        b"The nested audition package contains the exact mapping passport, IR, quality receipt, "
        b"transcript and WAV for the current revision.\n"
    )
    file_receipts: dict[str, dict[str, Any]] = {
        name: {"bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
        for name, payload in sorted(entries.items())
    }
    manifest = {
        "schema_id": "fluctara.cosmic-lab-bundle.v1",
        "exploration_id": current.exploration_id,
        "current_revision": current.revision,
        "revision_count": len(revisions),
        "evidence_label": "exploratory_not_validated",
        "promotion_allowed": False,
        "public_sharing_allowed": False,
        "audition_package_sha256": audition.archive_sha256,
        "files": file_receipts,
        "authority": (
            "private reproducibility export only; review required before claim or product use"
        ),
    }
    entries["manifest.json"] = _json_bytes(manifest)
    archive = _zip(entries)
    return archive, hashlib.sha256(archive).hexdigest()


def inspect_bundle_manifest(archive: bytes) -> dict[str, Any]:
    """Read the manifest from a generated bundle for runtime verification."""

    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        return cast(dict[str, Any], json.loads(bundle.read("manifest.json")))


__all__ = ["build_lab_bundle", "inspect_bundle_manifest"]
