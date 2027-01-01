# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Isolated Recovery Drill
"""Restore a portable bundle, reconcile it, time it, and roll it back safely."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from fluctara.contracts.recovery import (
    RECOVERY_REPORT_SCHEMA_V1,
    BundleEntry,
    BundleFileKind,
    CheckState,
    ContinuityPreparation,
    PostgreSQLDatabaseSource,
    RecoveryCheck,
    RecoveryPlan,
    RecoveryReport,
    recovery_digest,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.ops._process import run_command
from fluctara.ops._recovery_postgres import client_settings
from fluctara.ops.recovery_bundle import (
    BUNDLE_MARKER,
    RecoveryBundleError,
    decrypt_bundle_entry,
    read_recovery_key,
    verify_recovery_bundle,
)
from fluctara.ops.recovery_reconciliation import reconcile_recovery
from fluctara.ops.sqlite_backup import sqlite_integrity_check

DRILL_MARKER = ".fluctara-recovery-drill"


class RecoveryDrillError(RuntimeError):
    """Raised when an isolated recovery drill cannot proceed safely."""


def run_recovery_drill(
    plan: RecoveryPlan,
    manifest_path: Path,
    drill_root: Path,
    *,
    now: datetime | None = None,
    rights_journal: Path | None = None,
) -> RecoveryReport:
    """Run one isolated restore and return a redacted reconciliation report.

    Parameters
    ----------
    plan : RecoveryPlan
        Private plan that must match the authenticated manifest.
    manifest_path : Path
        Manifest of the encrypted bundle.
    drill_root : Path
        Fresh directory for the isolated restore.
    now : datetime | None
        Timezone-aware drill start time. Defaults to the current UTC time.
    rights_journal : Path | None
        Current SQLite rights journal retained outside the bundle and drill.
        An absent or unusable journal fails the deletion check.

    Returns
    -------
    RecoveryReport
        Redacted outcomes of restoration, reconciliation and timing checks.

    Raises
    ------
    RecoveryDrillError
        If the key-loss condition, manifest, plan or isolated restore is invalid.
    """
    started_at = _utc(now or datetime.now(UTC))
    started_monotonic = time.monotonic_ns()
    if os.environ.get(plan.primary_key_env) is not None:
        raise RecoveryDrillError("primary key must be unavailable during a key-loss drill")
    try:
        manifest = verify_recovery_bundle(
            manifest_path,
            recovery_key_env=plan.recovery_key_env,
        )
    except RecoveryBundleError as exc:
        raise RecoveryDrillError(str(exc)) from exc
    if manifest.plan_sha256 != recovery_digest(plan) or manifest.plan_id != plan.plan_id:
        raise RecoveryDrillError("recovery plan does not match the authenticated manifest")
    root = drill_root.expanduser().resolve()
    bundle_root = manifest_path.expanduser().resolve().parent
    try:
        _prepare_drill_root(root, bundle_root)
        recovery_key = read_recovery_key(plan.recovery_key_env)
        database_targets, resource_targets, restore_checks = _restore_entries(
            plan,
            manifest_path.parent.resolve(),
            root,
            manifest.entries,
            recovery_key,
        )
        domain_checks = reconcile_recovery(
            plan,
            database_targets,
            resource_targets,
            recovery_key=recovery_key,
            rights_journal=_independent_journal(rights_journal, bundle_root, root),
        )
        manifest_bytes = manifest_path.read_bytes()
    except (OSError, RecoveryBundleError, subprocess.SubprocessError) as exc:
        raise RecoveryDrillError("isolated recovery execution failed") from exc
    completed_at = datetime.now(UTC)
    duration_ms = (time.monotonic_ns() - started_monotonic) // 1_000_000
    rpo_seconds = int((manifest.created_at - manifest.recovery_point_at).total_seconds())
    timing = RecoveryCheck(
        name="recovery_time_objective",
        state=(
            CheckState.PASSED
            if duration_ms <= plan.maximum_rto_seconds * 1000
            else CheckState.FAILED
        ),
        count=duration_ms,
    )
    checks = (
        RecoveryCheck(
            name="bundle_authentication",
            state=CheckState.PASSED,
            count=len(manifest.entries),
            digest=hashlib.sha256(manifest_bytes).hexdigest(),
        ),
        *restore_checks,
        *domain_checks,
        timing,
    )
    communications = tuple(
        ContinuityPreparation(
            stage=step.stage,
            audience=step.audience,
            channel_reference=step.channel_reference,
        )
        for step in plan.continuity_steps
    )
    passed = all(check.state is CheckState.PASSED for check in checks)
    return RecoveryReport(
        schema_version="fluctara.recovery-report.v1",
        plan_id=plan.plan_id,
        manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
        started_at=started_at,
        completed_at=completed_at,
        duration_milliseconds=duration_ms,
        rpo_seconds=rpo_seconds,
        maximum_rto_seconds=plan.maximum_rto_seconds,
        primary_key_unavailable=True,
        isolated_restore=True,
        rollback_ready=(root / DRILL_MARKER).is_file(),
        checks=checks,
        communications=communications,
        passed=passed,
    )


def rollback_recovery_drill(drill_root: Path) -> None:
    """Remove only a marker-owned isolated drill directory."""
    root = drill_root.expanduser().resolve()
    marker = root / DRILL_MARKER
    if root == Path(root.anchor) or not marker.is_file() or marker.is_symlink():
        raise RecoveryDrillError("refusing to remove an unmarked recovery drill directory")
    try:
        if marker.read_text(encoding="utf-8").strip() != RECOVERY_REPORT_SCHEMA_V1:
            raise RecoveryDrillError("recovery drill marker is invalid")
    except OSError as exc:
        raise RecoveryDrillError("recovery drill marker is unreadable") from exc
    if (root / BUNDLE_MARKER).exists():
        raise RecoveryDrillError("refusing to remove a recovery bundle as a drill")
    try:
        shutil.rmtree(root)
    except OSError as exc:
        raise RecoveryDrillError("recovery drill rollback failed") from exc


def _independent_journal(path: Path | None, bundle_root: Path, drill_root: Path) -> Path | None:
    """Exclude bundled and restored evidence even when reached through a symlink."""
    if path is None:
        return None
    try:
        source = path.expanduser().resolve(strict=True)
    except OSError, RuntimeError, ValueError:
        return None
    if source.is_relative_to(bundle_root) or source.is_relative_to(drill_root):
        return None
    return source


def _prepare_drill_root(root: Path, bundle_root: Path) -> None:
    """Create a private, marked drill directory separate from the bundle tree."""
    if root.exists():
        raise RecoveryDrillError("recovery drill destination already exists")
    if root == bundle_root or root.is_relative_to(bundle_root) or bundle_root.is_relative_to(root):
        raise RecoveryDrillError("recovery drill and bundle roots must be separate")
    root.mkdir(mode=0o700, parents=True)
    marker = root / DRILL_MARKER
    marker.write_text(RECOVERY_REPORT_SCHEMA_V1 + "\n", encoding="utf-8")
    marker.chmod(0o600)


def _restore_entries(
    plan: RecoveryPlan,
    bundle_root: Path,
    drill_root: Path,
    entries: tuple[BundleEntry, ...],
    recovery_key: bytes,
) -> tuple[dict[str, str], dict[str, Path], tuple[RecoveryCheck, ...]]:
    """Restore the bundle entries and return database targets, resource paths and checks."""
    database_sources = {source.role: source for source in plan.databases}
    database_targets: dict[str, str] = {}
    resource_targets: dict[str, Path] = {}
    seen_targets: set[Path] = set()
    restored_bytes = 0
    for entry in entries:
        destination = (drill_root / entry.relative_path).resolve()
        if not destination.is_relative_to(drill_root) or destination in seen_targets:
            raise RecoveryDrillError("recovery manifest has an unsafe duplicate target")
        seen_targets.add(destination)
        decrypt_bundle_entry(
            bundle_root,
            entry,
            destination,
            recovery_key=recovery_key,
        )
        restored_bytes += entry.plaintext_size
        if entry.file_kind is BundleFileKind.SQLITE_DATABASE:
            if sqlite_integrity_check(destination) != "ok":
                raise RecoveryDrillError("restored SQLite database failed integrity checking")
            database_targets[entry.role] = sqlite_url_for_path(destination)
        elif entry.file_kind is BundleFileKind.POSTGRES_ARCHIVE:
            source = database_sources.get(entry.role)
            if not isinstance(source, PostgreSQLDatabaseSource):
                raise RecoveryDrillError("PostgreSQL archive has no matching plan source")
            database_targets[entry.role] = _restore_postgres(source, destination)
        else:
            resource_targets[entry.role] = drill_root / "resources" / entry.role
    expected_databases = {source.role for source in plan.databases}
    expected_resources = {source.role for source in plan.resources}
    database_complete = set(database_targets) == expected_databases
    resource_complete = set(resource_targets) == expected_resources
    if not database_complete or not resource_complete:
        raise RecoveryDrillError("recovery manifest does not cover every planned source")
    checks = (
        RecoveryCheck(
            name="database_restore",
            state=CheckState.PASSED,
            count=len(database_targets),
        ),
        RecoveryCheck(
            name="resource_restore",
            state=CheckState.PASSED,
            count=len(resource_targets),
        ),
        RecoveryCheck(
            name="restored_payload_checksums",
            state=CheckState.PASSED,
            count=restored_bytes,
        ),
    )
    return database_targets, resource_targets, checks


def _restore_postgres(source: PostgreSQLDatabaseSource, archive: Path) -> str:
    """Restore a PostgreSQL archive into the configured drill database and return its URL."""
    target_url = os.environ.get(source.restore_url_env)
    if not target_url:
        raise RecoveryDrillError("PostgreSQL restore URL environment reference is unset")
    listed = run_command(
        (source.restore_executable, "--list", str(archive)), env={"PATH": os.defpath}, timeout=300
    )
    if listed.returncode != 0 or not listed.stdout.strip():
        raise RecoveryDrillError("PostgreSQL archive verification failed")
    env, target_url = client_settings(
        target_url, source.restore_executable, restoring=True, error_type=RecoveryDrillError
    )
    restored = run_command(
        (
            source.restore_executable,
            # Select direct restore mode. libpq reads the database name from PGDATABASE.
            "--dbname=",
            "--single-transaction",
            "--no-password",
            "--exit-on-error",
            "--no-owner",
            "--no-privileges",
            str(archive),
        ),
        env=env,
        timeout=3600,
    )
    if restored.returncode != 0:
        raise RecoveryDrillError("PostgreSQL isolated restore failed")
    return target_url


def _utc(value: datetime) -> datetime:
    """Require an explicit UTC offset and convert the drill timestamp to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise RecoveryDrillError("recovery timestamp must include a UTC offset")
    return value.astimezone(UTC)


__all__ = [
    "DRILL_MARKER",
    "RecoveryDrillError",
    "rollback_recovery_drill",
    "run_recovery_drill",
]
