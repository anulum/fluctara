# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cli
"""Fluctara CLI entry point."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="fluctara",
        description="Fluctara — Rust-first SCPN audio engine",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="Start the API server")

    ops = sub.add_parser("ops", help="Production operations safeguards")
    ops_sub = ops.add_subparsers(dest="ops_command")
    backup = ops_sub.add_parser("sqlite-backup", help="Create verified SQLite backups")
    backup.add_argument(
        "--database",
        action="append",
        default=[],
        metavar="ROLE=PATH",
        help="SQLite database to back up; repeat for auth, billing, mail, app",
    )
    backup.add_argument("--backup-root", required=True, help="Backup directory")
    backup.add_argument("--reason", default="manual", help="Operational backup reason")

    verify = ops_sub.add_parser("sqlite-verify-backup", help="Verify a backup manifest")
    verify.add_argument("--manifest", required=True, help="Path to manifest.json")

    restore = ops_sub.add_parser("sqlite-restore", help="Restore SQLite backups")
    restore.add_argument("--manifest", required=True, help="Path to manifest.json")
    restore.add_argument(
        "--target",
        action="append",
        default=[],
        metavar="ROLE=PATH",
        help="Restore target; repeat once for every manifest role",
    )
    restore.add_argument(
        "--replace",
        action="store_true",
        help="Atomically replace existing restore targets",
    )

    gate = ops_sub.add_parser(
        "sqlite-safety-gate",
        help="Back up SQLite DBs and rehearse migrations on staging copies",
    )
    gate.add_argument(
        "--database",
        action="append",
        default=[],
        metavar="ROLE=PATH",
        help="SQLite database to protect; repeat for auth, billing, mail, app",
    )
    gate.add_argument("--backup-root", required=True, help="Append-only backup directory")
    gate.add_argument("--staging-root", required=True, help="Restore-drill staging directory")
    gate.add_argument("--reason", default="predeploy", help="Operational backup reason")
    gate.add_argument(
        "--migration-command",
        help="Command to run against restored staging DBs before deploy continues",
    )
    gate.add_argument(
        "--smoke-command",
        action="append",
        default=[],
        help="Command to run after migration rehearsal; may be repeated",
    )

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
    recovery_drill.add_argument("--report", required=True, help="New redacted report path")

    recovery_rollback = ops_sub.add_parser(
        "recovery-rollback",
        help="Remove one marker-owned isolated recovery drill",
    )
    recovery_rollback.add_argument(
        "--drill-root",
        required=True,
        help="Previously created isolated restore directory",
    )

    audio_routing_inventory = ops_sub.add_parser(
        "audio-routing-inventory",
        help="Inspect an exact PipeWire playback/capture pair without emitting audio",
    )
    audio_routing_inventory.add_argument(
        "--plan", required=True, help="Private audio-routing plan JSON"
    )
    audio_routing_inventory.add_argument(
        "--output", required=True, help="New private inventory JSON path"
    )

    audio_routing_probe = ops_sub.add_parser(
        "audio-routing-probe",
        help="Measure a physical multichannel route with a bounded low-level probe",
    )
    audio_routing_probe.add_argument(
        "--plan", required=True, help="Private audio-routing plan JSON"
    )
    audio_routing_probe.add_argument(
        "--receipt", required=True, help="New private routing receipt JSON path"
    )
    audio_routing_probe.add_argument(
        "--raw-capture",
        help="Optional new private WAVE path; plan must explicitly retain raw capture",
    )

    audio_routing_verify = ops_sub.add_parser(
        "audio-routing-verify",
        help="Verify a routing receipt and its exact plan binding",
    )
    audio_routing_verify.add_argument(
        "--plan", required=True, help="Private audio-routing plan JSON"
    )
    audio_routing_verify.add_argument(
        "--receipt", required=True, help="Existing routing receipt JSON path"
    )

    evidence_migrate = ops_sub.add_parser(
        "evidence-migrate",
        help="Copy a frozen SQLite frame store to PostgreSQL/Timescale",
    )
    evidence_migrate.add_argument("--migration-id", required=True)
    evidence_migrate.add_argument(
        "--source-url-env",
        default="FLUCTARA_EVIDENCE_SOURCE_DB_URL",
        help="Environment variable containing the source SQLAlchemy URL",
    )
    evidence_migrate.add_argument(
        "--target-url-env",
        default="FLUCTARA_EVIDENCE_TARGET_DB_URL",
        help="Environment variable containing the target SQLAlchemy URL",
    )
    evidence_migrate.add_argument(
        "--backup-root",
        help="Append-only backup directory; required for file-backed SQLite",
    )
    evidence_migrate.add_argument("--receipt", required=True, help="JSON receipt output path")
    evidence_migrate.add_argument(
        "--require-timescale",
        action="store_true",
        help="Fail unless the PostgreSQL target has TimescaleDB installed",
    )

    evidence_rollback = ops_sub.add_parser(
        "evidence-rollback",
        help="Remove rows introduced solely by one evidence migration",
    )
    evidence_rollback.add_argument("--migration-id", required=True)
    evidence_rollback.add_argument(
        "--target-url-env",
        default="FLUCTARA_EVIDENCE_TARGET_DB_URL",
        help="Environment variable containing the target SQLAlchemy URL",
    )
    evidence_rollback.add_argument("--receipt", required=True, help="JSON receipt output path")

    evidence_export = ops_sub.add_parser(
        "evidence-export",
        help="Export one bounded owner frame-evidence page",
    )
    evidence_export.add_argument("--owner-id", required=True)
    evidence_export.add_argument("--tenant-id")
    evidence_export.add_argument(
        "--database-url-env",
        default="FLUCTARA_EVIDENCE_DB_URL",
        help="Environment variable containing the SQLAlchemy URL",
    )
    evidence_export.add_argument("--limit", type=int, default=1000)
    evidence_export.add_argument("--start", help="Inclusive ISO-8601 UTC receipt time")
    evidence_export.add_argument("--end", help="Exclusive ISO-8601 UTC receipt time")
    evidence_export.add_argument("--output", required=True, help="JSON export output path")

    mail_gate = ops_sub.add_parser(
        "mail-readiness",
        help="Check DNS/TLS/seed-send gates before enabling real mail",
    )
    mail_gate.add_argument("--domain", default="fluctara.com", help="Mail domain to inspect")
    mail_gate.add_argument(
        "--provider-mx-suffix",
        default=".webhouse.sk",
        help="Required suffix for all accepted MX hosts",
    )
    mail_gate.add_argument(
        "--spf-include",
        default="include:_spf.webhouse.sk",
        help="Required SPF include token",
    )
    mail_gate.add_argument("--dkim-selector", default="webhouse", help="DKIM selector to check")
    mail_gate.add_argument("--smtp-host", default="mail.webhouse.sk", help="SMTP host")
    mail_gate.add_argument("--smtp-port", type=int, default=587, help="SMTP STARTTLS port")
    mail_gate.add_argument("--imap-host", default="mail.webhouse.sk", help="IMAP host")
    mail_gate.add_argument("--imap-port", type=int, default=993, help="IMAP TLS port")
    mail_gate.add_argument(
        "--seed-evidence",
        help="Internal controlled-send evidence file with Authentication-Results",
    )
    mail_gate.add_argument(
        "--role-mailbox-inventory",
        help="Internal evidence file listing reviewed role mailbox status",
    )
    mail_gate.add_argument(
        "--legal-review",
        help="Internal legal/compliance review evidence file",
    )
    mail_gate.add_argument(
        "--require-real-send-ready",
        action="store_true",
        help="Return failure unless seed-send evidence proves real-send readiness",
    )
    mail_gate.add_argument("--output", help="Write the readiness JSON report to this path")
    mail_gate.add_argument("--json", action="store_true", help="Render machine-readable JSON")

    mail_intake = ops_sub.add_parser(
        "mail-intake-once",
        help="Poll one gated IMAP role mailbox batch",
    )
    mail_intake.add_argument(
        "--role",
        required=True,
        choices=["bounces", "support", "security", "privacy", "billing"],
        help="Role mailbox to poll",
    )
    mail_intake.add_argument("--limit", type=int, default=10, help="Maximum messages to ingest")
    mail_intake.add_argument(
        "--readiness-report",
        help="Mail-readiness JSON report path; defaults to FLUCTARA_MAIL_READINESS_REPORT_PATH",
    )

    mail_deliver = ops_sub.add_parser(
        "mail-deliver",
        help="Drain queued outbox rows through the gated mail transport",
    )
    mail_deliver.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum queued rows to attempt in this drain pass",
    )

    ops_sub.add_parser(
        "user-statistics-snapshot",
        help="Record today's aggregate account counts (once per UTC day, counts only)",
    )

    phi_reseal = ops_sub.add_parser(
        "phi-reseal",
        help="Seal stored plaintext rows of every store that seals PHI at rest",
    )
    phi_reseal.add_argument(
        "--apply",
        action="store_true",
        help="Seal the rows; without it the pass only counts them",
    )
    phi_reseal.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Rows read and sealed per transaction",
    )
    phi_reseal.add_argument(
        "--max-batches",
        type=int,
        default=None,
        help="Optional maximum batches per invocation; repeat until remaining_plaintext_rows=0",
    )
    phi_reseal.add_argument(
        "--vacuum",
        action="store_true",
        help=(
            "After all live rows are sealed under --apply, truncate the SQLite WAL "
            "and run VACUUM to rewrite historical freelist pages (maintenance window)"
        ),
    )
    phi_reseal.add_argument("--receipt", required=True, help="JSON report output path")
    partner_keys = ops_sub.add_parser(
        "partner-keys-migrate",
        help="Replace plaintext partner API keys stored by the earlier scheme with keyed digests",
    )
    partner_keys.add_argument(
        "--apply",
        action="store_true",
        help="Convert the rows; without it the pass only counts them",
    )
    partner_keys.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Rows converted per run; repeat until the report shows remaining=0",
    )
    partner_keys.add_argument("--receipt", required=True, help="JSON report output path")

    gen = sub.add_parser("generate", help="Generate an audio session")
    gen.add_argument("-o", "--output", required=True, help="Output WAV file path")
    gen.add_argument("-d", "--duration", type=float, default=60.0, help="Duration in seconds")
    gen.add_argument("--carrier", type=float, default=400.0, help="Carrier frequency Hz")
    gen.add_argument("--beat", type=float, default=10.0, help="Binaural beat frequency Hz")
    gen.add_argument("--amplitude", type=float, default=0.8, help="Binaural amplitude (0-1)")
    gen.add_argument("--sample-rate", type=int, default=44100, help="Audio sample rate Hz")
    gen.add_argument(
        "--bit-depth", type=int, choices=[16, 24, 32], default=16, help="WAV bit depth"
    )
    gen.add_argument(
        "--noise",
        choices=["white", "pink", "brown", "blue", "violet"],
        help="Mix background noise",
    )
    gen.add_argument("--noise-amp", type=float, default=0.15, help="Noise amplitude (0-1)")

    cal = sub.add_parser("calibrate", help="Run baseline calibration")
    cal.add_argument("--duration", type=float, default=10.0, help="Calibration duration in seconds")
    cal.add_argument(
        "--sample-rate", type=float, default=256.0, help="EEG sample rate in Hz (64-4096)"
    )

    conformance = sub.add_parser(
        "conformance",
        help="Run deterministic replay conformance for a device adapter fixture",
    )
    conformance.add_argument("--fixture", required=True, help="Conformance suite JSON path")
    conformance.add_argument("--output", help="Write the canonical receipt JSON")
    conformance.add_argument(
        "--json",
        action="store_true",
        help="Print the canonical receipt instead of a concise summary",
    )
    device_bench = _add_device_bench_parser(sub)
    edge_sync = sub.add_parser(
        "edge-sync",
        help="Replay a smartwatch edge-node sync fixture",
    )
    edge_sync.add_argument("--fixture", required=True, help="Edge-sync suite JSON path")
    edge_sync.add_argument("--output", help="Write the canonical receipt JSON")
    edge_sync.add_argument(
        "--json",
        action="store_true",
        help="Print the canonical receipt instead of a concise summary",
    )

    args = parser.parse_args(argv)

    if args.command == "serve":
        return _serve()
    elif args.command == "ops":
        return _ops(args)
    elif args.command == "generate":
        return _generate(args)
    elif args.command == "calibrate":
        return _calibrate(args)
    elif args.command == "conformance":
        return _conformance(args)
    elif args.command == "edge-sync":
        return _edge_sync(args)
    elif args.command == "device-bench":
        if args.bench_command is None:
            device_bench.print_help()
            return 0
        from fluctara.devices.bench.commands import run_device_bench

        return run_device_bench(args)
    else:
        parser.print_help()
        return 0


#: Unit acquisition kinds; equal to ``UnitAcquisition`` in the device-bench contract.
_BENCH_ACQUISITIONS = ("loan", "purchase", "donation")


def _add_device_bench_parser(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``device-bench`` and its subcommands; their handlers load on use."""

    bench = sub.add_parser(
        "device-bench",
        help="Record, replay, evaluate and verify device bench evidence",
    )
    commands = bench.add_subparsers(dest="bench_command")
    procedures = commands.add_parser("procedures", help="List procedures and cited sources")
    procedures.add_argument("--json", action="store_true", help="Print the listing as JSON")

    inventory = commands.add_parser("inventory", help="Write a sealed unit inventory entry")
    inventory.add_argument("--entry-id", required=True, help="Inventory entry identifier")
    inventory.add_argument("--device", required=True, help="Catalogue device type")
    inventory.add_argument(
        "--unit-serial", required=True, help="Unit serial; only its digest is written"
    )
    inventory.add_argument("--received-on", required=True, help="Receipt date, YYYY-MM-DD")
    inventory.add_argument("--acquisition", required=True, choices=_BENCH_ACQUISITIONS)
    inventory.add_argument("--supplier", required=True, help="Who supplied the unit")
    inventory.add_argument("--output", required=True, help="New inventory entry JSON path")

    capture = commands.add_parser("capture", help="Record a BrainFlow bench session")
    capture.add_argument("--device", required=True, help="Catalogue device type")
    capture.add_argument("--capture-id", required=True, help="Capture identifier")
    capture.add_argument("--duration-s", required=True, type=float, help="Session seconds")
    capture.add_argument(
        "--unit-serial", required=True, help="Unit serial; only its digest is written"
    )
    capture.add_argument("--firmware-version", required=True, help="Unit firmware version")
    capture.add_argument("--site-id", required=True, help="Bench site identifier")
    capture.add_argument("--hardware-revision", help="Unit hardware revision")
    capture.add_argument("--serial-port", help="BrainFlow serial port of the unit")
    capture.add_argument("--mac-address", help="BrainFlow MAC address of the unit")
    capture.add_argument(
        "--synthetic-board",
        action="store_true",
        help="Rehearse on BrainFlow's synthetic board; the capture can never pass",
    )
    capture.add_argument("--output", required=True, help="New capture JSON path (mode 0600)")

    replay = commands.add_parser("replay", help="Replay a BrainFlow capture through the adapter")
    replay.add_argument("--capture", required=True, help="Capture JSON path")
    replay.add_argument("--output", help="Write the conformance receipt JSON")
    replay.add_argument("--json", action="store_true", help="Print the canonical receipt")

    evaluate = commands.add_parser("evaluate", help="Evaluate a capture into a sealed record")
    evaluate.add_argument("--capture", required=True, help="Capture JSON path")
    evaluate.add_argument("--record-id", required=True, help="Record identifier")
    evaluate.add_argument("--operator-id", required=True, help="Bench operator identifier")
    evaluate.add_argument(
        "--limitation",
        required=True,
        action="append",
        help="Limitation stated in the record; repeat for each",
    )
    evaluate.add_argument("--output", help="Write the sealed record JSON")
    evaluate.add_argument("--json", action="store_true", help="Print the canonical record")

    verify = commands.add_parser("verify", help="Re-validate captures, records and inventory")
    verify.add_argument("paths", nargs="+", help="Bench contract JSON files")

    ladder = commands.add_parser("ladder", help="Derive each device path's qualification rung")
    ladder.add_argument(
        "--evidence",
        default="operations/evidence/device_bench",
        help="Committed evidence directory",
    )
    ladder.add_argument("--json", action="store_true", help="Print the ladder as JSON")
    return bench


