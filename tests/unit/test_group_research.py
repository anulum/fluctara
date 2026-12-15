# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group research records tests
"""Research records from collective sessions: consent first, nobody inside a band unasked."""

from __future__ import annotations

import json
import os
import runpy
import secrets
import stat
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from tools import group_research_records as tool

from fluctara.db.models import Base
from fluctara.privacy.registry import (
    RETENTION_PROFILES,
    notice_version_for,
)
from fluctara.privacy.rights import RightsJobStore
from fluctara.sessions.group import GroupRoomManager
from fluctara.sessions.group_research import pseudonym, research_records, to_minute
from tests.group_clock_support import install_group_clock

SALT = b"s" * 32


def _ended_room(mgr: GroupRoomManager, monkeypatch: pytest.MonkeyPatch) -> str:
    """Alice 60 / calm 4, Bob 70 / calm 3, Carol 95 / calm 2 — all aggregate — ended at T+2."""
    clock = install_group_clock(monkeypatch)
    rid = mgr.create_room("host", "calm").room_id
    for uid, score, calm in (("alice", 60.0, 4), ("bob", 70.0, 3), ("carol", 95.0, 2)):
        mgr.join_room(rid, uid, uid.title())
        mgr.set_share(rid, uid, "aggregate")
        mgr.set_self_report_share(rid, uid, "aggregate")
        mgr.update_evs(rid, uid, score)
        mgr.store_feeling(rid, uid, calm=calm)
    mgr.start_room(rid, "host")
    mgr.check_in(rid, "alice", note="private words")
    clock.advance_ticks(2)
    mgr.end_room(rid)
    return rid


