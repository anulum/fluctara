# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Liveness and readiness through the production application
"""Exercise the mounted probes with real SQLite and application lifespan."""

from __future__ import annotations

import asyncio
import socket
import time
from collections.abc import Iterator
from contextlib import ExitStack, suppress
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fluctara.db.engine as engine_module
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform import user_store_provider
from fluctara.server import create_app


@pytest.fixture
def probe_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Isolate SQLite and the security-notice storage before starting the real app."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "false")
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_SECURITY_NOTICE_POLL_SECONDS", "0.02")
    monkeypatch.delenv("FLUCTARA_REDIS_URL", raising=False)
    monkeypatch.setattr(engine_module, "_engine", None)
    monkeypatch.setattr(engine_module, "_SessionLocal", None)
    monkeypatch.setattr(user_store_provider, "_mfa_store", None)
    yield tmp_path
    if engine_module._engine is not None:
        engine_module._engine.dispose()


def _wait_for_readiness(client: TestClient) -> dict[str, str]:
    """Wait for the real notice worker's first successful cycle."""
    deadline = time.monotonic() + 120
    response = client.get("/ready")
    while response.status_code == 503 and time.monotonic() < deadline:
        time.sleep(0.025)
        response = client.get("/ready")

    assert response.status_code == 200, response.json()
    assert response.headers["Cache-Control"] == "no-store"
    return dict(response.json())


def test_probes_are_separate_and_exempt_exactly(probe_home: Path) -> None:
    """Both probes work unauthenticated while neighbouring paths stay protected."""
    with TestClient(create_app()) as client:
        live = client.get("/live")
        assert live.status_code == 200
        assert live.json() == {"status": "ok"}
        assert live.headers["Cache-Control"] == "no-store"
        report = _wait_for_readiness(client)
        assert report["status"] == report["database"] == report["workers"] == "ok"
        assert report["redis"] == "disabled"
        assert report["version"] and report["release"]
        assert (probe_home / "app.db").is_file()
        assert (probe_home / "auth.db").is_file()
        assert client.get("/ready/private").status_code == 401
        assert client.get("/live/private").status_code == 401


def test_missing_sqlite_path_blocks_readiness_without_stopping_liveness(
    probe_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bad real SQLite path returns readiness 503 and preserves the old health report."""
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(probe_home / "absent" / "app.db"))
    with TestClient(create_app()) as client:
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json()["database"] == "unavailable"
        assert response.json()["status"] == "degraded"
        assert client.get("/live").status_code == 200
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "degraded"


def test_stopped_worker_removes_readiness(probe_home: Path) -> None:
    """Stopping one owned task degrades its client and leaves the other ready."""
    app = create_app()
    with TestClient(app) as client, TestClient(app) as peer:
        _wait_for_readiness(client)
        _wait_for_readiness(peer)

        async def cancel_worker() -> None:
            """Cancel the owned task on its running application loop."""
            task = next(
                task for task in asyncio.all_tasks() if task.get_name() == "security-notice-poller"
            )
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

        assert client.portal is not None
        client.portal.call(cancel_worker)
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json()["workers"] == "unavailable"
        assert response.json()["database"] == "ok"
        assert client.get("/live").status_code == 200
        assert peer.get("/ready").status_code == 200


@pytest.mark.parametrize("first_to_close", [0, 1], ids=["outer-first", "inner-first"])
def test_overlapping_lifespans_keep_the_surviving_worker_ready(
    probe_home: Path, first_to_close: int
) -> None:
    """Close either of two real lifespans and probe the surviving HTTP transport."""
    app = create_app()
    with ExitStack() as outer, ExitStack() as inner:
        lifespans = (outer, inner)
        clients = tuple(stack.enter_context(TestClient(app)) for stack in lifespans)
        for client in clients:
            _wait_for_readiness(client)

        lifespans[first_to_close].close()
        survivor = clients[1 - first_to_close].get("/ready")
        assert survivor.status_code == 200, survivor.json()
        assert survivor.json()["workers"] == "ok"


def test_notice_worker_requires_a_successful_cycle(
    probe_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real failed security-outbox connection prevents readiness while the process runs."""
    auth_dir = probe_home / "not-an-auth-file"
    auth_dir.mkdir()
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_dir))
    with TestClient(create_app()) as client:
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json()["workers"] == "unavailable"
        assert response.json()["database"] == "ok"
        assert client.get("/live").status_code == 200


def test_configured_redis_failure_removes_readiness(
    probe_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A configured Redis transport that cannot connect is a failed dependency."""
    with socket.socket() as refused:
        refused.bind(("127.0.0.1", 0))
        port = refused.getsockname()[1]
        monkeypatch.setenv("FLUCTARA_REDIS_URL", f"redis://127.0.0.1:{port}/0")
        with TestClient(create_app()) as client:
            response = client.get("/ready")
            assert response.status_code == 503
            assert response.json()["redis"] == "unavailable"
            assert response.json()["database"] == "ok"
            assert client.get("/live").status_code == 200
