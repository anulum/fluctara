# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Background drains and the in-memory auth database
"""The lifespan's background drains leave an in-memory auth database to the requests.

An in-memory auth database (the dev and test default) shares one SQLite connection between
threads. Hosted CI died with a segmentation fault when ``reset_user_store()`` closed that
connection while the security-notice drainer was reading it on its own thread. The drainer
and the passkey recovery drain now do no work on such a database; a file database is
drained as before.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.auth_passkeys as passkeys
from fluctara.config import auth_db_in_memory
from fluctara.db import engine
from fluctara.mail import provider as mail
from fluctara.platform import security_notice_drain as notices
from fluctara.platform import user_store_provider as auth
from fluctara.platform.service_storage import service_storage
from fluctara.server import create_app


@pytest.fixture
def isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Start without borrowed stores, with the ORM database in a file of its own."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "false")
    monkeypatch.delenv("FLUCTARA_REDIS_URL", raising=False)
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    monkeypatch.setenv("FLUCTARA_DB_URL", engine.sqlite_url_for_path(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_SECURITY_NOTICE_POLL_SECONDS", "0.001")
    for name in ("_engine", "_SessionLocal"):
        monkeypatch.setattr(engine, name, None)
    for name in ("_store", "_mfa_store", "_email_verification_store", "_refresh_store"):
        monkeypatch.setattr(auth, name, None)
    for name in ("_store", "_service", "_inbound_store", "_inbound_service"):
        monkeypatch.setattr(mail, name, None)
    yield
    auth.reset_user_store()
    if engine._engine is not None:
        engine._engine.dispose()
    mail.reset_mail_provider(close_store=True)


def _count_calls(monkeypatch: pytest.MonkeyPatch, module: object, name: str) -> list[int]:
    """Replace ``module.name`` with a recorder and return its list of calls."""
    calls: list[int] = []
    original = getattr(module, name)

    def record(*args: object, **kwargs: object) -> object:
        """Count the call and run the real drain."""
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, name, record)
    return calls


def _cycles(calls: list[int]) -> int:
    """Run the notice worker until it is ready and has polled a few times; count drains."""

    async def run() -> None:
        """Poll on the real worker thread for a short while."""
        with service_storage():
            async with notices.security_notice_worker(0.001) as ready:
                async with asyncio.timeout(120):
                    while not ready():
                        await asyncio.sleep(0.001)
                await asyncio.sleep(0.05)

    asyncio.run(run())
    return len(calls)


@pytest.mark.usefixtures("isolated")
def test_the_notice_worker_leaves_an_in_memory_auth_database_to_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the auth stores in memory the worker becomes ready without draining."""
    assert auth_db_in_memory()
    calls = _count_calls(monkeypatch, notices, "drain_auth_security_notice_outbox")
    assert _cycles(calls) == 0


@pytest.mark.usefixtures("isolated")
def test_the_notice_worker_drains_a_file_auth_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A named auth database is drained on the worker's own thread as before."""
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    assert not auth_db_in_memory()
    calls = _count_calls(monkeypatch, notices, "drain_auth_security_notice_outbox")
    assert _cycles(calls) >= 1


@pytest.mark.usefixtures("isolated")
@pytest.mark.parametrize("file_database", [False, True])
def test_the_passkey_recovery_drain_runs_only_on_a_file_auth_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, file_database: bool
) -> None:
    """The startup recovery drain follows the same rule as the notice worker."""
    if file_database:
        monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    calls = _count_calls(monkeypatch, passkeys, "drain_pending_passkey_recovery_handoffs")
    with TestClient(create_app()) as client:
        assert client.get("/live").status_code == 200
    assert len(calls) == (1 if file_database else 0)


@pytest.mark.usefixtures("isolated")
def test_store_resets_during_a_running_lifespan_never_meet_a_drain() -> None:
    """Resetting the in-memory auth stores while the worker polls every millisecond is safe.

    The crash this replays needed a drain on the shared connection at the moment of a reset.
    """
    with TestClient(create_app()) as client:
        end = time.monotonic() + 1.5
        resets = 0
        while time.monotonic() < end:
            auth.reset_user_store()
            auth.get_mfa_store().is_enabled("account-1")
            resets += 1
        assert resets > 10
        assert client.get("/live").status_code == 200
