# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Collaboration Route Authorisation Tests
"""Acting-identity authorisation for the /api/v1/researchcollab/* writes.

The write routes previously recorded a client-asserted identity verbatim:
``requester`` on an access request, ``author`` on a study comment, ``reviewer``
on a review, and ``actor`` on a DSA revoke all came from the request body or
query. A caller could therefore file a request, post a comment, approve access,
or revoke an agreement under a *forged* identity. These tests drive two real
bearer tokens and confirm the recorded identity is always the authenticated
caller — a forged body/query value is ignored.

The residual object-level authorisation gap (any authenticated caller can read
or mutate any DSA/site/comment by id, because the surface has no membership
roster tied to an authenticated identity) is an architectural change tracked
with the operator-surface BFLA work; the intended end-state is pinned by the
``xfail`` regression at the foot of this file so it starts failing loudly the
moment a membership model lands.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _client(db_url: str, user_id: str) -> TestClient:
    init_db(db_url)
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module")
def db_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    db_path = tmp_path_factory.mktemp("researchcollab-authz") / "researchcollab.sqlite"
    return f"sqlite:///{db_path}"


@pytest.fixture(scope="module")
def alice(db_url: str) -> Iterator[TestClient]:
    c = _client(db_url, "alice")
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def reset_state() -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == "researchcollab").delete()
        db.commit()
    finally:
        db.close()


def _make_dsa(caller: TestClient) -> str:
    r = caller.post(
        "/api/v1/researchcollab/dsa",
        json={"study_id": "s1", "title": "Agreement", "parties": ["AliceOrg"]},
    )
    assert r.status_code == 200, r.text
    dsa_id: str = r.json()["dsa_id"]
    return dsa_id


class TestActingIdentityIsTheToken:
    """A write records the authenticated caller — a forged body/query is ignored."""

    def test_access_request_records_the_caller_not_a_forged_requester(
        self, alice: TestClient
    ) -> None:
        dsa_id = _make_dsa(alice)
        bob = _as("bob")
        r = bob.post(
            "/api/v1/researchcollab/access",
            # a forged requester is silently dropped (the field no longer exists)
            json={"dsa_id": dsa_id, "requester": "alice", "justification": "need data"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["requester"] == "bob"

    def test_comment_records_the_caller_not_a_forged_author(self, alice: TestClient) -> None:
        bob = _as("bob")
        r = bob.post(
            "/api/v1/researchcollab/studies/s1/comments",
            json={"author": "alice", "body": "words put in alice's mouth"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["author"] == "bob"

    def test_review_records_the_caller_not_a_forged_reviewer(self, alice: TestClient) -> None:
        dsa_id = _make_dsa(alice)
        bob = _as("bob")
        req_id = bob.post(
            "/api/v1/researchcollab/access",
            json={"dsa_id": dsa_id, "justification": "need data"},
        ).json()["request_id"]
        r = bob.post(
            f"/api/v1/researchcollab/access/{req_id}/review",
            json={"approved": True, "reviewer": "admin"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["reviewer"] == "bob"
        assert body["status"] == "approved"

    def test_revoke_records_the_caller_not_a_forged_actor(self, alice: TestClient) -> None:
        dsa_id = _make_dsa(alice)
        bob = _as("bob")
        # a forged ?actor= query is ignored; the token identity wins
        r = bob.post(f"/api/v1/researchcollab/dsa/{dsa_id}/revoke?actor=admin")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["revoked_by"] == "bob"
        assert body["status"] == "revoked"

    def test_review_of_a_missing_request_is_reported_not_found(self, alice: TestClient) -> None:
        r = alice.post(
            "/api/v1/researchcollab/access/does_not_exist/review",
            json={"approved": False},
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "not_found"

    def test_revoke_of_a_missing_dsa_is_rejected(self, alice: TestClient) -> None:
        r = alice.post("/api/v1/researchcollab/dsa/does_not_exist/revoke")
        assert r.status_code == 400

    def test_activate_of_a_missing_dsa_is_rejected(self, alice: TestClient) -> None:
        r = alice.post("/api/v1/researchcollab/dsa/does_not_exist/activate")
        assert r.status_code == 400


class TestObjectAuthzGapConfirmedPending:
    """The object-level authorisation gap is confirmed and tracked (architectural).

    A study/collaboration membership model plus an admin role is required to gate
    reads and mutations by id; until it lands, any authenticated caller can read a
    foreign DSA. The ``xfail`` pins the intended end-state so this test fails loudly
    (xpass under ``strict``) the moment the membership model is wired.
    """

    @pytest.mark.xfail(
        reason="object-level authorisation needs a membership/role model — "
        "architectural, tracked with the operator-surface BFLA work",
        strict=True,
    )
    def test_outsider_should_not_read_a_foreign_dsa(self, alice: TestClient) -> None:
        dsa_id = _make_dsa(alice)
        bob = _as("bob")
        assert bob.get(f"/api/v1/researchcollab/dsa/{dsa_id}").status_code == 404
