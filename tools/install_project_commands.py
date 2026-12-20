# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Put this project's own commands on the operator's PATH
"""Install this project's commands on PATH, as launchers for the tracked scripts.

The project's quality tools are only used if they are reachable the way any other
command is. Typing a path and remembering a flag set is how a check quietly stops
being run.

Each command is a launcher that names the project's own interpreter and the
script it runs. Not a symlink: the scripts follow the repository convention of
carrying the licence header first and no interpreter line, and an executable text
file without one is handed to the shell, which then reads the module docstring as
commands. That failed exactly once, silently enough to produce a suite run under
the wrong interpreter and eighty-three import errors that looked like a code
defect. A launcher also pins *which* interpreter runs the tool, where an
interpreter line would have taken whichever came first on PATH.

Not a copy either: the launcher points at the working tree, so editing a tool and
running it cannot disagree.

Nothing outside the destination directory is touched, an existing file that is not
one of these launchers is never replaced, every installed command is executed once
to prove it runs, and `--uninstall` removes exactly what was installed.
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING or __package__:
    from tools._process import run_command
else:
    from _process import run_command

#: Repository root, one level above `tools/`.
ROOT: Final = Path(__file__).resolve().parents[1]

#: Command name on PATH, and the tracked script it runs.
COMMANDS: Final = {
    "fluctara-doc-audit": "tools/documentation_audit.py",
    "fluctara-gate": "tools/scoped_gate.py",
    "fluctara-ci-suite": "tools/ci_suite.py",
    "fluctara-env-report": "tools/environment_report.py",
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


#: Second line of every launcher, used to recognise one this installer wrote.
LAUNCHER_MARK: Final = "# fluctara project command launcher"


def launcher_text(relative: str) -> str:
    """Return the launcher that runs one script under the project interpreter.

    Parameters
    ----------
    relative:
        Repository-relative path of the script to run.

    Returns
    -------
    str
        A shell launcher naming the project environment, falling back to the
        interpreter on PATH when the environment is absent.
    """
    interpreter = shlex.quote(str(ROOT / ".venv" / "bin" / "python"))
    script = shlex.quote(str(ROOT / relative))
    return (
        f"#!/bin/sh\n{LAUNCHER_MARK}\n"
        f"if [ -x {interpreter} ]; then\n"
        f'  exec {interpreter} {script} "$@"\n'
        "fi\n"
        f'exec python3 {script} "$@"\n'
    )


def is_ours(path: Path) -> bool:
    """Report whether a file is a launcher this installer wrote.

    Parameters
    ----------
    path:
        Candidate file.

    Returns
    -------
    bool
        True only for a regular file whose second line carries the mark.
    """
    if path.is_symlink() or not path.is_file():
        return False
    with path.open(errors="replace") as stream:
        return stream.readline() == "#!/bin/sh\n" and stream.readline() == LAUNCHER_MARK + "\n"


def install(destination: Path) -> int:
    """Write a launcher for every command and prove each one runs.

    Parameters
    ----------
    destination:
        Directory to install into.

    Returns
    -------
    int
        Zero when every command is installed and runs, one otherwise.
    """
    destination.mkdir(parents=True, exist_ok=True)
    refused = 0
    for name, relative in COMMANDS.items():
        target = ROOT / relative
        command = destination / name
        if not target.is_file():
            print(f"  skip      {name}: {relative} does not exist")
            refused += 1
            continue
        if (command.exists() or command.is_symlink()) and not is_ours(command):
            print(f"  refused   {name}: something else is already there")
            refused += 1
            continue
        # Probe a sibling candidate before atomically replacing an owned launcher.
        # A broken target must leave the previous working command intact.
        with tempfile.NamedTemporaryFile(mode="w", dir=destination, delete=False) as stream:
            candidate = Path(stream.name)
            stream.write(launcher_text(relative))
        try:
            candidate.chmod(0o755)
            probe = run_command([str(candidate), "--help"], timeout=10)
            if probe.returncode != 0 or "usage:" not in probe.stdout:
                detail = (probe.stderr or probe.stdout).strip()[:120] or "no usage line"
                print(f"  BROKEN    {name}: previous command preserved: {detail}")
                refused += 1
                continue
            if (command.exists() or command.is_symlink()) and not is_ours(command):
                print(f"  refused   {name}: destination changed during validation")
                refused += 1
                continue
            candidate.replace(command)
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"  BROKEN    {name}: previous command preserved: {error}")
            refused += 1
            continue
        finally:
            candidate.unlink(missing_ok=True)
        print(f"  installed {name} -> {relative}")
    return 1 if refused else 0


def uninstall(destination: Path) -> int:
    """Remove exactly the launchers this installer wrote.

    Parameters
    ----------
    destination:
        Directory to remove from.

    Returns
    -------
    int
        Zero always; a command that is not installed is not an error.
    """
    for name in COMMANDS:
        command = destination / name
        if command.exists() and is_ours(command):
            command.unlink()
            print(f"  removed   {name}")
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
