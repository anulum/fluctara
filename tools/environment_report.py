# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — How this workstation differs from the environment CI runs against
"""Report how a local environment differs from the one the remote job runs in.

A local run only means something if it ran against the environment CI runs
against, and a workstation legitimately differs from a runner on the optional
tiers. Those two facts together are why this is a **report and not a gate**: a
push must not be blocked because a machine lacks an optional extra, but a local
result must not be trusted before someone has looked at what differed.

Python major/minor, pinned distributions and local toolchain presence are
compared. Build provenance, compiled-extension presence and exact remote Rust
versions are not measured here; they are reported as limitations, never as
confirmed differences or proof of equivalence.

The comparison is separated from the collection on purpose. Comparing two
mappings is a pure function, so the calibration below can drift an interpreter,
a package version, an absent distribution and a missing toolchain and check that
each is named — and a report that has never been shown to notice a difference is
not evidence when it reports none.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING or __package__:
    from tools._process import run_command
else:
    from _process import run_command

#: Repository root, one level above `tools/`.
ROOT: Final = Path(__file__).resolve().parents[1]

#: Lockfile describing the environment most remote jobs install.
BASE_LOCKFILE: Final = ROOT / "requirements/ci/requirements-ci-py3.14.txt"

#: Matches a pinned distribution and its version in a lockfile.
PIN: Final = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([^\s;\\]+)", re.M)

#: Information this report does not collect or compare.
UNMEASURED: Final = {
    "interpreter build": "exact patch/build provenance is not compared",
    "native extension": "compiled-extension presence is not measured by this report",
    "Rust versions": "local presence is checked, but remote versions are not compared",
    "extra packages": "packages absent from the lockfile are not compared",
}


@dataclass(frozen=True)
class Difference:
    """One way the local environment differs from the remote one.

    Attributes
    ----------
    axis:
        What was compared.
    detail:
        What differed, in the form a reader can act on.
    """

    axis: str
    detail: str


def _output(argv: list[str]) -> str | None:
    """Run a command and return its output, or ``None`` when it cannot run.

    `check=False` suppresses a non-zero exit but not a missing executable, and a
    missing executable is exactly the drift this report exists to name — a
    toolchain that is absent locally. Raising there would crash the report on the
    difference it was asked about.

    Parameters
    ----------
    argv:
        Argument vector, run without a shell.

    Returns
    -------
    str or None
        Stripped standard output, or ``None`` when the command is absent or fails.
    """
    try:
        result = run_command(argv)
    except OSError:
        return None
    return result.stdout if result.returncode == 0 else None


def parse_pins(text: str) -> dict[str, str]:
    """Return the distributions and versions a lockfile pins.

    Parameters
    ----------
    text:
        Lockfile contents.

    Returns
    -------
    dict
        Distribution name, normalised the way an installed name would be, to the
        exact version pinned.
    """
    return {name.lower().replace("_", "-"): version for name, version in PIN.findall(text)}


def installed_distributions(interpreter: Path) -> dict[str, str]:
    """Return what an environment actually has installed.

    Parameters
    ----------
    interpreter:
        Python executable of the environment to inspect.

    Returns
    -------
    dict
        Distribution name to version, empty when the environment cannot be read.
    """
    probe = (
        "import importlib.metadata as m;"
        "print('\\n'.join(f'{d.metadata[\"Name\"]}=={d.version}'"
        " for d in m.distributions() if d.metadata['Name']))"
    )
    output = _output([str(interpreter), "-c", probe])
    return {} if output is None else parse_pins(output)


def compare_distributions(pinned: dict[str, str], installed: dict[str, str]) -> list[Difference]:
    """Compare a lockfile against what an environment holds.

    Parameters
    ----------
    pinned:
        What the remote job installs.
    installed:
        What the local environment holds.

    Returns
    -------
    list of Difference
        One entry per distribution that is absent locally or held at another
        version. Extra local distributions are not reported: a workstation
        carrying more than a runner is expected and reporting it would bury the
        differences that matter.
    """
    differences: list[Difference] = []
    for name, version in sorted(pinned.items()):
        local = installed.get(name)
        if local is None:
            differences.append(Difference("distribution", f"{name} {version} is not installed"))
        elif local != version:
            differences.append(
                Difference("distribution", f"{name} is {local} locally and {version} remotely")
            )
    return differences


def interpreter_version(interpreter: Path) -> str:
    """Return an environment's Python version.

    Parameters
    ----------
    interpreter:
        Python executable to ask.

    Returns
    -------
    str
        Dotted version, or ``"unavailable"`` when the interpreter does not run.
    """
    output = _output(
        [str(interpreter), "-c", "import sys;print('.'.join(map(str, sys.version_info[:3])))"]
    )
    return "unavailable" if output is None else output.strip()


def toolchain_versions() -> dict[str, str]:
    """Return the local Rust toolchain versions.

    Returns
    -------
    dict
        Tool name to reported version, or ``"absent"`` when the tool is missing.
        The remote job resolves its toolchain through a pinned action, so this
        axis is reported rather than compared: there is no single version in the
        repository to compare against.
    """
    versions: dict[str, str] = {}
    for tool in ("rustc", "cargo"):
        output = _output([tool, "--version"])
        versions[tool] = "absent" if output is None else output.strip()
    return versions


def report(interpreter: Path, lockfile: Path) -> list[Difference]:
    """Compare one environment against the remote one.

    Parameters
    ----------
    interpreter:
        Python executable of the environment to inspect.
    lockfile:
        Lockfile the remote job installs.

    Returns
    -------
    list of Difference
        Every difference found, in axis order.
    """
    differences: list[Difference] = []
    if not lockfile.is_file():
        return [Difference("lockfile", f"{lockfile.name} is absent, so nothing can be compared")]

    local_version = interpreter_version(interpreter)
    remote_version = re.search(r"py(\d+\.\d+)", lockfile.name)
    if remote_version is not None and ".".join(
        local_version.split(".")[:2]
    ) != remote_version.group(1):
        differences.append(
            Difference(
                "interpreter",
                f"local Python {local_version} against {remote_version.group(1)} remotely",
            )
        )
    differences.extend(
        compare_distributions(
            parse_pins(lockfile.read_text()), installed_distributions(interpreter)
        )
    )
    for tool, version in toolchain_versions().items():
        if version == "absent":
            differences.append(Difference("toolchain", f"{tool} is not installed locally"))
    return differences


def main(argv: list[str] | None = None) -> int:
    """Print measured differences and the explicitly unmeasured boundaries.

    Parameters
    ----------
    argv:
        Arguments to parse; the process arguments by default.

    Returns
    -------
    int
        Always zero. This is a report: a workstation differing from a runner on
        an optional tier is not a failure, and returning non-zero would turn it
        into a gate that blocks a push for a difference that does not matter.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interpreter", type=Path, default=ROOT / ".venv" / "bin" / "python")
    parser.add_argument("--lockfile", type=Path, default=BASE_LOCKFILE)
    args = parser.parse_args(argv)

    differences = report(args.interpreter, args.lockfile)
    print(f"environment report: {args.interpreter} against {args.lockfile.name}\n")
    if differences:
        for difference in differences:
            print(f"  {difference.axis:14s} {difference.detail}")
    else:
        print("  every compared axis agrees")
    print("\n  unmeasured boundaries (not evidence of agreement or difference):")
    for axis, reason in UNMEASURED.items():
        print(f"  {axis:14s} {reason}")
    print(f"\n{len(differences)} difference(s). This is a report, not a gate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
