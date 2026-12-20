# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group Room Persistence Tests
"""Persistence contract for the group-session room store.

Pins the Tier 4.1 conversion of ``GroupRoomManager`` onto the ORM store:
rooms, rosters, lifecycle timestamps and EVS scores survive a process restart
(simulated by a brand-new manager over a brand-new session on the same
database); the REST routes and the ``/ws/group`` socket serve ONE store — the
two previously independent module-global managers made a room created on one
surface invisible to the other; the stored row shape (engine/entity/owner
column) is pinned; concurrent joins cannot overfill a room (the in-memory
predecessor's check-then-append race); the REST end response is the
post-mutation snapshot; and an externally purged room is reported as missing
by the socket's per-message reads.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.ws.group_session as ws_group
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.group import JOIN_FAILURE_LIMIT, GroupRoomManager, RoomStatus
from fluctara.ws import backplane
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED, biometric_choice_required_frame
from tests.group_clock_support import install_group_clock
from tests.ws_backplane_discard_support import isolated_redis

_BASE = "/api/v1/sessions/group"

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
    """Isolated empty database per test, served to REST and the WS factory alike."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    monkeypatch.setattr(ws_group, "_session_factory", _TestSession)
    yield


@pytest.fixture(autouse=True)
def _isolated_rights(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private rights store per test; nobody has the biometric choice until granted."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _grant_biometric(subject: str) -> None:
    get_rights_store().record_grant(
        subject,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _as(uid: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return client


def _ws_url(uid: str) -> str:
    return f"/ws/group?token={create_token(uid, _AUTH_SECRET)}"


def _host_room(host: TestClient, **overrides: Any) -> str:
    body: dict[str, Any] = {"max_participants": 5, **overrides}
    r = host.post(f"{_BASE}/rooms", json=body)
    assert r.status_code == 200, r.text
    return str(r.json()["room_id"])


def _fresh_manager() -> GroupRoomManager:
    """A restart-equivalent reader: new manager, new session, no shared state."""
    return GroupRoomManager(db=_TestSession())


def _code(rid: str) -> str:
    """The room's join code — the way in for anyone not invited (a room id alone is not)."""
    room = _fresh_manager().get_room(rid)
    assert room is not None
    return room.join_code


class TestRestartSurvival:
    def test_room_and_roster_survive_restart(self) -> None:
        alice, carol = _as("gp_alice"), _as("gp_carol")
        rid = _host_room(alice, protocol_id="calm_circle")
        joined = carol.post(
            f"{_BASE}/rooms/join", json={"code": _code(rid), "display_name": "Carol"}
        )
        assert joined.json()["room_id"] == rid

        room = _fresh_manager().get_room(rid)
        assert room is not None
        assert room.host_user_id == "gp_alice"
        assert room.protocol_id == "calm_circle"
        assert room.max_participants == 5
        assert room.status == RoomStatus.WAITING
        assert [p.user_id for p in room.participants] == ["gp_carol"]
        assert room.participants[0].display_name == "Carol"
        assert room.participants[0].joined_at

    def test_lifecycle_timestamps_survive_restart(self) -> None:
        alice = _as("gp2_alice")
        rid = _host_room(alice)
        assert alice.post(f"{_BASE}/rooms/{rid}/start").json()["started"] is True

        active = _fresh_manager().get_room(rid)
        assert active is not None
        assert active.status == RoomStatus.ACTIVE
        assert active.started_at

        assert alice.post(f"{_BASE}/rooms/{rid}/end").json()["status"] == "ended"
        ended = _fresh_manager().get_room(rid)
        assert ended is not None
        assert ended.status == RoomStatus.ENDED
        assert ended.ended_at

    def test_evs_scores_survive_restart(self) -> None:
        _grant_biometric("gp3_host")
        host = _as("gp3_host")
        with host.websocket_connect(_ws_url("gp3_host")) as ws:
            ws.send_json({"action": "create", "display_name": "Hostess"})
            rid = ws.receive_json()["room_id"]
            ws.send_json({"action": "evs_update", "evs_score": 80.0})
            echoed = ws.receive_json()
            assert (echoed["evs_score"], echoed["group_avg"]) == (80.0, None)

        room = _fresh_manager().get_room(rid)
        assert room is not None
        assert room.participants[0].evs_score == 80.0
        assert host.get(f"{_BASE}/rooms/{rid}").json()["participants"][0]["evs_score"] == 80.0

    def test_evs_needs_the_biometric_choice_and_withdrawal_clears_it(self) -> None:
        """No choice, no score stored or sent; withdrawing clears it and keeps the seat."""
        host = _as("gp_evs_host")
        with host.websocket_connect(_ws_url("gp_evs_host")) as ws:
            ws.send_json({"action": "create", "display_name": "Hostess"})
            rid = ws.receive_json()["room_id"]
            ws.send_json({"action": "evs_update", "evs_score": 80.0})
            assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED
            room_before = _fresh_manager().get_room(rid)
            assert room_before is not None and room_before.participants[0].evs_score is None

            _grant_biometric("gp_evs_host")
            ws.send_json({"action": "evs_update", "evs_score": 80.0})
            assert ws.receive_json()["evs_score"] == 80.0

        withdrawn = host.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert withdrawn.json() == {"withdrawn": True}
        room = _fresh_manager().get_room(rid)
        assert room is not None
        assert [(p.user_id, p.evs_score) for p in room.participants] == [("gp_evs_host", None)]
        assert host.get(f"{_BASE}/rooms/{rid}/evs").json() == {"evs_avg": None}


@contextmanager
def _observe_publications(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, published: list[tuple[str, Any]]
) -> Iterator[TestClient]:
    """Listen on the real worker channels until the final ordered marker arrives."""
    with isolated_redis(tmp_path) as url, Redis.from_url(url, decode_responses=True) as broker:
        monkeypatch.setenv("FLUCTARA_REDIS_URL", url)
        app = create_app()
        app.dependency_overrides[get_db] = _override_get_db
        with broker.pubsub() as subscriber:
            subscriber.psubscribe(f"{backplane.CHANNEL}*")
            ready = subscriber.get_message(timeout=5.0)
            assert ready is not None and ready["type"] == "psubscribe"
            with TestClient(app) as sockets:
                assert backplane.active() is not None
                yield sockets
            marker = f"{backplane.CHANNEL}:test-finished"
            broker.publish(marker, "done")
            while True:
                message = subscriber.get_message(timeout=5.0)
                assert message is not None, "Redis publication marker missing"
                if message["channel"] == marker:
                    break
                envelope = json.loads(message["data"])
                if envelope["kind"] == "room_view":
                    assert message["channel"] == backplane.room_channel(envelope["target"])
                published.append((envelope["kind"], envelope["payload"]))


class TestResponseSharing:
    """A score reaches only whom its owner shares it with; the average needs three sharers."""

    def _join(self, ws: Any, rid: str, name: str) -> None:
        ws.send_json({"action": "join", "code": _code(rid), "display_name": name})
        assert ws.receive_json()["type"] == "joined"

    def _quiet(self, ws: Any) -> None:
        """Assert no message is pending: the next one is the answer to a ``status``."""
        ws.send_json({"action": "status"})
        reply = ws.receive_json()
        assert reply["type"] == "room_status", reply

    def test_each_member_receives_only_what_the_sender_shares(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """room → all; host → host; aggregate/none → only the sender, others the average."""
        clock = install_group_clock(monkeypatch)
        users = ("rs_host", "rs_room", "rs_hst", "rs_agg")
        for uid in users:
            _grant_biometric(uid)
        published: list[tuple[str, Any]] = []

        with (
            _observe_publications(tmp_path, monkeypatch, published) as sockets,
            sockets.websocket_connect(_ws_url(users[0])) as host,
            sockets.websocket_connect(_ws_url(users[1])) as room_ws,
            sockets.websocket_connect(_ws_url(users[2])) as hst,
            sockets.websocket_connect(_ws_url(users[3])) as agg,
        ):
            host.send_json({"action": "create", "display_name": "Host"})
            rid = host.receive_json()["room_id"]
            for ws, name in ((room_ws, "Room"), (hst, "Hst"), (agg, "Agg")):
                self._join(ws, rid, name)
            self._quiet(agg)
            for ws, joins in ((host, 3), (room_ws, 2), (hst, 1)):
                for _ in range(joins):
                    assert ws.receive_json()["type"] == "participant_joined"
            for ws, share in ((room_ws, "room"), (hst, "host"), (agg, "aggregate")):
                ws.send_json({"action": "share", "share": share})
                assert ws.receive_json() == {"type": "share_set", "share": share}

            # A status round trip proves all projected sends have finished before the next update.
            room_ws.send_json({"action": "evs_update", "evs_score": 30.0})
            for ws in (room_ws, host, hst, agg):
                got = ws.receive_json()
                assert (got["type"], got["user_id"], got["evs_score"]) == (
                    "evs_update",
                    "rs_room",
                    30.0,
                )
                assert got["group_avg"] is None
                if ws is room_ws:
                    self._quiet(room_ws)

            hst.send_json({"action": "evs_update", "evs_score": 60.0})
            assert hst.receive_json()["evs_score"] == 60.0
            self._quiet(hst)
            assert host.receive_json()["evs_score"] == 60.0
            for ws in (room_ws, agg, host):
                self._quiet(ws)

            agg.send_json({"action": "evs_update", "evs_score": 90.0})
            # Three sharers now, but the set formed in this tick: no band before a whole tick
            # passed, and nobody else is told of the update.
            echoed = agg.receive_json()
            assert (echoed["evs_score"], echoed["group_avg"]) == (90.0, None)
            self._quiet(agg)
            for ws in (host, hst, room_ws):
                self._quiet(ws)

            clock.advance_ticks(2)
            # The host's status read releases the band first; agg's score still announces it.
            self._quiet(host)
            agg.send_json({"action": "evs_update", "evs_score": 90.0})
            # Released: room 30 (seen by all), host-only 60, aggregate 90 → 60. Exactly one of
            # them hidden from a viewer would be readable by subtraction, so only rs_room (two
            # hidden) gets the band.
            assert agg.receive_json()["group_avg"] is None
            self._quiet(agg)
            for ws in (host, hst):
                self._quiet(ws)
            assert room_ws.receive_json() == {"type": "group_update", "group_avg": 60.0}
            # Within the same tick a further score moves no band, so nobody else hears of it.
            agg.send_json({"action": "evs_update", "evs_score": 85.0})
            assert agg.receive_json()["evs_score"] == 85.0
            self._quiet(agg)
            self._quiet(room_ws)

            host.send_json({"action": "status"})
            rows = {r["user_id"]: r["evs_score"] for r in host.receive_json()["participants"]}
            assert rows == {"rs_host": None, "rs_room": 30.0, "rs_hst": 60.0, "rs_agg": None}

        room_views = [payload for kind, payload in published if kind == "room_view"]
        assert room_views and all(
            set(p) <= {"event", "sender_id", "band_changed"} for p in room_views
        )
        assert all(kind != "room" or "evs_score" not in payload for kind, payload in published)

    def test_scores_are_checked_and_the_rest_average_is_the_released_band(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A score is a number from 0 to 100; ``…/evs`` gives the band, released on the read."""
        clock = install_group_clock(monkeypatch)
        host = _as("rb_host")
        rid = host.post(f"{_BASE}/rooms", json={}).json()["room_id"]
        refused = {"type": "error", "msg": "evs_score must be a number from 0 to 100"}
        for uid, score in (("rb_a", 61.0), ("rb_b", 62.0), ("rb_c", 64.0)):
            _grant_biometric(uid)
            with _as(uid).websocket_connect(_ws_url(uid)) as ws:
                self._join(ws, rid, uid)
                for bad in (True, -1, 100.5, "50", float("nan"), float("inf")):
                    ws.send_json({"action": "evs_update", "evs_score": bad})
                    assert ws.receive_json() == refused
                own = _as(uid).get(f"{_BASE}/rooms/{rid}").json()["participants"]
                assert [row["evs_score"] for row in own if row["user_id"] == uid] == [None]
                ws.send_json({"action": "share", "share": "aggregate"})
                assert ws.receive_json()["type"] == "share_set"
                ws.send_json({"action": "evs_update", "evs_score": score})
                assert ws.receive_json()["evs_score"] == score
        assert host.get(f"{_BASE}/rooms/{rid}/evs").json() == {"evs_avg": None}
        clock.advance_ticks(1)
        assert host.get(f"{_BASE}/rooms/{rid}/evs").json() == {"evs_avg": None}
        clock.advance_ticks(1)
        # 61, 62 and 64 average 62.33: released as the 60 band, never the exact value.
        assert host.get(f"{_BASE}/rooms/{rid}/evs").json() == {"evs_avg": 60.0}
        assert _as("rb_a").get(f"{_BASE}/rooms/{rid}/evs").json() == {"evs_avg": 60.0}
        assert "release" not in host.get(f"{_BASE}/rooms/{rid}").json()

    def test_feelings_go_where_their_scope_says_without_the_biometric_choice(self) -> None:
        """Self-report over the socket: its own scope, validated, and refused after the end."""
        with (
            _as("fs_host").websocket_connect(_ws_url("fs_host")) as host,
            _as("fs_ann").websocket_connect(_ws_url("fs_ann")) as ann,
        ):
            host.send_json({"action": "create", "display_name": "Host"})
            rid = host.receive_json()["room_id"]
            self._join(ann, rid, "Ann")
            self._quiet(ann)
            assert host.receive_json()["type"] == "participant_joined"
            ann.send_json({"action": "self_report_share", "share": "everyone"})
            assert "share must be one of" in ann.receive_json()["msg"]
            ann.send_json({"action": "self_report_share", "share": "host"})
            assert ann.receive_json() == {"type": "self_report_share_set", "share": "host"}
            for bad in ({}, {"calm": 9}, {"calm": True}, {"alert": "3"}):
                ann.send_json({"action": "feeling", **bad})
                assert ann.receive_json()["type"] == "error"
            ann.send_json({"action": "feeling", "calm": 4})
            mine = {
                "type": "feeling_update",
                "user_id": "fs_ann",
                "calm": 4,
                "alert": None,
                "group_calm": None,
                "group_alert": None,
            }
            assert ann.receive_json() == mine
            self._quiet(ann)
            assert host.receive_json() == mine
            host.send_json({"action": "status"})
            status = host.receive_json()
            assert (status["group_calm"], status["group_alert"]) == (None, None)
            assert status["group_sync"] is None
            rows = {r["user_id"]: (r["calm"], r["note"]) for r in status["participants"]}
            assert rows == {"fs_host": (None, None), "fs_ann": (4, None)}

            host.send_json({"action": "end"})
            assert host.receive_json()["type"] == "session_ended"
            self._quiet(host)
            assert ann.receive_json()["type"] == "session_ended"
            ann.send_json({"action": "feeling", "alert": 2})
            assert ann.receive_json() == {"type": "error", "msg": "the room has ended"}

    def test_a_note_alone_tells_no_socket_that_it_was_written(self) -> None:
        """A room-shared member's note-only check-in pushes nothing to the others."""
        with (
            _as("nb_host").websocket_connect(_ws_url("nb_host")) as host,
            _as("nb_r").websocket_connect(_ws_url("nb_r")) as room_ws,
            _as("nb_b").websocket_connect(_ws_url("nb_b")) as other,
        ):
            host.send_json({"action": "create", "display_name": "Host"})
            rid = host.receive_json()["room_id"]
            for ws, name in ((room_ws, "R"), (other, "B")):
                self._join(ws, rid, name)
                self._quiet(ws)
            for ws, joins in ((host, 2), (room_ws, 1)):
                for _ in range(joins):
                    assert ws.receive_json()["type"] == "participant_joined"
            room_ws.send_json({"action": "self_report_share", "share": "room"})
            assert room_ws.receive_json()["type"] == "self_report_share_set"
            room_ws.send_json({"action": "feeling", "calm": 4})
            assert room_ws.receive_json()["type"] == "feeling_update"
            self._quiet(room_ws)
            for ws in (host, other):
                assert ws.receive_json()["type"] == "feeling_update"
            host.send_json({"action": "start", "lead_seconds": 2})
            assert host.receive_json()["type"] == "session_started"
            self._quiet(host)
            for ws in (room_ws, other):
                assert ws.receive_json()["type"] == "session_started"
            checkin = f"{_BASE}/rooms/{rid}/checkin"
            note_only = _as("nb_r").post(checkin, json={"note": "host only reflection"})
            assert note_only.json() == {"checked_in": True}
            for ws in (host, room_ws, other):
                self._quiet(ws)

    def test_a_check_in_over_rest_is_checked_and_its_note_reaches_only_the_host(self) -> None:
        host, ann, eve = _as("ci_host"), _as("ci_ann"), _as("ci_eve")
        created = host.post(f"{_BASE}/rooms", json={}).json()
        rid = created["room_id"]
        joined = ann.post(
            f"{_BASE}/rooms/join", json={"code": created["join_code"], "display_name": "A"}
        )
        assert joined.json()["room_id"] == rid
        checkin = f"{_BASE}/rooms/{rid}/checkin"
        assert eve.post(checkin, json={"calm": 3}).json() == {"error": "Room not found"}
        assert ann.post(checkin, json={"calm": 3}).json() == {"checked_in": False}
        assert host.post(f"{_BASE}/rooms/{rid}/start", json={"lead_seconds": 2}).json()["started"]
        for bad in (
            {"calm": True},
            {"calm": "3"},
            {"calm": 3.0},
            {"alert": 6},
            {"note": "x" * 2001},
        ):
            assert ann.post(checkin, json=bad).status_code == 422
        for bad in ({}, {"note": " " + "x" * 281}):
            refused = ann.post(checkin, json=bad)
            assert refused.status_code == 422
        scope = f"{_BASE}/rooms/{rid}/self-report-share"
        assert eve.post(scope, json={"share": "host"}).json() == {"error": "Room not found"}
        assert ann.post(scope, json={"share": "host"}).json() == {"self_report_share": "host"}
        assert ann.post(checkin, json={"calm": 4, "note": "  tired  "}).json() == {
            "checked_in": True
        }
        seen = {r["user_id"]: r for r in host.get(f"{_BASE}/rooms/{rid}").json()["participants"]}
        assert (seen["ci_ann"]["calm"], seen["ci_ann"]["note"]) == (4, "tired")
        own = ann.get(f"{_BASE}/rooms/{rid}").json()["participants"]
        assert [(r["note"], r["self_report_share"]) for r in own] == [("tired", "host")]
        host.post(f"{_BASE}/rooms/{rid}/end")
        assert ann.post(checkin, json={"alert": 2}).json() == {"checked_in": True}

    def test_the_host_reads_each_response_as_shared_with_the_host_and_the_bands(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``…/responses``: the host only; values as shared with the host; released bands."""
        clock = install_group_clock(monkeypatch)
        host = _as("hr_host")
        created = host.post(f"{_BASE}/rooms", json={}).json()
        rid = created["room_id"]
        members = (
            ("hr_a", "room", "host", 60.0, 4),
            ("hr_b", "aggregate", "room", 70.0, 2),
            ("hr_c", "aggregate", "aggregate", 80.0, 5),
        )
        for uid, share, report_share, score, calm in members:
            _grant_biometric(uid)
            with _as(uid).websocket_connect(_ws_url(uid)) as ws:
                self._join(ws, rid, uid)
                ws.send_json({"action": "share", "share": share})
                assert ws.receive_json()["type"] == "share_set"
                ws.send_json({"action": "self_report_share", "share": report_share})
                assert ws.receive_json()["type"] == "self_report_share_set"
                ws.send_json({"action": "evs_update", "evs_score": score})
                assert ws.receive_json()["evs_score"] == score
                ws.send_json({"action": "feeling", "calm": calm})
                assert ws.receive_json()["type"] == "feeling_update"
        assert host.post(f"{_BASE}/rooms/{rid}/start", json={"lead_seconds": 2}).json()["started"]
        note = _as("hr_a").post(f"{_BASE}/rooms/{rid}/checkin", json={"note": "for the host"})
        assert note.json() == {"checked_in": True}
        url = f"{_BASE}/rooms/{rid}/responses"

        forming = host.get(url).json()
        assert (forming["status"], forming["group_avg"], forming["group_calm"]) == (
            "active",
            None,
            None,
        )
        rows = {
            r["user_id"]: (r["evs_score"], r["calm"], r["note"]) for r in forming["participants"]
        }
        assert rows == {
            "hr_a": (60.0, 4, "for the host"),
            "hr_b": (None, 2, None),
            "hr_c": (None, None, None),
        }
        assert forming["starts_at_ms"] is not None
        clock.advance_ticks(2)
        released = host.get(url).json()
        # Score: only hr_a's is the host's to see, two hidden → the 70 band. Calm: hr_c's alone
        # is hidden from the host, so its band is withheld.
        assert (released["group_avg"], released["group_calm"], released["group_alert"]) == (
            70.0,
            None,
            None,
        )
        # One tick of scores is far from the six a synchrony index needs.
        assert released["group_sync"] is None
        not_found = {"error": "Room not found"}
        assert _as("hr_a").get(url).json() == not_found
        assert _as("hr_stranger").get(url).json() == not_found
        assert host.get(f"{_BASE}/rooms/nope/responses").json() == not_found

    def test_a_synchrony_band_is_announced_over_the_sockets(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Eight ticks of scores from three sharers: the host's socket gets ``group_sync``."""
        clock = install_group_clock(monkeypatch)
        users = ("sy_a", "sy_b", "sy_c")
        for uid in users:
            _grant_biometric(uid)

        def drain(ws: Any) -> list[dict[str, Any]]:
            """Read everything queued for ``ws`` up to the answer to a ``status``."""
            ws.send_json({"action": "status"})
            frames = []
            while (frame := ws.receive_json())["type"] != "room_status":
                frames.append(frame)
            return frames

        with (
            _as("sy_host").websocket_connect(_ws_url("sy_host")) as host,
            _as(users[0]).websocket_connect(_ws_url(users[0])) as a,
            _as(users[1]).websocket_connect(_ws_url(users[1])) as b,
            _as(users[2]).websocket_connect(_ws_url(users[2])) as c,
        ):
            host.send_json({"action": "create", "display_name": "Host"})
            rid = host.receive_json()["room_id"]
            for ws, name in ((a, "A"), (b, "B"), (c, "C")):
                self._join(ws, rid, name)
                ws.send_json({"action": "share", "share": "aggregate"})
                assert ws.receive_json()["type"] == "share_set"
            heard: list[dict[str, Any]] = []
            for k in range(8):
                step = k * (1 + k % 2)
                for ws, score in ((a, 50.0 + step), (b, 60.0 + step), (c, 90.0 - step)):
                    ws.send_json({"action": "evs_update", "evs_score": score})
                    drain(ws)
                heard.extend(drain(host))
                clock.advance_ticks(1)
            syncs = [frame for frame in heard if frame["type"] == "group_sync"]
            # a and b rise together, c falls: (1 − 1 − 1) / 3 → −0.3, announced once.
            assert syncs == [{"type": "group_sync", "group_sync": -0.3}]

    def test_sharing_needs_the_choice_and_withdrawal_resets_it(self) -> None:
        """Only ``none`` is free; a withdrawal clears the score and the scope."""
        member = _as("rs_member")
        with member.websocket_connect(_ws_url("rs_member")) as ws:
            ws.send_json({"action": "create", "display_name": "Solo"})
            rid = ws.receive_json()["room_id"]
            ws.send_json({"action": "share", "share": "room"})
            assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED
            ws.send_json({"action": "share", "share": "everyone"})
            assert "share must be one of" in ws.receive_json()["msg"]
            ws.send_json({"action": "share", "share": "none"})
            assert ws.receive_json() == {"type": "share_set", "share": "none"}
        assert member.post(f"{_BASE}/rooms/{rid}/share", json={"share": "host"}).status_code == 403
        _grant_biometric("rs_member")
        assert member.post(f"{_BASE}/rooms/{rid}/share", json={"share": "host"}).json() == {
            "share": "host"
        }
        assert member.post(f"{_BASE}/rooms/{rid}/share", json={"share": "all"}).status_code == 422
        stranger = _as("rs_stranger")
        assert stranger.post(f"{_BASE}/rooms/{rid}/share", json={"share": "none"}).json() == {
            "error": "Room not found"
        }
        member.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert member.get(f"{_BASE}/rooms/{rid}").json()["participants"][0]["share"] == "none"
        with member.websocket_connect(_ws_url("rs_member")) as ws:
            ws.send_json({"action": "join", "room_id": rid, "display_name": "Solo"})
            assert ws.receive_json()["type"] == "joined"
            ws.send_json({"action": "share", "share": "room"})
            refused_share = ws.receive_json()
            assert refused_share == biometric_choice_required_frame("withdrawn")
            assert refused_share["reason"] == "withdrawn"
            ws.send_json({"action": "evs_update", "evs_score": 55.0})
            refused_evs = ws.receive_json()
            assert refused_evs == biometric_choice_required_frame("withdrawn")
            assert refused_evs["reason"] == "withdrawn"


class TestEndAndLeave:
    """Only the host ends; members leave; the host leaving ends the room for everyone."""

    def _quiet(self, ws: Any) -> None:
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] in {"room_status", "error"}

    def test_members_leave_and_only_the_host_ends(self) -> None:
        """A member cannot end; a leave is announced; the host leaving ends it for the rest."""
        with (
            _as("el_host").websocket_connect(_ws_url("el_host")) as host,
            _as("el_bob").websocket_connect(_ws_url("el_bob")) as bob,
            _as("el_eve").websocket_connect(_ws_url("el_eve")) as eve,
        ):
            host.send_json({"action": "create", "display_name": "Host"})
            rid = host.receive_json()["room_id"]
            for ws, name in ((bob, "Bob"), (eve, "Eve")):
                ws.send_json({"action": "join", "code": _code(rid), "display_name": name})
                assert ws.receive_json()["type"] == "joined"
                self._quiet(ws)
            for ws, joins in ((host, 2), (bob, 1)):
                for _ in range(joins):
                    assert ws.receive_json()["type"] == "participant_joined"

            bob.send_json({"action": "end"})
            assert bob.receive_json() == {
                "type": "error",
                "msg": "only the host can end the room; leave instead",
            }
            eve.send_json({"action": "leave"})
            assert eve.receive_json() == {"type": "left", "room_id": rid}
            self._quiet(eve)
            for ws in (host, bob):
                assert ws.receive_json() == {
                    "type": "participant_left",
                    "user_id": "el_eve",
                    "left": True,
                }
            eve.send_json({"action": "leave"})
            assert eve.receive_json() == {"type": "error", "msg": "not in a room"}

            host.send_json({"action": "leave"})
            assert host.receive_json() == {"type": "left", "room_id": rid}
            self._quiet(host)
            assert bob.receive_json() == {
                "type": "session_ended",
                "room_id": rid,
                "group_avg": None,
                "reason": "host_left",
            }
        room = _fresh_manager().get_room(rid)
        assert room is not None and room.status == RoomStatus.ENDED
        assert [p.user_id for p in room.participants] == ["el_bob"]

    def test_rest_end_and_leave_reach_the_sockets(self) -> None:
        """A leave and an end over REST are announced to the connected sockets."""
        host = _as("rl_host")
        with _as("rl_bob").websocket_connect(_ws_url("rl_bob")) as bob:
            rid = host.post(f"{_BASE}/rooms", json={}).json()["room_id"]
            bob.send_json({"action": "join", "code": _code(rid), "display_name": "Bob"})
            assert bob.receive_json()["type"] == "joined"
            carol = _as("rl_carol")
            carol.post(f"{_BASE}/rooms/join", json={"code": _code(rid), "display_name": "Carol"})
            assert carol.post(f"{_BASE}/rooms/{rid}/leave").json() == {
                "left": True,
                "status": "waiting",
            }
            assert bob.receive_json() == {
                "type": "participant_left",
                "user_id": "rl_carol",
                "left": True,
            }
            assert host.post(f"{_BASE}/rooms/{rid}/end").json()["status"] == "ended"
            assert bob.receive_json() == {
                "type": "session_ended",
                "room_id": rid,
                "group_avg": None,
            }
        assert carol.post(f"{_BASE}/rooms/{rid}/end").json() == {"error": "Room not found"}

    def test_a_member_who_left_over_rest_is_out_of_the_room_on_the_socket(self) -> None:
        """No status, no chat, nothing delivered, and no second leave on disconnect."""
        with _as("xr_host").websocket_connect(_ws_url("xr_host")) as host:
            host.send_json({"action": "create", "display_name": "Host"})
            rid = host.receive_json()["room_id"]
            with _as("xr_bob").websocket_connect(_ws_url("xr_bob")) as bob:
                bob.send_json({"action": "join", "code": _code(rid), "display_name": "Bob"})
                assert bob.receive_json()["type"] == "joined"
                self._quiet(bob)
                assert host.receive_json()["type"] == "participant_joined"
                left = _as("xr_bob").post(f"{_BASE}/rooms/{rid}/leave").json()
                assert left == {"left": True, "status": "waiting"}
                assert host.receive_json() == {
                    "type": "participant_left",
                    "user_id": "xr_bob",
                    "left": True,
                }
                for action in ({"action": "status"}, {"action": "chat", "text": "still here"}):
                    bob.send_json(action)
                    assert bob.receive_json() == {"type": "error", "msg": "not in a room"}
                host.send_json({"action": "chat", "text": "only for members"})
                assert host.receive_json()["type"] == "chat"
            with _as("xr_carol").websocket_connect(_ws_url("xr_carol")) as carol:
                carol.send_json({"action": "join", "code": _code(rid), "display_name": "Carol"})
                assert carol.receive_json()["type"] == "joined"
                self._quiet(carol)
                assert host.receive_json()["type"] == "participant_joined"
                _as("xr_carol").post(f"{_BASE}/rooms/{rid}/leave")
                assert host.receive_json()["left"] is True
            # Carol's socket closed without another message: no second, presence-only frame.
            host.send_json({"action": "status"})
            assert host.receive_json()["type"] == "room_status"

    def test_the_host_leaving_after_an_end_does_not_end_it_again(self) -> None:
        """An ended room is not ended a second time by its host's leave."""
        with _as("ae_host").websocket_connect(_ws_url("ae_host")) as host:
            host.send_json({"action": "create", "display_name": "Host"})
            rid = host.receive_json()["room_id"]
            with _as("ae_bob").websocket_connect(_ws_url("ae_bob")) as bob:
                bob.send_json({"action": "join", "code": _code(rid), "display_name": "Bob"})
                assert bob.receive_json()["type"] == "joined"
                self._quiet(bob)
                assert host.receive_json()["type"] == "participant_joined"
                assert _as("ae_host").post(f"{_BASE}/rooms/{rid}/end").json()["status"] == "ended"
                assert bob.receive_json()["type"] == "session_ended"
                assert host.receive_json()["type"] == "session_ended"
                host.send_json({"action": "leave"})
                assert host.receive_json() == {"type": "left", "room_id": rid}
                self._quiet(host)
                assert bob.receive_json() == {
                    "type": "participant_left",
                    "user_id": "ae_host",
                    "left": True,
                }
        rest_host = _as("ae2_host")
        rid2 = rest_host.post(f"{_BASE}/rooms", json={}).json()["room_id"]
        rest_host.post(f"{_BASE}/rooms/{rid2}/end")
        assert rest_host.post(f"{_BASE}/rooms/{rid2}/leave").json() == {"error": "Room not found"}

    def test_a_purged_room_cannot_be_left(self) -> None:
        """Leaving a room deleted underneath answers not found."""
        with _as("pl_host").websocket_connect(_ws_url("pl_host")) as ws:
            ws.send_json({"action": "create"})
            rid = ws.receive_json()["room_id"]
            _purge_room(rid)
            ws.send_json({"action": "leave"})
            assert ws.receive_json() == {"type": "error", "msg": "room not found"}

    @pytest.mark.parametrize("size", [1, 11, "4", True])
    def test_socket_create_refuses_a_capacity_outside_two_to_ten(self, size: Any) -> None:
        """Only an integer from 2 to 10 is a capacity on the socket."""
        with _as("cap_host").websocket_connect(_ws_url("cap_host")) as ws:
            ws.send_json({"action": "create", "max_participants": size})
            assert ws.receive_json() == {
                "type": "error",
                "msg": "max_participants must be 2 to 10",
            }


class TestJoinCodeAndPause:
    """Codes join over socket and REST; the host pauses and resumes; members are told."""

    def test_socket_join_by_code_and_host_pause(self) -> None:
        """A lower-case code joins; a wrong one does not; pause and resume reach both sockets."""

        def settle(ws: Any) -> None:
            """A status round trip: the server has finished the sender's last action."""
            ws.send_json({"action": "status"})
            assert ws.receive_json()["type"] == "room_status"

        with (
            _as("jc_host").websocket_connect(_ws_url("jc_host")) as host,
            _as("jc_guest").websocket_connect(_ws_url("jc_guest")) as guest,
        ):
            host.send_json({"action": "create", "display_name": "Host"})
            created = host.receive_json()
            code = created["join_code"]
            wrong = "ZZZZZZ" if code != "ZZZZZZ" else "YYYYYY"
            with _as("jc_locked").websocket_connect(_ws_url("jc_locked")) as locked:
                for _ in range(JOIN_FAILURE_LIMIT):
                    locked.send_json({"action": "join", "code": wrong, "display_name": "L"})
                    assert locked.receive_json() == {"type": "error", "msg": "cannot join room"}
                locked.send_json({"action": "join", "code": code.lower(), "display_name": "L"})
                assert locked.receive_json() == {
                    "type": "error",
                    "msg": "too many attempts; try later",
                }

            # The exhausted account stays locked across transports. Another account may join.
            refused = _as("jc_locked").post(
                f"{_BASE}/rooms/join", json={"code": code, "display_name": "L"}
            )
            assert refused.status_code == 429
            guest.send_json({"action": "join", "code": wrong, "display_name": "G"})
            assert guest.receive_json() == {"type": "error", "msg": "cannot join room"}
            guest.send_json({"action": "join", "code": code.lower(), "display_name": "G"})
            joined = guest.receive_json()
            assert (joined["type"], joined["room_id"]) == ("joined", created["room_id"])
            assert joined["starts_at_ms"] is None and joined["server_ms"] > 0
            settle(guest)
            assert host.receive_json()["type"] == "participant_joined"

            guest.send_json({"action": "pause"})
            assert guest.receive_json() == {
                "type": "error",
                "msg": "only the host can pause a running room",
            }
            host.send_json({"action": "start"})
            assert host.receive_json()["type"] == "session_started"
            settle(host)
            assert guest.receive_json()["type"] == "session_started"
            host.send_json({"action": "pause"})
            for ws in (host, guest):
                got = ws.receive_json()
                assert got["type"] == "session_paused" and got["position_ms"] >= 0
                if ws is host:
                    settle(host)
            host.send_json({"action": "resume"})
            for ws in (host, guest):
                got = ws.receive_json()
                assert got["type"] == "session_resumed" and got["paused_ms"] >= 0
                if ws is host:
                    settle(host)
            guest.send_json({"action": "resume"})
            assert guest.receive_json()["msg"] == "only the host can resume a paused room"
            guest.send_json({"action": "status"})
            status = guest.receive_json()
            assert status["status"] == "active" and status["position_ms"] >= 0
            assert "join_code" not in str(status)

    def test_rest_join_by_code_pause_and_resume(self) -> None:
        """REST joins by code, refuses with 429 at the limit, and pauses for the host only."""
        host, guest = _as("rjc_host"), _as("rjc_guest")
        created = host.post(f"{_BASE}/rooms", json={}).json()
        code, rid = created["join_code"], created["room_id"]
        assert guest.get(f"{_BASE}/rooms/{rid}").json() == {"error": "Room not found"}
        joined = guest.post(f"{_BASE}/rooms/join", json={"code": code.lower(), "display_name": "G"})
        assert joined.json()["room_id"] == rid and "join_code" not in joined.json()
        stranger = _as("rjc_stranger")
        wrong = "QQQQQQ" if code != "QQQQQQ" else "ZZZZZZ"
        for _ in range(JOIN_FAILURE_LIMIT):
            miss = stranger.post(f"{_BASE}/rooms/join", json={"code": wrong, "display_name": "S"})
            assert miss.json() == {"error": "Room not found"}
        locked = stranger.post(f"{_BASE}/rooms/join", json={"code": code, "display_name": "S"})
        assert locked.status_code == 429

        started = host.post(f"{_BASE}/rooms/{rid}/start").json()
        assert started["started"] is True and started["countdown_ms"] > 0
        assert guest.post(f"{_BASE}/rooms/{rid}/pause").json() == {"error": "Room not found"}
        paused = host.post(f"{_BASE}/rooms/{rid}/pause").json()
        assert paused["status"] == "paused" and paused["join_code"] == code
        assert host.post(f"{_BASE}/rooms/{rid}/resume").json()["status"] == "active"
        assert host.post(f"{_BASE}/rooms/{rid}/resume").json() == {"error": "Room not found"}


class TestSynchronisedStart:
    """Clock offset by ping; the start lies ahead and reaches everyone; late joiners catch up."""

    def test_ping_pong_and_a_socket_start_with_a_lead(self) -> None:
        """``pong`` echoes ``t0``; ``session_started`` carries the moment playback begins."""
        with (
            TestClient(_app) as sockets,
            sockets.websocket_connect(_ws_url("ss_host")) as host,
            sockets.websocket_connect(_ws_url("ss_bob")) as bob,
        ):
            for t0, echoed in ((12345, 12345), ("x", None), (True, None), (float("inf"), None)):
                bob.send_json({"action": "ping", "t0": t0})
                pong = bob.receive_json()
                assert pong["type"] == "pong" and pong["t0"] == echoed and pong["server_ms"] > 0
            host.send_json({"action": "create", "display_name": "Host"})
            rid = host.receive_json()["room_id"]
            bob.send_json({"action": "join", "code": _code(rid), "display_name": "Bob"})
            assert bob.receive_json()["starts_at_ms"] is None
            bob.send_json({"action": "status"})
            assert bob.receive_json()["type"] == "room_status"
            assert host.receive_json()["type"] == "participant_joined"
            for lead in (1, 31, "5", True):
                host.send_json({"action": "start", "lead_seconds": lead})
                assert host.receive_json() == {
                    "type": "error",
                    "msg": "lead_seconds must be 2 to 30",
                }
            host.send_json({"action": "start", "lead_seconds": 3})
            started = host.receive_json()
            host.send_json({"action": "status"})
            status = host.receive_json()
            assert started["type"] == "session_started" and started["protocol_id"] is None
            assert 2_000 < started["starts_at_ms"] - started["server_ms"] <= 3_000
            assert status["starts_at_ms"] == started["starts_at_ms"]
            assert bob.receive_json()["starts_at_ms"] == started["starts_at_ms"]
            with sockets.websocket_connect(_ws_url("ss_late")) as late:
                late.send_json({"action": "join", "code": _code(rid), "display_name": "Late"})
                joined = late.receive_json()
                assert joined["starts_at_ms"] == started["starts_at_ms"]
                assert joined["position_ms"] == 0 and joined["countdown_ms"] > 0
                assert joined["status"] == "active" and joined["paused_at_ms"] is None
                assert host.receive_json()["type"] == "participant_joined"
                # Let the application handle the disconnect before TestClient cancels its task.
                late.close()
                assert host.receive_json() == {"type": "participant_left", "user_id": "ss_late"}
            host.send_json({"action": "pause"})
            paused = host.receive_json()
            assert paused["type"] == "session_paused" and paused["paused_at_ms"] is not None
            with sockets.websocket_connect(_ws_url("ss_later")) as later:
                later.send_json({"action": "join", "code": _code(rid), "display_name": "Later"})
                joined = later.receive_json()
                assert joined["status"] == "paused" and joined["paused_at_ms"] is not None

    def test_rest_start_with_a_lead_reaches_the_sockets(self) -> None:
        host = _as("rs2_host")
        rid = host.post(f"{_BASE}/rooms", json={}).json()["room_id"]
        with _as("rs2_bob").websocket_connect(_ws_url("rs2_bob")) as bob:
            bob.send_json({"action": "join", "code": _code(rid), "display_name": "Bob"})
            assert bob.receive_json()["type"] == "joined"
            too_far = host.post(f"{_BASE}/rooms/{rid}/start", json={"lead_seconds": 31})
            assert too_far.status_code == 422
            started = host.post(f"{_BASE}/rooms/{rid}/start", json={"lead_seconds": 10}).json()
            assert started["started"] is True and 9_000 < started["countdown_ms"] <= 10_000
            told = bob.receive_json()
            assert (
                told["type"] == "session_started"
                and told["starts_at_ms"] == started["starts_at_ms"]
            )
        assert host.post(f"{_BASE}/rooms/{rid}/start").json() == {"started": False}


class TestHostAdapt:
    """The host changes protocol or intensity for everyone, over the socket and REST."""

    def _quiet(self, ws: Any) -> None:
        """Assert no message is pending: the next one is the answer to a ``status``."""
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == "room_status"

    def test_the_host_adapts_over_the_socket_and_everyone_hears_it(self) -> None:
        with (
            _as("ad_host").websocket_connect(_ws_url("ad_host")) as host,
            _as("ad_guest").websocket_connect(_ws_url("ad_guest")) as guest,
        ):
            host.send_json({"action": "adapt", "intensity": 1.2})
            assert host.receive_json() == {"type": "error", "msg": "not in a room"}
            host.send_json({"action": "create", "protocol_id": "calm", "display_name": "Host"})
            rid = host.receive_json()["room_id"]
            guest.send_json({"action": "join", "code": _code(rid), "display_name": "Guest"})
            joined = guest.receive_json()
            assert (joined["protocol_id"], joined["intensity"]) == ("calm", 1.0)
            self._quiet(guest)
            assert host.receive_json()["type"] == "participant_joined"
            host.send_json({"action": "adapt", "intensity": 1.2})
            assert host.receive_json()["msg"] == "only the host can adapt a running room"
            host.send_json({"action": "start", "lead_seconds": 2})
            assert host.receive_json()["type"] == "session_started"
            for bad in ({"intensity": 3}, {"lead_seconds": 2.5, "intensity": 1.1}, {}):
                host.send_json({"action": "adapt", **bad})
                assert host.receive_json()["type"] == "error"
            guest.send_json({"action": "adapt", "intensity": 0.7})
            assert guest.receive_json()["type"] == "session_started"
            assert guest.receive_json()["msg"] == "only the host can adapt a running room"
            host.send_json({"action": "adapt", "protocol_id": "focus", "intensity": 0.9})
            told = host.receive_json()
            assert told["type"] == "session_adapted"
            assert (told["protocol_id"], told["intensity"], told["position_ms"]) == (
                "focus",
                0.9,
                0,
            )
            self._quiet(host)
            assert guest.receive_json() == told
            guest.send_json({"action": "status"})
            status = guest.receive_json()
            assert (status["protocol_id"], status["intensity"]) == ("focus", 0.9)

    def test_the_rest_twin_refuses_bad_bodies_and_strangers(self) -> None:
        host, guest = _as("ar_host"), _as("ar_guest")
        created = host.post(f"{_BASE}/rooms", json={"protocol_id": "calm"}).json()
        rid = created["room_id"]
        guest.post(f"{_BASE}/rooms/join", json={"code": created["join_code"], "display_name": "G"})
        url = f"{_BASE}/rooms/{rid}/adapt"
        assert host.post(url, json={"intensity": 1.1}).json() == {"adapted": False}
        host.post(f"{_BASE}/rooms/{rid}/start", json={"lead_seconds": 2})
        for bad in ({}, {"intensity": True}, {"intensity": 1.6}, {"protocol_id": ""}):
            assert host.post(url, json=bad).status_code == 422
        assert guest.post(url, json={"intensity": 1.1}).json() == {"adapted": False}
        adapted = host.post(url, json={"intensity": 1.1}).json()
        assert (adapted["adapted"], adapted["protocol_id"], adapted["intensity"]) == (
            True,
            "calm",
            1.1,
        )
        assert host.get(f"{_BASE}/rooms/{rid}").json()["intensity"] == 1.1


class TestHistoryAndDeletion:
    """Ended rooms are listed to their members until the host deletes them."""

    def test_history_then_the_host_deletes_and_a_connected_member_is_told(self) -> None:
        host, guest = _as("hd_host"), _as("hd_guest")
        created = host.post(f"{_BASE}/rooms", json={"protocol_id": "calm"}).json()
        rid = created["room_id"]
        guest.post(f"{_BASE}/rooms/join", json={"code": created["join_code"], "display_name": "G"})
        host.post(f"{_BASE}/rooms/{rid}/start", json={"lead_seconds": 2})
        guest.post(f"{_BASE}/rooms/{rid}/checkin", json={"calm": 3, "note": "felt calm"})
        assert host.get(f"{_BASE}/history").json() == {"rooms": []}
        assert host.delete(f"{_BASE}/rooms/{rid}").json() == {"deleted": False}
        host.post(f"{_BASE}/rooms/{rid}/end")
        mine = guest.get(f"{_BASE}/history").json()["rooms"]
        assert [(r["room_id"], r["members"], r["seat"]["note"]) for r in mine] == [
            (rid, 1, "felt calm")
        ]
        theirs = host.get(f"{_BASE}/history").json()["rooms"]
        assert theirs[0]["seat"] is None and "felt calm" not in str(theirs)
        assert guest.delete(f"{_BASE}/rooms/{rid}").json() == {"deleted": False}
        with _as("hd_guest").websocket_connect(_ws_url("hd_guest")) as ws:
            ws.send_json({"action": "join", "room_id": rid, "display_name": "G"})
            assert ws.receive_json() == {"type": "error", "msg": "cannot join room"}
        assert host.delete(f"{_BASE}/rooms/{rid}").json() == {"deleted": True}
        assert guest.get(f"{_BASE}/history").json() == {"rooms": []}
        assert host.get(f"{_BASE}/rooms/{rid}").json() == {"error": "Room not found"}

    def test_the_host_deletes_over_the_socket_once_the_room_is_waiting_or_ended(self) -> None:
        """The socket ``delete``: host only, never a running room; members are told."""
        refused = {"type": "error", "msg": "only the host can delete a waiting or ended room"}
        with (
            _as("sd_host").websocket_connect(_ws_url("sd_host")) as host,
            _as("sd_guest").websocket_connect(_ws_url("sd_guest")) as guest,
        ):
            host.send_json({"action": "delete"})
            assert host.receive_json() == {"type": "error", "msg": "not in a room"}
            host.send_json({"action": "create", "display_name": "Host"})
            rid = host.receive_json()["room_id"]
            guest.send_json({"action": "join", "code": _code(rid), "display_name": "G"})
            assert guest.receive_json()["type"] == "joined"
            guest.send_json({"action": "delete"})
            assert guest.receive_json() == refused
            assert host.receive_json()["type"] == "participant_joined"
            host.send_json({"action": "start", "lead_seconds": 2})
            assert host.receive_json()["type"] == "session_started"
            host.send_json({"action": "delete"})
            assert host.receive_json() == refused
            host.send_json({"action": "end"})
            assert host.receive_json()["type"] == "session_ended"
            host.send_json({"action": "delete"})
            assert host.receive_json() == {"type": "room_deleted", "room_id": rid}
            host.send_json({"action": "status"})
            assert host.receive_json() == {"type": "error", "msg": "not in a room"}
            frames = [guest.receive_json()["type"] for _ in range(3)]
            assert frames == ["session_started", "session_ended", "room_deleted"]
        assert _as("sd_host").get(f"{_BASE}/rooms/{rid}").json() == {"error": "Room not found"}

    def test_deleting_a_waiting_room_tells_its_connected_members(self) -> None:
        host = _as("hw_host")
        with _as("hw_host").websocket_connect(_ws_url("hw_host")) as host_ws:
            host_ws.send_json({"action": "create", "display_name": "Host"})
            rid = host_ws.receive_json()["room_id"]
            assert host.delete(f"{_BASE}/rooms/{rid}").json() == {"deleted": True}
            assert host_ws.receive_json() == {"type": "room_deleted", "room_id": rid}
            host_ws.send_json({"action": "status"})
            assert host_ws.receive_json() == {"type": "error", "msg": "room not found"}


_FRIENDS = "/api/v1/gamification/friends"


def _befriend(first: str, second: str) -> None:
    """Make the two accounts friends: each asks the other."""
    _as(first).post(_FRIENDS, json={"friend_id": second})
    _as(second).post(_FRIENDS, json={"friend_id": first})


class TestInvitationsAndFriendsRooms:
    """Hosts invite friends; friends find friends rooms; ending the friendship closes both."""

    def test_invitations_go_to_friends_only_and_lapse_with_the_friendship(self) -> None:
        """A friend is invited and listed; a stranger, a non-host and an ended room are not."""
        host, ann, eve = _as("iv_host"), _as("iv_ann"), _as("iv_eve")
        _befriend("iv_host", "iv_ann")
        room = host.post(f"{_BASE}/rooms", json={"max_participants": 2}).json()
        rid = room["room_id"]
        assert host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": "iv_eve"}).json() == {
            "error": "Room not found"
        }
        assert ann.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": "iv_host"}).json() == {
            "error": "Room not found"
        }
        assert host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": "iv_ann"}).json() == {
            "invited": True
        }
        assert host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": "iv_ann"}).json() == {
            "invited": True
        }
        listed = ann.get(f"{_BASE}/rooms/invitations").json()["invitations"]
        assert [item["room_id"] for item in listed] == [rid]
        assert "join_code" not in listed[0] and "participants" not in listed[0]
        assert listed[0]["seats_left"] == 2
        assert eve.get(f"{_BASE}/rooms/invitations").json() == {"invitations": []}
        joined = ann.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "Ann"})
        assert joined.json() == {"joined": True}
        # Taking the seat used the invitation up: its slot is free again.
        assert host.get(f"{_BASE}/rooms/{rid}").json()["invited"] == []
        assert ann.get(f"{_BASE}/rooms/invitations").json() == {"invitations": []}
        assert "invited" not in ann.get(f"{_BASE}/rooms/{rid}").json()
        # Already seated: the friend is not invited again, and joining again keeps the seat.
        assert host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": "iv_ann"}).json() == {
            "error": "Room not found"
        }
        again = ann.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "Ann"})
        assert again.json() == {"joined": True}
        assert [p["user_id"] for p in host.get(f"{_BASE}/rooms/{rid}").json()["participants"]] == [
            "iv_ann"
        ]

        second = host.post(f"{_BASE}/rooms", json={}).json()["room_id"]
        host.post(f"{_BASE}/rooms/{second}/invite", json={"friend_id": "iv_ann"})
        host.delete(f"{_FRIENDS}/iv_ann")
        assert ann.get(f"{_BASE}/rooms/invitations").json() == {"invitations": []}
        host.post(f"{_BASE}/rooms/{second}/end")
        _befriend("iv_host", "iv_ann")
        assert host.post(f"{_BASE}/rooms/{second}/invite", json={"friend_id": "iv_ann"}).json() == {
            "error": "Room not found"
        }

    def test_taking_the_seat_uses_the_invitation_up_before_any_listing(self) -> None:
        """Joining frees the slot at once; after leaving, the invitation does not come back."""
        host, ann = _as("tu_host"), _as("tu_ann")
        for friend in ("tu_ann", "tu_bob", "tu_carol"):
            _befriend("tu_host", friend)
        rid = host.post(f"{_BASE}/rooms", json={"max_participants": 2}).json()["room_id"]
        for friend in ("tu_ann", "tu_bob"):
            host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": friend})
        assert ann.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "A"}).json() == {
            "joined": True
        }
        assert host.get(f"{_BASE}/rooms/{rid}").json()["invited"] == ["tu_bob"]
        assert host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": "tu_carol"}).json() == {
            "invited": True
        }
        assert ann.post(f"{_BASE}/rooms/{rid}/leave").json()["left"] is True
        assert ann.get(f"{_BASE}/rooms/invitations").json() == {"invitations": []}
        assert ann.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "A"}).json() == {
            "joined": False
        }
        with _as("tu_ann").websocket_connect(_ws_url("tu_ann")) as ws:
            ws.send_json({"action": "join", "room_id": rid, "display_name": "A"})
            assert ws.receive_json() == {"type": "error", "msg": "cannot join room"}
        # An invitation to a room that then ended is not listed, and its row goes.
        assert _as("tu_bob").get(f"{_BASE}/rooms/invitations").json()["invitations"] != []
        host.post(f"{_BASE}/rooms/{rid}/end")
        assert _as("tu_bob").get(f"{_BASE}/rooms/invitations").json() == {"invitations": []}
        assert host.get(f"{_BASE}/rooms/{rid}").json()["invited"] == ["tu_carol"]

    def test_a_seated_member_whose_socket_dropped_attaches_again_by_id(self) -> None:
        """Guest and host reconnect by room id after a drop and get the room's state back."""
        host = _as("ra_host")
        with _as("ra_host").websocket_connect(_ws_url("ra_host")) as host_ws:
            host_ws.send_json({"action": "create", "display_name": "Host"})
            created = host_ws.receive_json()
            rid = created["room_id"]
            with _as("ra_guest").websocket_connect(_ws_url("ra_guest")) as guest_ws:
                guest_ws.send_json(
                    {"action": "join", "code": created["join_code"], "display_name": "G"}
                )
                assert guest_ws.receive_json()["type"] == "joined"
            assert host.post(f"{_BASE}/rooms/{rid}/start", json={"lead_seconds": 5}).json()[
                "started"
            ]
            with _as("ra_guest").websocket_connect(_ws_url("ra_guest")) as again:
                again.send_json({"action": "join", "room_id": rid, "display_name": "G"})
                rejoined = again.receive_json()
                assert rejoined["type"] == "joined" and rejoined["room_id"] == rid
                assert rejoined["status"] == "active" and rejoined["starts_at_ms"] is not None
        with _as("ra_host").websocket_connect(_ws_url("ra_host")) as host_again:
            host_again.send_json({"action": "join", "room_id": rid, "display_name": "Host"})
            back = host_again.receive_json()
            assert back["type"] == "joined" and back["status"] == "active"
        seated = host.get(f"{_BASE}/rooms/{rid}").json()["participants"]
        assert sorted(p["user_id"] for p in seated) == ["ra_guest", "ra_host"]

    def test_a_room_id_admits_only_the_invited_and_ending_a_friendship_revokes(self) -> None:
        """By id: invited current friends only; unfriending revokes for good and frees the slot."""
        host, ann, eve = _as("rv_host"), _as("rv_ann"), _as("rv_eve")
        _befriend("rv_host", "rv_ann")
        created = host.post(f"{_BASE}/rooms", json={"max_participants": 2}).json()
        rid, code = created["room_id"], created["join_code"]
        assert eve.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "E"}).json() == {
            "joined": False
        }
        with _as("rv_eve").websocket_connect(_ws_url("rv_eve")) as ws:
            ws.send_json({"action": "join", "room_id": rid, "display_name": "E"})
            assert ws.receive_json() == {"type": "error", "msg": "cannot join room"}
        assert ann.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "A"}).json() == {
            "joined": False
        }
        host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": "rv_ann"})
        host.delete(f"{_FRIENDS}/rv_ann")
        assert host.get(f"{_BASE}/rooms/{rid}").json()["invited"] == []
        assert ann.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "A"}).json() == {
            "joined": False
        }
        with _as("rv_ann").websocket_connect(_ws_url("rv_ann")) as ws:
            ws.send_json({"action": "join", "room_id": rid, "display_name": "A"})
            assert ws.receive_json() == {"type": "error", "msg": "cannot join room"}
        _befriend("rv_host", "rv_ann")
        assert ann.get(f"{_BASE}/rooms/invitations").json() == {"invitations": []}
        assert ann.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "A"}).json() == {
            "joined": False
        }
        by_code = eve.post(f"{_BASE}/rooms/join", json={"code": code, "display_name": "E"})
        assert by_code.json()["room_id"] == rid

    def test_ending_one_friendship_keeps_invitations_from_other_hosts(self) -> None:
        """Only the invitations between the two who stop being friends are taken back."""
        first, second = _as("mh_first"), _as("mh_second")
        for host in ("mh_first", "mh_second"):
            _befriend(host, "mh_guest")
        rooms = {}
        for name, host_client in (("mh_first", first), ("mh_second", second)):
            rid = host_client.post(f"{_BASE}/rooms", json={}).json()["room_id"]
            host_client.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": "mh_guest"})
            rooms[name] = rid
        first.delete(f"{_FRIENDS}/mh_guest")
        listed = _as("mh_guest").get(f"{_BASE}/rooms/invitations").json()["invitations"]
        assert [item["room_id"] for item in listed] == [rooms["mh_second"]]

    def test_unfriending_frees_the_invitation_slot(self) -> None:
        """A room at its invitation bound takes a new one once a friendship ended."""
        host = _as("fs_host")
        rid = host.post(f"{_BASE}/rooms", json={"max_participants": 2}).json()["room_id"]
        for friend in ("fs_a", "fs_b", "fs_c"):
            _befriend("fs_host", friend)
        for friend in ("fs_a", "fs_b"):
            host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": friend})
        full = host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": "fs_c"})
        assert full.json() == {"error": "Room not found"}
        host.delete(f"{_FRIENDS}/fs_a")
        assert host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": "fs_c"}).json() == {
            "invited": True
        }
        assert host.get(f"{_BASE}/rooms/{rid}").json()["invited"] == ["fs_b", "fs_c"]

    def test_a_room_holds_at_most_its_capacity_in_invitations(self) -> None:
        host = _as("cap2_host")
        rid = host.post(f"{_BASE}/rooms", json={"max_participants": 2}).json()["room_id"]
        for friend in ("cap2_a", "cap2_b", "cap2_c"):
            _befriend("cap2_host", friend)
        answers = [
            host.post(f"{_BASE}/rooms/{rid}/invite", json={"friend_id": f}).json()
            for f in ("cap2_a", "cap2_b", "cap2_c")
        ]
        assert answers == [{"invited": True}, {"invited": True}, {"error": "Room not found"}]

    def test_friends_rooms_are_listed_to_and_joined_by_friends_only(self) -> None:
        """Listing shows no code or roster; by id only friends get in; the code still works."""
        host, ann, eve = _as("fr_host"), _as("fr_ann"), _as("fr_eve")
        _befriend("fr_host", "fr_ann")
        created = host.post(f"{_BASE}/rooms", json={"visibility": "friends"}).json()
        rid, code = created["room_id"], created["join_code"]
        hidden = host.post(f"{_BASE}/rooms", json={}).json()["room_id"]
        listed = ann.get(f"{_BASE}/rooms/friends").json()["rooms"]
        assert [r["room_id"] for r in listed] == [rid] and hidden != rid
        assert set(listed[0]) == {
            "room_id",
            "host_user_id",
            "protocol_id",
            "status",
            "visibility",
            "seats_left",
        }
        assert eve.get(f"{_BASE}/rooms/friends").json() == {"rooms": []}
        assert eve.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "E"}).json() == {
            "joined": False
        }
        with _as("fr_eve").websocket_connect(_ws_url("fr_eve")) as ws:
            ws.send_json({"action": "join", "room_id": rid, "display_name": "E"})
            assert ws.receive_json() == {"type": "error", "msg": "cannot join room"}
        assert ann.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "A"}).json() == {
            "joined": True
        }
        by_code = eve.post(f"{_BASE}/rooms/join", json={"code": code, "display_name": "E"})
        assert by_code.json()["room_id"] == rid
        host.delete(f"{_FRIENDS}/fr_ann")
        assert ann.get(f"{_BASE}/rooms/friends").json() == {"rooms": []}
        assert host.post(f"{_BASE}/rooms", json={"visibility": "public"}).status_code == 422

    def test_socket_create_takes_a_visibility(self) -> None:
        with _as("vis_host").websocket_connect(_ws_url("vis_host")) as ws:
            ws.send_json({"action": "create", "visibility": "everyone"})
            assert ws.receive_json() == {
                "type": "error",
                "msg": "visibility must be one of: friends, invite",
            }
            ws.send_json({"action": "create", "visibility": "friends"})
            rid = ws.receive_json()["room_id"]
        room = _fresh_manager().get_room(rid)
        assert room is not None and room.visibility == "friends"


