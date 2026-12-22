#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Environment alignment gate

"""Require every declaration of the same tool in this repository to agree.

`BROADCAST_2026-09-20_complete_environment_alignment_not_selective.md` makes the
whole environment one chain: a pre-commit hook `rev`, a `pyproject.toml` pin, a
hash-locked `requirements/ci/requirements-ci-*.txt` line, a workflow's toolchain field and a
container base image that name the same tool are one declaration set with one
answer. A dependency refresh regenerates the locks and leaves the hand-maintained
declarations behind, which is how a repository ends up split while every
individual file looks deliberate.

This gate enumerates each set and fails when its members disagree. It does not
decide what the answer should be — that is the dependency work's job under the
full-chain and remote-alignment rules — it only refuses a repository that gives
two answers at once.

Two locks for the same interpreter that both pin a package must pin the same
version: the jobs that install them test one product, so a package that is
1.64.1 in the typing job and 1.65.2 in the browser job means one of the two jobs
checks something that never ships. Locks for different interpreters may differ.

It also checks the container's Rust toolchain against the workspace's own
declared minimum, because a base image below `rust-version` cannot compile the
workspace at all and no version-comparison of the two CI fields would notice.

Run from anywhere inside the working tree::

    python3 tools/check_environment_alignment.py
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Declaration:
    """One place a version is declared, and what it says."""

    where: str
    value: str


@dataclass
class DeclarationSet:
    """Every declaration of one tool, and whether they agree."""

    tool: str
    declarations: list[Declaration] = field(default_factory=list)

    @property
    def values(self) -> set[str]:
        """Return the distinct answers this set gives."""
        return {declaration.value for declaration in self.declarations}

    @property
    def agrees(self) -> bool:
        """Return whether every declaration gives the same answer."""
        return len(self.values) <= 1


def repository_root() -> Path:
    """Return the top level of the working tree this script sits in."""
    top = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        check=True,
        cwd=Path(__file__).resolve().parent,
        text=True,
    ).stdout.strip()
    return Path(top)


def _read(root: Path, relative: str) -> str:
    path = root / relative
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _find(text: str, pattern: str) -> list[str]:
    """Return every capture of ``pattern``, anchoring ``^`` per line.

    MULTILINE matters: the generated hash locks declare one pin per line, and
    without it a gate that means to read them silently reads nothing — which
    under-reports exactly the files the alignment rule says drift.
    """
    return re.findall(pattern, text, flags=re.MULTILINE)


def python_tool_sets(root: Path) -> list[DeclarationSet]:
    """Build the declaration set for each pinned Python tool."""
    precommit = _read(root, ".pre-commit-config.yaml")
    pyproject = _read(root, "pyproject.toml")
    dockerfile = _read(root, "Dockerfile")
    locks = sorted(root.glob("requirements/ci/requirements-ci-*.txt"))

    sets: list[DeclarationSet] = []
    for tool in ("ruff", "mypy", "bandit", "maturin"):
        collected = DeclarationSet(tool)
        for rev in _find(precommit, rf"{tool}-pre-commit\s*\n\s*rev:\s*v?([0-9][^\s#]*)"):
            collected.declarations.append(Declaration(".pre-commit-config.yaml", rev))
        for pin in _find(pyproject, rf'"{tool}==([^"]+)"'):
            collected.declarations.append(Declaration("pyproject.toml", pin))
        for floor in _find(pyproject, rf'"{tool}>=([^",]+)"'):
            # A floor is a minimum, not a competing answer, but it must not sit
            # above the pinned answer.
            collected.declarations.append(Declaration("pyproject.toml (floor)", floor))
        for lock in locks:
            for pin in _find(lock.read_text(encoding="utf-8"), rf"^{tool}==([^\s\\]+)"):
                collected.declarations.append(Declaration(lock.name, pin))
        for pin in _find(dockerfile, rf"pip install[^\n]*\b{tool}==([^\s\\]+)"):
            collected.declarations.append(Declaration("Dockerfile", pin))
        if _find(dockerfile, rf"pip install[^\n]*\b{tool}\b(?!==)"):
            collected.declarations.append(Declaration("Dockerfile", "unpinned"))
        if collected.declarations:
            sets.append(collected)
    return sets


def rust_toolchain_set(root: Path) -> DeclarationSet:
    """Build the declaration set for the Rust toolchain."""
    collected = DeclarationSet("rust toolchain")
    for workflow in sorted((root / ".github" / "workflows").glob("*.yml")):
        text = workflow.read_text(encoding="utf-8")
        for pin in _find(text, r"toolchain:\s*([0-9][0-9.]*)"):
            collected.declarations.append(Declaration(workflow.name, pin))
    for image in _find(_read(root, "Dockerfile"), r"FROM\s+rust:([0-9][0-9.]*)"):
        collected.declarations.append(Declaration("Dockerfile", image))
    return collected


def python_runtime_set(root: Path) -> DeclarationSet:
    """Build the declaration set for the production Python runtime.

    The CI matrix deliberately spans several versions, so the container's base
    image and the interpreter the production host installs are compared here
    against the version the workflows use most, the primary runtime both are
    meant to mirror.
    """
    collected = DeclarationSet("runtime python")
    counts: dict[str, int] = {}
    for workflow in sorted((root / ".github" / "workflows").glob("*.yml")):
        for pin in _find(workflow.read_text(encoding="utf-8"), r'python-version:\s*"([0-9.]+)"'):
            counts[pin] = counts.get(pin, 0) + 1
    if counts:
        primary = max(counts, key=lambda key: counts[key])
        collected.declarations.append(Declaration("workflows (primary)", primary))
    for image in _find(_read(root, "Dockerfile"), r"FROM\s+python:([0-9][0-9.]*)"):
        collected.declarations.append(Declaration("Dockerfile", image))
    host = "deploy/python_environment.sh"
    for pin in _find(_read(root, host), r'^PRODUCTION_PYTHON="([0-9.]+)"'):
        collected.declarations.append(Declaration(host, pin))
    return collected


def lock_overlap_sets(root: Path) -> list[DeclarationSet]:
    """Build one set per package that two locks of the same interpreter both pin.

    Package names are compared in their normalised form (PEP 503), so
    ``types_jsonschema`` and ``types-jsonschema`` are one package.
    """
    by_package: dict[tuple[str, str], DeclarationSet] = {}
    for lock in sorted(root.glob("requirements/ci/requirements-ci-*.txt")):
        interpreter = re.search(r"py(\d+\.\d+)\.txt$", lock.name)
        if interpreter is None:
            continue
        # Two groups, so findall yields (name, version) pairs; _find is typed for one group.
        pins: list[tuple[str, str]] = re.findall(
            r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s\\;]+)",
            lock.read_text(encoding="utf-8"),
            flags=re.MULTILINE,
        )
        for name, pin in pins:
            key = (interpreter.group(1), re.sub(r"[-_.]+", "-", name).lower())
            collected = by_package.setdefault(
                key, DeclarationSet(f"{key[1]} in the Python {key[0]} locks")
            )
            collected.declarations.append(Declaration(lock.name, pin))
    return [collected for collected in by_package.values() if len(collected.declarations) > 1]


def msrv_problems(root: Path) -> list[str]:
    """Return a problem per base image below the workspace's declared minimum."""
    manifest = root / "fluctara-rs" / "Cargo.toml"
    if not manifest.is_file():
        return []
    workspace = tomllib.loads(manifest.read_text(encoding="utf-8"))
    declared = workspace.get("workspace", {}).get("package", {}).get("rust-version")
    if not isinstance(declared, str):
        return []
    minimum = tuple(int(part) for part in declared.split("."))
    problems: list[str] = []
    for image in _find(_read(root, "Dockerfile"), r"FROM\s+rust:([0-9][0-9.]*)"):
        used = tuple(int(part) for part in image.split(".") if part)
        if used < minimum[: len(used)]:
            problems.append(
                f"Dockerfile builds on rust:{image}, below the workspace's declared "
                f"rust-version {declared}; it cannot compile this workspace"
            )
    return problems


