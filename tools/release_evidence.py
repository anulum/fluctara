# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bind release evidence to verified distributions
"""Collect verified release records without uploading or signing them.

Use the exact tagged checkout, its verified distributions and a declaration
from tools.release_lifecycle. Supply only externally reviewed public advisory
pairs. Explicitly record an empty publication set when no documents are
being included. The latter makes no assertion about product impact.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from tools.release_advisories import collect
from tools.release_crate import CHECKSUMS_NAME, METADATA_NAME, crate_metadata
from tools.release_inventory import inventory
from tools.release_lifecycle import declaration


def _check_lifecycle(product: str, tag: str, data: bytes) -> str:
    """Recreate the complete per-release profile, check it and return the publication time."""
    doc = json.loads(data)
    events = doc.get("events") if isinstance(doc, dict) else None
    if not isinstance(events, list) or len(events) not in (1, 2):
        raise ValueError("Expected a release and optional replacement")
    replacement = None
    if len(events) == 2:
        ended = events[0]
        previous = ended["versions"][0]["range"].split("/", 1)[-1]
        replacement = ["v" + previous, ended["effective"], ended["published"]]
    published = str(events[-1]["published"])
    expected = declaration(product, tag, published, replacement)
    if data != (json.dumps(expected, indent=2, sort_keys=True) + "\n").encode():
        raise ValueError("Lifecycle declaration does not match the release")
    return published


def _archive(output: Path, files: dict[str, bytes]) -> None:
    """Write a reproducible evidence ZIP with a separate inner checksum manifest."""
    sums = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    )
    with ZipFile(output, "x", compression=ZIP_STORED) as archive:
        for name, content in sorted({**files, CHECKSUMS_NAME: sums.encode()}.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content)


def main(argv: Sequence[str] | None = None) -> None:
    """Prepare a release evidence archive from original documents and verified files.

    Parameters
    ----------
    argv : Sequence[str] or None
        Command arguments. The default reads the process argument list.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=("api", "web"))
    parser.add_argument("tag")
    parser.add_argument("source", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("lifecycle", type=Path)
    parser.add_argument("output", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--no-public-advisories", action="store_true")
    group.add_argument("--pair", action="append", nargs=2, type=Path, metavar=("ADVISORY", "VEX"))
    parser.add_argument("--schemas", type=Path, help="Directory of pinned CSAF and metric schemas")
    args = parser.parse_args(argv)
    if bool(args.pair) != bool(args.schemas):
        parser.error("provide --schemas exactly when including advisory pairs")

    lifecycle = args.lifecycle.read_bytes()
    published = _check_lifecycle(args.product, args.tag, lifecycle)
    release = inventory(args.product, args.tag, args.source, args.release)
    files = {**release.documents, "lifecycle.cle.json": lifecycle}
    notices = collect(release.product, args.pair or [], args.schemas)
    files.update(notices)
    index = {
        "product": release.product,
        "tag": args.tag,
        "packages": sorted(release.packages),
        "advisories": sorted(notices),
    }
    files["index.json"] = (json.dumps(index, sort_keys=True, indent=2) + "\n").encode()
    files[METADATA_NAME] = crate_metadata(args.product, release.product, args.tag, published, files)
    _archive(args.output, files)


if __name__ == "__main__":
    main()