class TestUnifiedSurfaces:
    def test_ws_created_room_served_by_rest(self) -> None:
        host = _as("uni_host")
        with host.websocket_connect(_ws_url("uni_host")) as ws:
            ws.send_json({"action": "create", "protocol_id": "sync_breath"})
            rid = ws.receive_json()["room_id"]

        read = host.get(f"{_BASE}/rooms/{rid}")
        assert read.status_code == 200
        body = read.json()
        assert body["room_id"] == rid
        assert body["host_user_id"] == "uni_host"
        assert body["protocol_id"] == "sync_breath"
        # The WS create enrols the host as the first participant.
        assert [p["user_id"] for p in body["participants"]] == ["uni_host"]

    def test_rest_created_room_joinable_via_ws(self) -> None:
        alice, guest = _as("uni2_alice"), _as("uni2_guest")
        rid = _host_room(alice)
        with guest.websocket_connect(_ws_url("uni2_guest")) as ws:
            ws.send_json({"action": "join", "code": _code(rid), "display_name": "Guest"})
            joined = ws.receive_json()
            assert (joined["type"], joined["room_id"]) == ("joined", rid)

        roster = alice.get(f"{_BASE}/rooms/{rid}").json()["participants"]
        assert [p["user_id"] for p in roster] == ["uni2_guest"]


