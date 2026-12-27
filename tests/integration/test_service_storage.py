# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Storage ownership across service restarts
"""Verify the real ASGI workers release their connections without closing a peer's stores."""

from __future__ import annotations

import asyncio
import gc
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.db import engine
from fluctara.mail import provider as mail
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform import user_store_provider as auth
from fluctara.platform.email_verification_store import EmailVerificationStore
from fluctara.platform.mfa_store import MFAStore
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.security_notice_drain import security_notice_worker
from fluctara.platform.service_storage import service_storage
from fluctara.server import create_app


@pytest.fixture
def isolated_service(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start without a borrowed engine or stores, preserving the test runner’s bindings."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "false")
    monkeypatch.delenv("FLUCTARA_REDIS_URL", raising=False)
    monkeypatch.setenv("FLUCTARA_SECURITY_NOTICE_POLL_SECONDS", "0.025")
    for name in ("_engine", "_SessionLocal"):
        monkeypatch.setattr(engine, name, None)
    for name in ("_store", "_mfa_store", "_email_verification_store", "_refresh_store"):
        monkeypatch.setattr(auth, name, None)
    for name in ("_store", "_service", "_inbound_store", "_inbound_service"):
        monkeypatch.setattr(mail, name, None)
    yield
    if engine._engine is not None:
        engine._engine.dispose()
    mail.reset_mail_provider(close_store=True)


def _configure(home: Path, patch: pytest.MonkeyPatch) -> None:
    """Use real databases with distinct directories for successive app instances."""
    home.mkdir()
    patch.setenv("FLUCTARA_DB_URL", engine.sqlite_url_for_path(home / "service.db"))
    patch.setenv("FLUCTARA_DB_PATH", str(home / "service.db"))
    for key in ("AUTH", "BILLING", "MAIL"):
        patch.setenv(f"FLUCTARA_{key}_DB_PATH", str(home / f"{key.lower()}.db"))


def _ready(client: TestClient) -> None:
    """Wait for the first successful poll and verify both live HTTP probes."""
    assert client.get("/live").status_code == 200
    end = time.monotonic() + 120
    response = client.get("/ready")
    while response.status_code == 503 and time.monotonic() < end:
        time.sleep(0.025)
        response = client.get("/ready")
    assert response.status_code == 200, response.text
    assert response.json()["workers"] == "ok"


@pytest.mark.usefixtures("isolated_service")
def test_real_restart_releases_databases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop and restart with a different home, retaining committed data on disk."""
    for index in range(2):
        root = tmp_path / str(index)
        _configure(root, monkeypatch)
        with TestClient(create_app()) as client:
            _ready(client)
            assert Path(str(engine.get_engine().url.database)) == root / "service.db"
            for db in ("service.db", "auth.db", "mail.db"):
                assert (root / db).is_file()
        gc.collect()
        assert engine._engine is None and engine._SessionLocal is None
        assert mail._store is None and mail._service is None
        assert auth._store is None and auth._mfa_store is None
        assert auth._refresh_store is None and auth._email_verification_store is None
        assert not any(t.name.startswith("fluctara-drain-") for t in threading.enumerate())
        with closing(sqlite3.connect(root / "auth.db")) as saved:
            assert saved.execute("SELECT count(*) FROM users").fetchone() == (0,)


@pytest.mark.usefixtures("isolated_service")
def test_last_exit_owns_teardown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first server may exit before another server using the same storage."""
    _configure(tmp_path / "shared", monkeypatch)
    with ExitStack() as first, TestClient(create_app()) as other:
        _ready(other)
        client = first.enter_context(TestClient(create_app()))
        _ready(client)
        db, queue = engine.get_engine(), mail.get_mail_store()
        intake = mail.get_inbound_mail_service()
        first.close()
        _ready(other)
        assert engine.get_engine() is db
        assert mail.get_mail_store() is queue
        assert mail.get_inbound_mail_service() is intake
    assert mail._inbound_store is None and mail._inbound_service is None
    assert engine._engine is None and mail._store is None


@pytest.mark.usefixtures("isolated_service")
def test_borrowed_stores_survive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An embedding caller owns its existing database, outbox and account provider."""
    _configure(tmp_path / "host", monkeypatch)
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", ":memory:")
    db, queue, users = engine.get_engine(), mail.get_mail_store(), auth.get_user_store()
    service = mail.get_mail_service()
    intake = mail.get_inbound_mail_service()
    try:
        with TestClient(create_app()) as client:
            _ready(client)
        assert engine.get_engine() is db
        assert mail.get_mail_store() is queue
        assert auth.get_user_store() is users
        assert mail.get_mail_service() is service
        assert mail.get_inbound_mail_service() is intake
        assert queue.get_outbox("missing") is None
        assert users.list_users() == []
        assert auth._mfa_store is None
    finally:
        users.close()


@pytest.mark.usefixtures("isolated_service")
def test_poll_timeouts_keep_worker_ready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A probe thread must not see a healthy worker cancelling between polls."""
    _configure(tmp_path / "polling", monkeypatch)

    def check_between_polls(ready: Callable[[], bool]) -> None:
        """Read the actual readiness callback from a separate request thread."""
        end = time.monotonic() + 0.25
        while time.monotonic() < end:
            assert ready()
            time.sleep(0)

    async def exercise() -> None:
        """Wait for a real outbox query before sampling successive timer expirations."""
        with service_storage():
            async with security_notice_worker(0.001) as ready:
                async with asyncio.timeout(120):
                    while not ready():
                        await asyncio.sleep(0.001)
                await asyncio.to_thread(check_between_polls, ready)
            assert not ready()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "open_store", [EmailVerificationStore, RefreshTokenStore, MFAStore, SQLiteMailStore]
)
def test_failed_bootstrap_releases_handle(
    tmp_path: Path, open_store: Callable[[str], object]
) -> None:
    """Reject an invalid database, release the file and allow a corrected restart."""
    target = tmp_path / "invalid.db"
    original = b"not a database" * 100
    target.write_bytes(original)
    with pytest.raises(sqlite3.DatabaseError):
        open_store(str(target))
    gc.collect()
    assert target.read_bytes() == original
    target.rename(tmp_path / "quarantined")
    with closing(sqlite3.connect(target)) as fresh:
        fresh.execute("CREATE TABLE health_check (ok INTEGER)")
