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

- It reads the library crates of the current workspace from ``cargo metadata``, and
  those of the baseline from ``cargo metadata`` of the baseline's own copy of the
  workspace, extracted from Git. Both sides count only packages with a library
  target, wherever their manifests live.
- A library crate present at the baseline but gone now is a removed public API, and
  the tool fails. A crate added since the baseline has nothing to compare against;
  the tool lists it.
- It fails when no crate is left to compare, when ``cargo semver-checks`` fails, and
  when the tool's own report does not show every named crate checked. A gate that
  checks nothing therefore fails instead of passing.

:func:`decide` makes every one of those decisions from the crate lists, the exit status
and the report; ``main`` only gathers them and prints the verdict.

Run it from the Rust workspace root (``fluctara-rs``) with the pinned
``cargo-semver-checks`` on ``PATH``::

    python3 ../tools/check_rust_semver.py --baseline-rev "$API_BASE"
"""

from __future__ import annotations

import argparse
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LIBRARY_KINDS = frozenset({"lib", "rlib", "cdylib", "staticlib", "proc-macro"})
"""Cargo target kinds that carry a public Rust API."""

_CHECKING = re.compile(r"^\s*Checking (\S+) v\S+ -> v\S+", re.MULTILINE)
_CHECKED = re.compile(r"^\s*Checked \[[^\]]*\] \d+ checks:", re.MULTILINE)


@dataclass(frozen=True)
class Verdict:
    """The gate's exit status and what it reports.

    Attributes
    ----------
    exit_code : int
        ``0`` only when every compared crate was checked and none broke its API.
    notes : tuple[str, ...]
        Lines for standard output.
    errors : tuple[str, ...]
        Lines for standard error, each a reason the gate fails.
    """

    exit_code: int
    notes: tuple[str, ...]
    errors: tuple[str, ...]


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


def workspace_metadata(workspace: Path) -> dict[str, Any]:
    """Read ``cargo metadata`` for the workspace rooted at ``workspace``, offline.

    Parameters
    ----------
    workspace : Path
        A directory holding the workspace's root ``Cargo.toml``.

    Returns
    -------
    dict[str, Any]
        The decoded metadata of the workspace's own packages.
    """
    output = subprocess.run(
        [
            "cargo",
            "metadata",
            "--no-deps",
            "--format-version",
            "1",
            "--offline",
            "--manifest-path",
            str(workspace / "Cargo.toml"),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    decoded: dict[str, Any] = json.loads(output)
    return decoded


def baseline_libraries(revision: str, workspace: Path) -> list[str]:
    """Return the library crates of the workspace as it was at ``revision``.

    The baseline's copy of the workspace directory is extracted from Git into a
    temporary directory and read with ``cargo metadata``, so its members are found
    the way Cargo finds them.

    Parameters
    ----------
    revision : str
        The baseline Git revision.
    workspace : Path
        The Rust workspace root inside the repository checkout.

    Returns
    -------
    list[str]
        The sorted library crates of the baseline workspace.
    """

    def git(*args: str) -> str:
        """Run one git command in the workspace and return its trimmed output."""
        return subprocess.run(
            ["git", *args], cwd=workspace, check=True, capture_output=True, text=True
        ).stdout.strip()

    # `git archive` run inside a subdirectory archives only that part of the tree, so
    # the tree of the workspace directory is archived from the repository root.
    top, prefix = git("rev-parse", "--show-toplevel"), git("rev-parse", "--show-prefix")
    archive = subprocess.run(
        ["git", "archive", "--format=tar", f"{revision}:{prefix}"],
        cwd=top,
        check=True,
        capture_output=True,
    ).stdout
    with tempfile.TemporaryDirectory(prefix="rust-semver-baseline-") as scratch:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(scratch, filter="data")
        return library_crates(workspace_metadata(Path(scratch)))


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


def compared_crates(current: Sequence[str], baseline: Sequence[str]) -> list[str]:
    """Return the library crates both revisions have, sorted.

    Parameters
    ----------
    current : Sequence[str]
        The current workspace's library crates.
    baseline : Sequence[str]
        The baseline workspace's library crates.

    Returns
    -------
    list[str]
        The crates ``cargo semver-checks`` must compare.
    """
    return sorted(set(current) & set(baseline))


def decide(
    current: Sequence[str],
    baseline: Sequence[str],
    returncode: int | None,
    report: str,
) -> Verdict:
    """Decide the gate's verdict from the crate lists and the comparison's result.

    Parameters
    ----------
    current : Sequence[str]
        The current workspace's library crates.
    baseline : Sequence[str]
        The baseline workspace's library crates.
    returncode : int | None
        The exit status of ``cargo semver-checks``, or ``None`` when it did not run.
    report : str
        Its combined standard output and error; empty when it did not run.

    Returns
    -------
    Verdict
        A failure for a workspace without libraries, a removed library crate, nothing
        to compare, a comparison that did not run or failed, or a crate the report does
        not show checked; otherwise success with the number of crates checked.
    """
    notes: list[str] = []
    errors: list[str] = []
    if not current:
        errors.append("no library crate found in the workspace")
    added = sorted(set(current) - set(baseline))
    removed = sorted(set(baseline) - set(current))
    compared = compared_crates(current, baseline)
    if added:
        notes.append("new since the baseline, nothing to compare: " + ", ".join(added))
    if removed:
        errors.append("library crates removed since the baseline: " + ", ".join(removed))
    if current and not compared:
        errors.append("no library crate exists at the baseline to compare")
    if errors:
        return Verdict(1, tuple(notes), tuple(errors))
    if returncode is None:
        return Verdict(1, tuple(notes), ("cargo semver-checks did not run",))
    if returncode != 0:
        status = returncode if returncode > 0 else 1
        return Verdict(status, tuple(notes), (f"cargo semver-checks exited {returncode}",))
    checked = set(checked_crates(report))
    unchecked = [crate for crate in compared if crate not in checked]
    if unchecked:
        return Verdict(1, tuple(notes), ("not checked: " + ", ".join(unchecked),))
    notes.append(f"checked {len(compared)} of {len(current)} library crates")
    return Verdict(0, tuple(notes), ())


def main(argv: Sequence[str] | None = None) -> int:
    """Gather the crate lists, run the comparison when it can pass, and print the verdict.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments; ``sys.argv[1:]`` when ``None``.

    Returns
    -------
    int
        The exit status :func:`decide` returns.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--baseline-rev", required=True, help="Git revision to compare with")
    args = parser.parse_args(argv)
    workspace = Path.cwd()

    current = library_crates(workspace_metadata(workspace))
    baseline = baseline_libraries(args.baseline_rev, workspace)
    compared = compared_crates(current, baseline)
    returncode: int | None = None
    report = ""
    if compared and set(baseline) <= set(current):
        command = ["cargo", "semver-checks"]
        for crate in compared:
            command += ["-p", crate]
        command += ["--default-features", "--baseline-rev", args.baseline_rev, "--color", "never"]
        result = subprocess.run(command, capture_output=True, text=True)
        returncode, report = result.returncode, result.stdout + result.stderr
        print(report, end="", flush=True)

    verdict = decide(current, baseline, returncode, report)
    for note in verdict.notes:
        print(f"check_rust_semver: {note}", flush=True)
    for error in verdict.errors:
        print(f"check_rust_semver: {error}", file=sys.stderr)
    return verdict.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
