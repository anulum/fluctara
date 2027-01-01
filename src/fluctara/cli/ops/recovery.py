# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disaster recovery operations
"""``fluctara ops`` disaster recovery: encrypted bundles, their verification, drills and rollback.

A bundle is provider-neutral and authenticated against its private plan; a drill restores it
into an isolated, marker-owned target and reconciles it, and a rollback removes that target.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from fluctara.cli.artefacts import new_artefact_path, write_json_atomic


def register(ops_sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the recovery bundle, verify, drill and rollback subcommands of ``fluctara ops``.

    Parameters
    ----------
    ops_sub : argparse._SubParsersAction[argparse.ArgumentParser]
        The ``ops`` command's subparsers.
    """
    recovery_bundle = ops_sub.add_parser(
        "recovery-bundle",
        help="Create an encrypted provider-neutral recovery bundle",
    )
    recovery_bundle.add_argument("--plan", required=True, help="Private recovery plan JSON")
    recovery_bundle.add_argument(
        "--bundle-root",
        required=True,
        help="New append-only bundle directory",
    )
    recovery_bundle.set_defaults(ops_handler=handle_recovery_bundle)

    recovery_verify = ops_sub.add_parser(
        "recovery-verify",
        help="Authenticate a recovery bundle without restoring it",
    )
    recovery_verify.add_argument("--plan", required=True, help="Private recovery plan JSON")
    recovery_verify.add_argument(
        "--manifest",
        required=True,
        help="Authenticated recovery-manifest.json path",
    )
    recovery_verify.set_defaults(ops_handler=handle_recovery_verify)

    recovery_drill = ops_sub.add_parser(
        "recovery-drill",
        help="Restore and reconcile a bundle in an isolated target",
    )
    recovery_drill.add_argument("--plan", required=True, help="Private recovery plan JSON")
    recovery_drill.add_argument(
        "--manifest",
        required=True,
        help="Authenticated recovery-manifest.json path",
    )
    recovery_drill.add_argument(
        "--drill-root",
        required=True,
        help="New isolated restore directory",
    )
    recovery_drill.add_argument(
        "--rights-journal",
        type=Path,
        help="Current independent SQLite rights journal, required for a passing drill",
    )
    recovery_drill.add_argument("--report", required=True, help="New redacted report path")
    recovery_drill.set_defaults(ops_handler=handle_recovery_drill)

    recovery_rollback = ops_sub.add_parser(
        "recovery-rollback",
        help="Remove one marker-owned isolated recovery drill",
    )
    recovery_rollback.add_argument(
        "--drill-root",
        required=True,
        help="Previously created isolated restore directory",
    )
    recovery_rollback.set_defaults(ops_handler=handle_recovery_rollback)


def handle_recovery_bundle(args: argparse.Namespace) -> int:
    """Create an encrypted provider-neutral recovery bundle from a private plan.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops recovery-bundle`` arguments.

    Returns
    -------
    int
        ``0`` once the manifest is written.
    """
    from fluctara.ops.recovery_bundle import create_recovery_bundle, load_recovery_plan

    recovery_plan = load_recovery_plan(Path(args.plan))
    recovery_manifest = create_recovery_bundle(
        recovery_plan,
        Path(args.bundle_root),
    )
    print(f"Recovery manifest: {recovery_manifest}")
    return 0


def handle_recovery_verify(args: argparse.Namespace) -> int:
    """Authenticate a recovery bundle against its plan without restoring it.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops recovery-verify`` arguments.

    Returns
    -------
    int
        ``0`` when the bundle authenticates and matches the plan.

    Raises
    ------
    RuntimeError
        The recovery plan does not match the authenticated state.
    """
    from fluctara.contracts.recovery import recovery_digest
    from fluctara.ops.recovery_bundle import load_recovery_plan, verify_recovery_bundle

    recovery_plan = load_recovery_plan(Path(args.plan))
    verified_manifest = verify_recovery_bundle(
        Path(args.manifest),
        recovery_key_env=recovery_plan.recovery_key_env,
    )
    if verified_manifest.plan_sha256 != recovery_digest(recovery_plan):
        raise RuntimeError("recovery plan does not match the authenticated manifest")
    print(f"Recovery bundle verified: entries={len(verified_manifest.entries)}")
    return 0


def handle_recovery_drill(args: argparse.Namespace) -> int:
    """Restore and reconcile a bundle in an isolated target and write the redacted report.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops recovery-drill`` arguments, including the independent rights journal.

    Returns
    -------
    int
        ``0`` when the drill passes, ``1`` when it fails.
    """
    from fluctara.contracts.recovery import CheckState
    from fluctara.ops.recovery_bundle import load_recovery_plan
    from fluctara.ops.recovery_reconciliation import DELETION_CHECK
    from fluctara.ops.recovery_restore import run_recovery_drill

    report_path = new_artefact_path(args.report)
    recovery_report = run_recovery_drill(
        load_recovery_plan(Path(args.plan)),
        Path(args.manifest),
        Path(args.drill_root),
        rights_journal=args.rights_journal,
    )
    write_json_atomic(report_path, recovery_report.model_dump(mode="json"))
    deletion = next(check for check in recovery_report.checks if check.name == DELETION_CHECK)
    if deletion.state is CheckState.FAILED:
        instruction = (
            "Resolve outstanding or inconsistent deletions before taking a fresh backup."
            if deletion.count
            else "Check the rights database and supply a current, independent --rights-journal."
        )
        print(f"Keep the restore isolated. {instruction}", file=sys.stderr)
    print(
        "Recovery drill "
        f"{'passed' if recovery_report.passed else 'failed'}: "
        f"duration_ms={recovery_report.duration_milliseconds}"
    )
    return 0 if recovery_report.passed else 1


def handle_recovery_rollback(args: argparse.Namespace) -> int:
    """Remove one marker-owned isolated recovery drill.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops recovery-rollback`` arguments.

    Returns
    -------
    int
        ``0`` once the drill is removed.
    """
    from fluctara.ops.recovery_restore import rollback_recovery_drill

    rollback_recovery_drill(Path(args.drill_root))
    print("Recovery drill rolled back")
    return 0
