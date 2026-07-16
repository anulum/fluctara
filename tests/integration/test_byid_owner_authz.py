# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — By-Id Per-User Resource Owner-Scoping Tests
"""Cross-tenant authorisation for the by-id per-user resource surfaces whose
routes bound ownership only on create (R82, R66 second pass).

Content playlists, protocol-gen blueprints, mobile devices, and sleep/dream
sessions all recorded an owner when created but resolved every by-id route on
the raw client-supplied id with no owner check — a valid foreign token could
read or drive another tenant's resource (BOLA). A foreign id must now be
indistinguishable from a missing one (404 / None / same error, no existence
oracle), the owner keeps full access, public playlists stay readable by anyone,
and anonymous callers get 401 from the global auth middleware.
"""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from fluctara.api.v1 import mobile
from fluctara.content.orm_library import ORMContentLibrary
from fluctara.mobile.suite import MobileSuite
from fluctara.platform.auth import create_token
from fluctara.protocolgen.blueprints import BlueprintGenerator
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sleep.orm_store import ORMSleepStore

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}


@pytest.fixture(scope="module")
def api() -> TestClient:
    return TestClient(create_app())


def _session_ids(api: TestClient, path: str, headers: dict[str, str]) -> set[str]:
    resp = api.get(path, headers=headers)
    assert resp.status_code == 200, resp.text
    return {s["session_id"] for s in resp.json()["sessions"]}


@pytest.fixture(autouse=True)
def _reset_singletons() -> None:
    """Force a fresh process-global in-memory mobile engine for every test.

    protocolgen is now ORM-backed (persist-the-Suite-state, Tier 4.1): its
    routes resolve a request-scoped ``BlueprintGenerator`` behind ``get_db``, so
    there is no module singleton to reset — the per-fresh-id owner-confinement
    assertions here hold on the shared DB exactly as the content-playlist and
    sleep route checks already do.
    """
    mobile._inmem = None
    yield
    mobile._inmem = None


# --------------------------------------------------------------------------- #
# content — playlists (ORM / GenericStore, is_public makes read owner-or-public)
# --------------------------------------------------------------------------- #
class TestContentPlaylistAuthz:
    @staticmethod
    def _new_playlist(api: TestClient, headers: dict[str, str], is_public: bool) -> str:
        r = api.post(
            "/api/v1/content/playlists",
            json={"title": "p", "is_public": is_public, "content_ids": []},
            headers=headers,
        )
        assert r.status_code == 200, r.text
        return r.json()["playlist_id"]

    def test_foreign_cannot_read_or_mutate_private(self, api: TestClient) -> None:
        pid = self._new_playlist(api, _ALICE, is_public=False)
        cid = api.get("/api/v1/content/items", headers=_ALICE).json()["items"][0]["content_id"]
        assert api.get(f"/api/v1/content/playlists/{pid}", headers=_BOB).status_code == 404
        assert (
            api.post(f"/api/v1/content/playlists/{pid}/add/{cid}", headers=_BOB).status_code == 404
        )

    def test_owner_retains_access(self, api: TestClient) -> None:
        pid = self._new_playlist(api, _ALICE, is_public=False)
        cid = api.get("/api/v1/content/items", headers=_ALICE).json()["items"][0]["content_id"]
        assert api.get(f"/api/v1/content/playlists/{pid}", headers=_ALICE).status_code == 200
        add = api.post(f"/api/v1/content/playlists/{pid}/add/{cid}", headers=_ALICE)
        assert add.status_code == 200
        assert cid in add.json()["content_ids"]

    def test_public_playlist_readable_by_anyone(self, api: TestClient) -> None:
        pid = self._new_playlist(api, _ALICE, is_public=True)
        # a foreign token may READ a public playlist ...
        assert api.get(f"/api/v1/content/playlists/{pid}", headers=_BOB).status_code == 200
        cid = api.get("/api/v1/content/items", headers=_ALICE).json()["items"][0]["content_id"]
        # ... but still may not MUTATE it
        assert (
            api.post(f"/api/v1/content/playlists/{pid}/add/{cid}", headers=_BOB).status_code == 404
        )


