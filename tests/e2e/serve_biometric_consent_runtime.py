# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disposable real backend for the C3 biometric consent loop chain
"""Serve one disposable real backend for end-to-end chain C3, the biometric consent loop.

The browser chain grants ``PUR-BIOMETRIC``, streams a heart-rate sensor into the closed loop,
withdraws the choice mid-session and checks that the loop stops and the biometric data goes.
Every store lives in a fresh temporary directory, so the chain reads the real files:

* ``rights.db`` holds the consent records, including the withdrawal;
* ``shared.db`` (``FLUCTARA_SHARED_COUNTERS_DB_PATH``) holds the sealed safety-flight exports
  (``safety_flight_bundles``);
* ``closedloop-state.db`` (``FLUCTARA_CLOSEDLOOP_STATE_DB_PATH``) holds the cross-worker
  closed-loop state mirror (``closedloop_state``), which a withdrawal must delete.

Two accounts are seeded. The subject has no biometric choice: the chain makes it in the
browser. The bystander has made the choice. A sealed flight export lives for one flight window
(60 s), so it is not stored here: the state file carries a verified bundle that the chain
stores with the bystander's token just before the subject withdraws, which shows that the
withdrawal leaves another account's data alone.

The state file is written exclusively and removed on exit. A leftover file from a crashed run
is refused with exit code ``2`` instead of being reused.

``--drop-forgetter`` is for the chain's negative control only: it leaves one entry out of
``BIOMETRIC_FORGETTERS`` in this process, so the chain can show that it notices a withdrawal
that keeps data. The state file names the dropped entry, and a name that is not an entry is
refused with exit code ``2``.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fluctara.db.engine import sqlite_url_for_path

DEFAULT_API_PORT = 8820
DEFAULT_APP_ORIGIN = "http://localhost:3120"
SUBJECT_EMAIL = "c3-subject@fluctara.test"
BYSTANDER_EMAIL = "c3-bystander@fluctara.test"
FLIGHT_SCHEMA = "fluctara.safety-flight-record.v1"


def _flight_entry(ts_ms: float, prev: bytes) -> dict[str, Any]:
    """Return one hash-chained safety-flight entry in the worklet's export format."""
    from fluctara.safety.flight_recorder import canonical_flight_entry_hash

    digest = canonical_flight_entry_hash(ts_ms, 1, 6, 0.0, 1.0, 1.0, prev)
    return {
        "ts_ms": ts_ms,
        "state": 1,
        "reason": 6,
        "optical_scale": 0.0,
        "audio_scale": 1.0,
        "haptic_scale": 1.0,
        "prev_hash": prev.hex(),
        "entry_hash": digest.hex(),
    }


def bystander_flight_bundle() -> dict[str, Any]:
    """Return a two-entry sealed flight export that the server's verifier accepts."""
    first = _flight_entry(0.0, bytes(32))
    second = _flight_entry(40.0, bytes.fromhex(first["entry_hash"]))
    return {
        "schema": FLIGHT_SCHEMA,
        "entries": [first, second],
        "window_anchor_hash": first["entry_hash"],
        "head_hash": second["entry_hash"],
    }


def _seed_accounts(auth_secret: str) -> dict[str, dict[str, Any]]:
    """Seed the subject (no biometric choice) and the bystander (biometric choice made)."""
    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.platform.auth import create_token
    from fluctara.platform.user_store_provider import get_user_store
    from fluctara.privacy.registry import notice_version_for

    users = get_user_store()
    subject_password = secrets.token_urlsafe(32)
    subject = users.create_user(
        SUBJECT_EMAIL, "Chain C3 Subject", subject_password, email_verified=True
    )
    bystander_password = secrets.token_urlsafe(32)
    bystander = users.create_user(
        BYSTANDER_EMAIL, "Chain C3 Bystander", bystander_password, email_verified=True
    )

    get_rights_store().record_grant(
        bystander.id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="user.choice",
        policy_region="ch",
        decision_source="user.choice",
        expires_at=(datetime.now(UTC) + timedelta(days=365)).isoformat(),
    )

    return {
        "subject": {
            "password": subject_password,
            "user": {"id": subject.id, "email": subject.email},
        },
        "bystander": {
            "token": create_token(bystander.id, auth_secret),
            "password": bystander_password,
            "user": {"id": bystander.id, "email": bystander.email},
            "flight_bundle": bystander_flight_bundle(),
        },
    }


def _drop_forgetter(entry: str) -> None:
    """Leave ``entry`` out of the withdrawal's forgetters in this process (negative control).

    Raises
    ------
    SystemExit
        Exits with code ``2`` when ``entry`` is not one of the forgetters.
    """
    from fluctara.privacy import biometric_retention

    kept = tuple(item for item in biometric_retention.BIOMETRIC_FORGETTERS if item != entry)
    if len(kept) == len(biometric_retention.BIOMETRIC_FORGETTERS):
        print(f"Refusing to start: {entry!r} is not a biometric forgetter.", file=sys.stderr)
        raise SystemExit(2)
    print(f"NEGATIVE CONTROL: the withdrawal will not run {entry}.", file=sys.stderr)
    biometric_retention.BIOMETRIC_FORGETTERS = kept