class TestStoreShape:
    def test_room_is_one_row_with_host_on_owner_column(self) -> None:
        """A room is one row owned by its host, plus the host's join-code row pointing at it."""
        alice = _as("shape_alice")
        rid = _host_room(alice)
        db = _TestSession()
        try:
            rows = {row.entity_type: row for row in db.query(GenericStore).all()}
            assert set(rows) == {"room", "join_code"}
            row = rows["room"]
            assert row.engine == "group"
            assert row.entity_id == rid
            assert row.user_id == "shape_alice"
            code = rows["join_code"]
            assert (code.engine, code.user_id) == ("group", "shape_alice")
            room = _fresh_manager().get_room(rid)
            assert room is not None and code.entity_id == room.join_code
        finally:
            db.close()


class TestJoinRaceAtomicity:
    def test_concurrent_joins_cannot_overfill_the_room(self) -> None:
        """Eight racers, three seats, ten rounds: never more than three, never an error.

        The rounds also pin that a join outside the room's lock touches nothing shared: an
        uninvited joiner used to delete its (absent) invitation row after the locked step,
        which raced the other threads on the test's one shared connection.
        """
        for round_no in range(10):
            room = _fresh_manager().create_room(f"race_host_{round_no}", max_participants=3)

            def _join(i: int, rid: str = room.room_id) -> bool:
                return _fresh_manager().join_room(rid, f"racer_{i}", f"R{i}")

            with ThreadPoolExecutor(max_workers=8) as pool:
                outcomes = list(pool.map(_join, range(8)))

            assert sum(outcomes) == 3
            final = _fresh_manager().get_room(room.room_id)
            assert final is not None
            assert len(final.participants) == 3
            assert len({p.user_id for p in final.participants}) == 3


