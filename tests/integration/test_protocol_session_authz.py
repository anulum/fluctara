# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Session Owner-Scoping Tests
"""Cross-tenant authorisation for the two by-id protocol-session surfaces (R84,
R66 second pass).

`api/v1/protocols.py` drives two kinds of per-user session by a raw client id
with no owner check:

  * **template sessions** (in-memory `_ACTIVE_TEMPLATE_SESSIONS`) — created with
    the caller's `user_id` but `GET/next/stop /session/{session_id}` resolved on
    the id alone: a foreign token read another user's guided-session state,
    advanced its phase (tamper), or stopped it (DoS).
  * **ORM protocol sessions** (`ORMProtocolSessionStore`) — `start_session`
    recorded no owner at all, and `stop_session` / `GET /sessions` were unscoped,
    so a foreign token stopped another user's session and the list returned every
    user's sessions.

A foreign id must now be indistinguishable from a missing one (404 / empty, no
existence oracle); the owner keeps full access; anonymous callers get 401.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import cast

import pytest
from starlette.testclient import TestClient

import fluctara.protocols.templates as templates
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}

_P = "/api/v1/protocols"


@pytest.fixture(scope="module")
def api() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def _reset_template_sessions() -> Iterator[None]:
    """Isolate the process-global in-memory template-session store per test."""
    templates._ACTIVE_TEMPLATE_SESSIONS.clear()
    yield
    templates._ACTIVE_TEMPLATE_SESSIONS.clear()


def _start_template(api: TestClient, headers: dict[str, str]) -> str:
    r = api.post(f"{_P}/templates/deep_focus/session/start", headers=headers)
    assert r.status_code == 200, r.text
    return cast("str", r.json()["session_id"])


def _start_orm(api: TestClient, headers: dict[str, str]) -> str:
    r = api.post(f"{_P}/sessions/start", headers=headers, json={"protocol_type": "gamma"})
    assert r.status_code == 200, r.text
    return cast("str", r.json()["session_id"])


def _list_ids(api: TestClient, headers: dict[str, str]) -> set[str]:
    r = api.get(f"{_P}/sessions", headers=headers)
    assert r.status_code == 200, r.text
    return {s["session_id"] for s in r.json()["sessions"]}


class TestTemplateSessionAuthz:
    def test_foreign_cannot_read_drive_or_stop(self, api: TestClient) -> None:
        sid = _start_template(api, _ALICE)
        assert api.get(f"{_P}/session/{sid}", headers=_BOB).status_code == 404
        assert api.post(f"{_P}/session/{sid}/next", headers=_BOB).status_code == 404
        assert api.post(f"{_P}/session/{sid}/stop", headers=_BOB).status_code == 404
        # alice's session is untouched — still active at phase 0
        own = api.get(f"{_P}/session/{sid}", headers=_ALICE).json()
        assert own["status"] == "active"
        assert own["current_phase_index"] == 0

    def test_owner_retains_full_drive(self, api: TestClient) -> None:
        sid = _start_template(api, _ALICE)
        got = api.get(f"{_P}/session/{sid}", headers=_ALICE)
        assert got.status_code == 200
        assert got.json()["user_id"] == "alice"
        advanced = api.post(f"{_P}/session/{sid}/next", headers=_ALICE)
        assert advanced.status_code == 200
        assert advanced.json()["current_phase_index"] == 1
        stopped = api.post(f"{_P}/session/{sid}/stop", headers=_ALICE)
        assert stopped.status_code == 200
        assert stopped.json()["status"] == "stopped"

    def test_templates_alias_path_also_scoped(self, api: TestClient) -> None:
        sid = _start_template(api, _ALICE)
        assert api.get(f"{_P}/templates/session/{sid}", headers=_BOB).status_code == 404
        assert api.get(f"{_P}/templates/session/{sid}", headers=_ALICE).status_code == 200

    def test_anon_cannot_touch_template_session(self, api: TestClient) -> None:
        sid = _start_template(api, _ALICE)
        assert api.get(f"{_P}/session/{sid}").status_code == 401
        assert api.post(f"{_P}/session/{sid}/next").status_code == 401
        assert api.post(f"{_P}/session/{sid}/stop").status_code == 401


class TestORMProtocolSessionAuthz:
    def test_foreign_cannot_stop(self, api: TestClient) -> None:
        sid = _start_orm(api, _ALICE)
        assert api.post(f"{_P}/sessions/{sid}/stop", headers=_BOB).status_code == 404
        # untouched — the owner can still stop it herself
        assert api.post(f"{_P}/sessions/{sid}/stop", headers=_ALICE).status_code == 200

    def test_list_is_owner_scoped(self, api: TestClient) -> None:
        sid = _start_orm(api, _ALICE)
        assert sid not in _list_ids(api, _BOB)
        assert sid in _list_ids(api, _ALICE)

    def test_owner_retains(self, api: TestClient) -> None:
        sid = _start_orm(api, _ALICE)
        stopped = api.post(f"{_P}/sessions/{sid}/stop", headers=_ALICE)
        assert stopped.status_code == 200
        assert stopped.json()["ended_at"] is not None

    def test_anon_cannot_touch_orm_session(self, api: TestClient) -> None:
        assert api.post(f"{_P}/sessions/start", json={"protocol_type": "gamma"}).status_code == 401
        assert api.post(f"{_P}/sessions/whatever/stop").status_code == 401
        assert api.get(f"{_P}/sessions").status_code == 401


class TestServiceOwnerScoping:
    """The owner kwarg gates at the service layer; owner=None is byte-unchanged."""

    def test_template_owner_none_is_legacy_unscoped(self) -> None:
        templates._ACTIVE_TEMPLATE_SESSIONS.clear()
        s = templates.start_protocol_template_session("deep_focus", "alice")
        sid = s["session_id"]
        # owner=None resolves regardless of the stored user_id (legacy/unit path)
        assert templates.get_protocol_template_session(sid)["user_id"] == "alice"
        assert templates.advance_protocol_template_session(sid)["current_phase_index"] == 1
        assert templates.stop_protocol_template_session(sid)["status"] == "stopped"

    def test_template_foreign_owner_raises_keyerror(self) -> None:
        templates._ACTIVE_TEMPLATE_SESSIONS.clear()
        sid = templates.start_protocol_template_session("deep_focus", "alice")["session_id"]
        for call in (
            templates.get_protocol_template_session,
            templates.advance_protocol_template_session,
            templates.stop_protocol_template_session,
        ):
            with pytest.raises(KeyError):
                call(sid, owner="bob")
        # the owner still resolves it
        assert templates.get_protocol_template_session(sid, owner="alice")["user_id"] == "alice"

    def test_orm_engine_owner_scoping(self) -> None:
        from fluctara.protocols.orm_sessions import ORMProtocolSessionStore

        eng = ORMProtocolSessionStore(db=None)  # in-memory fallback
        s = eng.start_session("gamma", {"x": 1}, owner="alice")
        sid = s["session_id"]
        assert eng.stop_session(sid, owner="bob") is None  # foreign == missing
        assert eng.list_sessions(owner="bob") == []
        assert {r["session_id"] for r in eng.list_sessions(owner="alice")} == {sid}
        stopped = eng.stop_session(sid, owner="alice")
        assert stopped is not None and stopped["ended_at"] is not None

    def test_orm_engine_owner_none_is_legacy(self) -> None:
        from fluctara.protocols.orm_sessions import ORMProtocolSessionStore

        eng = ORMProtocolSessionStore(db=None)
        sid = eng.start_session("hrv", owner=None)["session_id"]
        # unscoped legacy path resolves and lists it
        assert eng.stop_session(sid) is not None
        assert {r["session_id"] for r in eng.list_sessions()} == {sid}
