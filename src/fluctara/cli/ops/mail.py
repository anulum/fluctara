# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail operations
"""``fluctara ops`` mail: the readiness gate, one gated intake pass and the outbound delivery drain.

Real sending stays off unless ``FLUCTARA_MAIL_ALLOW_REAL_SEND`` is ``true`` and the readiness
evidence proves it safe.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path


def register(ops_sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the mail readiness, intake and delivery subcommands of ``fluctara ops``.

    Parameters
    ----------
    ops_sub : argparse._SubParsersAction[argparse.ArgumentParser]
        The ``ops`` command's subparsers.
    """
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
    mail_gate.set_defaults(ops_handler=handle_mail_readiness)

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
    mail_intake.set_defaults(ops_handler=handle_mail_intake_once)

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
    mail_deliver.set_defaults(ops_handler=handle_mail_deliver)


def handle_mail_readiness(args: argparse.Namespace) -> int:
    """Check the DNS, TLS and seed-send gates before real mail is enabled.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops mail-readiness`` arguments.

    Returns
    -------
    int
        ``0`` when the report says deployment is safe, ``1`` otherwise.
    """
    from fluctara.ops.mail_readiness import MailReadinessConfig, run_webhouse_mail_readiness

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
            legal_review_path=(Path(args.legal_review) if args.legal_review is not None else None),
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


def handle_mail_intake_once(args: argparse.Namespace) -> int:
    """Poll one gated IMAP role-mailbox batch and ingest its events.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops mail-intake-once`` arguments.

    Returns
    -------
    int
        ``0`` once the batch is ingested.
    """
    from fluctara.mail.inbound import IMAPIntakeConfig, build_imap_intake

    role_env = args.role.upper()
    intake = build_imap_intake(
        IMAPIntakeConfig(
            enabled=True,
            host=os.environ.get("FLUCTARA_IMAP_HOST", "mail.webhouse.sk"),
            port=int(os.environ.get("FLUCTARA_IMAP_PORT", "993")),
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


def handle_mail_deliver(args: argparse.Namespace) -> int:
    """Drain queued outbox rows through the gated mail transport.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops mail-deliver`` arguments.

    Returns
    -------
    int
        ``0`` after a successful drain, even when rows were dead-lettered.
    """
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


def _real_send_allowed() -> bool:
    """Return whether ``FLUCTARA_MAIL_ALLOW_REAL_SEND`` is set to ``true`` (any case)."""
    return os.environ.get("FLUCTARA_MAIL_ALLOW_REAL_SEND", "").strip().lower() == "true"
