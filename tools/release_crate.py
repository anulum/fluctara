# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Describe a release evidence archive as an RO-Crate
"""Write the RO-Crate 1.3 metadata of a release evidence archive.

The metadata names every file, says what it is and repeats its SHA-256, so a
research archive can read the evidence without knowing this project. It adds
no claim: the files and the release stay the authority.

Specification: https://www.researchobject.org/ro-crate/specification/1.3/
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

#: File name the specification fixes for the metadata document.
METADATA_NAME = "ro-crate-metadata.json"

#: Checksum list of the archive. It covers the metadata, so the metadata gives no digest for it.
CHECKSUMS_NAME = "SHA256SUMS"

_VERSION = "https://w3id.org/ro/crate/1.3"
_LICENCE = "https://spdx.org/licenses/AGPL-3.0-or-later.html"
_AUTHOR = "https://orcid.org/0009-0009-3560-0851"
_TITLES = {"api": "Fluctara", "web": "Fluctara web application"}


def _file_description(name: str) -> str:
    """Say what one archived file is, from the fixed layout of the archive."""
    known = {
        "index.json": "Application, package URLs and advisory paths of this archive.",
        "lifecycle.cle.json": "Release and support dates as a CLE declaration (ECMA-428).",
        "release/SHA256SUMS": "Checksums of the released distributions.",
        "release/SBOM.sha256": "Checksums that bind the source inventories to the release.",
        CHECKSUMS_NAME: "Checksums of every other file in this archive.",
    }
    if name in known:
        return known[name]
    if name.endswith(".cdx.json"):
        return "Software bill of materials (CycloneDX) from the tagged source."
    if name.endswith("/advisory.csaf.json"):
        return "Public security advisory (CSAF)."
    if name.endswith("/vex.csaf.json"):
        return "Statement on whether the product is affected (CSAF VEX)."
    raise ValueError(f"No description for the archived file {name}")


def _file_entity(name: str, content: bytes | None) -> dict[str, Any]:
    """Describe one file, with its size and digest when the content is settled."""
    entity: dict[str, Any] = {
        "@id": name,
        "@type": "File",
        "description": _file_description(name),
        "encodingFormat": "application/json" if name.endswith(".json") else "text/plain",
        "name": name,
    }
    if content is not None:
        entity["contentSize"] = str(len(content))
        entity["sha256"] = hashlib.sha256(content).hexdigest()
    return entity


def crate_metadata(
    product: str, identifier: str, tag: str, published: str, files: Mapping[str, bytes]
) -> bytes:
    """Return the metadata document for an evidence archive.

    Parameters
    ----------
    product : str
        Either api or web.
    identifier : str
        Versioned package URL of the application.
    tag : str
        Release tag, including ``v``.
    published : str
        Publication time of the release, in UTC.
    files : Mapping[str, bytes]
        Archived files by name, without this document and the checksum list.

    Returns
    -------
    bytes
        Formatted JSON-LD with a stable order.

    Raises
    ------
    ValueError
        A file has no description, or its name is reserved.
    """
    if reserved := {METADATA_NAME, CHECKSUMS_NAME} & files.keys():
        raise ValueError(f"Reserved archive name: {', '.join(sorted(reserved))}")
    title = _TITLES[product]
    entities = [_file_entity(name, content) for name, content in sorted(files.items())]
    entities.append(_file_entity(CHECKSUMS_NAME, None))
    graph = [
        {
            "@id": METADATA_NAME,
            "@type": "CreativeWork",
            "about": {"@id": "./"},
            "conformsTo": {"@id": _VERSION},
        },
        {
            "@id": "./",
            "@type": "Dataset",
            "author": {"@id": _AUTHOR},
            "datePublished": published,
            "description": (
                f"Checksums, software bills of materials, support dates and public security "
                f"records of {title} {tag}. A user can check a downloaded release against them."
            ),
            "hasPart": [{"@id": entity["@id"]} for entity in entities],
            "license": {"@id": _LICENCE},
            "mainEntity": {"@id": identifier},
            "name": f"Release evidence of {title} {tag}",
        },
        {
            "@id": identifier,
            "@type": "SoftwareApplication",
            "name": title,
            "softwareVersion": tag.removeprefix("v"),
            "url": "https://fluctara.com",
        },
        {"@id": _AUTHOR, "@type": "Person", "name": "Miroslav Šotek"},
        {
            "@id": _LICENCE,
            "@type": "CreativeWork",
            "description": "Free software licence. A commercial licence is available on request.",
            "name": "GNU Affero General Public License v3.0 or later",
        },
        *entities,
    ]
    document = {"@context": f"{_VERSION}/context", "@graph": graph}
    return (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
