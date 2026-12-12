#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local preflight and CI command parity audit
"""Prove that ``tools/preflight.py`` and CI run the same gate commands.

Both sides are read from the files and compared after one normalisation:

- the interpreter is ``python`` whatever its path or version suffix;
- ``python -m <tool>`` and ``<tool>`` are one command for the console tools
  ruff, mypy, bandit, pytest and mkdocs;
- leading ``NAME=value`` assignments (also after ``env``) and output redirections
  are dropped, and shell operators split a line into its commands;
- a command run in another directory is written ``<directory>: <command>``.

A CI line counts when its program is a gate program (Python, pytest, ruff, mypy,
bandit, cargo, maturin, mkdocs, reuse, pip-audit, pip, actionlint, pre-commit,
sphinx-build, Bash and Vale). Installation steps (pip installs, virtual environments, maturin
builds, cargo and Playwright installs) prepare a runner and are not gates. Checks a
step writes in shell, and a step's ``env:`` mapping, are not compared.

Every other CI command must be a preflight gate, the CI side of a recorded local
variant, or recorded as CI-only with a reason; every preflight gate must run in a
CI step, be a recorded local variant, or be recorded as local-only with a reason.
Records that name nothing, or contradict the files, fail too.
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
INVENTORY = REPOSITORY_ROOT / "tools" / "ci_command_parity.json"
SCHEMA = "fluctara.ci-command-parity.v1"

_CONSOLE_MODULES = frozenset({"ruff", "mypy", "bandit", "pytest", "mkdocs"})
_GATE_PROGRAMS = frozenset(
    {
        "python",
        "pytest",
        "ruff",
        "griffe",
        "interrogate",
        "lint-imports",
        "mypy",
        "bandit",
        "cargo",
        "maturin",
        "mkdocs",
        "reuse",
        "pip-audit",
        "pip",
        "actionlint",
        "gitleaks",
        "pre-commit",
        "sphinx-build",
        "bash",
        "vale",
    }
)
_SETUP = re.compile(
    r"^(?:[^:]+: )?(?:(?:python -m )?pip install\b|python -m venv\b|maturin (?:build|develop)\b"
    r"|cargo install\b|python -m playwright install\b)"
)
_OPERATORS = frozenset({"&&", "||", ";", "|", "&", "(", ")"})
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*")
_REDIRECTION = re.compile(r"\s+\d?>>?\s*(?:&\d|\S+)")
_HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?")
_INTERPRETER = re.compile(r"python(?:3(?:\.\d+)?)?")


def normalise(words: Sequence[str], directory: str | None = None) -> str | None:
    """Return the comparable form of one command, or ``None`` for a non-gate program.

    Parameters
    ----------
    words : Sequence[str]
        The command's words.
    directory : str or None
        Working directory relative to the repository, ``None`` or ``"."`` for its root.

    Returns
    -------
    str or None
        The normalised command, prefixed with ``<directory>: `` outside the root.
    """
    tokens = list(words)
    if tokens[:1] == ["env"]:
        tokens.pop(0)
    while tokens and _ASSIGNMENT.fullmatch(tokens[0]):
        tokens.pop(0)
    if not tokens:
        return None
    program = tokens[0].rsplit("/", 1)[-1]
    if _INTERPRETER.fullmatch(program):
        program = "python"
    tokens[0] = program
    if program not in _GATE_PROGRAMS:
        return None
    if tokens[:2] == ["python", "-m"] and len(tokens) > 2 and tokens[2] in _CONSOLE_MODULES:
        tokens = tokens[2:]
    command = " ".join(tokens)
    return command if directory in (None, ".") else f"{directory}: {command}"


def _logical_lines(script: str) -> Iterator[str]:
    """Yield a step script's lines with continuations joined and heredoc bodies skipped."""
    terminator: str | None = None
    for line in re.sub(r"\\\n\s*", " ", script).splitlines():
        if terminator is not None:
            if line.strip() == terminator:
                terminator = None
            continue
        if found := _HEREDOC.search(line):
            terminator = found.group(1)
        yield line


