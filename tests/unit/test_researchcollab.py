# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Researchcollab

from __future__ import annotations

from fluctara.researchcollab.suite import ResearchCollabSuite
from tests.unit._optional import must


def test_create_dsa() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("study1", "Sleep DSA", ["MIT", "Stanford"])
    assert dsa.dsa_id
    assert dsa.status == "draft"
    assert dsa.parties == ["MIT", "Stanford"]


def test_get_dsa() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    result = eng.get_dsa(dsa.dsa_id)
    assert result is not None
    assert result["title"] == "T"
    assert eng.get_dsa("nonexistent") is None


def test_list_dsas_filter() -> None:
    eng = ResearchCollabSuite()
    eng.create_dsa("s1", "A", ["X"])
    eng.create_dsa("s2", "B", ["Y"])
    eng.create_dsa("s1", "C", ["Z"])
    assert len(eng.list_dsas()) == 3
    assert len(eng.list_dsas(study_id="s1")) == 2


def test_activate_dsa() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    activated = eng.activate_dsa(dsa.dsa_id)
    assert activated is not None
    assert activated.status == "active"


def test_activate_dsa_invalid_status() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    eng.activate_dsa(dsa.dsa_id)
    eng.revoke_dsa(dsa.dsa_id)
    assert eng.activate_dsa(dsa.dsa_id) is None


def test_revoke_dsa() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    revoked = eng.revoke_dsa(dsa.dsa_id)
    assert revoked is not None
    assert revoked.status == "revoked"
    assert eng.revoke_dsa(dsa.dsa_id) is None


def test_request_access() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "researcher1", "Need data")
    assert req is not None
    assert req.status == "pending"
    assert eng.request_access("nonexistent", "r", "j") is None


def test_review_access_approve() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "r1", "Need data")
    reviewed = eng.review_access(must(req).request_id, True, "admin", "OK")
    assert reviewed is not None
    assert reviewed.status == "approved"
    assert reviewed.reviewer == "admin"


def test_review_access_deny() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "r1", "Why")
    reviewed = eng.review_access(must(req).request_id, False)
    assert must(reviewed).status == "denied"


def test_review_access_already_reviewed() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "r1", "j")
    eng.review_access(must(req).request_id, True)
    assert eng.review_access(must(req).request_id, False) is None


def test_list_access_requests() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    eng.request_access(dsa.dsa_id, "r1", "j1")
    eng.request_access(dsa.dsa_id, "r2", "j2")
    assert len(eng.list_access_requests()) == 2
    assert len(eng.list_access_requests(dsa_id=dsa.dsa_id)) == 2


def test_add_and_list_comments() -> None:
    eng = ResearchCollabSuite()
    c = eng.add_comment("s1", "alice", "Great study")
    assert c.comment_id
    assert c.body == "Great study"
    comments = eng.list_comments("s1")
    assert len(comments) == 1


def test_threaded_comments() -> None:
    eng = ResearchCollabSuite()
    parent = eng.add_comment("s1", "alice", "Top-level")
    eng.add_comment("s1", "bob", "Reply", parent_id=parent.comment_id)
    thread = eng.get_thread("s1", parent.comment_id)
    assert len(thread) == 2


def test_publish_dataset_version() -> None:
    eng = ResearchCollabSuite()
    v = eng.publish_dataset_version(
        "ds1",
        "1.0.0",
        record_count=1000,
        size_bytes=5000000,
        published_by="alice",
    )
    assert v.version_id
    assert v.sha256
    assert v.doi is not None


def test_list_and_get_dataset_versions() -> None:
    eng = ResearchCollabSuite()
    eng.publish_dataset_version("ds1", "1.0.0")
    eng.publish_dataset_version("ds1", "1.1.0")
    versions = eng.list_dataset_versions("ds1")
    assert len(versions) == 2
    result = eng.get_dataset_version("ds1", "1.0.0")
    assert result is not None
    assert eng.get_dataset_version("ds1", "9.9.9") is None


def test_add_site() -> None:
    eng = ResearchCollabSuite()
    site = eng.add_site("s1", "Site A", "MIT", "Dr. Smith", 50)
    assert site.site_id
    assert site.target_enrollment == 50
    assert site.status == "planning"


def test_update_site_status() -> None:
    eng = ResearchCollabSuite()
    site = eng.add_site("s1", "A", "MIT", "Dr. X")
    updated = eng.update_site_status(site.site_id, "recruiting")
    assert updated is not None
    assert updated.status == "recruiting"
    assert eng.update_site_status("nonexistent", "active") is None


def test_update_enrollment() -> None:
    eng = ResearchCollabSuite()
    site = eng.add_site("s1", "A", "MIT", "Dr. X", target_enrollment=100)
    updated = eng.update_enrollment(site.site_id, 42)
    assert updated is not None
    assert updated.current_enrollment == 42
    assert eng.update_enrollment("nonexistent", 1) is None


def test_list_sites() -> None:
    eng = ResearchCollabSuite()
    eng.add_site("s1", "A", "MIT", "Dr. X")
    eng.add_site("s2", "B", "Stanford", "Dr. Y")
    assert len(eng.list_sites()) == 2
    assert len(eng.list_sites(study_id="s1")) == 1


def test_get_site() -> None:
    """Looking up a site returns its serialised record or None when absent."""
    eng = ResearchCollabSuite()
    site = eng.add_site("s1", "Site A", "MIT", "Dr. X", target_enrollment=40)
    found = eng.get_site(site.site_id)
    assert found is not None
    assert found["site_id"] == site.site_id
    assert found["name"] == "Site A"
    assert found["institution"] == "MIT"
    assert found["target_enrollment"] == 40
    assert eng.get_site("nonexistent") is None


def test_activity_feed() -> None:
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    eng.activate_dsa(dsa.dsa_id)
    eng.add_comment("s1", "alice", "Note")
    eng.add_site("s1", "Site A", "MIT", "Dr. X")
    feed = eng.get_activity_feed(study_id="s1")
    assert len(feed) >= 3
    types = [e["activity_type"] for e in feed]
    assert "dsa_created" in types
    assert "dsa_activated" in types


def test_activity_feed_unfiltered_across_studies() -> None:
    """Omitting study_id returns recent activity entries across every study."""
    eng = ResearchCollabSuite()
    eng.add_site("s1", "Site A", "MIT", "Dr. X")
    eng.add_site("s2", "Site B", "Stanford", "Dr. Y")
    all_entries = eng.get_activity_feed()
    assert {entry["study_id"] for entry in all_entries} == {"s1", "s2"}
    assert len(all_entries) == 2