def _serve() -> int:
    import uvicorn

    from fluctara.config import load_config
    from fluctara.server import create_app

    cfg = load_config()
    app = create_app(cors_origins=cfg.cors_origins)
    uvicorn.run(app, host=cfg.server_host, port=cfg.server_port)
    return 0


def _ops(args: argparse.Namespace) -> int:
    from sqlalchemy import create_engine
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session

    from fluctara.contracts.recovery import recovery_digest
    from fluctara.db.field_seal import PHISealError
    from fluctara.evidence.store import EvidenceFrameStore, EvidenceStoreError
    from fluctara.ops.audio_routing_probe import (
        discover_pipewire_inventory,
        load_audio_routing_plan,
        run_audio_routing_probe,
        verify_audio_routing_envelope,
    )
    from fluctara.ops.evidence_store_migration import (
        EvidenceMigrationError,
        migrate_evidence_store,
        rollback_evidence_migration,
    )
    from fluctara.ops.mail_readiness import (
        MailReadinessConfig,
        run_webhouse_mail_readiness,
    )
    from fluctara.ops.recovery_bundle import (
        create_recovery_bundle,
        load_recovery_plan,
        verify_recovery_bundle,
    )
    from fluctara.ops.recovery_restore import (
        rollback_recovery_drill,
        run_recovery_drill,
    )
    from fluctara.ops.sqlite_backup import (
        BackupError,
        create_sqlite_backups,
        parse_database_spec,
        restore_sqlite_backups,
        verify_backup_manifest,
    )
    from fluctara.ops.sqlite_safety_gate import (
        SafetyGateError,
        parse_command_spec,
        run_sqlite_safety_gate,
    )

    try:
        if args.ops_command == "sqlite-backup":
            manifest = create_sqlite_backups(
                [parse_database_spec(value) for value in args.database],
                Path(args.backup_root),
                reason=args.reason,
            )
            print(f"Backup manifest: {manifest}")
            return 0
        if args.ops_command == "sqlite-verify-backup":
            verify_backup_manifest(Path(args.manifest))
            print(f"Backup verified: {args.manifest}")
            return 0
        if args.ops_command == "sqlite-restore":
            restore_sqlite_backups(
                Path(args.manifest),
                [parse_database_spec(value) for value in args.target],
                replace=args.replace,
            )
            print("Backup restored")
            return 0
        if args.ops_command == "sqlite-safety-gate":
            report = run_sqlite_safety_gate(
                [parse_database_spec(value) for value in args.database],
                Path(args.backup_root),
                Path(args.staging_root),
                reason=args.reason,
                migration_command=(
                    parse_command_spec(args.migration_command)
                    if args.migration_command is not None
                    else None
                ),
                smoke_commands=[parse_command_spec(value) for value in args.smoke_command],
            )
            print(f"Safety gate passed: {report.manifest_path}")
            return 0
        if args.ops_command == "recovery-bundle":
            recovery_plan = load_recovery_plan(Path(args.plan))
            recovery_manifest = create_recovery_bundle(
                recovery_plan,
                Path(args.bundle_root),
            )
            print(f"Recovery manifest: {recovery_manifest}")
            return 0
        if args.ops_command == "recovery-verify":
            recovery_plan = load_recovery_plan(Path(args.plan))
            verified_manifest = verify_recovery_bundle(
                Path(args.manifest),
                recovery_key_env=recovery_plan.recovery_key_env,
            )
            if verified_manifest.plan_sha256 != recovery_digest(recovery_plan):
                raise RuntimeError("recovery plan does not match the authenticated manifest")
            print(f"Recovery bundle verified: entries={len(verified_manifest.entries)}")
            return 0
        if args.ops_command == "recovery-drill":
            report_path = _new_artefact_path(args.report)
            recovery_report = run_recovery_drill(
                load_recovery_plan(Path(args.plan)),
                Path(args.manifest),
                Path(args.drill_root),
            )
            _write_json_atomic(report_path, recovery_report.model_dump(mode="json"))
            print(
                "Recovery drill "
                f"{'passed' if recovery_report.passed else 'failed'}: "
                f"duration_ms={recovery_report.duration_milliseconds}"
            )
            return 0 if recovery_report.passed else 1
        if args.ops_command == "recovery-rollback":
            rollback_recovery_drill(Path(args.drill_root))
            print("Recovery drill rolled back")
            return 0
        if args.ops_command == "audio-routing-inventory":
            inventory_path = _new_artefact_path(args.output)
            routing_inventory = discover_pipewire_inventory(
                load_audio_routing_plan(Path(args.plan))
            )
            _write_json_atomic(inventory_path, routing_inventory.model_dump(mode="json"))
            print(
                "Audio routing inventory: "
                f"playback_channels={routing_inventory.playback.channels} "
                f"capture_channels={routing_inventory.capture.channels}"
            )
            return 0
        if args.ops_command == "audio-routing-probe":
            probe_receipt = _new_artefact_path(args.receipt)
            routing_envelope = run_audio_routing_probe(
                load_audio_routing_plan(Path(args.plan)),
                raw_capture_path=(Path(args.raw_capture) if args.raw_capture is not None else None),
            )
            _write_json_atomic(probe_receipt, routing_envelope.model_dump(mode="json"))
            print(
                "Audio routing probe "
                f"{'passed' if routing_envelope.receipt.passed else 'failed'}: "
                f"routes={len(routing_envelope.receipt.routes)}"
            )
            return 0 if routing_envelope.receipt.passed else 1
        if args.ops_command == "audio-routing-verify":
            routing_envelope = verify_audio_routing_envelope(
                load_audio_routing_plan(Path(args.plan)),
                Path(args.receipt),
            )
            print(
                "Audio routing receipt verified: "
                f"passed={str(routing_envelope.receipt.passed).lower()}"
            )
            return 0 if routing_envelope.receipt.passed else 1
        if args.ops_command == "evidence-migrate":
            migration_receipt = _new_artefact_path(args.receipt)
            migration = migrate_evidence_store(
                _database_url_from_env(args.source_url_env),
                _database_url_from_env(args.target_url_env),
                args.migration_id,
                backup_root=Path(args.backup_root) if args.backup_root is not None else None,
                require_timescale=args.require_timescale,
            )
            _write_json_atomic(migration_receipt, migration.to_json())
            print(
                f"Evidence migration complete: rows={migration.source_rows} "
                f"sha256={migration.target_sha256}"
            )
            return 0
        if args.ops_command == "evidence-rollback":
            rollback_receipt = _new_artefact_path(args.receipt)
            rollback = rollback_evidence_migration(
                _database_url_from_env(args.target_url_env),
                args.migration_id,
            )
            _write_json_atomic(rollback_receipt, rollback.to_json())
            print(f"Evidence migration rolled back: rows={rollback.removed_rows}")
            return 0
        if args.ops_command == "evidence-export":
            export_path = _new_artefact_path(args.output)
            engine = create_engine(
                _database_url_from_env(args.database_url_env), pool_pre_ping=True
            )
            try:
                with Session(engine) as session:
                    exported = EvidenceFrameStore(session).export(
                        args.owner_id,
                        tenant_id=args.tenant_id,
                        start=_parse_utc_datetime(args.start),
                        end=_parse_utc_datetime(args.end),
                        limit=args.limit,
                    )
                _write_json_atomic(export_path, exported.to_json())
            finally:
                engine.dispose()
            print(
                f"Evidence export written: frames={len(exported.frames)} sha256={exported.sha256}"
            )
            return 0
        if args.ops_command == "mail-readiness":
            mail_report = run_webhouse_mail_readiness(
                MailReadinessConfig(
                    domain=args.domain,
                    provider_mx_suffix=args.provider_mx_suffix,
                    spf_include=args.spf_include,
                    dkim_selector=args.dkim_selector,
                    smtp_host=args.smtp_host,
                    smtp_port=args.smtp_port,
                    imap_host=args.imap_host,
                    imap_port=args.imap_port,
                    allow_real_send=_real_send_allowed(),
                    seed_evidence_path=(
                        Path(args.seed_evidence) if args.seed_evidence is not None else None
                    ),
                    role_mailbox_inventory_path=(
                        Path(args.role_mailbox_inventory)
                        if args.role_mailbox_inventory is not None
                        else None
                    ),
                    legal_review_path=(
                        Path(args.legal_review) if args.legal_review is not None else None
                    ),
                    require_real_send_ready=args.require_real_send_ready,
                )
            )
            if args.output is not None:
                output = Path(args.output)
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(mail_report.to_json() + "\n", encoding="utf-8")
                print(f"Mail readiness report: {output}")
            else:
                print(mail_report.to_json() if args.json else mail_report.render_text())
            return 0 if mail_report.deployment_safe else 1
        if args.ops_command == "mail-intake-once":
            from fluctara.mail.inbound import IMAPIntakeConfig, build_imap_intake

            role_env = args.role.upper()
            intake = build_imap_intake(
                IMAPIntakeConfig(
                    enabled=True,
                    mailbox_role=args.role,
                    username_env=f"FLUCTARA_IMAP_{role_env}_USERNAME",
                    password_env=f"FLUCTARA_IMAP_{role_env}_PASSWORD",
                    readiness_report_path=(
                        Path(args.readiness_report) if args.readiness_report is not None else None
                    ),
                    max_messages=args.limit,
                )
            )
            results = intake.poll()
            print(f"Ingested inbound events: {len(results)}")
            return 0
        if args.ops_command == "phi-reseal":
            from fluctara.db.engine import default_database_url
            from fluctara.db.phi_reseal import reseal_all_plaintext_phi, sealed_engine_names

            reseal_receipt = _new_artefact_path(args.receipt)
            # The service's database, resolved as the service resolves it; SQLite waits
            # for the running service's writes instead of failing on a busy file.
            url = default_database_url()
            bind = create_engine(
                url, connect_args={"timeout": 30} if url.startswith("sqlite") else {}
            )
            try:
                with Session(bind) as db:
                    reseal = reseal_all_plaintext_phi(
                        db,
                        engines=sealed_engine_names(),
                        apply=args.apply,
                        batch_size=args.batch_size,
                        max_batches=args.max_batches,
                        vacuum=bool(args.vacuum),
                    )
            finally:
                bind.dispose()
            _write_json_atomic(reseal_receipt, reseal.to_json())
            print(
                f"PHI re-seal ({'applied' if reseal.applied else 'dry run'}): "
                f"plaintext_rows={reseal.plaintext_rows} sealed_rows={reseal.sealed_rows} "
                f"remaining_plaintext_rows={reseal.remaining_plaintext_rows}"
            )
            return 0
        if args.ops_command == "partner-keys-migrate":
            from fluctara.db.engine import default_database_url
            from fluctara.hub.integrations import IntegrationHub

            keys_receipt = _new_artefact_path(args.receipt)
            url = default_database_url()
            bind = create_engine(
                url, connect_args={"timeout": 30} if url.startswith("sqlite") else {}
            )
            try:
                with Session(bind) as db:
                    keys_report = IntegrationHub(db=db).migrate_plaintext_api_keys(
                        apply=args.apply, batch_size=args.batch_size
                    )
            finally:
                bind.dispose()
            _write_json_atomic(keys_receipt, keys_report.to_json())
            # Counts only: the report and this line never carry a key.
            print(
                f"Partner key migration ({'applied' if keys_report.applied else 'dry run'}): "
                f"plaintext_rows={keys_report.plaintext_rows} converted={keys_report.converted} "
                f"remaining={keys_report.remaining}"
            )
            return 0
        if args.ops_command == "user-statistics-snapshot":
            from fluctara.ops.user_statistics import run_snapshot_command

            return run_snapshot_command()
        if args.ops_command == "mail-deliver":
            from fluctara.mail.delivery import MailDeliveryWorker
            from fluctara.mail.provider import get_mail_store, get_mail_transport
            from fluctara.platform.security_notice_drain import drain_auth_security_notice_outbox

            # Transfer any deferred auth factor-change security notices into the mail outbox
            # idempotently before draining outbound delivery.
            drain_auth_security_notice_outbox(limit=args.limit)
            worker = MailDeliveryWorker(get_mail_store(), get_mail_transport())
            summary = worker.drain(args.limit)
            print(
                "Mail delivery: "
                f"delivered={summary.delivered} "
                f"retried={summary.retried} "
                f"dead_lettered={summary.dead_lettered}"
            )
            # A successful drain returns 0 even when rows were dead-lettered:
            # permanent bounces are a routine outcome, not an operational failure,
            # so the minute timer must not report failed on every bounce. Real
            # failures (gate refusal, database errors) raise and exit non-zero.
            return 0
    except (
        BackupError,
        EvidenceMigrationError,
        EvidenceStoreError,
        RuntimeError,
        SafetyGateError,
    ) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (PHISealError, SQLAlchemyError, sqlite3.Error, ValueError):
        print("Error: evidence-store operation failed", file=sys.stderr)
        return 1

    print("Error: missing ops subcommand", file=sys.stderr)
    return 1


