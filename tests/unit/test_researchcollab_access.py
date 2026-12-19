# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research collaboration access
"""Research collaboration access through the public suite."""

from __future__ import annotations

from fluctara.researchcollab.suite import ResearchCollabSuite
from tests.unit._optional import must


def test_request_access() -> None:
    """Only an existing agreement can receive an access request."""
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "researcher1", "Need data")
    assert req is not None
    assert req.status == "pending"
    assert eng.request_access("nonexistent", "r", "j") is None


def test_review_access_approve() -> None:
    """Approval records the reviewer and decision."""
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "r1", "Need data")
    reviewed = eng.review_access(must(req).request_id, True, "admin", "OK")
    assert reviewed is not None
    assert reviewed.status == "approved"
    assert reviewed.reviewer == "admin"


def test_review_access_deny() -> None:
    """A rejected request carries the denied status."""
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "r1", "Why")
    reviewed = eng.review_access(must(req).request_id, False)
    assert must(reviewed).status == "denied"


def test_review_access_already_reviewed() -> None:
    """A second review cannot overwrite the first decision."""
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    req = eng.request_access(dsa.dsa_id, "r1", "j")
    eng.review_access(must(req).request_id, True)
    assert eng.review_access(must(req).request_id, False) is None


def test_list_access_requests() -> None:
    """The agreement filter includes both of its requests."""
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    eng.request_access(dsa.dsa_id, "r1", "j1")
    eng.request_access(dsa.dsa_id, "r2", "j2")
    assert len(eng.list_access_requests()) == 2
    assert len(eng.list_access_requests(dsa_id=dsa.dsa_id)) == 2


def test_review_uses_live_agreement_and_request_records() -> None:
    """Editing a returned request can detach it from its original agreement."""
    suite = ResearchCollabSuite()
    agreement = suite.create_dsa("a", "Trial", ["owner"])
    snapshot = must(suite.get_dsa(agreement.dsa_id))
    snapshot["parties"].append("outsider")
    assert agreement.parties == ["owner"]
    agreement.study_id = "b"
    request = must(suite.request_access(agreement.dsa_id, "reader", "Analysis"))
    assert suite.get_activity_feed("b")[0]["resource_id"] == request.request_id
    request.dsa_id = "missing"
    assert suite.review_access(request.request_id, False) is request
    assert suite.get_activity_feed()[-1]["study_id"] == ""
    assert suite.review_access("unknown", True) is None
    assert len(suite.get_activity_feed()) == 3