# --------------------------------------------------------------------------- #
# protocolgen — blueprints (in-memory, per-user)
# --------------------------------------------------------------------------- #
class TestProtocolgenBlueprintAuthz:
    @staticmethod
    def _new_blueprint(api: TestClient, headers: dict[str, str]) -> str:
        r = api.post("/api/v1/protocolgen/blueprints", json={"goal": "focus"}, headers=headers)
        assert r.status_code == 200, r.text
        return r.json()["blueprint_id"]

    def test_foreign_cannot_read_or_update(self, api: TestClient) -> None:
        bid = self._new_blueprint(api, _ALICE)
        assert api.get(f"/api/v1/protocolgen/blueprints/{bid}", headers=_BOB).status_code == 404
        assert (
            api.get(f"/api/v1/protocolgen/blueprints/{bid}/status", headers=_BOB).status_code == 404
        )
        patch = api.patch(
            f"/api/v1/protocolgen/blueprints/{bid}/status?status=archived", headers=_BOB
        )
        assert patch.status_code == 404

    def test_owner_retains_access(self, api: TestClient) -> None:
        bid = self._new_blueprint(api, _ALICE)
        assert api.get(f"/api/v1/protocolgen/blueprints/{bid}", headers=_ALICE).status_code == 200
        patch = api.patch(
            f"/api/v1/protocolgen/blueprints/{bid}/status?status=archived", headers=_ALICE
        )
        assert patch.status_code == 200
        assert patch.json()["status"] == "archived"

    def test_outcome_against_foreign_blueprint_leaks_no_goal(self, api: TestClient) -> None:
        # alice's blueprint has goal "focus"; bob recording an outcome against it
        # must read the goal back as "unknown" — no cross-tenant goal/existence leak.
        bid = self._new_blueprint(api, _ALICE)
        r = api.post(
            "/api/v1/protocolgen/outcomes",
            json={"blueprint_id": bid, "completed": True, "self_report_score": 5.0},
            headers=_BOB,
        )
        assert r.status_code == 200
        assert r.json()["goal"] == "unknown"


# --------------------------------------------------------------------------- #
# mobile — devices (in-memory, per-user)
# --------------------------------------------------------------------------- #
class TestMobileDeviceAuthz:
    @staticmethod
    def _register(api: TestClient, headers: dict[str, str]) -> str:
        r = api.post("/api/v1/mobile/device/register", json={"platform": "ios"}, headers=headers)
        assert r.status_code == 200, r.text
        return r.json()["device_id"]

    def test_foreign_cannot_touch_device(self, api: TestClient) -> None:
        did = self._register(api, _ALICE)
        push = api.patch(
            f"/api/v1/mobile/device/{did}/push-token", json={"push_token": "x"}, headers=_BOB
        )
        assert push.status_code == 404
        assert api.get(f"/api/v1/mobile/sync/status/{did}", headers=_BOB).status_code == 404
        queue = api.post(
            "/api/v1/mobile/sync/queue",
            json={"device_id": did, "resource_type": "s", "resource_id": "r"},
            headers=_BOB,
        )
        assert queue.status_code == 400
        batch = api.post(
            "/api/v1/mobile/sync/batch", json={"device_id": did, "items": []}, headers=_BOB
        )
        assert batch.status_code == 404

    def test_owner_retains_access(self, api: TestClient) -> None:
        did = self._register(api, _ALICE)
        push = api.patch(
            f"/api/v1/mobile/device/{did}/push-token", json={"push_token": "x"}, headers=_ALICE
        )
        assert push.status_code == 200
        assert api.get(f"/api/v1/mobile/sync/status/{did}", headers=_ALICE).status_code == 200
        batch = api.post(
            "/api/v1/mobile/sync/batch", json={"device_id": did, "items": []}, headers=_ALICE
        )
        assert batch.status_code == 200


# --------------------------------------------------------------------------- #
# sleep — sleep + dream sessions (ORM / GenericStore, owner now bound on create)
# --------------------------------------------------------------------------- #
class TestSleepSessionAuthz:
    @staticmethod
    def _start_sleep(api: TestClient, headers: dict[str, str]) -> str:
        r = api.post("/api/v1/sleep/sessions/start", params={"target_stage": "n3"}, headers=headers)
        assert r.status_code == 200, r.text
        return r.json()["session_id"]

    def test_foreign_cannot_read_or_drive_sleep(self, api: TestClient) -> None:
        sid = self._start_sleep(api, _ALICE)
        assert api.get(f"/api/v1/sleep/sessions/{sid}", headers=_BOB).status_code == 404
        stage = api.post(f"/api/v1/sleep/sessions/{sid}/stage", json={"stage": "rem"}, headers=_BOB)
        assert stage.status_code == 404
        assert api.post(f"/api/v1/sleep/sessions/{sid}/stop", headers=_BOB).status_code == 404

    def test_owner_retains_access_and_list_is_scoped(self, api: TestClient) -> None:
        sid = self._start_sleep(api, _ALICE)
        assert api.get(f"/api/v1/sleep/sessions/{sid}", headers=_ALICE).status_code == 200
        stage = api.post(
            f"/api/v1/sleep/sessions/{sid}/stage",
            json={"stage": "rem", "duration_min": 5.0},
            headers=_ALICE,
        )
        assert stage.status_code == 200
        assert sid in _session_ids(api, "/api/v1/sleep/sessions", _ALICE)
        assert sid not in _session_ids(api, "/api/v1/sleep/sessions", _BOB)
        assert api.post(f"/api/v1/sleep/sessions/{sid}/stop", headers=_ALICE).status_code == 200

    def test_foreign_cannot_drive_dream(self, api: TestClient) -> None:
        r = api.post(
            "/api/v1/sleep/dreams/start", params={"protocol": "lucid_induction"}, headers=_ALICE
        )
        did = r.json()["session_id"]
        assert api.post(f"/api/v1/sleep/dreams/{did}/cue", headers=_BOB).status_code == 404
        stop = api.post(
            f"/api/v1/sleep/dreams/{did}/stop", json={"dream_report": "x"}, headers=_BOB
        )
        assert stop.status_code == 404
        assert api.post(f"/api/v1/sleep/dreams/{did}/cue", headers=_ALICE).status_code == 200
        own_stop = api.post(
            f"/api/v1/sleep/dreams/{did}/stop", json={"dream_report": "ok"}, headers=_ALICE
        )
        assert own_stop.status_code == 200
        assert did in _session_ids(api, "/api/v1/sleep/dreams", _ALICE)


