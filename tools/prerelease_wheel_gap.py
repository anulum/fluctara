# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Name the wheels a prerelease interpreter still waits for
"""Say whether a dependency resolution failed only because wheels are not published yet.

A new CPython prerelease has its own ABI tag. A project that ships binary wheels follows weeks
or months later, and until then no resolution can succeed. That is not a fault of this
repository, but it is not a passed test either. This tool reads the report of ``uv pip compile``
and names the projects without a wheel. Every other reason, such as two requirements that
exclude each other, an unknown version or an unreachable index, stays a failure, and so does a
reason that this tool does not know.

Usage: ``python tools/prerelease_wheel_gap.py REPORT ABI``, for example with ``cp316``.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

_REASONS = re.compile(r"\bbecause (.+?), we can conclude that", re.DOTALL | re.IGNORECASE)
_MISSING_WHEEL = re.compile(
    r"([\w.-]+)\S* has no wheels with a matching Python ABI tag \(e\.g\., `(\w+)`\)"
)
_LINK = re.compile(
    r"\S+ depends on \S+|you require \S+|we know from \(\d+\) that \S+ cannot be used"
)


def missing_wheels(report: str, abi: str) -> list[str]:
    """Return the projects whose missing wheels are the whole reason of a failed resolution.

    Parameters
    ----------
    report : str
        What ``uv pip compile`` wrote to its error stream.
    abi : str
        The ABI tag of the interpreter, such as ``cp316``.

    Returns
    -------
    list[str]
        The names in alphabetical order, or an empty list when the report gives another reason.
    """
    names: set[str] = set()
    without_markers = re.sub(r"\{[^{}]*\}", "", report)
    for reasons in _REASONS.findall(without_markers):
        for reason in reasons.split(" and "):
            missing = _MISSING_WHEEL.fullmatch(reason)
            if missing and missing[2] == abi:
                names.add(missing[1])
            elif not _LINK.fullmatch(reason):
                return []
    return sorted(names)


def main(argv: list[str] | None = None) -> int:
    """Read the report named on the command line and print the missing wheels.

    Parameters
    ----------
    argv : list[str] | None
        Command-line arguments, or ``None`` for those of the process.

    Returns
    -------
    int
        0 when only wheels are missing, otherwise 1.
    """
    parser = argparse.ArgumentParser(description="Name the wheels a prerelease waits for.")
    parser.add_argument("report", type=Path, help="the error output of uv pip compile")
    parser.add_argument("abi", help="the ABI tag of the interpreter, such as cp316")
    arguments = parser.parse_args(argv)
    names = missing_wheels(arguments.report.read_text(encoding="utf-8"), arguments.abi)
    if not names:
        return 1
    print(f"no {arguments.abi} wheel is published for {', '.join(names)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
