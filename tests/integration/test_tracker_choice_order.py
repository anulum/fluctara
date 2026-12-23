# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tracker order across consent decisions
"""Keep a queued report within the grant under which its owner submitted it."""

from __future__ import annotations

import os
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from functools import cache
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event

from fluctara.api.v1.privacy import get_rights_store
from fluctara.db.engine import get_engine, init_db
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

_CHOICE = "/api/v1/privacy/consent"
_OBS = "/api/v1/health-data/observations"


def _start(database: str, directory: Path) -> None:
    """Use a shared journal and tracker in these two disposable server processes."""
    os.environ["FLUCTARA_RIGHTS_DB_PATH"] = str(directory / "rights.db")
    os.environ["FLUCTARA_DB_PATH"] = str(directory / "fluctara.db")
    init_db(database)


@cache
def _server() -> FastAPI:
    """Construct one independent application per spawned worker."""
    return create_app()


def _caller(user: str) -> TestClient:
    """Authenticate the account separately on each worker."""
    return TestClient(
        _server(), headers={"Authorization": "Bearer " + create_token(user, get_auth_secret())}
    )


def _change(user: str, action: str) -> int:
    """Commit a decision or read back the tracker through another HTTP client."""
    with closing(_caller(user)) as client:
        if action == "read":
            return int(client.get(_OBS).json()["count"])
        if action in {"denial", "regrant"}:
            assert client.post(_CHOICE + "/withdraw/PUR-BIOMETRIC").json() == {"withdrawn": True}
        if action == "denial":
            return 0
        assert client.post(_CHOICE, json={"purpose": "PUR-BIOMETRIC", "granted": True}).is_success
        return 0


def _write(user: str, channel: Connection) -> tuple[int, str]:
    """Stop the live writer at the SQL reservation until the other client finishes."""

    def wait_for_change() -> None:
        channel.send("waiting")
        assert channel.poll(90) and channel.recv() == "resume"

    with closing(channel), closing(_caller(user)) as client:
        return _report(client, wait_for_change)


def _report(client: TestClient, interleave: Callable[[], None]) -> tuple[int, str]:
    """Submit a real report and let another action run just before reservation."""
    waiting = True

    def pause(
        conn: object,
        cursor: object,
        statement: str,
        parameters: Any,
        context: object,
        executemany: bool,
    ) -> None:
        """Observe one actual reservation without replacing its implementation."""
        nonlocal waiting
        if waiting and (
            statement == "BEGIN IMMEDIATE" or "pg_advisory_xact_lock(5526091" in statement
        ):
            waiting = False
            interleave()

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", pause)
    try:
        response = client.post(
            _OBS,
            json={"type": "steps", "value": 41, "started_at": datetime.now(UTC).isoformat()},
        )
    finally:
        event.remove(engine, "before_cursor_execute", pause)
    if response.status_code == 403:
        return 403, str(response.json()["detail"]["reason"])
    return response.status_code, ""


def test_restriction_while_waiting_prevents_collection(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A new restriction takes effect even without an intervening withdrawal."""
    user = uuid4().hex[:16]
    grant_biometrics(user)
    client.headers["Authorization"] = "Bearer " + create_token(user, get_auth_secret())

    def restrict() -> None:
        get_rights_store().set_restriction(
            user, "*", "restriction", active=True, decision_code="user.choice"
        )

    assert _report(client, restrict) == (403, "restricted")
    get_rights_store().set_restriction(
        user, "*", "restriction", active=False, decision_code="user.choice"
    )
    assert client.get(_OBS).json()["count"] == 0


def test_queued_report_cannot_cross_withdrawal(studio_database_url: str, tmp_path: Path) -> None:
    """An uninterrupted grant survives renewal, but a fresh grant cannot revive old data."""
    context = get_context("spawn")

    def worker_pool() -> ProcessPoolExecutor:
        """Start one server in a fresh process on the shared test databases."""
        return ProcessPoolExecutor(1, context, _start, (studio_database_url, tmp_path))

    with worker_pool() as authority:
        user = uuid4().hex[:16]
        assert authority.submit(_change, user, "grant").result(timeout=90) == 0
        with worker_pool() as writer:
            for action in ("refresh", "other", "regrant", "denial"):
                control, worker = context.Pipe()
                with closing(control), closing(worker):
                    future = writer.submit(_write, user, worker)
                    try:
                        assert control.poll(90) and control.recv() == "waiting"
                        subject = uuid4().hex[:16] if action == "other" else user
                        if subject != user:
                            assert (
                                authority.submit(_change, subject, "grant").result(timeout=90) == 0
                            )
                        assert (
                            authority.submit(
                                _change, subject, "regrant" if action == "other" else action
                            ).result(timeout=90)
                            == 0
                        )
                    finally:
                        control.send("resume")
                    result = future.result(timeout=90)
                if action == "denial":
                    assert result == (403, "withdrawn")
                elif action == "regrant":
                    assert result == (403, "choice_changed")
                    assert authority.submit(_change, user, "read").result(timeout=90) == 0
                else:
                    assert result == (201, "")