def _real_send_allowed() -> bool:
    return os.environ.get("FLUCTARA_MAIL_ALLOW_REAL_SEND", "").strip().lower() == "true"


def _database_url_from_env(name: str) -> str:
    """Read a database URL from a named environment variable without printing it."""

    value = os.environ.get(name)
    if not value:
        raise ValueError(f"database URL environment variable is unset: {name}")
    return value


def _parse_utc_datetime(value: str | None) -> datetime | None:
    """Parse an optional timezone-aware ISO-8601 boundary."""

    if value is None:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("evidence export time boundaries require an explicit timezone")
    return parsed.astimezone(UTC)


def _new_artefact_path(value: str) -> Path:
    """Return ``value`` as the path of an evidence artefact that does not exist yet.

    Every ops command that writes an artefact calls this before any other work, so a
    migration, rollback, drill, probe or re-seal never runs only to be refused at
    the end, with its work done and no artefact recording it.

    Parameters
    ----------
    value:
        The artefact path given on the command line.

    Returns
    -------
    Path
        ``value`` as a path.

    Raises
    ------
    RuntimeError
        If the artefact or its temporary file already exists.
    """

    path = Path(value)
    _refuse_existing_artefact(path)
    return path


def _refuse_existing_artefact(path: Path) -> None:
    """Refuse an artefact path when it, or its temporary file, already exists."""

    if path.exists() or path.with_name(f".{path.name}.tmp").exists():
        raise RuntimeError(f"refusing to overwrite evidence artefact: {path}")


