# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hypothesis stateful qualification of the privacy choice journal
"""Drive the rights journal through generated sequences of decisions, restrictions and purges.

A Hypothesis state machine keeps a plain model of every subject's purpose decisions and
restrictions beside a real SQLite rights journal. After every step it checks that the
journal reports the same status for each subject, purpose and notice version, the same
active restriction for each purpose, and that each new decision receives a sequence
number no earlier decision ever had, including after the subject's choices were purged.
Live biometric windows rely on that last property to drop state from a replaced grant.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from fluctara.privacy.registry import PURPOSES
from fluctara.privacy.rights import GrantStatus, RightsJobStore

SUBJECTS = ("subject-a", "subject-b")
PURPOSE_IDS = tuple(sorted(PURPOSES))[:3]
VERSIONS = ("notice-1", "notice-2")
KINDS = ("restriction", "objection")
HMAC_KEY = b"qualification-only-key-not-a-secret"


class RightsChoiceMachine(RuleBasedStateMachine):
    """Compare the rights journal with a model after every generated step."""

    def __init__(self) -> None:
        """Open an empty journal in a private temporary directory."""
        super().__init__()
        self._directory = tempfile.TemporaryDirectory()
        self.store = RightsJobStore(
            str(Path(self._directory.name) / "rights.db"), hmac_key=HMAC_KEY
        )
        self.decisions: dict[tuple[str, str], tuple[bool, str]] = {}
        self.restrictions: dict[tuple[str, str, str], bool] = {}
        self.sequences: set[int] = set()

    @rule(
        subject=st.sampled_from(SUBJECTS),
        purpose=st.sampled_from(PURPOSE_IDS),
        version=st.sampled_from(VERSIONS),
        granted=st.booleans(),
    )
    def decide(self, subject: str, purpose: str, version: str, granted: bool) -> None:
        """Record a grant or a withdrawal; its sequence must be new and the latest."""
        before = self.store.latest_grant_sequence(subject, purpose)
        self.store.record_grant(
            subject, purpose, version, granted=granted, decision_code="qualification.decision"
        )
        after = self.store.latest_grant_sequence(subject, purpose)
        assert after is not None
        assert after not in self.sequences
        assert before is None or after > before
        self.sequences.add(after)
        self.decisions[subject, purpose] = (granted, version)

    @rule(
        subject=st.sampled_from(SUBJECTS),
        scope=st.sampled_from((*PURPOSE_IDS, "*")),
        kind=st.sampled_from(KINDS),
        active=st.booleans(),
    )
    def restrict(self, subject: str, scope: str, kind: str, active: bool) -> None:
        """Set or clear a restriction or objection for one purpose or for all of them."""
        self.store.set_restriction(
            subject, scope, kind, active=active, decision_code="qualification.restriction"
        )
        self.restrictions[subject, scope, kind] = active

    @rule(subject=st.sampled_from(SUBJECTS))
    def purge(self, subject: str) -> None:
        """Erase one subject's decisions and restrictions, leaving the other subject's."""
        self.store.purge_subject_choices(subject)
        self.decisions = {key: value for key, value in self.decisions.items() if key[0] != subject}
        self.restrictions = {
            key: value for key, value in self.restrictions.items() if key[0] != subject
        }

    @invariant()
    def statuses_match_the_model(self) -> None:
        """Only the latest decision counts, and only for the notice version it names."""
        for subject in SUBJECTS:
            for purpose in PURPOSE_IDS:
                latest = self.decisions.get((subject, purpose))
                if latest is None:
                    assert self.store.latest_grant_sequence(subject, purpose) is None
                for version in VERSIONS:
                    if latest is None or latest[1] != version:
                        expected = GrantStatus.MISSING
                    else:
                        expected = GrantStatus.GRANTED if latest[0] else GrantStatus.WITHDRAWN
                    assert self.store.grant_status(subject, purpose, version) == expected

    @invariant()
    def restrictions_match_the_model(self) -> None:
        """A restriction outranks an objection, and a global scope covers every purpose."""
        for subject in SUBJECTS:
            for purpose in PURPOSE_IDS:
                active = {
                    kind
                    for (owner, scope, kind), on in self.restrictions.items()
                    if owner == subject and scope in (purpose, "*") and on
                }
                expected = (
                    "restricted"
                    if "restriction" in active
                    else "objected"
                    if "objection" in active
                    else None
                )
                assert self.store.active_restriction(subject, purpose) == expected

    def teardown(self) -> None:
        """Close the journal and remove its directory."""
        self.store.close()
        self._directory.cleanup()


RightsChoiceMachine.TestCase.settings = settings(
    max_examples=60, stateful_step_count=40, derandomize=True, deadline=None
)
test_rights_choice_journal_matches_its_model = RightsChoiceMachine.TestCase
