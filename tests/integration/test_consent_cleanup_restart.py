# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent erasure on restart
"""Restart a real application on the same recording, consent and ORM stores."""

from __future__ import annotations

import os
import sqlite3
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path
from time import monotonic, sleep

import pytest

from tests.unit._perf_budget import perf_budget

# Up to three services start one after the other, and the periodic retry comes every 15 s.
pytestmark = pytest.mark.timeout(perf_budget(120.0, coverage_multiplier=2.5))

_CONSENT = "/api/v1/privacy/consent"
_GRANT = {"purpose": "PUR-BIOMETRIC", "granted": True}
_SAMPLE = {"samples": [{"t_s": 1.0, "hrv_rmssd": 44.0}]}


def _serve(
    directory: Path, database: str, url: str = "", pipe: Connection | None = None
) -> tuple[int, str]:
    """Use a fresh interpreter and the full service lifespan on each launch."""
    os.environ.update(
        FLUCTARA_DB_PATH=str(directory / "app.db"),
        FLUCTARA_AUTH_DB_PATH=str(directory / "auth.db"),
        FLUCTARA_RIGHTS_DB_PATH=str(directory / "rights.db"),
        FLUCTARA_DB_URL=database,
    )
    from fastapi.testclient import TestClient

    from fluctara.platform.auth import create_token, get_auth_secret
    from fluctara.server import create_app

    token = create_token("restarting-owner", get_auth_secret())
    with (
        TestClient(create_app(), headers={"Authorization": f"Bearer {token}"}) as client,
        closing(sqlite3.connect(directory / "sessions.db")) as db,
    ):
        if pipe is not None:
            with closing(pipe):
                assert client.get(url).status_code == 503
                pipe.send(os.getpid())
                assert pipe.poll(90)
                if pipe.recv() == "write":
                    assert client.post(_CONSENT, json=_GRANT).is_success
                    assert client.post(url, json=_SAMPLE).is_success
                    pipe.send("stored")
                assert client.get(url).json()["sample_count"] == 1
        elif not url:
            assert client.post(_CONSENT, json=_GRANT).is_success
            sid = client.post("/api/v1/sessions", json={}).json()["id"]
            url = f"/api/v1/sessions/{sid}/recording"
            assert client.post(url, json=_SAMPLE).is_success
            db.execute(
                "CREATE TRIGGER block_delete BEFORE DELETE ON session_recordings "
                "BEGIN SELECT RAISE(ABORT,'storage unavailable'); END"
            )
            assert client.post(_CONSENT + "/withdraw/PUR-BIOMETRIC").status_code == 503
            assert db.execute("SELECT count(*) FROM session_recordings").fetchone() == (1,)
        else:
            # Before a new choice or a second withdrawal could repair it.
            assert db.execute("SELECT count(*) FROM session_recordings").fetchone() == (0,)
            assert client.get(url).json()["samples"] == []
            assert client.post(_CONSENT, json=_GRANT).is_success
            assert client.get(url).json()["samples"] == []
        return os.getpid(), url


def test_service_restart_completes_failed_withdrawal(
    tmp_path: Path, studio_database_url: str
) -> None:
    """Only startup can finish this withdrawal after the failed process exits."""
    context = get_context("spawn")
    with ProcessPoolExecutor(1, context) as first:
        pid, url = first.submit(_serve, tmp_path, studio_database_url).result(timeout=90)
    with closing(sqlite3.connect(tmp_path / "sessions.db")) as db:
        db.execute("DROP TRIGGER block_delete")
        assert db.execute("SELECT count(*) FROM session_recordings").fetchone() == (1,)
    with ProcessPoolExecutor(1, context) as second:
        restarted, _ = second.submit(_serve, tmp_path, studio_database_url, url).result(timeout=90)
    assert restarted != pid


def test_two_live_servers_retry_without_erasing_a_new_recording(
    tmp_path: Path, studio_database_url: str
) -> None:
    """Both workers start with a failed deletion. Only the periodic worker can clear it."""
    context = get_context("spawn")
    with ProcessPoolExecutor(1, context) as previous:
        _, url = previous.submit(_serve, tmp_path, studio_database_url).result(timeout=90)
    first, left = context.Pipe()
    second, right = context.Pipe()
    with (
        ProcessPoolExecutor(2, context) as servers,
        closing(first),
        closing(left),
        closing(second),
        closing(right),
        closing(sqlite3.connect(tmp_path / "sessions.db")) as db,
    ):
        one = servers.submit(_serve, tmp_path, studio_database_url, url, left)
        assert first.poll(90)
        first_pid = first.recv()
        two = servers.submit(_serve, tmp_path, studio_database_url, url, right)
        assert second.poll(90)
        assert second.recv() != first_pid
        db.execute("DROP TRIGGER block_delete")
        deadline = monotonic() + 45
        with closing(sqlite3.connect(tmp_path / "rights.db")) as journal:
            while journal.execute("SELECT 1 FROM rights_pending_cleanup").fetchone():
                assert monotonic() < deadline
                sleep(0.1)
        assert db.execute("SELECT count(*) FROM session_recordings").fetchone() == (0,)
        first.send("write")
        assert first.poll(30) and first.recv() == "stored"
        second.send("check")
        assert two.result(timeout=30)[1] == url
        assert one.result(timeout=30)[1] == url
