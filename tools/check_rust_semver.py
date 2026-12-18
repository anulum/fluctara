# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rust Public API Comparison Gate
"""Compare every Rust library crate's public API with a Git baseline, and prove it ran.

``cargo semver-checks --workspace`` skips every package with ``publish = false``. Every
crate of this workspace is unpublished, so that command checked nothing and still
exited 0. This tool names each library crate with ``-p`` instead.

- It reads the current crates from ``cargo metadata``.
- It keeps the crates that also exist at the baseline revision. A crate added since
  the baseline has nothing to compare against, and the tool reports it.
- A library crate present at the baseline but gone now is a removed public API, and
  the tool fails.
- After ``cargo semver-checks`` succeeds, it confirms from the tool's own report that
  every named crate was actually checked. A gate that checks nothing therefore fails
  instead of passing.

Run it from the Rust workspace root (``fluctara-rs``) with the pinned
``cargo-semver-checks`` on ``PATH``::

    python3 ../tools/check_rust_semver.py --baseline-rev "$API_BASE"
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

LIBRARY_KINDS = frozenset({"lib", "rlib", "cdylib", "staticlib", "proc-macro"})
"""Cargo target kinds that carry a public Rust API."""

_CHECKING = re.compile(r"^\s*Checking (\S+) v\S+ -> v\S+", re.MULTILINE)
_CHECKED = re.compile(r"^\s*Checked \[[^\]]*\] \d+ checks:", re.MULTILINE)


def library_crates(metadata: dict[str, Any]) -> list[str]:
    """Return the sorted names of the workspace packages that build a library.

    Parameters
    ----------
    metadata : dict[str, Any]
        The decoded output of ``cargo metadata --no-deps --format-version 1``.

    Returns
    -------
    list[str]
        Package names with at least one library-kind target.
    """
    return sorted(
        package["name"]
        for package in metadata["packages"]
        if any(LIBRARY_KINDS & set(target["kind"]) for target in package["targets"])
    )


def baseline_packages(revision: str, workspace: Path) -> set[str]:
    """Return the package names under ``crates/`` at ``revision``, read from Git.

    Parameters
    ----------
    revision : str
        The baseline Git revision.
    workspace : Path
        The Rust workspace root inside the repository checkout.

    Returns
    -------
    set[str]
        The ``[package] name`` of every ``crates/*/Cargo.toml`` at that revision.
    """
    prefix = subprocess.run(
        ["git", "rev-parse", "--show-prefix"],
        cwd=workspace,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    listing = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", revision, "--", "crates"],
        cwd=workspace,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    names: set[str] = set()
    for path in listing:
        parts = Path(path).parts
        if len(parts) != 3 or parts[0] != "crates" or parts[2] != "Cargo.toml":
            continue
        manifest = subprocess.run(
            ["git", "show", f"{revision}:{prefix}{path}"],
            cwd=workspace,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        package = tomllib.loads(manifest).get("package", {})
        if isinstance(package.get("name"), str):
            names.add(package["name"])
    return names


def checked_crates(report: str) -> list[str]:
    """Return the crates ``cargo semver-checks`` reports as checked, in report order.

    A crate counts only when its ``Checking`` line is followed by a ``Checked`` result
    line before the next crate starts.

    Parameters
    ----------
    report : str
        The tool's combined standard output and error.

    Returns
    -------
    list[str]
        The names of the crates whose checks ran.
    """
    starts = list(_CHECKING.finditer(report))
    checked: list[str] = []
    for index, start in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(report)
        if _CHECKED.search(report, start.end(), end):
            checked.append(start.group(1))
    return checked


def plan(current: Sequence[str], baseline: set[str]) -> tuple[list[str], list[str], list[str]]:
    """Split the current library crates by whether the baseline has them.

    Parameters
    ----------
    current : Sequence[str]
        The current workspace's library crates.
    baseline : set[str]
        The package names at the baseline revision.

    Returns
    -------
    tuple[list[str], list[str], list[str]]
        The crates to compare, the crates added since the baseline, and the baseline
        packages that are no longer library crates of the workspace, each sorted.
    """
    compared = sorted(crate for crate in current if crate in baseline)
    added = sorted(crate for crate in current if crate not in baseline)
    removed = sorted(baseline - set(current))
    return compared, added, removed


def unchecked_crates(compared: Sequence[str], report: str) -> list[str]:
    """Return the compared crates the report does not show as checked, sorted.

    Parameters
    ----------
    compared : Sequence[str]
        The crates passed to ``cargo semver-checks`` with ``-p``.
    report : str
        The tool's combined standard output and error.

    Returns
    -------
    list[str]
        Crates without a completed check; empty when every crate ran.
    """
    return sorted(set(compared) - set(checked_crates(report)))


def main(argv: Sequence[str] | None = None) -> int:
    """Run the comparison for every library crate and fail unless all of them ran.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``sys.argv[1:]`` when ``None``.

    Returns
    -------
    int
        ``0`` when every compared crate was checked and none broke its API.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--baseline-rev", required=True, help="Git revision to compare with")
    args = parser.parse_args(argv)
    workspace = Path.cwd()

    metadata = json.loads(
        subprocess.run(
            ["cargo", "metadata", "--no-deps", "--format-version", "1"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    )
    current = library_crates(metadata)
    if not current:
        print("check_rust_semver: no library crate found in the workspace", file=sys.stderr)
        return 1
    compared, added, removed = plan(current, baseline_packages(args.baseline_rev, workspace))
    if removed:
        print(
            "check_rust_semver: library crates removed since the baseline: " + ", ".join(removed),
            file=sys.stderr,
        )
        return 1
    if added:
        print("check_rust_semver: new since the baseline, nothing to compare: " + ", ".join(added))
    if not compared:
        print("check_rust_semver: no crate exists at the baseline to compare", file=sys.stderr)
        return 1

    command = ["cargo", "semver-checks"]
    for crate in compared:
        command += ["-p", crate]
    command += ["--default-features", "--baseline-rev", args.baseline_rev, "--color", "never"]
    result = subprocess.run(command, capture_output=True, text=True)
    report = result.stdout + result.stderr
    print(report, end="")
    if result.returncode != 0:
        return result.returncode

    unchecked = unchecked_crates(compared, report)
    if unchecked:
        print("check_rust_semver: not checked: " + ", ".join(unchecked), file=sys.stderr)
        return 1
    print(f"check_rust_semver: checked {len(compared)} of {len(current)} library crates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
