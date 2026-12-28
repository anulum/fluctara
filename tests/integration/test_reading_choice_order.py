# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Order of readings across consent decisions
"""Keep a queued reading within the grant under which its owner submitted it.

Tracker reports, study outcomes, session analytics, clinical sessions and sleep use
routes that check the choice before and after reserving their store.
"""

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

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from fluctara.analytics.orm_session_analytics import (
    ORMSessionAnalytics,
    forget_session_biometrics,
)
from fluctara.api.v1.privacy import get_rights_store
from fluctara.clinical.orm_scip_compat_store import (
    ORMScipCompatStore,
    forget_scip_session_readings,
)
from fluctara.datacollection.orm_store import (
    ORMDataCollectionStore,
    forget_outcome_biometrics,
)
from fluctara.db.engine import get_engine, init_db
from fluctara.db.models import Base
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app
from fluctara.sleep.journal_retention import forget_sleep_journal
from fluctara.sleep.orm_store import ORMSleepStore

_CHOICE = "/api/v1/privacy/consent"
_OBS = "/api/v1/health-data/observations"
_OUTCOMES = "/api/v1/data/outcomes"
_ANALYTICS = "/api/v1/analytics"
_SCIP = "/api/v3/scip"
_SLEEP = "/api/v1/sleep/sessions"
_STORES = ("tracker", "outcome", "analytics", "clinical", "sleep")
_ACCEPTED = {"tracker": 201, "outcome": 200, "analytics": 200, "clinical": 200, "sleep": 200}


def _start(database: str, directory: Path) -> None:
    """Use a shared journal and database in these two disposable server processes."""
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


def _change(user: str, action: str) -> None:
    """Commit a decision through another HTTP client."""
    with closing(_caller(user)) as client:
        if action in {"denial", "regrant"}:
            assert client.post(_CHOICE + "/withdraw/PUR-BIOMETRIC").json() == {"withdrawn": True}
        if action != "denial":
            grant = {"purpose": "PUR-BIOMETRIC", "granted": True}
            assert client.post(_CHOICE, json=grant).is_success


def _patient(client: TestClient) -> str:
    """Create a patient of the caller; the record itself needs no biometric choice."""
    created = client.post(f"{_SCIP}/patients", json={"biological_sex": "female"})
    assert created.status_code == 200, created.text
    return str(created.json()["id"])


def _new_patient(user: str) -> str:
    """Create the patient whose clinical sessions both workers use."""
    with closing(_caller(user)) as client:
        return _patient(client)


def _stored(client: TestClient, patient: str) -> dict[str, int]:
    """Count the readings that each store still holds for the caller."""
    outcomes = client.get(_OUTCOMES).json()["outcomes"]
    sessions = client.get(f"{_ANALYTICS}/history").json()["sessions"]
    clinical = client.get(f"{_SCIP}/sessions/{patient}/history").json()["sessions"]
    return {
        "sleep": len(client.get(_SLEEP).json()["sessions"]),
        "tracker": client.get(_OBS).json()["count"],
        "outcome": sum(bool(outcome["biometrics"]) for outcome in outcomes),
        "analytics": sum(bool(session["biometrics"]) for session in sessions),
        "clinical": sum(session["peak_r_global"] is not None for session in clinical),
    }


def _read(user: str, patient: str) -> dict[str, int]:
    """Read every store back through a client that wrote nothing."""
    with closing(_caller(user)) as client:
        return _stored(client, patient)


def _write(user: str, store: str, patient: str, channel: Connection) -> tuple[int, str]:
    """Stop the live writer at the SQL reservation until the other client finishes."""

    def wait_for_change() -> None:
        """Hold the reservation until the independent worker finishes its decision."""
        channel.send("waiting")
        assert channel.poll(300) and channel.recv() == "resume"

    with closing(channel), closing(_caller(user)) as client:
        return _submit(client, store, patient, wait_for_change)


def _submit(
    client: TestClient, store: str, patient: str, interleave: Callable[[], None]
) -> tuple[int, str]:
    """Submit one real reading and let another action run just before the reservation."""
    requests: dict[str, tuple[str, dict[str, Any]]] = {
        "sleep": (f"{_SLEEP}/start", {}),
        "tracker": (
            _OBS,
            {"type": "steps", "value": 41, "started_at": datetime.now(UTC).isoformat()},
        ),
        "outcome": (
            _OUTCOMES,
            {"session_id": "s1", "protocol_id": "p1", "biometrics": {"hrv": 50}},
        ),
        "analytics": (f"{_ANALYTICS}/sessions/record", {"biometrics": {"hr": 61}}),
        "clinical": (
            f"{_SCIP}/sessions/{uuid4().hex}/record",
            {
                "patient_id": patient,
                "protocol_type": "alpha",
                "duration_minutes": 10,
                "peak_r_global": 0.8,
            },
        ),
    }
    path, body = requests[store]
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
        if waiting and (statement == "BEGIN IMMEDIATE" or "pg_advisory_xact_lock" in statement):
            waiting = False
            interleave()

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", pause)
    try:
        response = client.post(path, json=body)
    finally:
        event.remove(engine, "before_cursor_execute", pause)
    if response.status_code == 403:
        return 403, str(response.json()["detail"]["reason"])
    return response.status_code, ""


