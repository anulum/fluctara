# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — App API Consumption Copy Check
"""Check that the server's copy of the app's consumption snapshot is the app's current one.

The API surface ledger decides which routes the app uses from
``src/fluctara/api/v1/app_api_consumption.json``. That file is a copy of
``fluctara-app/config/api-consumption.json``, because CI in one repository cannot read
the other. A stale copy is the dangerous direction: a route the app started calling
after the copy was taken would look unused.

The tool compares the two files byte for byte and contacts nothing. When the sibling
app repository or its snapshot is absent, the check fails closed with exit status 1
instead of passing quietly; pass ``--app-root`` when ``fluctara-app`` is checked out
at another path. ``--update`` replaces the copy; the source commit recorded in
:mod:`fluctara.api.v1.surface_ledger` must then be updated in the same commit.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

COPY_PATH = Path("src/fluctara/api/v1/app_api_consumption.json")
APP_SNAPSHOT = Path("config/api-consumption.json")
DEFAULT_APP_ROOT = Path("../fluctara-app")


def compare(copy: Path, source: Path) -> str | None:
    """Return why the copy differs from the source snapshot, or ``None`` when identical.

    Parameters
    ----------
    copy : Path
        The server's committed copy.
    source : Path
        The app's snapshot.

    Returns
    -------
    str | None
        A one-line reason, or ``None`` when both files hold the same bytes.
    """
    if not copy.is_file():
        return f"{copy} is missing"
    if copy.read_bytes() != source.read_bytes():
        return f"{copy} differs from {source}"
    return None


def main(argv: list[str] | None = None) -> int:
    """Compare or update the copy and report the result.

    Parameters
    ----------
    argv : list[str] | None
        Command-line arguments; ``sys.argv`` when ``None``.

    Returns
    -------
    int
        ``0`` when the copy is current or was updated; ``1`` when the copy is stale or
        missing, or when the sibling app snapshot is absent.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=DEFAULT_APP_ROOT)
    parser.add_argument("--copy", type=Path, default=COPY_PATH)
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args(argv)
    source = args.app_root / APP_SNAPSHOT
    if not source.is_file():
        print(
            f"{source} is absent from this checkout; pass --app-root pointing to fluctara-app",
            file=sys.stderr,
        )
        return 1
    if args.update:
        shutil.copyfile(source, args.copy)
        print(f"copied {source} to {args.copy}; record the app commit in surface_ledger.py")
        return 0
    reason = compare(args.copy, source)
    if reason is not None:
        print(f"{reason}; run with --update and record the app commit", file=sys.stderr)
        return 1
    print(f"{args.copy} matches {source}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
