# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disposable actual account-lifecycle API runtime
"""Serve real auth, passkey, profile, mail and privacy routes for Chain C1."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sys
from collections.abc import MutableMapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fluctara.db.engine import sqlite_url_for_path

DEFAULT_API_PORT = 8818
DEFAULT_APP_ORIGIN = "http://localhost:3118"


def validate_app_origin(raw: str) -> tuple[str, str]:
    """Validate the browser origin used for WebAuthn, CORS and emailed links.

    Parameters
    ----------
    raw : str
        Browser origin such as ``http://localhost:3118``.

    Returns
    -------
    tuple[str, str]
        Canonical origin and comma-separated CORS origins including loopback IP.

    Raises
    ------
    ValueError
        The origin is malformed, carries a path or credentials, or uses a
        non-localhost plain HTTP host that WebAuthn cannot bind.
    """
    normalised = raw.strip().rstrip("/")
    parsed = urlsplit(normalised)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("app origin contains an invalid port") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("app origin must be an absolute http(s) origin without a path")
    hostname = parsed.hostname.lower()
    if hostname != "localhost":
        raise ValueError(
            "account-lifecycle runtime requires a localhost origin for WebAuthn passkeys"
        )
    cors_entries = [normalised]
    loopback = (
        f"{parsed.scheme}://127.0.0.1:{port}"
        if port is not None
        else f"{parsed.scheme}://127.0.0.1"
    )
    if loopback not in cors_entries:
        cors_entries.append(loopback)
    return normalised, ",".join(cors_entries)


def _seed_supporting_accounts(auth_secret: str) -> dict[str, dict[str, Any]]:
    """Seed the distinct operator and bystander accounts across all real stores.

    The primary lifecycle subject is intentionally not seeded: the browser
    chain creates, verifies, updates, exports and erases that account from
    scratch. The operator provides independent non-self approval for email
    changes, and the bystander carries persisted data across auth, ORM, mail
    and rights stores to prove cross-account erasure isolation.
    """
    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.db.engine import get_session
    from fluctara.mail.provider import get_mail_store
    from fluctara.platform.auth import create_token
    from fluctara.platform.user_store_provider import get_user_store
    from fluctara.privacy.registry import notice_version_for
    from fluctara.profiles.contracts import (
        ProfileFieldInput,
        ProfileRevisionCreate,
        ProfileValueState,
    )
    from fluctara.profiles.policy import PROFILE_SCHEMA_VERSION
    from fluctara.profiles.store import BodyProfileStore

    users = get_user_store()
    operator_password = secrets.token_urlsafe(32)
    operator = users.create_user(
        "c1-operator@fluctara.test",
        "Chain C1 Operator",
        operator_password,
        email_verified=True,
    )
    os.environ["FLUCTARA_OPERATOR_USERS"] = operator.id

    bystander_password = secrets.token_urlsafe(32)
    bystander = users.create_user(
        "c1-bystander@fluctara.test",
        "Chain C1 Bystander",
        bystander_password,
        email_verified=True,
    )
    users.update_preferences(bystander.id, {"time_zone": "Europe/Vienna"})

    now = datetime.now(UTC)
    get_rights_store().record_grant(
        bystander.id,
        "PUR-PERSONALISE",
        notice_version_for("PUR-PERSONALISE"),
        granted=True,
        decision_code="user.choice",
        policy_region="ch",
        decision_source="user.choice",
        expires_at=(now + timedelta(days=365)).isoformat(),
    )

    db = get_session()
    try:
        BodyProfileStore(db).append(
            bystander.id,
            ProfileRevisionCreate(
                idempotency_key="c1-bystander-seed-rev1",
                expected_revision=0,
                schema_version=PROFILE_SCHEMA_VERSION,
                notice_version=notice_version_for("PUR-PERSONALISE"),
                purpose_id="PUR-PERSONALISE",
                fields=(
                    ProfileFieldInput(
                        field_id="FLD-AUD-BINAURAL",
                        state=ProfileValueState.VALUE,
                        value="medium",
                        provenance="self_report",
                        measurement_method=None,
                        confidence="declared",
                        effective_at=now,
                        correction_of_revision=None,
                    ),
                    ProfileFieldInput(
                        field_id="FLD-VIS-MOTION",
                        state=ProfileValueState.VALUE,
                        value="standard",
                        provenance="self_report",
                        measurement_method=None,
                        confidence="declared",
                        effective_at=now,
                        correction_of_revision=None,
                    ),
                ),
            ),
        )
    finally:
        db.close()

    mail_store = get_mail_store()
    mail_store.upsert_preferences(
        bystander.id,
        {"digest_enabled": True, "preferred_locale": "en"},
    )
    mail_store.record_consent(
        user_id=bystander.id,
        email=bystander.email,
        purpose="digest",
        granted=True,
        source="user.preferences",
    )

    return {
        "operator": {
            "token": create_token(operator.id, auth_secret),
            "csrf": secrets.token_urlsafe(32),
            "password": operator_password,
            "user": {
                "id": operator.id,
                "email": operator.email,
                "display_name": operator.display_name,
            },
        },
        "bystander": {
            "token": create_token(bystander.id, auth_secret),
            "csrf": secrets.token_urlsafe(32),
            "password": bystander_password,
            "user": {
                "id": bystander.id,
                "email": bystander.email,
                "display_name": bystander.display_name,
            },
        },
    }


def configure_runtime_environment(
    temp: Path,
    *,
    auth_secret: str,
    app_origin: str,
    cors_origins: str,
    env: MutableMapping[str, str] | None = None,
) -> dict[str, str]:
    """Strip inherited provider/telemetry/store vars and apply C1 store paths.

    Parameters
    ----------
    temp : Path
        Private temporary directory owned by ``disposable_runtime``.
    auth_secret : str
        Ephemeral signing secret generated for this runtime instance.
    app_origin : str
        Validated ``localhost`` browser origin for WebAuthn and emailed links.
    cors_origins : str
        Comma-separated CORS allowlist derived from ``app_origin``.
    env : MutableMapping[str, str] | None, optional
        Environment mapping to isolate; mutates ``os.environ`` when omitted.

    Returns
    -------
    dict[str, str]
        Mapping of named disposable SQLite database paths under ``temp``.
    """
    from tests.e2e.disposable_runtime import isolate_runtime_environment

    target = os.environ if env is None else env
    stores = {
        "auth_db": str(temp / "auth.db"),
        "runtime_db": str(temp / "runtime.db"),
        "rights_db": str(temp / "rights.db"),
        "mail_db": str(temp / "mail.db"),
        "billing_db": str(temp / "billing.db"),
    }
    isolate_runtime_environment(
        target,
        {
            "FLUCTARA_AUTH_SECRET": auth_secret,
            "FLUCTARA_PRODUCTION": "false",
            "FLUCTARA_AUTH_DB_PATH": stores["auth_db"],
            "FLUCTARA_DB_PATH": stores["runtime_db"],
            "FLUCTARA_DB_URL": sqlite_url_for_path(stores["runtime_db"]),
            "FLUCTARA_RIGHTS_DB_PATH": stores["rights_db"],
            "FLUCTARA_MAIL_DB_PATH": stores["mail_db"],
            "FLUCTARA_BILLING_DB_PATH": stores["billing_db"],
            "FLUCTARA_DELIVERY_DB_PATH": str(temp / "delivery.db"),
            "FLUCTARA_EVIDENCE_GRAPH_DB_PATH": str(temp / "evidence-graph.db"),
            "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH": str(temp / "claim-lifecycle.db"),
            "FLUCTARA_PHI_ENCRYPTION_KEY": secrets.token_urlsafe(48),
            "FLUCTARA_APP_BASE_URL": app_origin,
            "FLUCTARA_WEBAUTHN_RP_ID": "localhost",
            "FLUCTARA_WEBAUTHN_RP_NAME": "Fluctara",
            "FLUCTARA_WEBAUTHN_ORIGIN": app_origin,
            "FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS": app_origin,
            "FLUCTARA_CORS_ORIGINS": cors_origins,
            "FLUCTARA_MAIL_TRANSPORT": "sink",
            "FLUCTARA_AUTH_RATE_LIMIT_REQUESTS": "100",
        },
    )
    return stores


def main(argv: Sequence[str] | None = None) -> None:
    """Serve the disposable real backend for the C1 account-lifecycle chain.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Explicit CLI arguments; reads ``sys.argv[1:]`` when omitted.

    Raises
    ------
    SystemExit
        Exits with code ``2`` when the state path already exists from an
        earlier crashed run or when ``--app-origin`` is invalid.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.e2e.disposable_runtime import disposable_runtime
    from tests.paid_membership import join_plan

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=DEFAULT_API_PORT)
    parser.add_argument("--app-origin", type=str, default=DEFAULT_APP_ORIGIN)
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        app_origin, cors_origins = validate_app_origin(args.app_origin)
    except ValueError as exc:
        print(f"Refusing to start account-lifecycle runtime: {exc}.", file=sys.stderr)
        raise SystemExit(2) from None

    args.state.parent.mkdir(parents=True, exist_ok=True)
    try:
        with (
            socket.socket() as listener,
            disposable_runtime(args.state, prefix="account-lifecycle-real-") as (temp, state),
        ):
            # Bind before the ASGI lifespan starts background work against these stores.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", args.port))
            bound_port = int(listener.getsockname()[1])

            auth_secret = secrets.token_urlsafe(48)
            stores = configure_runtime_environment(
                temp,
                auth_secret=auth_secret,
                app_origin=app_origin,
                cors_origins=cors_origins,
            )

            import uvicorn

            from fluctara.db.engine import get_engine
            from fluctara.server import create_app

            get_engine()
            accounts = _seed_supporting_accounts(auth_secret)
            join_plan(accounts["operator"]["user"]["id"])
            payload = {
                "api_url": f"http://127.0.0.1:{bound_port}",
                "app_origin": app_origin,
                "stores": stores,
                **accounts,
            }
            json.dump(payload, state)
            state.flush()

            config = uvicorn.Config(
                create_app(),
                host="127.0.0.1",
                port=bound_port,
                log_level="warning",
            )
            uvicorn.Server(config).run(sockets=[listener])
    except FileExistsError:
        print(
            f"Refusing to start account-lifecycle runtime: state file already exists at "
            f"{args.state}. A previous run may have crashed without cleanup; inspect and "
            "remove the leftover file before retrying.",
            file=sys.stderr,
        )
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
