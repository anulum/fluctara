# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disposable membership runtime for page tests
"""Serve the real billing and membership routes beside a local payment provider.

The accounts stand in this order: a member, a member whose page at the provider lies on
another site, an account that never paid, a member during an outage of the provider, and two
accounts that become members with their first checkout.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sys
from pathlib import Path

from fluctara.db.engine import sqlite_url_for_path


def main() -> None:
    """Create the accounts and serve the complete application until a shutdown signal.

    All generated session values are disposable and written only to the ignored state path
    supplied by the local test harness; none are printed. Production routes, the provider
    client and authentication are not replaced.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.e2e.disposable_runtime import disposable_runtime, isolate_runtime_environment
    from tests.membership_provider import PolarState, membership_provider

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8821)
    args = parser.parse_args()
    args.state.parent.mkdir(parents=True, exist_ok=True)
    customers: dict[str, PolarState] = {}
    with (
        socket.socket() as listener,
        disposable_runtime(args.state, prefix="membership-real-") as (temp, state),
        membership_provider(customers) as provider,
    ):
        # Bind before the ASGI lifespan can start background work against these stores.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", args.port))
        secret = secrets.token_urlsafe(48)
        isolate_runtime_environment(
            os.environ,
            {
                "FLUCTARA_AUTH_SECRET": secret,
                "FLUCTARA_PRODUCTION": "false",
                "FLUCTARA_AUTH_DB_PATH": str(temp / "auth.db"),
                "FLUCTARA_BILLING_DB_PATH": str(temp / "billing.db"),
                "FLUCTARA_RIGHTS_DB_PATH": str(temp / "rights.db"),
                "FLUCTARA_DB_PATH": str(temp / "runtime.db"),
                "FLUCTARA_DB_URL": sqlite_url_for_path(temp / "runtime.db"),
                "FLUCTARA_MAIL_DB_PATH": str(temp / "mail.db"),
                "FLUCTARA_MAIL_TRANSPORT": "sink",
                "FLUCTARA_PHI_ENCRYPTION_KEY": secrets.token_urlsafe(48),
                "POLAR_ACCESS_TOKEN": "local-provider-test",
                "POLAR_API_BASE": provider,
                "POLAR_PRODUCT_PREMIUM_MONTHLY": "test-premium",
                "POLAR_PRODUCT_PRO_MONTHLY": "test-pro",
            },
        )
        import uvicorn

        from fluctara.platform.auth import create_token
        from fluctara.platform.user_store_provider import get_user_store
        from fluctara.server import create_app

        sessions = []
        for name, held in (
            ("member", PolarState(subscription_id="sub-1")),
            ("stray", PolarState(subscription_id="sub-2", portal="https://example.invalid/portal")),
            ("newcomer", PolarState(subscription_id="sub-3", known=False)),
            ("outage", PolarState(subscription_id="sub-4", outage=True)),
            ("buyer", PolarState(subscription_id="sub-5", known=False, buys=True)),
            ("returner", PolarState(subscription_id="sub-6", known=False, buys=True)),
        ):
            user = get_user_store().create_user(
                f"membership-{name}@fluctara.test", f"Membership {name}", secrets.token_urlsafe(32)
            )
            customers[user.id] = held
            sessions.append(
                {
                    "token": create_token(user.id, secret),
                    "csrf": secrets.token_urlsafe(32),
                    "user": {"id": user.id, "email": user.email, "display_name": user.display_name},
                }
            )
        json.dump(sessions, state)
        state.flush()
        config = uvicorn.Config(create_app(), host="127.0.0.1", port=args.port, log_level="warning")
        uvicorn.Server(config).run(sockets=[listener])


if __name__ == "__main__":
    main()
