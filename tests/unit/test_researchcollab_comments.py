# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research collaboration comments
"""Research collaboration comments through the public suite."""

from __future__ import annotations

from fluctara.researchcollab.suite import ResearchCollabSuite


def test_add_and_list_comments() -> None:
    """A posted comment appears in its study."""
    eng = ResearchCollabSuite()
    c = eng.add_comment("s1", "alice", "Great study")
    assert c.comment_id
    assert c.body == "Great study"
    comments = eng.list_comments("s1")
    assert len(comments) == 1


def test_threaded_comments() -> None:
    """A thread includes the original message and its reply."""
    eng = ResearchCollabSuite()
    parent = eng.add_comment("s1", "alice", "Top-level")
    eng.add_comment("s1", "bob", "Reply", parent_id=parent.comment_id)
    thread = eng.get_thread("s1", parent.comment_id)
    assert len(thread) == 2
