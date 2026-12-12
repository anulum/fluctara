# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Questionnaire Session Response Authorisation Tests
"""Cross-tenant authorisation and submit robustness for questionnaire responses
addressed by session_id (R83, personalization).

Two entangled pre-existing defects on the questionnaire surface:

  * BOLA — ``GET /questionnaires/responses/{session_id}`` resolved responses by
    the raw path session_id with no user filter, so a foreign token read another
    user's questionnaire responses (health PII). A foreign session must now
    filter down to an empty list (no 404 existence oracle); the owner keeps full
    access; anonymous callers get 401 from the global auth middleware.
  * 500 on submit — ``session_id`` carried a foreign key to ``ent_sessions``,
    which no route ever populates, so every submit carrying a session_id raised
    IntegrityError -> HTTP 500. session_id is now a soft correlation reference,
    so a submit against an id that is not a persisted session must succeed and be
    retrievable by its owner.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any, cast

import pytest
from starlette.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}

_SUBMIT = "/api/v1/personalization/questionnaires/submit"
_SUBMIT_ALIAS = "/api/v1/personalization/questionnaires/responses"
_BY_SESSION = "/api/v1/personalization/questionnaires/responses/{sid}"
_PII = {"mood_baseline": 7, "note": "sensitive health note"}


@pytest.fixture(autouse=True)
def _authorise_answers(grant_biometrics: Callable[[str], None]) -> None:
    """Both subjects grant consent so cross-account isolation is tested independently."""
    grant_biometrics("alice")
    grant_biometrics("bob")


@pytest.fixture(scope="module")
def api() -> TestClient:
    return TestClient(create_app())


def _sid() -> str:
    # A per-run-unique session_id keeps these assertions idempotent against the
    # persistent default ORM database (submitted rows would otherwise accumulate
    # across repeated runs of this module in the same working tree).
    return f"r83-{uuid.uuid4().hex}"


def _submit(
    api: TestClient, headers: dict[str, str], session_id: str, path: str = _SUBMIT
) -> dict[str, Any]:
    resp = api.post(
        path,
        json={"template_id": "pre_session_v1", "responses": _PII, "session_id": session_id},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return cast("dict[Any, Any]", resp.json())


class TestQuestionnaireSessionAuthz:
    def test_foreign_cannot_read_session_responses(self, api: TestClient) -> None:
        sid = _sid()
        _submit(api, _ALICE, sid)
        resp = api.get(_BY_SESSION.format(sid=sid), headers=_BOB)
        assert resp.status_code == 200  # empty list, not a 404 existence oracle
        assert resp.json() == []

    def test_owner_reads_own_session_responses(self, api: TestClient) -> None:
        sid = _sid()
        _submit(api, _ALICE, sid)
        resp = api.get(_BY_SESSION.format(sid=sid), headers=_ALICE)
        assert resp.status_code == 200
        payload = resp.json()
        assert len(payload) == 1
        assert payload[0]["responses"] == _PII
        assert payload[0]["user_id"] == "alice"

    def test_two_users_same_session_id_are_isolated(self, api: TestClient) -> None:
        # A shared/guessable session_id must not merge two tenants' responses.
        sid = _sid()
        _submit(api, _ALICE, sid)
        _submit(api, _BOB, sid)
        alice_view = api.get(_BY_SESSION.format(sid=sid), headers=_ALICE).json()
        bob_view = api.get(_BY_SESSION.format(sid=sid), headers=_BOB).json()
        assert {r["user_id"] for r in alice_view} == {"alice"}
        assert {r["user_id"] for r in bob_view} == {"bob"}

    def test_anon_cannot_read_session_responses(self, api: TestClient) -> None:
        assert api.get(_BY_SESSION.format(sid=_sid())).status_code == 401


class TestQuestionnaireSubmitRobustness:
    def test_submit_with_unpersisted_session_id_does_not_500(self, api: TestClient) -> None:
        # session_id is a soft correlation reference, not an ent_sessions FK, so a
        # submit carrying an id that was never persisted as a session must succeed.
        sid = _sid()
        body = _submit(api, _ALICE, sid)
        assert body["session_id"] == sid
        readback = api.get(_BY_SESSION.format(sid=sid), headers=_ALICE).json()
        assert len(readback) == 1

    def test_submit_alias_route_also_persists(self, api: TestClient) -> None:
        sid = _sid()
        body = _submit(api, _ALICE, sid, path=_SUBMIT_ALIAS)
        assert body["session_id"] == sid

    def test_submit_without_session_id_still_works(self, api: TestClient) -> None:
        resp = api.post(
            _SUBMIT,
            json={"template_id": "pre_session_v1", "responses": {"mood_baseline": 3}},
            headers=_ALICE,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["session_id"] is None

    def test_anon_cannot_submit(self, api: TestClient) -> None:
        resp = api.post(
            _SUBMIT,
            json={"template_id": "pre_session_v1", "responses": {"x": 1}, "session_id": "s"},
        )
        assert resp.status_code == 401
