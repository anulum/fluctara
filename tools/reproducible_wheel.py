# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reproducible native wheel inventories
"""Remove the build directory from the embedded Rust inventory before auditwheel repair.

The input is an unsigned wheel just produced by the pinned Maturin build.
Validate the original RECORD before rewriting it. Preserve the compiled code,
the package metadata and the complete CycloneDX dependency graph.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

from tools.rust_sbom import normalise


def _record(payloads: dict[str, bytes], record: str) -> bytes:
    """Encode the SHA-256 entries in the order used by Maturin."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for name, content in payloads.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=")
        writer.writerow((name, "sha256=" + digest.decode("ascii"), len(content)))
    writer.writerow((record, "", ""))
    return buffer.getvalue().encode()


def prepare_wheel(source: Path, destination: Path, workspace: Path) -> None:
    """Write a new wheel with checkout-independent Cargo package identifiers.

    Parameters
    ----------
    source : Path
        Raw Linux wheel produced by Maturin with SOURCE_DATE_EPOCH set.
    destination : Path
        Existing output directory for the prepared wheel.
    workspace : Path
        Cargo workspace used by the build.

    Raises
    ------
    ValueError
        The wheel inventory is inconsistent or still contains an absolute path.
    """
    with ZipFile(source) as archive:
        (record,) = (name for name in archive.namelist() if name.endswith(".dist-info/RECORD"))
        payloads = {name: archive.read(name) for name in archive.namelist() if name != record}
        if archive.read(record) != _record(payloads, record):
            raise ValueError("Maturin wheel contents disagree with RECORD")
        (inventory,) = (name for name in payloads if name.endswith(".cyclonedx.json"))
        document = normalise(json.loads(payloads[inventory]), workspace)
        payloads[inventory] = json.dumps(document, sort_keys=True, indent=2).encode() + b"\n"
        if b"file:///" in payloads[inventory]:
            raise ValueError("The engine inventory still contains an absolute path")
        payloads[record] = _record(payloads, record)
        with ZipFile(destination / source.name, mode="x") as output:
            for name, content in payloads.items():
                output.writestr(archive.getinfo(name), content)


def main() -> None:
    """Prepare a fresh Maturin wheel for the platform repair step."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    prepare_wheel(args.source, args.destination, Path("fluctara-rs"))


if __name__ == "__main__":
    main()