class TestEndReturnsPostState:
    def test_rest_end_response_is_the_post_mutation_snapshot(self) -> None:
        alice = _as("end_alice")
        rid = _host_room(alice)
        ended = alice.post(f"{_BASE}/rooms/{rid}/end")
        assert ended.status_code == 200
        body = ended.json()
        assert body["status"] == "ended"
        assert body["ended_at"] is not None
        # The response body equals the persisted truth, not a stale pre-image.
        assert alice.get(f"{_BASE}/rooms/{rid}").json() == body


def _purge_room(room_id: str) -> None:
    db = _TestSession()
    try:
        db.query(GenericStore).filter(GenericStore.entity_id == room_id).delete()
        db.commit()
    finally:
        db.close()


class TestExternalPurge:
    """Per-message sessions make an externally deleted room visible mid-socket."""

    def test_ws_status_after_purge_reports_not_found(self) -> None:
        host = _as("purge_host")
        with host.websocket_connect(_ws_url("purge_host")) as ws:
            ws.send_json({"action": "create"})
            rid = ws.receive_json()["room_id"]
            _purge_room(rid)
            ws.send_json({"action": "status"})
            assert ws.receive_json() == {"type": "error", "msg": "room not found"}

    def test_ws_end_after_purge_reports_not_found(self) -> None:
        host = _as("purge2_host")
        with host.websocket_connect(_ws_url("purge2_host")) as ws:
            ws.send_json({"action": "create"})
            rid = ws.receive_json()["room_id"]
            _purge_room(rid)
            ws.send_json({"action": "end"})
            assert ws.receive_json() == {"type": "error", "msg": "room not found"}

    def test_ws_share_and_score_after_purge_change_nothing(self) -> None:
        """A purged room takes no choice and no score; nothing is sent for either."""
        _grant_biometric("purge3_host")
        host = _as("purge3_host")
        with host.websocket_connect(_ws_url("purge3_host")) as ws:
            ws.send_json({"action": "create"})
            rid = ws.receive_json()["room_id"]
            _purge_room(rid)
            ws.send_json({"action": "share", "share": "room"})
            assert ws.receive_json() == {"type": "error", "msg": "not in a room"}
            ws.send_json({"action": "evs_update", "evs_score": 10.0})
            ws.send_json({"action": "status"})
            assert ws.receive_json() == {"type": "error", "msg": "room not found"}

    def test_ws_self_report_outside_a_room_or_after_purge_changes_nothing(self) -> None:
        """Before a room, and in a purged one, self-report is refused and nothing is sent."""
        host = _as("purge4_host")
        with host.websocket_connect(_ws_url("purge4_host")) as ws:
            for action in (
                {"action": "self_report_share", "share": "room"},
                {"action": "feeling", "calm": 3},
            ):
                ws.send_json(action)
                assert ws.receive_json() == {"type": "error", "msg": "not in a room"}
            ws.send_json({"action": "create"})
            rid = ws.receive_json()["room_id"]
            _purge_room(rid)
            ws.send_json({"action": "self_report_share", "share": "room"})
            assert ws.receive_json() == {"type": "error", "msg": "not in a room"}
            ws.send_json({"action": "feeling", "calm": 3})
            assert ws.receive_json() == {"type": "error", "msg": "the room has ended"}
