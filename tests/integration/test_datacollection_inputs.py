# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Data collection request boundaries
"""Check the public data collection routes and persisted inputs with signed requests."""

from collections.abc import Callable, Iterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

_ROOT = "/api/v1/data"
_OUTCOMES = f"{_ROOT}/outcomes"
_REPORTS = f"{_ROOT}/reports"


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Engine]:
    """Use a private database without changing the process-wide engine."""
    path = tmp_path_factory.mktemp("data-inputs") / "sessions.sqlite"
    engine = create_engine(sqlite_url_for_path(path), connect_args={"check_same_thread": False})
    GenericStore.metadata.tables[GenericStore.__tablename__].create(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(scope="module")
def data_app(store: Engine) -> FastAPI:
    """Bind real request-scoped SQLite sessions to the application."""

    def database() -> Iterator[Session]:
        """Close the database session at the end of each request."""
        with Session(store, expire_on_commit=False) as db:
            yield db

    application = create_app()
    application.dependency_overrides[get_db] = database
    return application


@pytest.fixture
def account(data_app: FastAPI) -> TestClient:
    """Give each scenario a fresh authenticated owner over the module database."""
    token = create_token(uuid4().hex[:16], get_auth_secret())
    return TestClient(data_app, headers={"Authorization": f"Bearer {token}"})


@pytest.mark.parametrize("field", ["mood", "stress", "energy", "sleep_quality", "pain_level"])
@pytest.mark.parametrize("value", [True, "5", 4.5])
def test_report_rejects_invalid_ratings(account: TestClient, field: str, value: object) -> None:
    """A malformed rating must never create a report."""
    response = account.post(_REPORTS, json={field: value, "notes": "discard"})
    assert response.status_code == 422
    assert account.get(_REPORTS).json()["reports"] == []


@pytest.mark.parametrize("field", ["pre_score", "post_score"])
@pytest.mark.parametrize("value", [False, "3.75"])
def test_score_types(account: TestClient, field: str, value: object) -> None:
    """Reject accidental booleans and strings before they become measurements."""
    response = account.post(
        _OUTCOMES, json={"session_id": "night", "protocol_id": "rest", field: value}
    )
    assert response.status_code == 422
    assert account.get(_OUTCOMES).json()["outcomes"] == []


def test_biometric_export(
    data_app: FastAPI, grant_biometrics: Callable[[str], None], store: Engine
) -> None:
    """Keep finite samples and report boundaries readable after reconnecting."""
    uid = uuid4().hex[:16]
    grant_biometrics(uid)
    token = create_token(uid, get_auth_secret())
    client = TestClient(
        data_app, headers={"Authorization": f"Bearer {token}"}, raise_server_exceptions=False
    )
    outcome = {
        "session_id": "night",
        "protocol_id": "rest",
        "pre_score": 0,
        "post_score": 3.75,
        "biometrics": {"samples": [{"value": 8.5, "valid": True}, None]},
    }
    report = {"mood": 1, "stress": 10, "sleep_quality": 5, "pain_level": 0, "energy": 7}
    assert client.post(_OUTCOMES, json=outcome).status_code == 200
    assert client.post(_REPORTS, json=report).status_code == 200
    invalid = client.post(
        _OUTCOMES,
        headers={"Content-Type": "application/json"},
        content='{"session_id":"night","protocol_id":"rest","biometrics":{"samples":[{"value":1e999}]}}',
    )
    assert invalid.status_code == 422
    store.dispose()
    export = client.get(f"{_ROOT}/export").json()
    (saved,) = export["outcomes"]
    (ratings,) = export["reports"]
    assert {key: saved[key] for key in outcome} == outcome
    assert {key: ratings[key] for key in report} == report