def _tokens(line: str) -> list[str]:
    """Return a shell line's words and operators.

    A line whose quotes do not close on it, such as the opening of a command
    substitution around a heredoc, falls back to its whitespace-separated words, so
    a gate program at the start of a command is still recognised.
    """
    lexer = shlex.shlex(_REDIRECTION.sub("", line), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = "#"
    try:
        return list(lexer)
    except ValueError:
        return line.split()


def _segments(line: str) -> Iterator[list[str]]:
    """Split one shell line into the word lists of its commands."""
    words: list[str] = []
    for token in _tokens(line):
        if token in _OPERATORS or token.startswith("<<"):
            if words:
                yield words
            words = []
            if token.startswith("<<"):
                return
        else:
            words.append(token)
    if words:
        yield words


def _directory(container: Mapping[str, Any]) -> str | None:
    """Return a mapping's ``defaults.run.working-directory``, if it declares one."""
    defaults = container.get("defaults")
    run = defaults.get("run") if isinstance(defaults, dict) else None
    directory = run.get("working-directory") if isinstance(run, dict) else None
    return directory if isinstance(directory, str) else None


def ci_commands(workflows: Sequence[Path]) -> dict[str, set[str]]:
    """Return every gate command the workflows run, with the jobs that run it.

    Parameters
    ----------
    workflows : Sequence[Path]
        Workflow files to read.

    Returns
    -------
    dict[str, set[str]]
        Normalised command to ``<workflow>#<job>`` locations.
    """
    found: dict[str, set[str]] = {}
    for path in workflows:
        document: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
        for job_id, job in (document.get("jobs") or {}).items():
            default = _directory(job) or _directory(document)
            for step in job.get("steps") or []:
                script = step.get("run")
                if not isinstance(script, str):
                    continue
                directory = step.get("working-directory", default)
                for line in _logical_lines(script):
                    for words in _segments(line):
                        if command := normalise(words, directory):
                            found.setdefault(command, set()).add(f"{path.name}#{job_id}")
    return found


def preflight_commands(
    gates: Sequence[tuple[str, list[str], Path]], interpreter: str, root: Path
) -> dict[str, str]:
    """Return the normalised command of every preflight gate, keyed by command.

    Parameters
    ----------
    gates : Sequence[tuple[str, list[str], Path]]
        ``(name, argv, working directory)`` as ``tools/preflight.py`` declares them.
    interpreter : str
        The interpreter path preflight runs Python gates with.
    root : Path
        Repository root the working directories are relative to.

    Returns
    -------
    dict[str, str]
        Normalised command to gate name.
    """
    commands: dict[str, str] = {}
    for name, argv, cwd in gates:
        words = ["python" if word == interpreter else word for word in argv]
        command = normalise(words, str(cwd.relative_to(root)))
        commands[command or " ".join(words)] = name
    return commands


def audit(
    inventory: Mapping[str, Any], ci: Mapping[str, set[str]], local: Mapping[str, str]
) -> list[str]:
    """Compare the two command sets against the inventory.

    Parameters
    ----------
    inventory : Mapping[str, Any]
        The parsed ``tools/ci_command_parity.json``.
    ci : Mapping[str, set[str]]
        CI commands from :func:`ci_commands`.
    local : Mapping[str, str]
        Preflight commands from :func:`preflight_commands`.

    Returns
    -------
    list[str]
        Violations in a deterministic order; empty when the commands agree.
    """
    if inventory.get("schema") != SCHEMA:
        return ["CI command inventory schema is unsupported"]
    ci_only: dict[str, str] = inventory["ci_only"]
    local_only: dict[str, str] = inventory["local_only"]
    variants: dict[str, dict[str, str]] = inventory["local_variants"]
    errors: list[str] = []
    for kind, entries in (("CI-only command", ci_only), ("local-only gate", local_only)):
        for command, reason in sorted(entries.items()):
            if not isinstance(reason, str) or not reason.strip():
                errors.append(f"{kind} {command!r} has no reason")
    for command, variant in sorted(variants.items()):
        if not str(variant.get("reason", "")).strip():
            errors.append(f"local variant {command!r} has no reason")
        if variant.get("ci") not in ci:
            errors.append(f"local variant {command!r} names a CI command no step runs")
        if command not in local:
            errors.append(f"local variant {command!r} is not a preflight gate")
    variant_targets = {
        variant.get("ci") for command, variant in variants.items() if command in local
    }
    for command, name in sorted(local.items()):
        if command not in ci and command not in variants and command not in local_only:
            errors.append(f"preflight gate {name!r} runs {command!r}, which no CI step runs")
    for command, where in sorted(ci.items()):
        if _SETUP.match(command) or command in local or command in ci_only:
            continue
        if command not in variant_targets:
            errors.append(
                f"CI runs {command!r} ({', '.join(sorted(where))}), which preflight does not "
                "run; add it to tools/preflight.py or record why it is CI-only"
            )
    for command in sorted(ci_only):
        if command not in ci:
            errors.append(f"CI-only command {command!r} is not run by any CI step")
        elif command in local:
            errors.append(f"CI-only command {command!r} is also a preflight gate")
    for command in sorted(local_only):
        if command not in local:
            errors.append(f"local-only gate {command!r} is not a preflight gate")
        elif command in ci:
            errors.append(f"local-only gate {command!r} also runs in CI")
    return errors


def main(argv: Sequence[str] | None = None) -> int:
    """Run the audit on this repository and report the result.

    Parameters
    ----------
    argv : Sequence[str] or None
        Unused; the audit takes no arguments.

    Returns
    -------
    int
        0 when the commands agree, 1 when any violation is found.
    """
    del argv
    sys.path.insert(0, str(REPOSITORY_ROOT))
    from tools import preflight

    gates = [
        *preflight.STATIC_GATES,
        *preflight.PYTHON_RIGOUR_GATES,
        preflight.PYTEST_GATE,
        preflight.COVERAGE_GATE,
        preflight.BROWSER_GATE,
        *preflight.RUST_GATES,
    ]
    inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
    ci = ci_commands(sorted((REPOSITORY_ROOT / ".github" / "workflows").glob("*.yml")))
    local = preflight_commands(gates, preflight._PY, preflight.ROOT)
    errors = audit(inventory, ci, local)
    for error in errors:
        print(error)
    if errors:
        return 1
    print(
        f"CI command parity passed: {len(local)} preflight gates all run in CI or are recorded; "
        f"{len(inventory['ci_only'])} CI-only commands and {len(inventory['local_variants'])} "
        "local variants carry a reason"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