def _write_json_atomic(path: Path, payload: dict[str, object]) -> None:
    """Write one mode-0600 JSON artefact without exposing a partial file."""

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    _refuse_existing_artefact(path)
    descriptor: int | None = None
    created = False
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = None
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(0o600)
        try:
            os.link(temporary, path)
        except FileExistsError as exc:
            raise RuntimeError(f"refusing to overwrite evidence artefact: {path}") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if created:
            temporary.unlink(missing_ok=True)


def _generate(args: argparse.Namespace) -> int:
    from fluctara.audio.synthesizer import (
        AudioSynthesizer,
        BinauralParams,
        NoiseParams,
        stereo_to_wav_bytes,
    )
    from fluctara.db.sessions import SessionStore

    output = Path(args.output)
    if not output.parent.exists():
        print(f"Error: directory {output.parent} does not exist", file=sys.stderr)
        return 1

    duration = args.duration
    engine = AudioSynthesizer(sample_rate=args.sample_rate)

    left, right = engine.binaural(
        BinauralParams(carrier_hz=args.carrier, beat_hz=args.beat, amplitude=args.amplitude),
        duration,
    )

    if args.noise:
        noise_buf = engine.noise(NoiseParams(color=args.noise, amplitude=args.noise_amp), duration)
        left = left + noise_buf
        right = right + noise_buf

    wav = stereo_to_wav_bytes(left, right, sample_rate=args.sample_rate, bit_depth=args.bit_depth)
    output.write_bytes(wav)

    store = SessionStore()
    session = store.create(
        protocol_id=f"binaural_{args.beat}hz",
        state={
            "carrier_hz": args.carrier,
            "beat_hz": args.beat,
            "amplitude": args.amplitude,
            "duration_s": duration,
            "sample_rate": args.sample_rate,
            "bit_depth": args.bit_depth,
        },
    )
    store.update(session.id, duration_s=duration)

    carrier, beat = args.carrier, args.beat
    print(f"Generated {duration:.0f}s binaural audio ({carrier} Hz carrier, {beat} Hz beat)")
    if args.noise:
        print(f"  + {args.noise} noise at amplitude {args.noise_amp}")
    print(f"  Output: {output}")
    print(f"  Session: {session.id}")
    print(f"  Size: {len(wav):,} bytes")
    return 0


