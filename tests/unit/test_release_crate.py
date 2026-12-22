# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for the RO-Crate metadata of release evidence
"""Build a whole evidence archive from a small release and read its metadata back."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest
from tools.release_crate import CHECKSUMS_NAME, METADATA_NAME, crate_metadata
from tools.release_evidence import main
from tools.release_lifecycle import main as lifecycle

TAG = "v0.3.3"
PURL = "pkg:npm/fluctara-app@0.3.3"
PUBLISHED = "2026-12-09T18:49:48Z"


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _release(root: Path) -> tuple[Path, Path]:
    """Write a minimal web source tree and its verified distributions."""
    source, release = root / "source", root / "release"
    (source / "config").mkdir(parents=True)
    release.mkdir()
    (source / "package.json").write_text('{"name": "fluctara-app", "version": "0.3.3"}')
    component = {"name": "fluctara-app", "version": "0.3.3", "purl": PURL, "bom-ref": PURL}
    sbom = json.dumps(
        {"bomFormat": "CycloneDX", "metadata": {"component": component}, "components": []}
    ).encode()
    (source / "config/runtime-sbom.cdx.json").write_bytes(sbom)
    binding = f"{_digest(sbom)}  config/runtime-sbom.cdx.json\n".encode()
    (release / "SBOM.sha256").write_bytes(binding)
    archive = b"static export"
    (release / "fluctara-app-static.tar.gz").write_bytes(archive)
    (release / "SHA256SUMS").write_text(
        f"{_digest(archive)}  fluctara-app-static.tar.gz\n{_digest(binding)}  SBOM.sha256\n"
    )
    return source, release


@pytest.fixture
def evidence(tmp_path: Path) -> dict[str, bytes]:
    """Return every file of an archive that the command wrote."""
    source, release = _release(tmp_path)
    record, output = tmp_path / "lifecycle.json", tmp_path / "evidence.zip"
    lifecycle(["web", TAG, PUBLISHED, str(record)])
    main(
        ["web", TAG, str(source), str(release), str(record), str(output), "--no-public-advisories"]
    )
    with ZipFile(output) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _entities(document: bytes) -> dict[str, dict[str, Any]]:
    graph = json.loads(document)["@graph"]
    entities = {entity["@id"]: entity for entity in graph}
    assert len(entities) == len(graph)
    return entities


def test_descriptor_and_root_meet_the_specification(evidence: dict[str, bytes]) -> None:
    """Carry every property RO-Crate 1.3 requires of the descriptor and the root."""
    document = json.loads(evidence[METADATA_NAME])
    entities = _entities(evidence[METADATA_NAME])
    assert document["@context"] == "https://w3id.org/ro/crate/1.3/context"
    assert entities[METADATA_NAME] == {
        "@id": METADATA_NAME,
        "@type": "CreativeWork",
        "about": {"@id": "./"},
        "conformsTo": {"@id": "https://w3id.org/ro/crate/1.3"},
    }
    root = entities["./"]
    assert root["@type"] == "Dataset"
    assert root["datePublished"] == PUBLISHED
    assert TAG in root["name"]
    assert root["description"]
    assert entities[root["mainEntity"]["@id"]]["softwareVersion"] == "0.3.3"
    assert root["mainEntity"]["@id"] == PURL
    for reference in ("license", "author"):
        assert entities[root[reference]["@id"]]["name"]


def test_every_archived_file_is_described_once_with_its_digest(evidence: dict[str, bytes]) -> None:
    """List all files but the metadata itself, and repeat their true size and digest."""
    entities = _entities(evidence[METADATA_NAME])
    parts = [part["@id"] for part in entities["./"]["hasPart"]]
    assert sorted(parts) == sorted(evidence.keys() - {METADATA_NAME})
    for name in parts:
        entity = entities[name]
        assert entity["@type"] == "File"
        assert entity["description"]
        if name != CHECKSUMS_NAME:
            assert entity["sha256"] == _digest(evidence[name])
            assert entity["contentSize"] == str(len(evidence[name]))
    # The checksum list covers the metadata, so the metadata cannot state its digest.
    assert "sha256" not in entities[CHECKSUMS_NAME]
    listed = f"{_digest(evidence[METADATA_NAME])}  {METADATA_NAME}\n"
    assert listed in evidence[CHECKSUMS_NAME].decode()


def test_advisories_are_described_and_the_order_is_stable() -> None:
    """Describe an advisory pair, and write the same bytes for the same files."""
    files = {
        "advisories/ab/vex.csaf.json": b"{}",
        "advisories/ab/advisory.csaf.json": b"{}",
    }
    first = crate_metadata("api", "pkg:pypi/fluctara@1.0.0", "v1.0.0", PUBLISHED, files)
    again = crate_metadata(
        "api", "pkg:pypi/fluctara@1.0.0", "v1.0.0", PUBLISHED, dict(reversed(files.items()))
    )
    assert first == again
    entities = _entities(first)
    assert "advisory" in entities["advisories/ab/advisory.csaf.json"]["description"]
    assert "VEX" in entities["advisories/ab/vex.csaf.json"]["description"]


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("notes.txt", "No description"),
        (METADATA_NAME, "Reserved archive name"),
        (CHECKSUMS_NAME, "Reserved archive name"),
    ],
)
def test_refuse_a_file_it_cannot_describe(name: str, reason: str) -> None:
    """Refuse an unknown file rather than publish it without a meaning."""
    with pytest.raises(ValueError, match=reason):
        crate_metadata("web", PURL, TAG, PUBLISHED, {name: b""})
