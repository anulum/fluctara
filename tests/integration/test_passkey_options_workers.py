# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passkey options across worker processes
"""Several worker processes share one challenge table."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.user_store_provider import reset_user_store
from fluctara.server import create_app

_OPTIONS = "/api/v1/auth/passkeys/authentication/options"


def _options_worker(auth_db: str, app_db: str, host: str, count: int, queue: Any) -> None:
    """Post authentication options from one client network and report the statuses."""
    os.environ["FLUCTARA_AUTH_DB_PATH"] = auth_db
    os.environ["FLUCTARA_DB_PATH"] = app_db
    os.environ["FLUCTARA_BILLING_DB_PATH"] = f"{app_db}.billing"
    os.environ["FLUCTARA_MAIL_DB_PATH"] = f"{app_db}.mail"
    os.environ["FLUCTARA_MAIL_TRANSPORT"] = "sink"
    os.environ.pop("FLUCTARA_DEV_MODE", None)
    os.environ.pop("FLUCTARA_PASSKEY_OPTIONS_RATE_LIMIT_REQUESTS", None)
    os.environ.pop("FLUCTARA_PASSKEY_OPTIONS_GLOBAL_RATE_LIMIT_REQUESTS", None)
    reset_user_store()
    reset_mail_provider(close_store=True)
    client = TestClient(create_app(), base_url="https://localhost", client=(host, 443))
    codes: list[int] = []
    for _ in range(count):
        codes.append(client.post(_OPTIONS, json={}).status_code)
    queue.put({"host": host, "codes": codes})


def _isolate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[str, str]:
    auth_db = str(tmp_path / "auth.db")
    app_db = str(tmp_path / "app.db")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", auth_db)
    monkeypatch.setenv("FLUCTARA_DB_PATH", app_db)
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_DEV_MODE", raising=False)
    monkeypatch.delenv("FLUCTARA_PASSKEY_OPTIONS_RATE_LIMIT_REQUESTS", raising=False)
    monkeypatch.delenv("FLUCTARA_PASSKEY_OPTIONS_GLOBAL_RATE_LIMIT_REQUESTS", raising=False)
    reset_user_store()
    reset_mail_provider(close_store=True)
    return auth_db, app_db


def _challenge_counts(auth_db: str) -> dict[str, int]:
    with closing(sqlite3.connect(auth_db)) as conn, conn:
        rows = conn.execute(
            """
            SELECT client_key, COUNT(*) FROM passkey_challenges
            WHERE purpose = 'authentication'
            GROUP BY client_key
            """
        ).fetchall()
    return {str(key): int(count) for key, count in rows}


def test_a_trusted_proxy_keeps_forwarded_clients_apart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A victim ceremony survives eight options calls from another forwarded address."""
    auth_db, _app_db = _isolate(monkeypatch, tmp_path)
    monkeypatch.setenv("FLUCTARA_TRUSTED_PROXIES", "127.0.0.1")
    proxy = TestClient(create_app(), base_url="https://localhost", client=("127.0.0.1", 443))
    victim = proxy.post(_OPTIONS, json={}, headers={"X-Forwarded-For": "198.51.100.10"})
    assert victim.status_code == 200, "victim options"
    token = victim.json()["ceremony_token"]
    for _ in range(8):
        attack = proxy.post(_OPTIONS, json={}, headers={"X-Forwarded-For": "203.0.113.99"})
        assert attack.status_code == 200, "attacker options"
    counts = _challenge_counts(auth_db)
    assert counts == {"198.51.100.10": 1, "203.0.113.99": 8}
    assert PasskeyStore(auth_db).consume_challenge(token, "authentication") is not None


def test_an_untrusted_connection_ignores_a_forged_forwarded_for(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A forged X-Forwarded-For header does not split one direct client into many quotas."""
    auth_db, _app_db = _isolate(monkeypatch, tmp_path)
    monkeypatch.delenv("FLUCTARA_TRUSTED_PROXIES", raising=False)
    client = TestClient(create_app(), base_url="https://localhost", client=("203.0.113.50", 443))
    tokens: list[str] = []
    for index in range(9):
        response = client.post(
            _OPTIONS, json={}, headers={"X-Forwarded-For": f"198.51.100.{index}"}
        )
        assert response.status_code == 200, "spoofed options"
        tokens.append(response.json()["ceremony_token"])
    assert _challenge_counts(auth_db) == {"203.0.113.50": 8}
    store = PasskeyStore(auth_db)
    assert store.consume_challenge(tokens[0], "authentication") is None
    assert store.consume_challenge(tokens[-1], "authentication") is not None


def test_another_network_is_admitted_after_one_network_spends_its_budget(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Sixty options from one address do not refuse the next address."""
    _isolate(monkeypatch, tmp_path)
    app = create_app()
    busy = TestClient(app, base_url="https://localhost", client=("203.0.113.20", 443))
    for _ in range(60):
        assert busy.post(_OPTIONS, json={}).status_code == 200
    blocked = busy.post(_OPTIONS, json={})
    assert blocked.status_code == 429
    assert blocked.headers["X-RateLimit-Scope"] == "client"
    fresh = TestClient(app, base_url="https://localhost", client=("203.0.113.30", 443))
    assert fresh.post(_OPTIONS, json={}).status_code == 200


def test_workers_keep_a_ceremony_while_other_sources_fill_their_quota(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A ceremony survives other workers, and each of those workers stays within 8 rows."""
    auth_db, app_db = _isolate(monkeypatch, tmp_path)
    legit = TestClient(create_app(), base_url="https://localhost", client=("203.0.113.10", 443))
    started = legit.post(_OPTIONS, json={})
    assert started.status_code == 200
    token = started.json()["ceremony_token"]

    context = get_context("spawn")
    queue = context.Queue()
    workers = []
    for index, count in enumerate((10, 3, 3, 3), start=1):
        process = context.Process(
            target=_options_worker,
            args=(auth_db, app_db, f"203.0.113.{20 + index}", count, queue),
        )
        process.start()
        workers.append(process)
    reports = [queue.get(timeout=300) for _ in workers]
    for process in workers:
        process.join(300)
        assert process.exitcode == 0
    for report in reports:
        assert report["codes"]
        assert set(report["codes"]) == {200}

    with closing(sqlite3.connect(auth_db)) as conn, conn:
        hog = conn.execute(
            """
            SELECT COUNT(*) FROM passkey_challenges
            WHERE purpose = 'authentication' AND client_key = ?
            """,
            ("203.0.113.21",),
        ).fetchone()
        quiet = conn.execute(
            """
            SELECT COUNT(*) FROM passkey_challenges
            WHERE purpose = 'authentication' AND client_key = ?
            """,
            ("203.0.113.10",),
        ).fetchone()
    assert int(hog[0]) == 8
    assert int(quiet[0]) == 1
    assert PasskeyStore(auth_db).consume_challenge(token, "authentication") is not None