@pytest.mark.parametrize("store", _STORES)
def test_restriction_while_waiting_prevents_collection(
    client: TestClient, grant_biometrics: Callable[[str], None], store: str
) -> None:
    """A new restriction takes effect even without an intervening withdrawal."""
    user = uuid4().hex[:16]
    grant_biometrics(user)
    client.headers["Authorization"] = "Bearer " + create_token(user, get_auth_secret())
    patient = _patient(client)

    def restrict() -> None:
        """Apply the account restriction while the writer is queued."""
        get_rights_store().set_restriction(
            user, "*", "restriction", active=True, decision_code="user.choice"
        )

    assert _submit(client, store, patient, restrict) == (403, "restricted")
    get_rights_store().set_restriction(
        user, "*", "restriction", active=False, decision_code="user.choice"
    )
    assert _stored(client, patient) == dict.fromkeys(_STORES, 0)


def test_queued_reading_cannot_cross_withdrawal(studio_database_url: str, tmp_path: Path) -> None:
    """An uninterrupted grant survives renewal, but a fresh grant cannot revive old data."""
    context = get_context("spawn")

    def worker_pool() -> ProcessPoolExecutor:
        """Start one server in a fresh process on the shared test databases."""
        return ProcessPoolExecutor(1, context, _start, (studio_database_url, tmp_path))

    with worker_pool() as authority, worker_pool() as writer:
        user = uuid4().hex[:16]
        patient = authority.submit(_new_patient, user).result(timeout=300)

        def interrupted(store: str, action: str) -> tuple[int, str]:
            """Queue one reading and commit the decision while its writer waits."""
            subject = uuid4().hex[:16] if action == "other" else user
            if subject != user:
                authority.submit(_change, subject, "grant").result(timeout=300)
            control, worker = context.Pipe()
            with closing(control), closing(worker):
                future = writer.submit(_write, user, store, patient, worker)
                try:
                    assert control.poll(300) and control.recv() == "waiting"
                    decision = "regrant" if action == "other" else action
                    authority.submit(_change, subject, decision).result(timeout=300)
                finally:
                    control.send("resume")
                return future.result(timeout=300)

        def every_store(action: str) -> dict[str, tuple[int, str]]:
            """Start each round under a valid grant and collect the answers."""
            answers = {}
            for store in _STORES:
                authority.submit(_change, user, "grant").result(timeout=300)
                answers[store] = interrupted(store, action)
            return answers

        accepted = {store: (status, "") for store, status in _ACCEPTED.items()}
        assert every_store("refresh") == accepted
        assert every_store("other") == accepted
        kept = authority.submit(_read, user, patient).result(timeout=300)
        assert kept == dict.fromkeys(_STORES, 2)
        assert every_store("regrant") == dict.fromkeys(_STORES, (403, "choice_changed"))
        assert authority.submit(_read, user, patient).result(timeout=300) == dict.fromkeys(
            _STORES, 0
        )
        assert every_store("denial") == dict.fromkeys(_STORES, (403, "withdrawn"))


@pytest.mark.parametrize(
    ("store", "forget"),
    [
        (ORMDataCollectionStore, forget_outcome_biometrics),
        (ORMSessionAnalytics, forget_session_biometrics),
        (ORMScipCompatStore, forget_scip_session_readings),
        (ORMSleepStore, forget_sleep_journal),
    ],
)
def test_an_erasure_that_finds_nothing_releases_the_account(
    studio_database_url: str,
    store: Callable[[Session], PersistentEngineMixin],
    forget: Callable[[str, Session], int],
) -> None:
    """The stores that follow in the same withdrawal can write at once."""
    engine = create_engine(studio_database_url)
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as erasure, Session(engine) as next_writer:
            assert forget("nobody", erasure) == 0
            assert not erasure.in_transaction()
            store(next_writer).reserve("nobody")
            assert next_writer.in_transaction()
    finally:
        engine.dispose()
