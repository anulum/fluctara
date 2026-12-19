# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research collaboration sites
"""Research collaboration sites through the public suite."""

from __future__ import annotations

from fluctara.researchcollab.suite import ResearchCollabSuite


def test_add_site() -> None:
    """Registration creates a site in the planning state."""
    eng = ResearchCollabSuite()
    site = eng.add_site("s1", "Site A", "MIT", "Dr. Smith", 50)
    assert site.site_id
    assert site.target_enrollment == 50
    assert site.status == "planning"


def test_update_site_status() -> None:
    """The status changes only for a known site."""
    eng = ResearchCollabSuite()
    site = eng.add_site("s1", "A", "MIT", "Dr. X")
    updated = eng.update_site_status(site.site_id, "recruiting")
    assert updated is not None
    assert updated.status == "recruiting"
    assert eng.update_site_status("nonexistent", "active") is None


def test_update_enrollment() -> None:
    """Enrollment updates require an existing site."""
    eng = ResearchCollabSuite()
    site = eng.add_site("s1", "A", "MIT", "Dr. X", target_enrollment=100)
    updated = eng.update_enrollment(site.site_id, 42)
    assert updated is not None
    assert updated.current_enrollment == 42
    assert eng.update_enrollment("nonexistent", 1) is None


def test_list_sites() -> None:
    """Filtering sites by study excludes unrelated locations."""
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
