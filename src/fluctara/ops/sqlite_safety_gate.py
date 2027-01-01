# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite deployment safety gate
"""Fail-closed SQLite safety gate for deploy and migration operations.

The gate backs up live SQLite databases, verifies the backup manifest, restores
those backups into a staging directory, and runs migration or smoke commands
only against the restored staging databases.
"""

from __future__ import annotations

import os
import shlex
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from fluctara.db.engine import sqlite_url_for_path
from fluctara.ops._process import run_text
from fluctara.ops.sqlite_backup import (
    BackupError,
    DatabaseSpec,
    create_sqlite_backups,
    restore_sqlite_backups,
    staging_integrity_check,
    verify_backup_manifest,
)

# Each command gets the same hour as a database recovery operation.
COMMAND_TIMEOUT_SECONDS = 60 * 60


class SafetyGateError(RuntimeError):
    """Raised when a deploy or migration safety gate cannot proceed."""


@dataclass(frozen=True)
class CommandSpec:
    """One migration or smoke command and its individual time limit.

    Attributes
    ----------
    argv : tuple[str, ...]
        Executable and arguments, passed directly without a shell.
    timeout_seconds : float
        Positive time limit for this command, up to one hour.

    Raises
    ------
    SafetyGateError
        If the command's deadline is invalid.
    """

    argv: tuple[str, ...]
    timeout_seconds: float = COMMAND_TIMEOUT_SECONDS

    def __post_init__(self) -> None:
        """Validate the time limit before backing up or restoring any data."""
        if (
            isinstance(self.timeout_seconds, bool)
            or not 0 < self.timeout_seconds <= COMMAND_TIMEOUT_SECONDS
        ):
            raise SafetyGateError(
                f"command timeout must be positive and at most {COMMAND_TIMEOUT_SECONDS} seconds"
            )


@dataclass(frozen=True)
class CommandResult:
    """Captured result from one safety-gate subprocess command."""

    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class SafetyGateReport:
    """Evidence produced by a successful SQLite safety gate run."""

    manifest_path: Path
    staging_targets: dict[str, Path]
    command_results: tuple[CommandResult, ...]


def parse_command_spec(value: str) -> CommandSpec:
    """Parse a CLI command string into an argv-only command specification.

    The parser uses shell-like quoting rules but the command is later executed
    with ``shell=False``. Empty commands are rejected so deploy scripts fail
    closed instead of silently skipping a required rehearsal step.
    """
    argv = tuple(shlex.split(value))
    if not argv:
        raise SafetyGateError("command cannot be empty")
    return CommandSpec(argv=argv)


def run_sqlite_safety_gate(
    databases: Sequence[DatabaseSpec],
    backup_root: Path,
    staging_root: Path,
    *,
    migration_command: CommandSpec | None = None,
    smoke_commands: Sequence[CommandSpec] = (),
    reason: str = "predeploy",
) -> SafetyGateReport:
    """Run the full backup, restore-drill, and command-rehearsal gate.

    Parameters
    ----------
    databases : Sequence[DatabaseSpec]
        Live SQLite databases that must be protected.
    backup_root : Path
        Append-only directory for verified backups and ``manifest.json``.
    staging_root : Path
        Directory for restored rehearsal databases. This must not be inside the
        backup directory.
    migration_command : CommandSpec | None
        Optional migration rehearsal command. It receives environment variables
        pointing to staging databases, not live databases.
    smoke_commands : Sequence[CommandSpec]
        Optional smoke commands to run after the migration rehearsal.
    reason : str
        Backup manifest reason, normally ``predeploy`` or ``premigration``.

    Returns
    -------
    SafetyGateReport
        Manifest path, restored staging targets, and command evidence.

    Raises
    ------
    SafetyGateError
        If backup, verification, restore, or any command fails.
    """
    database_list = list(databases)
    _validate_roots(backup_root, staging_root)
    staging_targets = _staging_targets(database_list, staging_root)

    try:
        manifest_path = create_sqlite_backups(database_list, backup_root, reason=reason)
        verify_backup_manifest(manifest_path)
        restore_sqlite_backups(
            manifest_path,
            [DatabaseSpec(role, path) for role, path in staging_targets.items()],
        )
    except BackupError as exc:
        raise SafetyGateError(str(exc)) from exc

    _verify_staging_targets(staging_targets)
    env = _staging_environment(staging_targets, manifest_path, staging_root)
    commands = _ordered_commands(migration_command, smoke_commands)
    completed = []
    for command in commands:
        completed.append(_run_command(command, env))
        _verify_staging_targets(staging_targets)
    results = tuple(completed)
    return SafetyGateReport(
        manifest_path=manifest_path,
        staging_targets=staging_targets,
        command_results=results,
    )


