# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disposable actual single-neuron API runtime
"""Serve real model, SQL and account routes for same-origin browser qualification."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

from fluctara.db.engine import sqlite_url_for_path


def main() -> None:
    """Create isolated real accounts and serve the complete actual application.

    All generated session values are disposable and written only to the ignored
    state path supplied by the local test harness; none are printed. Production
    routes, computation, owner persistence and authentication are not replaced.
    Separate account pairs keep model/player and ARSIS journeys from sharing
    the real Free listening allowance in the combined browser suite. The first
    two accounts bought the Pro plan through the demonstration checkout, so they
    may use every paid workspace; the others are on Free. The last account holds
    the operator role, so reviews by a second person are real too.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.e2e.disposable_runtime import disposable_runtime
    from tests.paid_membership import join_plan

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8817)
    args = parser.parse_args()
    args.state.parent.mkdir(parents=True, exist_ok=True)
    with disposable_runtime(args.state, prefix="lif-real-") as (temp, state):
        secret = secrets.token_urlsafe(48)
        os.environ.update(
            {
                "FLUCTARA_AUTH_SECRET": secret,
                "FLUCTARA_PRODUCTION": "false",
                "FLUCTARA_AUTH_DB_PATH": str(temp / "auth.db"),
                "FLUCTARA_BILLING_DB_PATH": str(temp / "billing.db"),
                "FLUCTARA_RIGHTS_DB_PATH": str(temp / "rights.db"),
                "FLUCTARA_DB_PATH": str(temp / "runtime.db"),
                "FLUCTARA_DB_URL": sqlite_url_for_path(temp / "runtime.db"),
                "FLUCTARA_PHI_ENCRYPTION_KEY": secrets.token_urlsafe(48),
                # Browser suites open sockets through the Vitest browser server (port 63315),
                # which forwards the page origin as the production reverse proxy does; the
                # socket origin check must admit that page like any served app origin.
                "FLUCTARA_CORS_ORIGINS": (
                    "http://127.0.0.1:3117,http://localhost:3117,http://localhost:63315,http://127.0.0.1:63315"
                ),
            }
        )
        if metadata := os.environ.get("FLUCTARA_EXPERIENCE_TEST_DATABASE_STATE"):
            with Path(metadata).open("x", encoding="utf-8") as database_state:
                json.dump({"database_url": os.environ["FLUCTARA_DB_URL"]}, database_state)
        import uvicorn

        from fluctara.platform.auth import create_token
        from fluctara.platform.user_store_provider import get_user_store
        from fluctara.server import create_app

        sessions = []
        for name in ("alice", "bob", "carol", "dave", "erin"):
            password = secrets.token_urlsafe(32)
            user = get_user_store().create_user(
                f"lif-{name}@fluctara.test", f"Model {name}", password
            )
            if name in {"alice", "bob"}:
                join_plan(user.id)
            sessions.append(
                {
                    "token": create_token(user.id, secret),
                    "csrf": secrets.token_urlsafe(32),
                    "password": password,
                    "user": {"id": user.id, "email": user.email, "display_name": user.display_name},
                }
            )
        os.environ["FLUCTARA_OPERATOR_USERS"] = user.id
        json.dump(sessions, state)
        state.flush()
        uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
