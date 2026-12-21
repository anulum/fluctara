# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Built distributions carry their PEP 639 licence metadata and files
"""Refuse a built wheel or source distribution without its PEP 639 licence metadata.

Each distribution must declare core metadata version 2.4 or later, exactly one
``License-Expression`` equal to the expected SPDX expression, at least one
``License-File``, and must contain every file it names: below ``.dist-info/licenses/``
in a wheel and at the archive root in a source distribution. The release packaging
script runs this on every wheel and source distribution it builds.
"""

from __future__ import annotations

import argparse
import sys
import tarfile
import zipfile
from email.parser import HeaderParser
from pathlib import Path

EXPECTED_EXPRESSION = "AGPL-3.0-or-later"


def _metadata_and_names(path: Path) -> tuple[str, set[str], str]:
    """Return the core metadata text, member names and licence folder of one archive."""
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as wheel:
            names = set(wheel.namelist())
            metadata = [n for n in names if n.count("/") == 1 and n.endswith(".dist-info/METADATA")]
            if len(metadata) != 1:
                raise ValueError(f"{path.name}: expected one .dist-info/METADATA")
            return (
                wheel.read(metadata[0]).decode("utf-8"),
                names,
                metadata[0][: -len("METADATA")] + "licenses/",
            )
    if path.name.endswith(".tar.gz"):
        with tarfile.open(path) as sdist:
            names = {member.name for member in sdist.getmembers()}
            info = [n for n in names if n.count("/") == 1 and n.endswith("/PKG-INFO")]
            if len(info) != 1:
                raise ValueError(f"{path.name}: expected one top-level PKG-INFO")
            handle = sdist.extractfile(info[0])
            if handle is None:
                raise ValueError(f"{path.name}: PKG-INFO is not a regular file")
            return handle.read().decode("utf-8"), names, info[0][: -len("PKG-INFO")]
    raise ValueError(f"{path.name}: not a wheel or a .tar.gz source distribution")


def problems(path: Path, expression: str = EXPECTED_EXPRESSION) -> list[str]:
    """List every licence metadata problem of one built distribution.

    Parameters
    ----------
    path : Path
        A ``.whl`` or ``.tar.gz`` file.
    expression : str
        The SPDX licence expression the distribution must declare.

    Returns
    -------
    list[str]
        One message per problem; empty when the distribution conforms.
    """
    try:
        text, names, folder = _metadata_and_names(path)
    except (ValueError, OSError, zipfile.BadZipFile, tarfile.TarError) as error:
        return [str(error)]
    headers = HeaderParser().parsestr(text)
    found: list[str] = []
    version = tuple(int(part) for part in headers.get("Metadata-Version", "0").split("."))
    if version < (2, 4):
        found.append(
            f"{path.name}: Metadata-Version {headers.get('Metadata-Version')} is below 2.4"
        )
    expressions = headers.get_all("License-Expression") or []
    if expressions != [expression]:
        found.append(f"{path.name}: License-Expression {expressions} is not [{expression!r}]")
    files = headers.get_all("License-File") or []
    if not files:
        found.append(f"{path.name}: no License-File")
    found.extend(
        f"{path.name}: License-File {name} is missing from the archive"
        for name in files
        if folder + name not in names
    )
    return found


def main(argv: list[str] | None = None) -> int:
    """Check every distribution named on the command line and report each problem."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("distributions", nargs="+", type=Path)
    parser.add_argument("--expression", default=EXPECTED_EXPRESSION)
    args = parser.parse_args(argv)
    found = [item for path in args.distributions for item in problems(path, args.expression)]
    for item in found:
        print(item, file=sys.stderr)
    if not found:
        print(f"licence metadata: {len(args.distributions)} distributions conform")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