# --------------------------------------------------------------------------- #
# service-level owner semantics (owner=None stays byte-unchanged legacy)
# --------------------------------------------------------------------------- #
class TestServiceOwnerScoping:
    def test_content_owner_and_legacy(self) -> None:
        lib = ORMContentLibrary()  # db=None -> in-memory fallback
        pid = lib.create_playlist("alice", "t", is_public=False)["playlist_id"]
        assert lib.get_playlist(pid, owner="bob") is None
        assert lib.get_playlist(pid, owner="alice")["playlist_id"] == pid
        assert lib.get_playlist(pid) is not None  # legacy unscoped
        assert lib.add_to_playlist(pid, "c1", owner="bob") is None
        assert lib.add_to_playlist(pid, "c1", owner="alice") is not None
        pub = lib.create_playlist("alice", "pub", is_public=True)["playlist_id"]
        assert lib.get_playlist(pub, owner="bob") is not None  # public readable

    def test_protocolgen_owner_and_legacy(self) -> None:
        eng = BlueprintGenerator()
        bid = eng.generate_blueprint("focus", user_id="alice").blueprint_id
        assert eng.get_blueprint(bid, owner="bob") is None
        assert eng.get_blueprint(bid, owner="alice")["blueprint_id"] == bid
        assert eng.get_blueprint(bid) is not None  # legacy unscoped
        assert eng.update_status(bid, "archived", owner="bob") is None
        assert eng.update_status(bid, "archived", owner="alice")["status"] == "archived"
        assert eng.record_outcome(bid, "bob", True, 5.0, owner="bob").goal == "unknown"
        assert eng.record_outcome(bid, "alice", True, 5.0, owner="alice").goal == "focus"

    def test_mobile_owner_and_legacy(self) -> None:
        eng = MobileSuite()
        did = eng.register_device("alice", "ios").device_id
        for call in (
            lambda: eng.update_push_token(did, "x", owner="bob"),
            lambda: eng.get_sync_status(did, owner="bob"),
            lambda: eng.queue_sync_action(did, "create", "s", "r", owner="bob"),
            lambda: eng.process_sync_batch(did, [], owner="bob"),
        ):
            with pytest.raises(ValueError, match="not found"):
                call()
        assert eng.update_push_token(did, "x", owner="alice")["updated"] is True
        assert eng.get_sync_status(did, owner="alice")["device_id"] == did
        assert eng.get_sync_status(did)["device_id"] == did  # legacy unscoped

    def test_sleep_owner_and_legacy(self) -> None:
        eng = ORMSleepStore()  # db=None -> in-memory fallback
        sid = eng.start_sleep_session("n3", owner="alice")["session_id"]
        assert eng.get_sleep_session(sid, owner="bob") is None
        assert eng.get_sleep_session(sid, owner="alice")["session_id"] == sid
        assert eng.get_sleep_session(sid) is not None  # legacy unscoped
        assert eng.update_stage(sid, "rem", 5.0, owner="bob") is None
        assert eng.update_stage(sid, "rem", 5.0, owner="alice") is not None
        assert eng.stop_sleep_session(sid, owner="bob") is None
        assert any(s["session_id"] == sid for s in eng.list_sleep_sessions(owner="alice"))
        assert all(s["session_id"] != sid for s in eng.list_sleep_sessions(owner="bob"))
        dsid = eng.start_dream_session("lucid_induction", owner="alice")["session_id"]
        assert eng.send_lucidity_cue(dsid, owner="bob") is None
        assert eng.send_lucidity_cue(dsid, owner="alice") is not None
        assert eng.stop_dream_session(dsid, "r", owner="bob") is None


# --------------------------------------------------------------------------- #
# anonymous callers rejected by the global auth middleware
# --------------------------------------------------------------------------- #
class TestUnauthenticated:
    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("get", "/api/v1/content/playlists/x"),
            ("post", "/api/v1/content/playlists/x/add/y"),
            ("get", "/api/v1/protocolgen/blueprints/x"),
            ("patch", "/api/v1/protocolgen/blueprints/x/status?status=ready"),
            ("patch", "/api/v1/mobile/device/x/push-token"),
            ("get", "/api/v1/mobile/sync/status/x"),
            ("get", "/api/v1/sleep/sessions/x"),
            ("post", "/api/v1/sleep/sessions/x/stop"),
            ("post", "/api/v1/sleep/dreams/x/cue"),
        ],
    )
    def test_anonymous_rejected(self, api: TestClient, method: str, path: str) -> None:
        call = getattr(api, method)
        resp = call(path) if method == "get" else call(path, json={})
        assert resp.status_code == 401
