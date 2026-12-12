# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ratchet production Python function complexity
"""Measure Ruff C901 findings and reject new or more complex functions."""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_BASELINE = _ROOT / "tools" / "complexity_baseline.json"
_FINDING = re.compile(r"`([^`]+)` is too complex \((\d+) > \d+\)")


def _definitions(
    node: ast.AST, parent: tuple[str, ...] = ()
) -> Iterator[tuple[tuple[int, str], str]]:
    """Map a Ruff source location to its enclosing class and function names."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = (*parent, child.name)
            yield (child.lineno, child.name), ".".join(name)
            yield from _definitions(child, name)
        else:
            yield from _definitions(child, parent)


def measure() -> dict[str, int]:
    """Return the highest observed C901 score for each qualified function."""
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--select",
            "C901",
            "--ignore-noqa",
            "--config",
            "lint.mccabe.max-complexity=10",
            "--output-format",
            "json",
            "src/fluctara",
        ],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if process.returncode not in (0, 1):
        raise ValueError(f"Ruff complexity measurement failed: {process.stderr.strip()}")

    measured: dict[str, int] = {}
    definitions: dict[Path, dict[tuple[int, str], str]] = {}
    for finding in json.loads(process.stdout):
        path = _ROOT / finding["filename"]
        relative = path.relative_to(_ROOT)
        match = _FINDING.fullmatch(finding["message"])
        if finding["code"] != "C901" or match is None:
            raise ValueError(f"Unrecognized complexity finding: {finding!r}")
        if path not in definitions:
            definitions[path] = dict(_definitions(ast.parse(path.read_text(encoding="utf-8"))))
        location = (finding["location"]["row"], match[1])
        name = definitions[path][location]
        key = f"{relative.as_posix()}:{name}"
        measured[key] = max(measured.get(key, 0), int(match[2]))
    return measured


def main() -> None:
    """Compare the measured functions with the checked-in limits."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true", help="emit a fresh measurement as JSON")
    args = parser.parse_args()

    measured = measure()
    if args.measure:
        print(json.dumps(measured, indent=2, sort_keys=True))
        return

    baseline = json.loads(_BASELINE.read_text(encoding="utf-8"))
    regressions = [
        f"{function}: complexity {score} exceeds {baseline.get(function, 10)}"
        for function, score in sorted(measured.items())
        if score > baseline.get(function, 10)
    ]
    if regressions:
        raise SystemExit("\n".join(regressions))
    print(f"Python complexity ratchet passed ({len(measured)} functions above 10).")


if __name__ == "__main__":
    main()
