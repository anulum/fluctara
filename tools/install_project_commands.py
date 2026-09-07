# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Put this project's own commands on the operator's PATH
"""Install this project's commands on PATH, as symlinks to the tracked scripts.

The project's quality tools are only used if they are reachable the way any other
command is. Typing a path and remembering a flag set is how a check quietly stops
being run.

Symlinks rather than copies, and to the tracked scripts rather than to a build
artefact: an installed command is then always the version in the working tree,
so editing a tool and running it cannot disagree. The scripts keep their `.py`
suffix in the repository because the linters and the type checker only see files
they recognise, and an extensionless script silently escapes both; the installed
name drops it.

Nothing outside the destination directory is touched, an existing file that is
not one of these symlinks is never replaced, and `--uninstall` removes exactly
what was installed.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Final

#: Repository root, one level above `tools/`.
ROOT: Final = Path(__file__).resolve().parents[1]

#: Command name on PATH, and the tracked script it runs.
COMMANDS: Final = {
    "fluctara-doc-audit": "tools/documentation_audit.py",
    "fluctara-gate": "tools/scoped_gate.py",
    "fluctara-ci-suite": "tools/ci_suite.py",
}

#: Where commands are installed unless the operator names another directory.
DEFAULT_DESTINATION: Final = Path.home() / ".local" / "bin"


def on_path(destination: Path) -> bool:
    """Report whether a directory is on the current PATH.

    Parameters
    ----------
    destination:
        Directory the commands would be installed into.

    Returns
    -------
    bool
        True when the shell would find commands placed there.
    """
    entries = os.environ.get("PATH", "").split(os.pathsep)
    return any(entry and Path(entry).expanduser().resolve() == destination for entry in entries)


def install(destination: Path) -> int:
    """Create or refresh a symlink for every command.

    Parameters
    ----------
    destination:
        Directory to install into.

    Returns
    -------
    int
        Zero when every command is installed, one when any was refused.
    """
    destination.mkdir(parents=True, exist_ok=True)
    refused = 0
    for name, relative in COMMANDS.items():
        target = ROOT / relative
        link = destination / name
        if not target.is_file():
            print(f"  skip     {name}: {relative} does not exist")
            refused += 1
            continue
        if link.exists() and not link.is_symlink():
            print(f"  refused  {name}: a file that is not a symlink is already there")
            refused += 1
            continue
        if link.is_symlink():
            link.unlink()
        link.symlink_to(target)
        target.chmod(target.stat().st_mode | 0o111)
        print(f"  linked   {name} -> {relative}")
    return 1 if refused else 0


def uninstall(destination: Path) -> int:
    """Remove exactly the symlinks this installer creates.

    Parameters
    ----------
    destination:
        Directory to remove from.

    Returns
    -------
    int
        Zero always; a command that is not installed is not an error.
    """
    for name, relative in COMMANDS.items():
        link = destination / name
        if link.is_symlink() and link.resolve() == (ROOT / relative).resolve():
            link.unlink()
            print(f"  removed  {name}")
    return 0


def main() -> int:
    """Install or remove the project's commands.

    Returns
    -------
    int
        Zero on success, one when any command could not be installed.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, default=DEFAULT_DESTINATION)
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()

    destination = args.destination.expanduser().resolve()
    status = uninstall(destination) if args.uninstall else install(destination)
    if not args.uninstall and not on_path(destination):
        print(f"\n{destination} is not on PATH; the commands will not be found until it is")
    return status


if __name__ == "__main__":
    sys.exit(main())
