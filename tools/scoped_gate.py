#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scoped pre-commit checks for the paths a change touches
"""Run the scoped checks a commit is gated on, over the paths a change touches.

The commit gate requires lint, formatting and strict typing to pass on the
touched scope before anything is staged. Those are three commands with different
flags, and the flags matter: the type check must be invoked the way the
continuous integration job invokes it, or a local pass and a remote failure mean
the same code.

This runs them as one command and reports each outcome separately, so a failure
names which check failed rather than leaving the reader to infer it from a wall
of output. It deliberately does not run the test suite: that is a different
question with a different cost, and `fluctara-ci-suite` answers it.

Rust paths are recognised and routed to `cargo fmt --check` and
`cargo clippy -- -D warnings` for the crate that owns them, so a change spanning
both languages needs one command rather than two.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

#: Repository root, one level above `tools/`.
ROOT: Final = Path(__file__).resolve().parents[1]

#: Rust workspace directory.
RUST_WORKSPACE: Final = ROOT / "fluctara-rs"

#: Type-check flags, matching what `ci-static-analysis.yml` invokes.
#:
#: Kept identical on purpose. A stricter local invocation would fail on code the
#: remote gate accepts, and a looser one would pass code the remote gate refuses;
#: either way the local result would stop predicting the remote one.
MYPY_FLAGS: Final = ("--ignore-missing-imports",)


@dataclass(frozen=True)
class Outcome:
    """One check's result.

    Attributes
    ----------
    name:
        Which check ran.
    passed:
        Whether it exited zero.
    output:
        What it printed, kept for a failure report.
    """

    name: str
    passed: bool
    output: str


def _python(command: list[str]) -> list[str]:
    """Return the command run through the project environment when there is one.

    Parameters
    ----------
    command:
        Arguments after the interpreter, beginning with `-m`.

    Returns
    -------
    list of str
        A full argument vector.
    """
    interpreter = ROOT / ".venv" / "bin" / "python"
    return [str(interpreter) if interpreter.is_file() else sys.executable, *command]


def run(name: str, argv: list[str], cwd: Path) -> Outcome:
    """Run one check and capture its result.

    Parameters
    ----------
    name:
        Label for the report.
    argv:
        Argument vector, passed without a shell.
    cwd:
        Directory to run in.

    Returns
    -------
    Outcome
        What happened.
    """
    result = subprocess.run(  # noqa: S603 — fixed argv, no shell
        argv, capture_output=True, text=True, cwd=cwd, check=False
    )
    return Outcome(name, result.returncode == 0, result.stdout + result.stderr)


def crates_for(paths: list[Path]) -> list[str]:
    """Return the crates that own the given Rust paths.

    Parameters
    ----------
    paths:
        Paths a change touches.

    Returns
    -------
    list of str
        Crate names, without duplicates, in a stable order.
    """
    crates: list[str] = []
    for path in paths:
        try:
            relative = path.resolve().relative_to(RUST_WORKSPACE / "crates")
        except ValueError:
            continue
        crate = relative.parts[0]
        if crate not in crates:
            crates.append(crate)
    return crates


def main() -> int:
    """Run every applicable check over the given paths.

    Returns
    -------
    int
        Zero when every check passed, one otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="files or directories a change touches")
    parser.add_argument(
        "--fix",
        action="store_true",
        help="apply the formatters instead of only checking them",
    )
    args = parser.parse_args()

    missing = [path for path in args.paths if not path.exists()]
    if missing:
        parser.error(f"no such path: {', '.join(str(path) for path in missing)}")

    python_paths = [path for path in args.paths if path.suffix == ".py" or path.is_dir()]
    rust_crates = crates_for(args.paths)
    if not python_paths and not rust_crates:
        parser.error("nothing to check: give Python paths or paths inside a Rust crate")

    outcomes: list[Outcome] = []
    if python_paths:
        names = [str(path) for path in python_paths]
        format_argv = _python(["-m", "ruff", "format", *([] if args.fix else ["--check"]), *names])
        outcomes.append(run("ruff check", _python(["-m", "ruff", "check", *names]), ROOT))
        outcomes.append(run("ruff format", format_argv, ROOT))
        outcomes.append(run("mypy", _python(["-m", "mypy", *names, *MYPY_FLAGS]), ROOT))
    for crate in rust_crates:
        fmt = ["cargo", "fmt", "-p", crate, *([] if args.fix else ["--check"])]
        outcomes.append(run(f"cargo fmt [{crate}]", fmt, RUST_WORKSPACE))
        outcomes.append(
            run(
                f"cargo clippy [{crate}]",
                ["cargo", "clippy", "-p", crate, "--all-targets", "--", "-D", "warnings"],
                RUST_WORKSPACE,
            )
        )

    failed = [outcome for outcome in outcomes if not outcome.passed]
    for outcome in outcomes:
        print(f"  {'pass' if outcome.passed else 'FAIL'}  {outcome.name}")
    for outcome in failed:
        print(f"\n----- {outcome.name} -----\n{outcome.output.rstrip()}")
    print(f"\n{len(outcomes) - len(failed)} of {len(outcomes)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
