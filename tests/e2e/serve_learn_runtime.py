# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Isolated real API for chart-reading browser tests.
"""Serve unchanged production chart, Learn and authentication routes locally."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import tempfile
from pathlib import Path


def main() -> None:
    """Seed a disposable account and serve the real application.

    The caller supplies ``--state`` for the browser's local session bootstrap.
    All SQLite stores are isolated below that file's parent. Normal return
    removes the temporary directory; process termination may leave it in the
    ignored runtime output. No chart, Learn response or authentication is mocked.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--state", required=True, type=Path)
    args = parser.parse_args()
    args.state.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="learn-real-", dir=args.state.parent) as directory:
        temp = Path(directory)
        secret = secrets.token_urlsafe(48)
        os.environ.update(
            {
                "FLUCTARA_AUTH_SECRET": secret,
                "FLUCTARA_PRODUCTION": "false",
                "FLUCTARA_AUTH_DB_PATH": str(temp / "auth.db"),
                "FLUCTARA_RIGHTS_DB_PATH": str(temp / "rights.db"),
                "FLUCTARA_DB_PATH": str(temp / "runtime.db"),
                "FLUCTARA_DB_URL": f"sqlite:///{temp / 'runtime.db'}",
                "FLUCTARA_PHI_ENCRYPTION_KEY": secrets.token_urlsafe(48),
                "FLUCTARA_CORS_ORIGINS": "http://127.0.0.1:3101",
            }
        )
        import uvicorn

        from fluctara.platform.auth import create_token
        from fluctara.platform.user_store_provider import get_user_store
        from fluctara.server import create_app

        user = get_user_store().create_user(
            "learn-real@fluctara.test", "Learn Runtime Reader", secrets.token_urlsafe(32)
        )
        args.state.write_text(
            json.dumps(
                {
                    "token": create_token(user.id, secret),
                    "csrf": secrets.token_urlsafe(32),
                    "user": {
                        "id": user.id,
                        "email": user.email,
                        "display_name": user.display_name,
                    },
                }
            ),
            encoding="utf-8",
        )
        uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
