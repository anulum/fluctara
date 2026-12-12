# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research metadata round trips
"""Verify research registration and readback across SQLite engine restarts."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.research import router
from fluctara.db.engine import get_engine, init_db, sqlite_url_for_path
from fluctara.middleware.auth import AuthMiddleware
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.research.orm_store import ORMResearchStore

_ROOT = "/api/v1/research"


@pytest.fixture(scope="module")
def research_app() -> FastAPI:
    """Serve the research router with production authentication and database dependencies."""
    app = FastAPI()
    app.add_middleware(AuthMiddleware, secret=get_auth_secret())
    app.include_router(router)
    return app


@pytest.fixture
def client(research_app: FastAPI) -> Iterator[TestClient]:
    """Open a fresh authenticated client for each study."""
    with TestClient(research_app) as caller:
        caller.headers["Authorization"] = (
            f"Bearer {create_token('investigator', get_auth_secret())}"
        )
        yield caller


def _post(client: TestClient, path: str, **payload: object) -> dict[str, Any]:
    """Submit one registration and return its public representation."""
    result = client.post(_ROOT + path, json=payload)
    assert result.status_code == 200, result.text
    return dict(result.json())


def test_registration_fields_survive_reopen(client: TestClient, tmp_path: Path) -> None:
    """Keep directory, study, approval, observation and citation metadata intact."""
    url = sqlite_url_for_path(tmp_path / "records.db")
    init_db(url)
    institution = _post(
        client,
        "/institutions",
        name="Example",
        country="SK",
        irb_name="Board",
        irb_contact="board@example.org",
    )
    investigator = _post(
        client,
        "/researchers",
        name="Investigator",
        email="pi@example.org",
        institution_id=institution["institution_id"],
        orcid="0000-0002-1825-0097",
        role="PI",
    )
    study = _post(
        client,
        "/studies",
        title="Observation",
        institution_id=institution["institution_id"],
        pi_id=investigator["researcher_id"],
        template_id="pilot",
        target_enrollment=12,
    )
    path = f"/studies/{study['study_id']}"
    approval = _post(
        client,
        path + "/irb",
        protocol_number="P1",
        approved_date="2026-02-01",
        expiry_date="2027-02-01",
    )
    participant = _post(client, path + "/participants")
    point = _post(
        client,
        path + "/data",
        participant_id=participant["participant_id"],
        metric="score",
        value=1.5,
        quality_score=0.0,
    )
    article = _post(
        client, path + "/publications", title="Study", doi="10.1234/trial", pmid="12345"
    )
    get_engine().dispose()
    init_db(url)
    assert client.get(_ROOT + "/institutions").json()["institutions"] == [institution]
    assert client.get(_ROOT + "/researchers").json()["researchers"] == [investigator]
    assert client.get(_ROOT + path).json() == study
    assert client.get(_ROOT + path + "/data").json()["data"] == [point]
    assert client.get(_ROOT + "/publications").json()["publications"] == [article]
    assert (institution["irb_name"], institution["irb_contact"]) == ("Board", "board@example.org")
    assert (investigator["orcid"], investigator["role"]) == ("0000-0002-1825-0097", "PI")
    assert (study["template_id"], study["target_enrollment"]) == ("pilot", 12)
    assert point["quality_score"] == 0.0
    assert (article["doi"], article["pmid"]) == ("10.1234/trial", "12345")
    assert client.get(_ROOT + path + "/irb").json() == approval
    assert approval["expiry_date"] == "2027-02-01"


def test_approval_readback_and_replacement(client: TestClient, tmp_path: Path) -> None:
    """Read the current record only after checking the owning study."""
    init_db(sqlite_url_for_path(tmp_path / "approval.db"))
    study = _post(client, "/studies", title="Pilot", pi_id="pi", institution_id="inst")
    path = f"/studies/{study['study_id']}/irb"
    assert client.get(_ROOT + path).status_code == 404
    for expiry in ("2027-03-12", "2028-03-12"):
        _post(client, path, protocol_number="P2", approved_date="2026-03-12", expiry_date=expiry)
        assert client.get(_ROOT + path).json()["expiry_date"] == expiry
    headers = {"Authorization": f"Bearer {create_token('other', get_auth_secret())}"}
    other = client.get(_ROOT + path, headers=headers)
    missing = client.get(_ROOT + "/studies/missing/irb", headers=headers)
    assert other.status_code == missing.status_code == 404
    assert other.json() == missing.json()


@pytest.mark.parametrize("score", [-0.1, 1.1])
def test_quality_range(client: TestClient, tmp_path: Path, score: float) -> None:
    """Reject out-of-range quality without creating an observation."""
    init_db(sqlite_url_for_path(tmp_path / "quality.db"))
    study = _post(client, "/studies", title="Pilot", pi_id="pi", institution_id="inst")
    path = _ROOT + f"/studies/{study['study_id']}/data"
    body = {"participant_id": "p", "metric": "score", "value": 5, "quality_score": score}
    assert client.post(path, json=body).status_code == 422
    assert client.get(path).json()["data"] == []


def test_store_preserves_legacy_approval_and_rejects_invalid_quality() -> None:
    """Keep undated approvals readable and leave failed measurements unwritten."""
    store = ORMResearchStore()
    study = store.create_study("Pilot", owner_id="owner")
    sid = study["study_id"]
    approval = store.set_irb(sid, "P1", "2026-01-01", "owner")
    assert "expiry_date" not in approval
    assert store.get_irb(sid, user_id="owner") == approval
    assert store.get_irb(sid, user_id="other") is None
    with pytest.raises(ValueError, match="quality_score"):
        store.record_datapoint(sid, "p", "score", 2.0, "owner", quality_score=float("nan"))
    assert store.get_study_data(sid, user_id="owner") == []
    assert store.record_datapoint(sid, "p", "score", 2.0, "owner")["quality_score"] == 1.0