class TestRecords:
    """Only consenting participants, only exportable values, only consent-complete bands."""

    def test_everyone_consenting_gives_their_values_and_the_bands(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mgr = GroupRoomManager()
        rid = _ended_room(mgr, monkeypatch)
        waiting = mgr.create_room("other")
        mgr.join_room(waiting.room_id, "dave", "Dave")
        rooms = [*mgr.ended_rooms(), mgr.get_room(waiting.room_id)]
        assert len(rooms) == 2
        records = research_records(
            [room for room in rooms if room is not None], lambda _: True, lambda _: True, SALT
        )
        assert len(records) == 3
        by_participant = {r["participant_id"]: r for r in records}
        alice = by_participant[pseudonym(SALT, "participant", "alice")]
        assert (alice["evs_score"], alice["calm"], alice["members"]) == (60.0, 4, 3)
        assert alice["room_id"] == pseudonym(SALT, "room", rid)
        assert (alice["group_avg"], alice["group_calm"]) == (75.0, 3.0)
        assert alice["group_sync"] is None and alice["protocol_id"] == "calm"
        assert len(alice["started_at"]) == 16 and len(alice["ended_at"]) == 16
        text = json.dumps(records)
        for leak in ("alice", "Alice", "private words", "aggregate", rid):
            assert leak not in text

    def test_a_refusing_member_is_absent_and_inside_no_band(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Carol refused: her 95 must not be readable as 3 × 75 − 60 − 70 from the band."""
        mgr = GroupRoomManager()
        _ended_room(mgr, monkeypatch)
        records = research_records(
            mgr.ended_rooms(), lambda uid: uid != "carol", lambda _: True, SALT
        )
        assert len(records) == 2
        assert all(r["group_avg"] is None and r["group_calm"] is None for r in records)
        assert pseudonym(SALT, "participant", "carol") not in json.dumps(records)

    def test_scores_need_the_biometric_choice_and_so_do_score_bands(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mgr = GroupRoomManager()
        _ended_room(mgr, monkeypatch)
        records = research_records(
            mgr.ended_rooms(), lambda _: True, lambda uid: uid != "bob", SALT
        )
        scores = {r["participant_id"]: r["evs_score"] for r in records}
        assert scores[pseudonym(SALT, "participant", "bob")] is None
        assert all(r["group_avg"] is None for r in records)
        assert all(r["group_calm"] == 3.0 for r in records)

    def test_nobody_consenting_gives_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mgr = GroupRoomManager()
        _ended_room(mgr, monkeypatch)
        assert research_records(mgr.ended_rooms(), lambda _: False, lambda _: True, SALT) == []

    def test_pseudonyms_differ_by_salt_and_by_domain(self) -> None:
        assert pseudonym(SALT, "participant", "x") == pseudonym(SALT, "participant", "x")
        assert pseudonym(SALT, "participant", "x") != pseudonym(b"t" * 32, "participant", "x")
        assert pseudonym(SALT, "participant", "x") != pseudonym(SALT, "room", "x")
        assert len(pseudonym(SALT, "room", "x")) == 16
        assert to_minute("2026-11-23T08:30:59.123456+00:00") == "2026-11-23T08:30"
        assert to_minute(None) is None


class TestTool:
    """The operator tool: fail-closed gate, a fresh owner-only file, nothing else written."""

    def _store(self, tmp_path: Path) -> RightsJobStore:
        return RightsJobStore(str(tmp_path / "rights.db"))

    def test_the_gate_refuses_research_until_its_retention_is_approved(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        store = self._store(tmp_path)
        for purpose in ("PUR-RESEARCH", "PUR-BIOMETRIC"):
            store.record_grant(
                "alice", purpose, notice_version_for(purpose), granted=True, decision_code="t"
            )
        research = tool.export_allowed(store, "PUR-RESEARCH")
        assert research("alice") is False
        assert tool.export_allowed(store, "PUR-BIOMETRIC")("alice") is True
        approved = replace(RETENTION_PROFILES["RET-RESEARCH"], approved=True)
        monkeypatch.setitem(RETENTION_PROFILES, "RET-RESEARCH", approved)
        assert research("alice") is True
        assert research("bob") is False

    def test_records_go_to_a_new_owner_only_file(self, tmp_path: Path) -> None:
        """Owner-only whatever the umask: under a permissive 022 the file is still 0600."""
        out = tmp_path / "records.json"
        previous = os.umask(0o022)
        try:
            tool.write_records(out, [{"participant_id": "p"}])
        finally:
            os.umask(previous)
        assert json.loads(out.read_text()) == {"sessions": [{"participant_id": "p"}]}
        assert stat.S_IMODE(out.stat().st_mode) == 0o600
        with pytest.raises(FileExistsError):
            tool.write_records(out, [])

    def test_a_run_writes_the_consenting_records_and_never_the_salt(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=engine)
        sessions = sessionmaker(bind=engine, expire_on_commit=False)
        _ended_room(GroupRoomManager(sessions()), monkeypatch)
        monkeypatch.setattr("fluctara.db.engine.get_session", sessions)
        monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
        from fluctara.api.v1.privacy import get_rights_store

        for uid in ("alice", "bob", "carol"):
            get_rights_store().record_grant(
                uid,
                "PUR-RESEARCH",
                notice_version_for("PUR-RESEARCH"),
                granted=True,
                decision_code="t",
            )
        out = tmp_path / "closed.json"
        assert tool.main(["--out", str(out)]) == 0
        assert json.loads(out.read_text()) == {"sessions": []}
        approved = replace(RETENTION_PROFILES["RET-RESEARCH"], approved=True)
        monkeypatch.setitem(RETENTION_PROFILES, "RET-RESEARCH", approved)
        drawn: list[bytes] = []
        real = secrets.token_bytes

        def recording(n: int) -> bytes:
            salt = real(n)
            drawn.append(salt)
            return salt

        monkeypatch.setattr(secrets, "token_bytes", recording)
        out = tmp_path / "open.json"
        assert tool.main(["--out", str(out)]) == 0
        written = out.read_text()
        sessions_out = json.loads(written)["sessions"]
        assert len(sessions_out) == 3 and all(r["evs_score"] is None for r in sessions_out)
        assert len(drawn) == 1 and len(drawn[0]) == 32
        assert drawn[0].hex() not in written and drawn[0].hex() not in capsys.readouterr().out

        # Run as a script, the tool exits with main's code.
        monkeypatch.setattr(
            "sys.argv", ["group_research_records.py", "--out", str(tmp_path / "s.json")]
        )
        # Run it fresh, as ``python tools/group_research_records.py`` would, not the imported copy.
        monkeypatch.delitem(sys.modules, "tools.group_research_records")
        with pytest.raises(SystemExit) as exited:
            runpy.run_module("tools.group_research_records", run_name="__main__")
        assert exited.value.code == 0 and (tmp_path / "s.json").exists()
