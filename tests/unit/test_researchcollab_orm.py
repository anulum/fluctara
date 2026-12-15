# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ResearchCollab ORM Engine
"""Tests for the ORM-backed collaboration store.

Covers the collaboration lifecycle with member addition and shared-data
listing, the data-sharing-agreement lifecycle (draft → active → revoked)
with access requests and review, threaded comments and dataset versions,
multi-site management with status and enrollment updates, the activity feed,
and the not-found returns across every mutating lookup. Each test runs
against a fresh in-memory SQLite database; the engine persists through the
PersistentEngineMixin and has no Rust path.
"""

from __future__ import annotations

import time

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.models import Base
from fluctara.researchcollab.orm_collaborations import ORMCollaborationStore
from tests.orm_session_support import owned_session
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _engine() -> ORMCollaborationStore:
    return ORMCollaborationStore(db=_db())


class TestORMResearchCollab:
    def test_collaboration_workflow(self) -> None:
        eng = _engine()
        c = eng.create_collaboration("Collab", "u1", "s1")
        assert c["owner_id"] == "u1"
        assert must(eng.get_collaboration(c["collab_id"]))["title"] == "Collab"
        updated = eng.add_member(c["collab_id"], "u2")
        assert "u2" in must(updated)["members"]
        share = eng.share_data(c["collab_id"], "u1", "data1", {"values": [1, 2]})
        assert share["label"] == "data1"
        assert len(eng.list_collaborations()) == 1
        assert len(eng.list_shared_data()) == 1

    def test_dsa_lifecycle(self) -> None:
        eng = _engine()
        dsa = eng.create_dsa("s1", "DSA", ["u1", "u2"], purpose="research")
        did = dsa["dsa_id"]
        assert dsa["status"] == "draft"
        assert must(eng.get_dsa(did))["title"] == "DSA"
        assert [d["dsa_id"] for d in eng.list_dsas(study_id="s1")] == [did]
        assert must(eng.activate_dsa(did))["status"] == "active"
        req = eng.request_access(did, "u3", "need data")
        assert req["status"] == "pending"
        # Earlier access request remains visible behind >200 newer requests for other DSAs.
        for idx in range(205):
            eng.request_access(f"other-dsa-{idx}", "u4", "bulk")
        reqs = eng.list_access_requests(dsa_id=did)
        assert [r["request_id"] for r in reqs] == [req["request_id"]]
        reviewed = eng.review_access(
            reqs[0]["request_id"], approved=True, reviewer="lead", note="IRB verified"
        )
        assert reviewed["status"] == "approved"
        assert reviewed["note"] == "IRB verified"
        assert must(eng.revoke_dsa(did, actor="admin"))["status"] == "revoked"

    def test_access_review_denied(self) -> None:
        eng = _engine()
        dsa = eng.create_dsa("s1", "DSA", ["u1"])
        req = eng.request_access(dsa["dsa_id"], "u3", "j")
        reviewed = eng.review_access(req["request_id"], approved=False, note="Incomplete protocol")
        assert reviewed["status"] == "denied"
        assert reviewed["note"] == "Incomplete protocol"

    def test_comments_and_versions(self) -> None:
        eng = _engine()
        parent = eng.add_comment("s1", "u1", "hello")
        eng.add_comment("s1", "u2", "reply", parent_id=parent["comment_id"])
        for idx in range(205):
            eng.add_comment("other-study", "u9", f"noise-{idx}")
        assert len(eng.list_comments("s1")) == 2
        thread = eng.get_thread("s1", parent["comment_id"])
        assert len(thread) == 1
        eng.publish_version("ds1", "v1.0")
        for idx in range(105):
            eng.publish_version("other-ds", f"v0.{idx}")
        assert len(eng.list_versions("ds1")) == 1
        assert must(eng.get_version("ds1", "v1.0"))["version_tag"] == "v1.0"
        assert eng.get_version("ds1", "v9.9") is None

    def test_sites(self) -> None:
        eng = _engine()
        site = eng.add_site("s1", "Site A", "MIT", pi_name="Dr X", target_enrollment=100)
        sid = site["site_id"]
        assert site["status"] == "active"
        for idx in range(205):
            eng.add_site("other-study", f"Other {idx}", "Inst")
        assert [s["site_id"] for s in eng.list_sites(study_id="s1")] == [sid]
        assert must(eng.get_site(sid))["institution"] == "MIT"
        assert must(eng.update_site_status(sid, "paused"))["status"] == "paused"
        assert must(eng.update_enrollment(sid, 50))["current_enrollment"] == 50
        assert eng.get_activity_feed(study_id="s1") == []

    def test_not_found_paths(self) -> None:
        eng = _engine()
        assert eng.get_collaboration("bad") is None
        assert eng.add_member("bad", "u1") is None
        assert eng.get_dsa("bad") is None
        assert eng.activate_dsa("bad") is None
        assert eng.revoke_dsa("bad") is None
        assert eng.get_site("bad") is None
        assert eng.update_site_status("bad", "x") is None
        assert eng.update_enrollment("bad", 0) is None
        assert eng.review_access("bad", True)["status"] == "not_found"

    def test_list_filters_by_study(self) -> None:
        eng = _engine()
        d1 = eng.create_dsa("s1", "A", ["u1"])
        for idx in range(105):
            eng.create_dsa("s2", f"B-{idx}", ["u1"])
        assert [d["dsa_id"] for d in eng.list_dsas(study_id="s1")] == [d1["dsa_id"]]
        assert len(eng.list_dsas()) == 100

    def test_unfiltered_lists_and_idempotent_member(self) -> None:
        eng = _engine()
        c = eng.create_collaboration("C", "u1")
        eng.add_member(c["collab_id"], "u2")
        again = eng.add_member(c["collab_id"], "u2")
        assert must(again)["members"].count("u2") == 1
        dsa = eng.create_dsa("s1", "D", ["u1"])
        eng.request_access(dsa["dsa_id"], "u3", "j")
        assert len(eng.list_access_requests()) == 1
        eng.add_site("s1", "Site", "MIT")
        assert len(eng.list_sites()) == 1


class TestORMResearchCollabPerformance:
    """Collaboration creation and lookup persist on the research-collaboration path."""

    def test_create_and_list_budget(self) -> None:
        eng = _engine()
        start = time.perf_counter()
        for i in range(300):
            c = eng.create_collaboration(f"C{i}", "u1", "s1")
            eng.get_collaboration(c["collab_id"])
        eng.list_collaborations(limit=50)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"researchcollab orm too slow: {elapsed:.3f}s"
