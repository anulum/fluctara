# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research collaboration agreements
"""Research collaboration agreements through the public suite."""

from __future__ import annotations

from fluctara.researchcollab.suite import ResearchCollabSuite


def test_create_dsa() -> None:
    """New agreements start in draft with the supplied parties."""
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("study1", "Sleep DSA", ["MIT", "Stanford"])
    assert dsa.dsa_id
    assert dsa.status == "draft"
    assert dsa.parties == ["MIT", "Stanford"]


def test_get_dsa() -> None:
    """An unknown identifier returns no agreement."""
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    result = eng.get_dsa(dsa.dsa_id)
    assert result is not None
    assert result["title"] == "T"
    assert eng.get_dsa("nonexistent") is None


def test_list_dsas_filter() -> None:
    """Filtering by study excludes agreements from other studies."""
    eng = ResearchCollabSuite()
    eng.create_dsa("s1", "A", ["X"])
    eng.create_dsa("s2", "B", ["Y"])
    eng.create_dsa("s1", "C", ["Z"])
    assert len(eng.list_dsas()) == 3
    assert len(eng.list_dsas(study_id="s1")) == 2


def test_activate_dsa() -> None:
    """Activation moves a draft into the active state."""
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    activated = eng.activate_dsa(dsa.dsa_id)
    assert activated is not None
    assert activated.status == "active"


def test_activate_dsa_invalid_status() -> None:
    """A revoked agreement cannot be activated again."""
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    eng.activate_dsa(dsa.dsa_id)
    eng.revoke_dsa(dsa.dsa_id)
    assert eng.activate_dsa(dsa.dsa_id) is None


def test_revoke_dsa() -> None:
    """Revocation succeeds only once."""
    eng = ResearchCollabSuite()
    dsa = eng.create_dsa("s1", "T", ["A"])
    revoked = eng.revoke_dsa(dsa.dsa_id)
    assert revoked is not None
    assert revoked.status == "revoked"
    assert eng.revoke_dsa(dsa.dsa_id) is None
