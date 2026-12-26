# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disposable actual progress API runtime
"""Serve real progress, SQL and account routes for same-origin browser qualification."""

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
    """Create three isolated real accounts and serve the complete actual application.

    All generated session values are disposable and written only to the ignored
    state path supplied by the local test harness; none are printed. Production
    routes, computation, owner persistence and authentication are not replaced.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.e2e.disposable_runtime import disposable_runtime
    from tests.paid_membership import join_plan

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8817)
    args = parser.parse_args()
    args.state.parent.mkdir(parents=True, exist_ok=True)
    with (
        socket.socket() as listener,
        disposable_runtime(args.state, prefix="progress-real-") as (temp, state),
    ):
        # Bind before the ASGI lifespan can start background work against these stores.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", args.port))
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
                "FLUCTARA_CORS_ORIGINS": "http://127.0.0.1:3117",
            }
        )
        from datetime import UTC, datetime, timedelta

        for provider_key in ("POLAR_ACCESS_TOKEN", "STRIPE_SECRET_KEY"):
            os.environ.pop(provider_key, None)
        import uvicorn

        from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics
        from fluctara.analytics.session_analytics import SessionRecord
        from fluctara.db.engine import get_session
        from fluctara.db.orm.shared import GenericStore
        from fluctara.platform.auth import create_token
        from fluctara.platform.user_store_provider import get_user_store
        from fluctara.rewards.listening import Interval
        from fluctara.rewards.store import RewardsStore
        from fluctara.server import create_app

        sessions = []
        for name in ("alice", "bob", "cara"):
            user = get_user_store().create_user(
                f"progress-{name}@fluctara.test", f"Progress {name}", secrets.token_urlsafe(32)
            )
            if name in {"alice", "bob"}:
                join_plan(user.id)
            db = get_session()
            try:
                if name == "alice":
                    now = datetime.now(UTC)
                    RewardsStore(db).award_listening(
                        user.id,
                        receipt_id="synthetic-progress-receipt",
                        receipt_created_at=now - timedelta(minutes=2),
                        intervals=[Interval(now - timedelta(minutes=2), now)],
                    )
                    analytics = ORMSessionAnalytics(db)
                    for index in range(2):
                        analytics.record_session(
                            SessionRecord(
                                session_id=f"synthetic-progress-{index}",
                                user_id=user.id,
                                protocol_type="reported-practice",
                                started_at="2010-01-01T00:00:00+00:00",
                                duration_seconds=(index + 2) * 60,
                                completed=index == 0,
                            )
                        )
                    for current in (1, 3):
                        goal = analytics.create_goal(user.id, "Reported practice", 2, "sessions")
                        analytics.update_goal(user.id, goal["goal_id"], current)
                elif name == "cara":
                    # An explicit synthetic legacy XP row exercises retained top-level reads.
                    db.add(
                        GenericStore(
                            engine="gamification",
                            entity_type="progress",
                            entity_id=user.id,
                            user_id=user.id,
                            data_json=json.dumps(
                                {
                                    "user_id": user.id,
                                    "xp": 80000,
                                    "coins": 0,
                                    "achievements": [],
                                    "skill_nodes_unlocked": [],
                                }
                            ),
                        )
                    )
                    db.commit()
            finally:
                db.close()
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
