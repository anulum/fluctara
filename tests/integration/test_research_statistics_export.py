# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research statistics and export route tests
"""``GET /api/v1/research/studies/{id}/statistics`` and ``/export`` over real stored data.

Both routes used to answer every study with an empty record (``{"statistics": {}}`` and
``{"data": []}``) while the manual described computed statistics and a JSON or CSV export, and the
export accepted any ``format``. These tests record data through the routes and the store and check
the counts, the per-metric summaries, the downloaded files and the refused formats.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator, Mapping

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from fluctara.db.engine import get_engine, get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.research.orm_store import EXPORT_FIELDS, ORMResearchStore

pytestmark = pytest.mark.usefixtures("pro_members")

_BASE = "/api/v1/research"


@pytest.fixture(scope="module")
def alice(app: FastAPI, tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    """Use a dedicated SQLite database and an investigator client on the session app."""
    db_path = tmp_path_factory.mktemp("research-statistics") / "research.sqlite"
    init_db(sqlite_url_for_path(db_path))
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('alice', get_auth_secret())}"
    try:
        yield client
    finally:
        client.close()


@pytest.fixture(autouse=True)
def reset_state(alice: TestClient) -> None:
    """Clear research records between independent statistics and export scenarios."""
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == "research").delete()
        db.commit()
    finally:
        db.close()


def _post(client: TestClient, path: str, body: Mapping[str, object]) -> dict[str, object]:
    """Submit a research request and return its successful JSON response."""
    response = client.post(f"{_BASE}{path}", json=body)
    assert response.status_code == 200, response.text
    result: dict[str, object] = response.json()
    return result


def _study(client: TestClient, title: str = "Alice RCT") -> str:
    """Create a draft study for the signed-in investigator."""
    body = {"title": title, "pi_id": "dr_who", "institution_id": "mit"}
    return str(_post(client, "/studies", body)["study_id"])


def _participant(client: TestClient, study_id: str) -> str:
    """Enroll a subject and return its assigned identifier."""
    return str(_post(client, f"/studies/{study_id}/participants", {})["participant_id"])


def _data(
    client: TestClient, study_id: str, participant_id: str, metric: str, value: float
) -> None:
    """Submit a metric observation through the study data endpoint."""
    body = {"participant_id": participant_id, "metric": metric, "value": value}
    _post(client, f"/studies/{study_id}/data", body)


def _store_datapoints(study_id: str, owner: str, values: list[float]) -> None:
    """Commit the series together before querying it over independent HTTP requests."""
    with get_engine().begin() as connection, Session(bind=connection) as db:
        store = ORMResearchStore(db=db)
        for value in values:
            store.record_datapoint(study_id, "bulk", "load", value, user_id=owner)


class TestStatistics:
    """Verify study summaries against known participant and metric histories."""

    def test_counts_and_summarises_each_metric_of_the_study(self, alice: TestClient) -> None:
        """Separate other studies and owners while counting events, withdrawals and metrics."""
        sid = _study(alice)
        p1, p2, p3 = (_participant(alice, sid) for _ in range(3))
        _post(alice, f"/participants/{p3}/withdraw", {})
        _post(
            alice,
            f"/participants/{p1}/adverse-event",
            {"description": "headache", "severity": "mild"},
        )
        _data(alice, sid, p1, "hr", 60.0)
        _data(alice, sid, p1, "hr", 70.0)
        _data(alice, sid, p2, "hr", 80.0)
        _data(alice, sid, p2, "hrv", 50.0)
        other = _study(alice, "Another study")
        _data(alice, other, _participant(alice, other), "hr", 999.0)
        _store_datapoints(sid, "bob", [1.0])

        response = alice.get(f"{_BASE}/studies/{sid}/statistics")

        assert response.status_code == 200
        assert response.json() == {
            "study_id": sid,
            "total_participants": 3,
            "enrolled": 2,
            "withdrawn": 1,
            "adverse_events": 1,
            "datapoint_count": 4,
            "metrics": {
                "hr": {
                    "count": 3,
                    "participants": 2,
                    "mean": 70.0,
                    "std": 10.0,
                    "min": 60.0,
                    "max": 80.0,
                },
                "hrv": {
                    "count": 1,
                    "participants": 1,
                    "mean": 50.0,
                    "std": None,
                    "min": 50.0,
                    "max": 50.0,
                },
            },
        }

    def test_counts_every_data_point_past_the_data_listing_cap(self, alice: TestClient) -> None:
        """Include observations beyond the 500-point listing window."""
        sid = _study(alice)
        point = {"participant_id": "bulk", "metric": "baseline", "value": 0.5}
        _post(alice, f"/studies/{sid}/data", point)
        _store_datapoints(sid, "alice", [float(i % 7) for i in range(520)])
        url = f"{_BASE}/studies/{sid}/data"
        page = alice.get(url).raise_for_status().json()["data"]
        assert len(page) == 500 and all(row["metric"] == "load" for row in page)
        [earlier] = alice.get(url, params={"metric": "baseline"}).raise_for_status().json()["data"]
        assert earlier["metric"] == "baseline" and earlier["value"] == 0.5

        stats = alice.get(f"{_BASE}/studies/{sid}/statistics").json()

        assert stats["datapoint_count"] == 521
        assert stats["metrics"]["load"]["count"] == 520

    def test_an_empty_study_has_zero_counts_and_no_metrics(self, alice: TestClient) -> None:
        """Return zero counts and an empty metric mapping for a new study."""
        sid = _study(alice)

        stats = alice.get(f"{_BASE}/studies/{sid}/statistics").json()

        assert stats == {
            "study_id": sid,
            "total_participants": 0,
            "enrolled": 0,
            "withdrawn": 0,
            "adverse_events": 0,
            "datapoint_count": 0,
            "metrics": {},
        }


class TestExport:
    """Verify downloadable representations of a study's recorded measurements."""

    def _recorded(self, alice: TestClient) -> tuple[str, str]:
        """Record two metrics and an unrelated study with a distinguishable value."""
        sid = _study(alice)
        pid = _participant(alice, sid)
        _data(alice, sid, pid, "hr", 61.5)
        _data(alice, sid, pid, "hrv", 42.0)
        other = _study(alice, "Another study")
        _data(alice, other, _participant(alice, other), "hr", 999.0)
        return sid, pid

    def test_json_is_the_default_and_downloads_every_data_point(self, alice: TestClient) -> None:
        """Check the default attachment name, column order and study-specific rows."""
        sid, pid = self._recorded(alice)

        response = alice.get(f"{_BASE}/studies/{sid}/export")

        assert response.status_code == 200
        assert response.headers["content-type"] == "application/json"
        assert response.headers["content-disposition"] == f'attachment; filename="{sid}.json"'
        body = response.json()
        assert body["study_id"] == sid
        assert body["record_count"] == 2
        assert [tuple(r) for r in body["data"]] == [EXPORT_FIELDS, EXPORT_FIELDS]
        assert [(r["participant_id"], r["metric"], r["value"]) for r in body["data"]] == [
            (pid, "hr", 61.5),
            (pid, "hrv", 42.0),
        ]
        assert {r["study_id"] for r in body["data"]} == {sid}

    def test_csv_has_a_header_and_one_row_per_data_point(self, alice: TestClient) -> None:
        """Parse the downloaded CSV and match each observation to its participant."""
        sid, pid = self._recorded(alice)

        response = alice.get(f"{_BASE}/studies/{sid}/export", params={"format": "csv"})

        assert response.status_code == 200
        assert response.headers["content-type"] == "text/csv; charset=utf-8"
        assert response.headers["content-disposition"] == f'attachment; filename="{sid}.csv"'
        rows = list(csv.reader(io.StringIO(response.text)))
        assert tuple(rows[0]) == EXPORT_FIELDS
        assert [(r[2], r[3], r[4]) for r in rows[1:]] == [(pid, "hr", "61.5"), (pid, "hrv", "42.0")]

    def test_an_empty_study_exports_no_records(self, alice: TestClient) -> None:
        """Check empty JSON metadata and the empty CSV response."""
        sid = _study(alice)

        as_json = alice.get(f"{_BASE}/studies/{sid}/export")
        as_csv = alice.get(f"{_BASE}/studies/{sid}/export", params={"format": "csv"})

        assert json.loads(as_json.content) == {"study_id": sid, "record_count": 0, "data": []}
        assert as_csv.status_code == 200
        assert as_csv.content == b""

    @pytest.mark.parametrize("fmt", ["xml", "hdf5", "CSV", ""])
    def test_another_format_is_refused(self, alice: TestClient, fmt: str) -> None:
        """Reject formats outside the documented lowercase JSON and CSV choices."""
        sid = _study(alice)

        response = alice.get(f"{_BASE}/studies/{sid}/export", params={"format": fmt})

        assert response.status_code == 422