def _calibrate(args: argparse.Namespace) -> int:
    import math

    import numpy as np

    from fluctara.biometrics.processing import (
        EEG_SAMPLE_RATE_RANGE_HZ,
        BiometricsAnalyzer,
        band_power_window,
    )

    duration = args.duration
    sample_rate = args.sample_rate
    low, high = EEG_SAMPLE_RATE_RANGE_HZ
    if not math.isfinite(sample_rate) or not low <= sample_rate <= high:
        print(
            f"Error: EEG sample rate must be a finite number from {low:g} to {high:g} Hz",
            file=sys.stderr,
        )
        return 1
    if not math.isfinite(duration) or duration <= 0.0:
        print("Error: calibration duration must be a finite positive number", file=sys.stderr)
        return 1

    window = band_power_window(sample_rate)
    n_samples = int(duration * sample_rate)
    full_windows = n_samples // window
    if full_windows < 1:
        print(
            f"Error: duration {duration:g}s at {sample_rate:g} Hz yields {n_samples} samples, "
            f"fewer than one {window}-sample window (minimum {window / sample_rate:.3f}s)",
            file=sys.stderr,
        )
        return 1

    engine = BiometricsAnalyzer(eeg_sample_rate=sample_rate, eeg_window=window)

    rng = np.random.default_rng(seed=0)
    band_readings = []

    print(f"Calibrating ({duration:g}s at {sample_rate:g} Hz, {window}-sample windows)...")
    t0 = time.monotonic()

    for _ in range(full_windows):
        chunk = rng.normal(0, 50, size=window).tolist()
        powers = engine.eeg_band_powers(chunk)
        band_readings.append(powers)

    elapsed = time.monotonic() - t0

    # Every band power is numeric; "dominant", the only other key, names a band.
    numeric_bands: tuple[Literal["delta", "theta", "alpha", "beta", "gamma", "smr"], ...] = (
        "delta",
        "theta",
        "alpha",
        "beta",
        "gamma",
        "smr",
    )
    avg_powers: dict[str, float] = {}
    for band in numeric_bands:
        vals = [r[band] for r in band_readings]
        avg_powers[band] = sum(vals) / len(vals)

    print(f"Calibration complete in {elapsed:.2f}s ({len(band_readings)} windows)")
    print("Baseline band powers (uV^2):")
    for name, power in sorted(avg_powers.items()):
        print(f"  {name:>10}: {power:.4f}")
    return 0


