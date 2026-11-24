# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Collaboration Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/researchcollab`` functional surface.

The acting-identity binding on the write routes (requester/author/reviewer/actor
come from the token, not the body) and the operator access control live in
``test_researchcollab_authz.py``; this file pins the
functional/catalogue contract. Drives the real ORM-backed HTTP surface through
``TestClient`` on an isolated in-memory database (no mocks): the DSA lifecycle
(create/list/get/activate + 404), access request/review/list, study comments +
threads, dataset versions, sites, the activity feed, and the auth contract
(non-exempt prefix -> 401 anonymous).

Three real degradations are pinned as-is (route discards body fields / stub), not
mocked, and logged as findings: ``POST /sites`` drops ``pi_name`` and
``target_enrollment`` (the route passes only 3 args to the engine — ``pi_name`` is
even required at the boundary yet ignored), ``POST
/datasets/{id}/versions`` drops ``record_count``/``size_bytes``/``content_hash``
(only the tag is stored), and ``GET /activity`` always returns ``[]`` (the engine
feed is a hardcoded empty stub).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/researchcollab"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "rc-user")
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


@pytest.fixture
def app() -> FastAPI:
    return _app


def _as(user_id: str = "rc-user") -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _make_dsa(cm: TestClient, study_id: str = "s1") -> str:
    r = cm.post(
        f"{_BASE}/dsa",
        json={"study_id": study_id, "title": "Agreement", "parties": ["OrgA", "OrgB"]},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["dsa_id"])


class TestDSALifecycle:
    def test_create_defaults_to_draft(self, app: FastAPI) -> None:
        body = (
            _as()
            .post(
                f"{_BASE}/dsa",
                json={"study_id": "s1", "title": "T", "parties": ["A", "B"]},
            )
            .json()
        )
        assert body["status"] == "draft"
        assert body["parties"] == ["A", "B"]
        assert body["data_types"] == []
        assert "dsa_id" in body and "created_at" in body

    def test_list_is_filtered_by_study(self, app: FastAPI) -> None:
        cm = _as()
        _make_dsa(cm, "study-x")
        _make_dsa(cm, "study-y")
        only_x = cm.get(f"{_BASE}/dsa", params={"study_id": "study-x"}).json()["dsas"]
        assert [d["study_id"] for d in only_x] == ["study-x"]
        assert len(cm.get(f"{_BASE}/dsa").json()["dsas"]) == 2

    def test_get_then_activate(self, app: FastAPI) -> None:
        cm = _as()
        did = _make_dsa(cm)
        assert cm.get(f"{_BASE}/dsa/{did}").json()["dsa_id"] == did
        activated = cm.post(f"{_BASE}/dsa/{did}/activate")
        assert activated.status_code == 200
        assert activated.json()["status"] == "active"

    def test_get_missing_is_404(self, app: FastAPI) -> None:
        assert _as().get(f"{_BASE}/dsa/nope").status_code == 404


class TestAccessRequests:
    def test_request_is_pending_then_listed_by_dsa(self, app: FastAPI) -> None:
        cm = _as()
        did = _make_dsa(cm)
        req = cm.post(f"{_BASE}/access", json={"dsa_id": did, "justification": "need data"}).json()
        assert req["status"] == "pending"
        assert req["dsa_id"] == did
        listed = cm.get(f"{_BASE}/access", params={"dsa_id": did}).json()["requests"]
        assert [r["request_id"] for r in listed] == [req["request_id"]]

    def test_review_denied_branch(self, app: FastAPI) -> None:
        cm = _as()
        did = _make_dsa(cm)
        req_id = cm.post(f"{_BASE}/access", json={"dsa_id": did, "justification": "j"}).json()[
            "request_id"
        ]
        reviewed = cm.post(
            f"{_BASE}/access/{req_id}/review",
            json={"approved": False, "note": "Missing ethics approval"},
        )
        assert reviewed.status_code == 200
        assert reviewed.json()["status"] == "denied"
        assert reviewed.json()["note"] == "Missing ethics approval"


