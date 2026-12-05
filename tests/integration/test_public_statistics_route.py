# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public statistics route tests
"""``GET /api/v1/public/statistics`` through the real application, without an account."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.ops.user_statistics import UserStatisticsCounts, record_daily_snapshot
from fluctara.server import create_app

URL = "/api/v1/public/statistics"


@pytest.fixture
def db() -> Iterator[Session]:
    """A private SQLite database for the route, so other tests' snapshots never leak in."""
    # One shared connection: the route runs on a worker thread of the same in-memory database.
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    """The real application with its database dependency bound to ``db``."""
    app = create_app()

    def _db() -> Iterator[Session]:
        yield db

    app.dependency_overrides[get_db] = _db
    with TestClient(app) as test_client:
        yield test_client


def test_before_any_snapshot_nothing_is_estimated(client: TestClient) -> None:
    """No account is needed, and the values stay null until the first snapshot."""
    response = client.get(URL)

    assert response.status_code == 200
    assert response.json() == {
        "as_of": None,
        "registered_users": None,
        "schema": "fluctara.public-statistics.v1",
    }


def test_the_newest_external_count_is_published_and_cacheable(
    client: TestClient, db: Session
) -> None:
    """Team accounts are excluded and the response may be cached for an hour."""
    record_daily_snapshot(
        db,
        UserStatisticsCounts(
            accounts_total=7,
            accounts_internal=2,
            external_email_verified=3,
            passkey_accounts=1,
            active_subscriptions=0,
        ),
        datetime(2026, 12, 4, 0, 15, tzinfo=UTC),
    )

    response = client.get(URL)

    assert response.status_code == 200
    assert response.json() == {
        "as_of": "2026-12-04",
        "registered_users": 5,
        "schema": "fluctara.public-statistics.v1",
    }
    assert response.headers["cache-control"] == "public, max-age=3600"
    body = response.text
    for private in ("accounts_internal", "passkey", "subscription", "verified"):
        assert private not in body


@pytest.mark.parametrize("origin", ["https://fluctara.com", "https://www.fluctara.com"])
def test_the_website_origins_may_read_it(client: TestClient, origin: str) -> None:
    """The application's CORS policy lets the fluctara.com origins read the figure."""
    response = client.get(URL, headers={"Origin": origin})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "http://fluctara.com", "https://fluctara.com.evil.example", "null"],
)
def test_other_origins_get_no_allow_origin(client: TestClient, origin: str) -> None:
    """Any other origin, a plain-HTTP twin or a look-alike host included, is not allowed."""
    response = client.get(URL, headers={"Origin": origin})

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") != origin
    assert response.headers.get("access-control-allow-origin") != "*"
