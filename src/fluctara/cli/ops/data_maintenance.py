# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stored-data maintenance operations
"""``fluctara ops`` stored-data maintenance: statistics, consent-proof retention, migrations.

The daily statistics snapshot and the consent-proof retention sweep run on timers; the PHI
re-seal and the partner-key migration convert data stored by earlier schemes.

The PHI re-seal and the partner-key migration count by default and change rows only with
``--apply``; every report carries counts only.
"""

from __future__ import annotations

import argparse

from fluctara.cli.artefacts import new_artefact_path, write_json_atomic


def register(ops_sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the stored-data maintenance subcommands of ``fluctara ops``.

    Parameters
    ----------
    ops_sub : argparse._SubParsersAction[argparse.ArgumentParser]
        The ``ops`` command's subparsers.
    """
    user_statistics_snapshot = ops_sub.add_parser(
        "user-statistics-snapshot",
        help="Record today's aggregate account counts (once per UTC day, counts only)",
    )
    user_statistics_snapshot.set_defaults(ops_handler=handle_user_statistics_snapshot)

    consent_proof_retention = ops_sub.add_parser(
        "consent-proof-retention",
        help="Delete the consent proofs whose three years after an erasure have ended",
    )
    consent_proof_retention.set_defaults(ops_handler=handle_consent_proof_retention)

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
    phi_reseal.set_defaults(ops_handler=handle_phi_reseal)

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
    partner_keys.set_defaults(ops_handler=handle_partner_keys_migrate)


def handle_user_statistics_snapshot(args: argparse.Namespace) -> int:
    """Record today's aggregate account counts, once per UTC day.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops user-statistics-snapshot`` arguments.

    Returns
    -------
    int
        The snapshot command's exit status.
    """
    from fluctara.ops.user_statistics import run_snapshot_command

    return run_snapshot_command()


def handle_consent_proof_retention(args: argparse.Namespace) -> int:
    """Delete the consent proofs whose three-year retention after an erasure has ended.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops consent-proof-retention`` arguments.

    Returns
    -------
    int
        ``0`` once the sweep is done.
    """
    from fluctara.config import rights_db_path
    from fluctara.privacy.rights import RightsJobStore

    # RET-CONSENT-PROOF: an erasure keeps a minimised proof of each consent decision
    # for three years; this sweep deletes the proofs past that period. Counts only.
    rights = RightsJobStore(rights_db_path())
    try:
        deleted_proofs = rights.purge_expired_consent_proofs()
    finally:
        rights.close()
    print(f"Consent proofs past their retention deleted: {deleted_proofs}")
    return 0


def handle_phi_reseal(args: argparse.Namespace) -> int:
    """Seal the stored plaintext rows of every store that seals PHI at rest, or count them.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops phi-reseal`` arguments.

    Returns
    -------
    int
        ``0`` once the pass and its receipt are complete.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from fluctara.db.engine import default_database_url
    from fluctara.db.phi_reseal import reseal_all_plaintext_phi, sealed_engine_names

    reseal_receipt = new_artefact_path(args.receipt)
    # The service's database, resolved as the service resolves it; SQLite waits
    # for the running service's writes instead of failing on a busy file.
    url = default_database_url()
    bind = create_engine(url, connect_args={"timeout": 30} if url.startswith("sqlite") else {})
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
    write_json_atomic(reseal_receipt, reseal.to_json())
    print(
        f"PHI re-seal ({'applied' if reseal.applied else 'dry run'}): "
        f"plaintext_rows={reseal.plaintext_rows} sealed_rows={reseal.sealed_rows} "
        f"remaining_plaintext_rows={reseal.remaining_plaintext_rows}"
    )
    return 0


def handle_partner_keys_migrate(args: argparse.Namespace) -> int:
    """Replace plaintext partner API keys of the earlier scheme with keyed digests, or count them.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops partner-keys-migrate`` arguments.

    Returns
    -------
    int
        ``0`` once the pass and its receipt are complete.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from fluctara.db.engine import default_database_url
    from fluctara.hub.integrations import IntegrationHub

    keys_receipt = new_artefact_path(args.receipt)
    url = default_database_url()
    bind = create_engine(url, connect_args={"timeout": 30} if url.startswith("sqlite") else {})
    try:
        with Session(bind) as db:
            keys_report = IntegrationHub(db=db).migrate_plaintext_api_keys(
                apply=args.apply, batch_size=args.batch_size
            )
    finally:
        bind.dispose()
    write_json_atomic(keys_receipt, keys_report.to_json())
    # Counts only: the report and this line never carry a key.
    print(
        f"Partner key migration ({'applied' if keys_report.applied else 'dry run'}): "
        f"plaintext_rows={keys_report.plaintext_rows} converted={keys_report.converted} "
        f"remaining={keys_report.remaining}"
    )
    return 0