def _conformance(args: argparse.Namespace) -> int:
    from fluctara.contracts.conformance import (
        AdapterConformanceSuite,
        canonical_conformance_json,
        parse_conformance_contract,
    )
    from fluctara.devices.conformance import run_conformance_suite

    try:
        fixture = Path(args.fixture)
        contract = parse_conformance_contract(fixture.read_text(encoding="utf-8"))
        if not isinstance(contract, AdapterConformanceSuite):
            raise ValueError("fixture must contain a conformance suite")
        receipt = run_conformance_suite(contract)
        rendered = canonical_conformance_json(receipt)
        if args.output is not None:
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        if args.json:
            print(rendered)
        else:
            print(
                "Replay conformance "
                f"{'passed' if receipt.passed else 'failed'}: "
                f"suite={receipt.suite_id} receipt={receipt.receipt_sha256}"
            )
            print(f"Boundary: {receipt.qualification_boundary}")
            if args.output is not None:
                print(f"Receipt: {args.output}")
        return 0 if receipt.passed else 1
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _edge_sync(args: argparse.Namespace) -> int:
    from fluctara.contracts.edge_sync import (
        EdgeSyncSuite,
        canonical_edge_sync_json,
        parse_edge_sync_contract,
    )
    from fluctara.devices.edge_sync import run_edge_sync_suite

    try:
        fixture = Path(args.fixture)
        contract = parse_edge_sync_contract(fixture.read_text(encoding="utf-8"))
        if not isinstance(contract, EdgeSyncSuite):
            raise ValueError("fixture must contain an edge-sync suite")
        receipt = run_edge_sync_suite(contract)
        rendered = canonical_edge_sync_json(receipt)
        if args.output is not None:
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        if args.json:
            print(rendered)
        else:
            print(
                "Edge-sync replay "
                f"{'passed' if receipt.passed else 'failed'}: "
                f"suite={receipt.suite_id} receipt={receipt.receipt_sha256}"
            )
            print(f"Boundary: {receipt.qualification_boundary}")
            if args.output is not None:
                print(f"Receipt: {args.output}")
        return 0 if receipt.passed else 1
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _version() -> str:
    from fluctara import __version__

    return __version__


if __name__ == "__main__":
    sys.exit(main())
