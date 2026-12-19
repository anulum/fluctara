# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Purpose and action checks at the processing gate
"""Purpose and action checks at the processing gate."""

from __future__ import annotations

from pathlib import Path

from fluctara.privacy.registry import ProcessingAction, notice_version_for
from fluctara.privacy.rights import ProcessingGate
from tests.unit.privacy_rights_support import (
    open_store,
)


def test_gate_denies_an_undeclared_purpose(tmp_path: Path) -> None:
    """Processing for a purpose outside the registry is never allowed."""
    store = open_store(tmp_path / "rights.db")
    decision = ProcessingGate(store).check(
        "subject-a",
        "PUR-UNDECLARED",
        notice_version_for("PUR-UNDECLARED"),
        ProcessingAction.COLLECT,
    )
    assert (decision.allowed, decision.reason) == (False, "unknown_purpose")
    store.close()


def test_gate_allows_a_required_purpose_without_a_grant(tmp_path: Path) -> None:
    """Required purposes rest on a non-consent basis and need no recorded grant."""
    store = open_store(tmp_path / "rights.db")
    decision = ProcessingGate(store).check(
        "subject-a", "PUR-SESSION", notice_version_for("PUR-SESSION"), ProcessingAction.USE
    )
    assert (decision.allowed, decision.reason) == (True, "allow")
    store.close()


def test_gate_denies_an_action_the_purpose_does_not_declare(tmp_path: Path) -> None:
    """Account delivery collects, uses and exports; it never derives new data."""
    store = open_store(tmp_path / "rights.db")
    decision = ProcessingGate(store).check(
        "subject-a", "PUR-ACCOUNT", notice_version_for("PUR-ACCOUNT"), ProcessingAction.DERIVE
    )
    assert (decision.allowed, decision.reason) == (False, "unsupported_action")
    store.close()