class TestComments:
    def test_add_list_and_thread(self, app: FastAPI) -> None:
        cm = _as()
        root = cm.post(f"{_BASE}/studies/study1/comments", json={"body": "root comment"}).json()
        reply = cm.post(
            f"{_BASE}/studies/study1/comments",
            json={"body": "a reply", "parent_id": root["comment_id"]},
        ).json()
        listing = cm.get(f"{_BASE}/studies/study1/comments").json()["comments"]
        assert {c["comment_id"] for c in listing} == {root["comment_id"], reply["comment_id"]}
        thread = cm.get(f"{_BASE}/studies/study1/comments/{root['comment_id']}/thread").json()[
            "thread"
        ]
        assert [c["comment_id"] for c in thread] == [reply["comment_id"]]

    def test_comments_are_scoped_to_study(self, app: FastAPI) -> None:
        cm = _as()
        cm.post(f"{_BASE}/studies/studyA/comments", json={"body": "in A"})
        assert cm.get(f"{_BASE}/studies/studyB/comments").json()["comments"] == []


class TestDatasetVersions:
    def test_publish_discards_extra_metadata(self, app: FastAPI) -> None:
        # Real contract: the route stores only the tag; record_count/size_bytes/
        # content_hash from the body are silently dropped.
        cm = _as()
        published = cm.post(
            f"{_BASE}/datasets/ds1/versions",
            json={
                "version_tag": "v1",
                "record_count": 500,
                "size_bytes": 1024,
                "content_hash": "deadbeef",
            },
        ).json()
        assert set(published) == {"version_id", "dataset_id", "version_tag", "created_at"}
        assert published["dataset_id"] == "ds1"
        assert published["version_tag"] == "v1"

    def test_list_get_and_missing_version(self, app: FastAPI) -> None:
        cm = _as()
        cm.post(f"{_BASE}/datasets/ds1/versions", json={"version_tag": "v1"})
        versions = cm.get(f"{_BASE}/datasets/ds1/versions").json()["versions"]
        assert [v["version_tag"] for v in versions] == ["v1"]
        assert cm.get(f"{_BASE}/datasets/ds1/versions/v1").json()["version_tag"] == "v1"
        assert cm.get(f"{_BASE}/datasets/ds1/versions/nope").status_code == 404


class TestSites:
    def test_add_drops_pi_and_enrollment(self, app: FastAPI) -> None:
        # Real contract: the route passes only (study_id, name, institution) to the
        # engine, so pi_name and target_enrollment from the body are discarded.
        body = (
            _as()
            .post(
                f"{_BASE}/sites",
                json={
                    "study_id": "s1",
                    "name": "Site A",
                    "institution": "MIT",
                    "pi_name": "Dr. X",
                    "target_enrollment": 100,
                },
            )
            .json()
        )
        assert body["name"] == "Site A"
        assert body["institution"] == "MIT"
        assert body["status"] == "active"
        assert body["pi_name"] == ""
        assert body["target_enrollment"] == 0

    def test_list_get_status_and_enrollment(self, app: FastAPI) -> None:
        cm = _as()
        sid = cm.post(
            f"{_BASE}/sites",
            json={"study_id": "s1", "name": "S", "institution": "I", "pi_name": "P"},
        ).json()["site_id"]
        assert [s["site_id"] for s in cm.get(f"{_BASE}/sites").json()["sites"]] == [sid]
        assert cm.get(f"{_BASE}/sites/{sid}").json()["site_id"] == sid
        st = cm.patch(f"{_BASE}/sites/{sid}/status", params={"status": "recruiting"})
        assert st.status_code == 200 and st.json()["status"] == "recruiting"
        en = cm.patch(f"{_BASE}/sites/{sid}/enrollment", params={"count": 25})
        assert en.status_code == 200 and en.json()["current_enrollment"] == 25

    def test_missing_site_operations_are_404(self, app: FastAPI) -> None:
        cm = _as()
        assert cm.get(f"{_BASE}/sites/nope").status_code == 404
        assert cm.patch(f"{_BASE}/sites/nope/status", params={"status": "x"}).status_code == 404
        assert cm.patch(f"{_BASE}/sites/nope/enrollment", params={"count": 1}).status_code == 404


class TestActivityFeed:
    def test_feed_is_always_empty(self, app: FastAPI) -> None:
        # Real contract: get_activity_feed is a hardcoded empty stub — even after
        # writes the feed returns nothing.
        cm = _as()
        _make_dsa(cm)
        cm.post(f"{_BASE}/studies/s1/comments", json={"body": "hi"})
        assert cm.get(f"{_BASE}/activity").json()["activity"] == []


class TestAuthContract:
    def test_surface_requires_authentication(self) -> None:
        anon = TestClient(_app)
        assert anon.get(f"{_BASE}/dsa").status_code == 401
        assert anon.get(f"{_BASE}/activity").status_code == 401
        assert (
            anon.post(
                f"{_BASE}/dsa",
                json={"study_id": "s", "title": "t", "parties": []},
            ).status_code
            == 401
        )
