# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local cross-reference inventories for the Sphinx build
"""Check the reference inventories offline and renew them on explicit request."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory

# The base URI still points readers at the publisher. Each class must survive a refresh.
_PROJECTS = {
    "FastAPI": ("https://fastapi.tiangolo.com/", "fastapi.FastAPI"),
    "NumPy": ("https://numpy.org/doc/stable/", "numpy.ndarray"),
    "Python": ("https://docs.python.org/3", "dict"),
    "SQLAlchemy": ("https://docs.sqlalchemy.org/en/20/", "sqlalchemy.engine.Engine"),
}


def _checksums(directory: Path) -> str:
    """Return the complete inventory list in sha256sum order and format."""
    lines = []
    for project in _PROJECTS:
        name = f"{project.lower()}.inv"
        digest = hashlib.sha256((directory / name).read_bytes()).hexdigest()
        lines.append(f"{digest}  {name}\n")
    return "".join(lines)


def intersphinx_mapping(directory: Path) -> dict[str, tuple[str, str]]:
    """Give Sphinx only local inventory paths after checking all four digests."""
    if (directory / "SHA256SUMS").read_text(encoding="ascii") != _checksums(directory):
        raise ValueError(f"Inventory checksums differ in {directory}. Check the files against Git.")
    return {
        name.lower(): (base, str(directory / f"{name.lower()}.inv"))
        for name, (base, _) in _PROJECTS.items()
    }


def install_inventories(source: Path, destination: Path) -> None:
    """Check all staged files before moving them into the adjacent inventory directory."""
    for project, (_, symbol) in _PROJECTS.items():
        path = source / f"{project.lower()}.inv"
        header = path.read_bytes().split(b"\n", 4)
        if (
            len(header) != 5
            or header[0] != b"# Sphinx inventory version 2"
            or header[1] != f"# Project: {project}".encode()
            or not header[2].startswith(b"# Version: ")
            or not header[2][len(b"# Version: ") :].strip()
            or header[3] != b"# The remainder of this file is compressed using zlib."
        ):
            raise ValueError(f"{path.name} is not a version 2 inventory for {project}")
        inflater = zlib.decompressobj()
        body = inflater.decompress(header[4], 8 * 1024 * 1024)
        if not inflater.eof or inflater.unused_data:
            raise ValueError(f"{path.name} needs one complete zlib stream of at most 8 MiB")
        if not any(line.startswith(f"{symbol} py:class ") for line in body.decode().splitlines()):
            raise ValueError(f"{path.name} has no class entry for {symbol}")

    destination.mkdir(exist_ok=True)
    manifest = source / "SHA256SUMS"
    manifest.write_text(_checksums(source), encoding="ascii", newline="\n")
    for project in _PROJECTS:
        name = f"{project.lower()}.inv"
        (source / name).replace(destination / name)
    manifest.replace(destination / manifest.name)


def main() -> None:
    """Verify the checked-in bytes by default. Only --refresh contacts the publishers."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh", action="store_true", help="download and replace all inventories"
    )
    directory = Path(__file__).resolve().parents[1] / "docs/sphinx/_intersphinx"
    if parser.parse_args().refresh:
        curl = [
            "curl",
            "-q",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--proto",
            "=https",
            "--max-time",
            "60",
            "--max-filesize",
            "4194304",
        ]
        with TemporaryDirectory(dir=directory.parent) as temporary:
            staging = Path(temporary)
            for project, (base, _) in _PROJECTS.items():
                subprocess.run(
                    [
                        *curl,
                        "--output",
                        str(staging / f"{project.lower()}.inv"),
                        f"{base.rstrip('/')}/objects.inv",
                    ],
                    check=True,
                )
            install_inventories(staging, directory)
    for name, (base, path) in intersphinx_mapping(directory).items():
        print(f"{name}  {base}  {path}")


if __name__ == "__main__":
    main()