def _validate_roots(backup_root: Path, staging_root: Path) -> None:
    """Require separate backup and staging trees with neither nested in the other."""
    backup = backup_root.expanduser().resolve()
    staging = staging_root.expanduser().resolve()
    if backup == staging:
        raise SafetyGateError("staging root cannot be the backup root")
    if staging.is_relative_to(backup):
        raise SafetyGateError("staging root cannot be inside backup root")
    if backup.is_relative_to(staging):
        raise SafetyGateError("backup root cannot be inside staging root")


def _staging_targets(databases: Sequence[DatabaseSpec], staging_root: Path) -> dict[str, Path]:
    """Choose unused staging paths for distinct roles and reject live database paths."""
    if not databases:
        raise SafetyGateError("at least one database is required")
    target_root = staging_root.expanduser().resolve()
    target_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    targets: dict[str, Path] = {}
    for database in databases:
        if database.role in targets:
            raise SafetyGateError(f"duplicate database role: {database.role}")
        target = target_root / f"{database.role}.sqlite3"
        if database.path.expanduser().resolve() == target:
            raise SafetyGateError(f"staging target cannot be live database for {database.role}")
        if target.exists():
            raise SafetyGateError(f"staging target already exists for {database.role}: {target}")
        targets[database.role] = target
    return targets


def _verify_staging_targets(targets: Mapping[str, Path]) -> None:
    """Require a successful integrity check for every staged database."""
    for role, target in targets.items():
        try:
            integrity = staging_integrity_check(target)
        except BackupError as exc:
            raise SafetyGateError(f"staging database integrity check failed for {role}") from exc
        if integrity != "ok":
            raise SafetyGateError(
                f"staging database integrity check failed for {role}: {integrity}"
            )


def _staging_environment(
    targets: Mapping[str, Path],
    manifest_path: Path,
    staging_root: Path,
) -> dict[str, str]:
    """Prepare the command environment with the manifest and staged database paths."""
    env = os.environ.copy()
    env["FLUCTARA_GATE_MANIFEST"] = str(manifest_path)
    env["FLUCTARA_GATE_STAGING_ROOT"] = str(staging_root.expanduser().resolve())
    for role, target in targets.items():
        env[f"FLUCTARA_GATE_DB_{role.upper().replace('-', '_')}"] = str(target)

    app_target = targets.get("app")
    if app_target is not None:
        env["FLUCTARA_DB_PATH"] = str(app_target)
        env["FLUCTARA_DB_URL"] = sqlite_url_for_path(app_target)
    auxiliary_env = {
        "auth": "FLUCTARA_AUTH_DB_PATH",
        "billing": "FLUCTARA_BILLING_DB_PATH",
        "mail": "FLUCTARA_MAIL_DB_PATH",
        "rights": "FLUCTARA_RIGHTS_DB_PATH",
        "delivery": "FLUCTARA_DELIVERY_DB_PATH",
        "evidence-graph": "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        "claim-lifecycle": "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
    }
    for role, env_name in auxiliary_env.items():
        auxiliary_target = targets.get(role)
        if auxiliary_target is not None:
            env[env_name] = str(auxiliary_target)
    return env


def _ordered_commands(
    migration_command: CommandSpec | None,
    smoke_commands: Sequence[CommandSpec],
) -> tuple[CommandSpec, ...]:
    """Place the optional migration before the smoke checks in execution order."""
    if migration_command is None:
        return tuple(smoke_commands)
    return (migration_command, *tuple(smoke_commands))


def _run_command(command: CommandSpec, env: Mapping[str, str]) -> CommandResult:
    """Stop the rehearsal on timeout or failure before starting the next command."""
    try:
        completed = run_text(command.argv, env=env, timeout=command.timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        raise SafetyGateError(
            f"safety gate command timed out after {command.timeout_seconds:g} seconds"
        ) from exc
    result = CommandResult(
        command=command.argv,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )
    if completed.returncode != 0:
        rendered = " ".join(shlex.quote(part) for part in command.argv)
        raise SafetyGateError(f"safety gate command failed ({completed.returncode}): {rendered}")
    return result