def report(sets: list[DeclarationSet], msrv: list[str], shared_pins: int | None = None) -> int:
    """Print every declaration set; return a process exit status.

    ``shared_pins`` counts the agreeing lock overlaps, which are summarised in one
    line rather than listed one package at a time.
    """
    print("Environment alignment gate")
    failed = False
    if shared_pins is not None:
        print(f"  OK    {shared_pins} packages pinned by several locks of one interpreter agree")
    for collected in sets:
        if collected.agrees:
            value = next(iter(collected.values), "—")
            print(f"  OK    {collected.tool}: {value} ({len(collected.declarations)} declarations)")
            continue
        failed = True
        print(f"  FAIL  {collected.tool} is declared {len(collected.values)} ways:")
        for declaration in sorted(collected.declarations, key=lambda item: item.where):
            print(f"          {declaration.value:<12} {declaration.where}")
    for problem in msrv:
        failed = True
        print(f"  FAIL  {problem}")
    if failed:
        print(
            "\nEvery declaration of one tool must give one answer, and that answer must be "
            "the newest compatible verified version. Advance them in the same batch."
        )
        return 1
    print("\nEvery declaration set agrees.")
    return 0


def main() -> int:
    """Audit every declaration set in this repository; return an exit status."""
    root = repository_root()
    sets = python_tool_sets(root)
    sets.append(rust_toolchain_set(root))
    sets.append(python_runtime_set(root))
    overlaps = lock_overlap_sets(root)
    sets.extend(collected for collected in overlaps if not collected.agrees)
    shared = sum(1 for collected in overlaps if collected.agrees)
    return report([s for s in sets if s.declarations], msrv_problems(root), shared)


if __name__ == "__main__":
    sys.exit(main())
