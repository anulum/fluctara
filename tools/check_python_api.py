# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Python public interface gate
"""Compare the public Python interface with a Git base and honour approved removals.

``griffe check`` reports every public name that is gone or changed since the base. It has
no way to accept a removal that was decided, so a deliberate one could never pass. This
tool runs the same comparison and accepts a removed name, or a parameter that is gone or has
moved, only when ``tools/python_api_removals.toml`` lists it with a reason. A field that
leaves a dataclass changes the constructor too, so each parameter needs its own entry.
A base class that a public class no longer has is named the same way, one entry each.
Every other finding, every line that it cannot read and a comparison that did not finish
fail the gate.

Run it from the repository root with the pinned ``griffe`` on ``PATH``::

    python tools/check_python_api.py "$API_BASE"
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REMOVALS = Path("tools/python_api_removals.toml")
_APPROVABLE = frozenset(
    {
        "Public object was removed",
        "Parameter was removed",
        "Positional parameter was moved",
    }
)
_LOST_BASE = re.compile(r"Base class was removed: \[(?P<base>[\w.]+)\] -> \[\]")
_FINDING = re.compile(r"src/(?P<module>\S+?)(?:/__init__)?\.py:\d+: (?P<name>\S+): (?P<what>.+)")


def approved_removals(document: str) -> dict[str, str]:
    """Read the approved removals.

    Parameters
    ----------
    document : str
        Content of ``tools/python_api_removals.toml``.

    Returns
    -------
    dict[str, str]
        The reason for each removed name.

    Raises
    ------
    ValueError
        An entry has no reason, or a name is listed twice.
    """
    approved: dict[str, str] = {}
    for entry in tomllib.loads(document).get("removed", []):
        name, reason = entry["name"], entry.get("reason", "").strip()
        if not reason or name in approved:
            raise ValueError(f"{name} needs one entry with a reason")
        approved[name] = reason
    return approved


def decide(
    returncode: int, report: str, approved: Mapping[str, str]
) -> tuple[list[str], list[str]]:
    """Sort the findings of the comparison into accepted removals and errors.

    Parameters
    ----------
    returncode : int
        Exit status of ``griffe check``: 0 without findings, 1 with findings.
    report : str
        Its report with one finding per line.
    approved : Mapping[str, str]
        As :func:`approved_removals` returns them.

    Returns
    -------
    tuple[list[str], list[str]]
        The accepted removals with their reasons, and the reasons why the gate fails.
    """
    accepted: list[str] = []
    errors: list[str] = []
    lines = [line for line in report.splitlines() if line.strip()]
    for line in lines:
        found = _FINDING.fullmatch(line)
        if found is None:
            errors.append(f"cannot read: {line}")
            continue
        module = found["module"].replace("/", ".")
        name = module if found["name"] == "<module>" else f"{module}.{found['name']}"
        lost_base = _LOST_BASE.fullmatch(found["what"])
        if lost_base is not None:
            name = f"{name}({lost_base['base']})"
        if (lost_base is not None or found["what"] in _APPROVABLE) and name in approved:
            accepted.append(f"{name}: {approved[name]}")
        else:
            errors.append(line)
    if returncode != bool(lines):
        errors.append(f"griffe exited {returncode} with {len(lines)} findings")
    return accepted, errors


def check(repository: Path, base: str, package: str = "fluctara") -> int:
    """Compare the package at ``HEAD`` with the package at ``base``.

    Parameters
    ----------
    repository : Path
        Root of the Git checkout, with the package below ``src``.
    base : str
        The Git revision to compare with.
    package : str
        Name of the package.

    Returns
    -------
    int
        0 when every finding is an approved removal, otherwise 1.
    """
    approved = approved_removals((repository / REMOVALS).read_text(encoding="utf-8"))
    command = ["griffe", "check", "--no-inspection", "--no-color", "--format", "oneline"]
    done = subprocess.run(
        [*command, "--search", "src", "--base-ref", "HEAD", "--against", base, package],
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
    )
    # Griffe writes its findings, like its own errors, to standard error.
    accepted, errors = decide(done.returncode, done.stderr, approved)
    for line in accepted:
        print(f"approved removal: {line}")
    if errors:
        print("\n".join(errors), file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(check(ROOT, sys.argv[1]))
