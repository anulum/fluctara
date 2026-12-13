# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Expansion request boundaries
"""Check the public expansion catalogue and persisted inputs with signed requests."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

_ROOT = "/api/v1/expansion"
_SESSIONS = f"{_ROOT}/sessions"


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Engine]:
    """Use a private database without changing the process-wide engine."""
    path = tmp_path_factory.mktemp("expansion-inputs") / "sessions.sqlite"
    engine = create_engine(sqlite_url_for_path(path), connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(scope="module")
def expansion_app(store: Engine) -> FastAPI:
    """Bind real request-scoped SQLite sessions to the application."""

    def database() -> Iterator[Session]:
        """Close the database session at the end of each request."""
        with Session(store, expire_on_commit=False) as db:
            yield db

    application = create_app()
    application.dependency_overrides[get_db] = database
    return application


@pytest.fixture
def account(expansion_app: FastAPI) -> TestClient:
    """Give each scenario a fresh authenticated owner over the module database."""
    token = create_token(uuid4().hex[:16], get_auth_secret())
    return TestClient(expansion_app, headers={"Authorization": f"Bearer {token}"})


@pytest.mark.parametrize("intensity", ["-0.01", "1.01", "NaN", "Infinity", "1e999"])
def test_preview_rejects_invalid_intensity(account: TestClient, intensity: str) -> None:
    """Keep the preview inside the selected frequency band."""
    response = account.post(f"{_ROOT}/protocols/pain_gate/params", params={"intensity": intensity})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        '{"protocol":""}',
        '{"protocol":"not-listed"}',
        '{"protocol":"pain_gate","config":{"stages":[{"value":1e999}]}}',
        '{"protocol":"pain_gate","config":{"value":NaN}}',
    ],
)
def test_rejected_start_leaves_no_session(account: TestClient, payload: str) -> None:
    """Reject unknown IDs and nonfinite JSON numbers before creating any database row."""
    response = account.post(
        f"{_SESSIONS}/start", content=payload, headers={"Content-Type": "application/json"}
    )
    listing = account.get(_SESSIONS).raise_for_status().json()
    assert (response.status_code, listing["sessions"]) == (422, [])


@pytest.mark.parametrize("series", ["pain", "anxiety"])
@pytest.mark.parametrize("value", [False, True, "4.5", -0.1, 10.1])
def test_score_requires_a_number(account: TestClient, series: str, value: object) -> None:
    """A rejected reading must leave both histories intact."""
    session = (
        account.post(f"{_SESSIONS}/start", json={"protocol": "pain_gate"}).raise_for_status().json()
    )
    url = f"{_SESSIONS}/{session['session_id']}"
    result = account.post(f"{url}/{series}", json={"score": value})
    assert result.status_code == 422
    assert account.get(url).raise_for_status().json() == session


def test_every_catalogue_entry_supports_start_and_preview(account: TestClient) -> None:
    """Check both endpoints of the interpolation and start every advertised protocol."""
    base = f"{_ROOT}/protocols"
    entries = account.get(base).raise_for_status().json()["protocols"]
    assert len(entries) == 6
    for entry in entries:
        protocol = entry["id"]
        url = f"{base}/{protocol}"
        assert account.get(url).raise_for_status().json() == entry
        for intensity, expected in enumerate(entry["frequency_range"]):
            result = account.post(f"{url}/params", params={"intensity": intensity})
            assert result.raise_for_status().json()["target_frequency_hz"] == expected
        saved = account.post(f"{_SESSIONS}/start", json={"protocol": protocol})
        assert saved.raise_for_status().json()["protocol"] == protocol
    assert account.get(f"{base}/absent").status_code == 404


def test_saved_settings_and_scores_after_reopen(account: TestClient, store: Engine) -> None:
    """Preserve valid JSON types, both score boundaries and notes across a database reopen."""
    config = {"adaptive": True, "stages": [None, {"gain": 0.5}], "title": "Pilot"}
    body = {"protocol": "pain_gate", "config": config}
    session = account.post(f"{_SESSIONS}/start", json=body).raise_for_status().json()
    url = f"{_SESSIONS}/{session['session_id']}"
    for series, score in [("pain", 0), ("anxiety", 10), ("pain", 4.5)]:
        account.post(f"{url}/{series}", json={"score": score}).raise_for_status()
    result = account.post(f"{url}/stop", params={"notes": "finished"}).raise_for_status().json()
    assert result["config"] == config and result["outcome_notes"] == "finished"
    assert result["pain_scores"] == [0, 4.5] and result["anxiety_scores"] == [10]
    store.dispose()
    assert account.get(url).raise_for_status().json() == result
    assert account.get(_SESSIONS).raise_for_status().json() == {"sessions": [result]}
