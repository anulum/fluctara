# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.researchcollab.engine import ResearchCollabEngine


def test_create_dsa():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("study1", "Sleep DSA", ["MIT", "Stanford"])
    assert dsa.dsa_id
    assert dsa.status == "draft"
    assert dsa.parties == ["MIT", "Stanford"]


def test_get_dsa():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("s1", "T", ["A"])
    result = eng.get_dsa(dsa.dsa_id)
    assert result is not None
    assert result["title"] == "T"
    assert eng.get_dsa("nonexistent") is None


def test_list_dsas_filter():
    eng = ResearchCollabEngine()
    eng.create_dsa("s1", "A", ["X"])
    eng.create_dsa("s2", "B", ["Y"])
    eng.create_dsa("s1", "C", ["Z"])
    assert len(eng.list_dsas()) == 3
    assert len(eng.list_dsas(study_id="s1")) == 2


def test_activate_dsa():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("s1", "T", ["A"])
    activated = eng.activate_dsa(dsa.dsa_id)
    assert activated is not None
    assert activated.status == "active"


def test_activate_dsa_invalid_status():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("s1", "T", ["A"])
    eng.activate_dsa(dsa.dsa_id)
    eng.revoke_dsa(dsa.dsa_id)
    assert eng.activate_dsa(dsa.dsa_id) is None


def test_revoke_dsa():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("s1", "T", ["A"])
    revoked = eng.revoke_dsa(dsa.dsa_id)
    assert revoked is not None
    assert revoked.status == "revoked"
    assert eng.revoke_dsa(dsa.dsa_id) is None


def test_request_access():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "researcher1", "Need data")
    assert req is not None
    assert req.status == "pending"
    assert eng.request_access("nonexistent", "r", "j") is None


def test_review_access_approve():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "r1", "Need data")
    reviewed = eng.review_access(req.request_id, True, "admin", "OK")
    assert reviewed is not None
    assert reviewed.status == "approved"
    assert reviewed.reviewer == "admin"


def test_review_access_deny():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "r1", "Why")
    reviewed = eng.review_access(req.request_id, False)
    assert reviewed.status == "denied"


def test_review_access_already_reviewed():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "r1", "j")
    eng.review_access(req.request_id, True)
    assert eng.review_access(req.request_id, False) is None


def test_list_access_requests():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("s1", "T", ["A"])
    eng.request_access(dsa.dsa_id, "r1", "j1")
    eng.request_access(dsa.dsa_id, "r2", "j2")
    assert len(eng.list_access_requests()) == 2
    assert len(eng.list_access_requests(dsa_id=dsa.dsa_id)) == 2


def test_add_and_list_comments():
    eng = ResearchCollabEngine()
    c = eng.add_comment("s1", "alice", "Great study")
    assert c.comment_id
    assert c.body == "Great study"
    comments = eng.list_comments("s1")
    assert len(comments) == 1


def test_threaded_comments():
    eng = ResearchCollabEngine()
    parent = eng.add_comment("s1", "alice", "Top-level")
    eng.add_comment("s1", "bob", "Reply", parent_id=parent.comment_id)
    thread = eng.get_thread("s1", parent.comment_id)
    assert len(thread) == 2


def test_publish_dataset_version():
    eng = ResearchCollabEngine()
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


def test_list_and_get_dataset_versions():
    eng = ResearchCollabEngine()
    eng.publish_dataset_version("ds1", "1.0.0")
    eng.publish_dataset_version("ds1", "1.1.0")
    versions = eng.list_dataset_versions("ds1")
    assert len(versions) == 2
    result = eng.get_dataset_version("ds1", "1.0.0")
    assert result is not None
    assert eng.get_dataset_version("ds1", "9.9.9") is None


def test_add_site():
    eng = ResearchCollabEngine()
    site = eng.add_site("s1", "Site A", "MIT", "Dr. Smith", 50)
    assert site.site_id
    assert site.target_enrollment == 50
    assert site.status == "planning"


def test_update_site_status():
    eng = ResearchCollabEngine()
    site = eng.add_site("s1", "A", "MIT", "Dr. X")
    updated = eng.update_site_status(site.site_id, "recruiting")
    assert updated is not None
    assert updated.status == "recruiting"
    assert eng.update_site_status("nonexistent", "active") is None


def test_update_enrollment():
    eng = ResearchCollabEngine()
    site = eng.add_site("s1", "A", "MIT", "Dr. X", target_enrollment=100)
    updated = eng.update_enrollment(site.site_id, 42)
    assert updated is not None
    assert updated.current_enrollment == 42
    assert eng.update_enrollment("nonexistent", 1) is None


def test_list_sites():
    eng = ResearchCollabEngine()
    eng.add_site("s1", "A", "MIT", "Dr. X")
    eng.add_site("s2", "B", "Stanford", "Dr. Y")
    assert len(eng.list_sites()) == 2
    assert len(eng.list_sites(study_id="s1")) == 1


def test_activity_feed():
    eng = ResearchCollabEngine()
    dsa = eng.create_dsa("s1", "T", ["A"])
    eng.activate_dsa(dsa.dsa_id)
    eng.add_comment("s1", "alice", "Note")
    eng.add_site("s1", "Site A", "MIT", "Dr. X")
    feed = eng.get_activity_feed(study_id="s1")
    assert len(feed) >= 3
    types = [e["activity_type"] for e in feed]
    assert "dsa_created" in types
    assert "dsa_activated" in types