def main(argv: Sequence[str] | None = None) -> None:
    """Serve the disposable real backend for the C3 biometric consent loop chain.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Explicit CLI arguments; reads ``sys.argv[1:]`` when omitted.

    Raises
    ------
    SystemExit
        Exits with code ``2`` when the state path already exists from an earlier crashed
        run, when ``--app-origin`` is not a localhost origin, or when ``--drop-forgetter``
        names no forgetter.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.e2e.disposable_runtime import disposable_runtime
    from tests.e2e.serve_account_lifecycle_runtime import validate_app_origin
    from tests.paid_membership import join_plan

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=DEFAULT_API_PORT)
    parser.add_argument("--app-origin", type=str, default=DEFAULT_APP_ORIGIN)
    parser.add_argument(
        "--drop-forgetter",
        default=None,
        help="Negative control only: leave this BIOMETRIC_FORGETTERS entry out of this process.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        app_origin, cors_origins = validate_app_origin(args.app_origin)
    except ValueError as exc:
        print(f"Refusing to start biometric-consent runtime: {exc}.", file=sys.stderr)
        raise SystemExit(2) from None

    args.state.parent.mkdir(parents=True, exist_ok=True)
    try:
        with (
            socket.socket() as listener,
            disposable_runtime(args.state, prefix="biometric-consent-real-") as (temp, state),
        ):
            # Bind before the ASGI lifespan starts background work against these stores.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", args.port))
            bound_port = int(listener.getsockname()[1])

            auth_secret = secrets.token_urlsafe(48)
            stores = {
                "auth_db": str(temp / "auth.db"),
                "runtime_db": str(temp / "runtime.db"),
                "rights_db": str(temp / "rights.db"),
                "shared_db": str(temp / "shared.db"),
                "closedloop_state_db": str(temp / "closedloop-state.db"),
            }
            os.environ.update(
                {
                    "FLUCTARA_AUTH_SECRET": auth_secret,
                    "FLUCTARA_PRODUCTION": "false",
                    "FLUCTARA_AUTH_DB_PATH": stores["auth_db"],
                    "FLUCTARA_DB_PATH": stores["runtime_db"],
                    "FLUCTARA_DB_URL": sqlite_url_for_path(stores["runtime_db"]),
                    "FLUCTARA_RIGHTS_DB_PATH": stores["rights_db"],
                    "FLUCTARA_SHARED_COUNTERS_DB_PATH": stores["shared_db"],
                    "FLUCTARA_CLOSEDLOOP_STATE_DB_PATH": stores["closedloop_state_db"],
                    "FLUCTARA_MAIL_DB_PATH": str(temp / "mail.db"),
                    "FLUCTARA_BILLING_DB_PATH": str(temp / "billing.db"),
                    "FLUCTARA_DELIVERY_DB_PATH": str(temp / "delivery.db"),
                    "FLUCTARA_EVIDENCE_GRAPH_DB_PATH": str(temp / "evidence-graph.db"),
                    "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH": str(temp / "claim-lifecycle.db"),
                    "FLUCTARA_PHI_ENCRYPTION_KEY": secrets.token_urlsafe(48),
                    "FLUCTARA_APP_BASE_URL": app_origin,
                    "FLUCTARA_CORS_ORIGINS": cors_origins,
                    "FLUCTARA_MAIL_TRANSPORT": "sink",
                    "FLUCTARA_AUTH_RATE_LIMIT_REQUESTS": "100",
                }
            )

            import uvicorn

            from fluctara.db.engine import get_engine
            from fluctara.server import create_app

            if args.drop_forgetter is not None:
                _drop_forgetter(args.drop_forgetter)
            get_engine()
            accounts = _seed_accounts(auth_secret)
            join_plan(accounts["subject"]["user"]["id"])
            payload = {
                "api_url": f"http://127.0.0.1:{bound_port}",
                "app_origin": app_origin,
                "stores": stores,
                "dropped_forgetter": args.drop_forgetter,
                **accounts,
            }
            json.dump(payload, state)
            state.flush()

            config = uvicorn.Config(
                create_app(), host="127.0.0.1", port=bound_port, log_level="warning"
            )
            uvicorn.Server(config).run(sockets=[listener])
    except FileExistsError:
        print(
            f"Refusing to start biometric-consent runtime: state file already exists at "
            f"{args.state}. A previous run may have crashed without cleanup; inspect and "
            "remove the leftover file before retrying.",
            file=sys.stderr,
        )
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
