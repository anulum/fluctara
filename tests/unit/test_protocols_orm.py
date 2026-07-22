# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Protocols ORM
"""Tests for the persistence-backed clinical protocol engine.

Covers the legacy gamma, vagus and HRV session starts, ending and lookup with
the not-found return and listing by type, the generic session start/stop with
the not-found return and listing, and protocol info for each known protocol and
the unknown fallback. Uses the in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.protocols.orm_sessions import ORMProtocolSessionStore
from tests.unit._optional import must


def _eng() -> ORMProtocolSessionStore:
    return ORMProtocolSessionStore(db=None)


class TestLegacySessions:
    def test_gamma_vagus_hrv_start(self) -> None:
        eng = _eng()
        gamma = eng.start_gamma_session(duration_min=45)
        vagus = eng.start_vagus_session(mode="ssp_inspired", duration_min=20)
        hrv = eng.start_hrv_session(target_hz=0.1, duration_min=15)
        assert gamma["protocol"] == "gamma_40hz"
        assert vagus["mode"] == "ssp_inspired"
        assert hrv["target_hz"] == 0.1

    def test_end_and_get_session(self) -> None:
        eng = _eng()
        gamma = eng.start_gamma_session()
        ended = eng.end_session("gamma", gamma["session_id"])
        assert must(ended)["status"] == "completed"
        assert "ended_at" in must(ended)
        assert must(eng.get_session("gamma", gamma["session_id"]))["status"] == "completed"

    def test_end_missing_returns_none(self) -> None:
        assert _eng().end_session("gamma", "nope") is None

    def test_get_missing_returns_none(self) -> None:
        assert _eng().get_session("gamma", "nope") is None

    def test_list_by_type(self) -> None:
        eng = _eng()
        eng.start_gamma_session()
        eng.start_gamma_session()
        assert len(eng.list_sessions_by_type("gamma")) == 2


class TestGenericSessions:
    def test_start_stop_list(self) -> None:
        eng = _eng()
        session = eng.start_session("gamma", {"intensity": 0.5})
        assert session["config"] == {"intensity": 0.5}
        stopped = eng.stop_session(session["session_id"])
        assert must(stopped)["ended_at"] is not None
        assert len(eng.list_sessions()) == 1

    def test_stop_missing_returns_none(self) -> None:
        assert _eng().stop_session("nope") is None


class TestProtocolInfo:
    def test_known_protocols(self) -> None:
        eng = _eng()
        assert eng.get_protocol_info("gamma")["duration_minutes"] == 60
        assert "modes" in eng.get_protocol_info("vagus")
        assert eng.get_protocol_info("hrv")["target_coherence_hz"] == 0.1
        assert "protocols" in eng.get_protocol_info("tinnitus")

    def test_unknown_protocol(self) -> None:
        assert _eng().get_protocol_info("bogus") == {"error": "unknown protocol"}
