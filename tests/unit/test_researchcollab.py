# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research collaboration activity
"""Research collaboration activity through the public suite."""

from __future__ import annotations

from fluctara.researchcollab.suite import ResearchCollabSuite


def test_activity_feed() -> None:
    """The feed combines agreement transitions with other study activity."""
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


def test_feed_orders_cross_store_writes_and_filters_before_limiting() -> None:
    """Each suite owns one ordered feed and returns independent snapshots."""
    suite = ResearchCollabSuite()
    agreement = suite.create_dsa("a", "Trial", [])
    request = suite.request_access(agreement.dsa_id, "reader", "Analysis")
    assert request is not None
    assert suite.review_access(request.request_id, True) is request
    site = suite.add_site("a", "North", "Institute", "Investigator")
    suite.add_comment("b", "author", "Other study")
    version = suite.publish_dataset_version("data", "v1", content_hash="provided")
    assert version.sha256 == "provided"
    assert suite.revoke_dsa(agreement.dsa_id, "owner") is agreement
    feed = suite.get_activity_feed(limit=0)
    assert [event["activity_type"] for event in feed] == [
        "dsa_created",
        "access_requested",
        "access_approved",
        "site_added",
        "comment_added",
        "dataset_published",
        "dsa_revoked",
    ]
    assert feed[0]["actor"] == "system"
    assert feed[-2]["study_id"] == ""
    assert feed[-2]["resource_id"] == version.version_id
    assert [event["resource_id"] for event in suite.get_activity_feed("a", 2)] == [
        site.site_id,
        agreement.dsa_id,
    ]
    assert suite.get_activity_feed(limit=-2) == feed[2:]
    feed[0]["actor"] = "changed"
    assert suite.get_activity_feed()[0]["actor"] == "system"
    assert ResearchCollabSuite().get_activity_feed() == []
