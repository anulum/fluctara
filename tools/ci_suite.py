# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Run the unit suite in a local replica of the remote environment
"""Run an explicitly requested local suite using the remote job's dependency locks.

The project does not run its full suite locally by default: the remote job owns
it. That trade only holds while the remote job is the one being run, and it stops
holding when work is deliberately kept unpublished. This tool provisions a local
environment for separately authorised full-suite work. The default invocation
does not build environments or start the suite.

**What is replicated.** The unit job installs a hash-locked environment per
Python version, installs the package without dependencies, and runs
`pytest tests/` with a thirty-second per-test timeout and no coverage. Notably it
does *not* build the Rust extension, so the suite runs on the pure-Python floor;
a replica that had the compiled engine available would exercise different code
and agree with the remote job by accident rather than by construction.

**What is not.** The coverage shard needs PostgreSQL, the browser smoke needs the
end-to-end extra, and neither is in these lockfiles. A green run here is evidence
about the unit job and about nothing else, and this prints that boundary rather
than leaving a reader to infer a stronger claim from a passing exit code.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Final

#: Repository root, one level above `tools/`.
ROOT: Final = Path(__file__).resolve().parents[1]

#: Python versions the remote unit job runs, in its matrix order.
MATRIX: Final = ("3.15",)

#: Test command the remote job runs, after the environment is in place.
SUITE: Final = ("-m", "pytest", "tests/", "--tb=short", "-q", "--timeout=30")


def replica_path(version: str) -> Path:
    """Return where a version's replica environment lives.

    Parameters
    ----------
    version:
        Python version, as the remote matrix names it.

    Returns
    -------
    pathlib.Path
        Directory inside the repository, on the working disk and ignored by git.
    """
    return ROOT / f".venv-ci-py{version}"


def build_replica(version: str) -> None:
    """Create the hash-locked environment for one matrix entry.

    Parameters
    ----------
    version:
        Python version to build for.

    Raises
    ------
    SystemExit
        If the interpreter, the lockfile, or any installation step is missing or
        fails. A partially built replica would produce a result that looks like
        the remote job's and is not.
    """
    interpreter = f"python{version}"
    lockfile = ROOT / f"requirements/ci/requirements-ci-py{version}.txt"
    extra_locks = (
        ROOT / f"requirements/ci/requirements-ci-hdf5-py{version}.txt",
        ROOT / f"requirements/ci/requirements-ci-parquet-py{version}.txt",
    )
    for required in (lockfile, *extra_locks):
        if not required.is_file():
            raise SystemExit(f"no lockfile for {version}: {required.name} is absent")
    destination = replica_path(version)
    steps: list[list[str]] = [
        [interpreter, "-m", "venv", str(destination)],
        [str(destination / "bin" / "pip"), "install", "--quiet", "--upgrade", "pip"],
        [
            str(destination / "bin" / "pip"),
            "install",
            "--require-hashes",
            "-r",
            str(lockfile),
        ],
        *[
            [
                str(destination / "bin" / "pip"),
                "install",
                "--require-hashes",
                "--no-deps",
                "-r",
                str(extra_lock),
            ]
            for extra_lock in extra_locks
        ],
        [str(destination / "bin" / "pip"), "install", "-e", ".", "--no-deps"],
    ]
    for step in steps:
        print(f"  {Path(step[0]).name} {' '.join(step[1:])}", flush=True)
        result = subprocess.run(step, cwd=ROOT, check=False)  # noqa: S603 — fixed argv, no shell
        if result.returncode != 0:
            raise SystemExit(f"building the {version} replica failed at: {' '.join(step)}")


def confirm_replica(version: str) -> None:
    """Check Python major/minor and reject a discoverable compiled extension.

    This does not compare installed dependencies, OS packages, interpreter build
    provenance or runner resources. An existing environment can be stale.

    Parameters
    ----------
    version:
        Python version to check.

    Raises
    ------
    SystemExit
        If the interpreter is the wrong version, or the compiled extension is
        present (even if broken) — the remote unit job has neither, so a replica that has one
        is measuring something else.
    """
    interpreter = replica_path(version) / "bin" / "python"
    probe = (
        "import importlib.util, sys;"
        "engine = importlib.util.find_spec('fluctara_engine') is not None;"
        "print(f'{sys.version_info.major}.{sys.version_info.minor}', engine)"
    )
    result = subprocess.run(  # noqa: S603 — fixed argv, no shell
        [str(interpreter), "-c", probe], capture_output=True, text=True, cwd=ROOT, check=False
    )
    if result.returncode != 0:
        raise SystemExit(f"the {version} replica does not run: {result.stderr.strip()}")
    reported, engine = result.stdout.split()
    if reported != version:
        raise SystemExit(f"the {version} replica reports Python {reported}")
    if engine == "True":
        raise SystemExit(
            f"the {version} replica has the compiled extension; the remote unit job does not, "
            "so the suites would not be comparable"
        )


def main() -> int:
    """Build the replica if needed, then run the suite in it.

    Returns
    -------
    int
        The suite's own exit status.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", default=MATRIX[0], choices=MATRIX)
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="build the environment even when one is already present",
    )
    parser.add_argument(
        "--run-full-suite",
        action="store_true",
        help="explicitly request the separately authorised full local suite",
    )
    args = parser.parse_args()
    if not args.run_full_suite:
        parser.error("full local suite requires an explicit --run-full-suite request")

    destination = replica_path(args.python)
    if args.rebuild or not (destination / "bin" / "python").is_file():
        print(f"building the Python {args.python} replica in {destination.name}", flush=True)
        build_replica(args.python)
    confirm_replica(args.python)

    print(
        f"\nrunning the unit suite on Python {args.python} without the compiled extension.\n"
        "Local dependencies, OS packages and runner resources are not compared with CI.\n"
        "This is local suite evidence only: the coverage shard needs PostgreSQL and the\n"
        "browser smoke needs the end-to-end extra, and neither is in these lockfiles.\n",
        flush=True,
    )
    result = subprocess.run(  # noqa: S603 — fixed argv, no shell
        [str(destination / "bin" / "python"), *SUITE], cwd=ROOT, check=False
    )
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
