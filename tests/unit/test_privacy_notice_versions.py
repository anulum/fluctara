# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Per-purpose privacy notice version tests
"""Tests that each processing purpose carries, and is judged by, its own notice version."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from fluctara.privacy import registry
from fluctara.privacy.registry import (
    BASELINE_NOTICE_VERSION,
    PURPOSE_REGISTRY_VERSION,
    PURPOSES,
    ProcessingAction,
    notice_version_for,
    registry_projection,
)
from fluctara.privacy.rights import GrantStatus, ProcessingGate, RightsJobStore
from tests.unit.privacy_rights_support import open_store

CHANGED = "PUR-BIOMETRIC"
UNCHANGED = "PUR-PERSONALISE"
NEW_NOTICE = "2026-12-15.1"
SUBJECT = "user-1"


def _revise_notice(monkeypatch: pytest.MonkeyPatch, purpose_id: str, version: str) -> None:
    """Publish a new notice for one purpose, as a registry edit would."""
    monkeypatch.setitem(PURPOSES, purpose_id, replace(PURPOSES[purpose_id], notice_version=version))


def _grant(store: RightsJobStore, purpose_id: str, *, granted: bool = True) -> None:
    store.record_grant(
        SUBJECT,
        purpose_id,
        notice_version_for(purpose_id),
        granted=granted,
        decision_code="user.choice",
        decision_source="user.explicit_choice",
    )


def _allowed(store: RightsJobStore, purpose_id: str) -> tuple[bool, str]:
    decision = ProcessingGate(store).check(
        SUBJECT,
        purpose_id,
        notice_version_for(purpose_id),
        ProcessingAction.COLLECT,
        requested_subject_id=SUBJECT,
    )
    return decision.allowed, decision.reason


def test_every_purpose_declares_a_notice_version_no_later_than_the_registry() -> None:
    """The registry version moves with every notice change, so it is never the earlier one."""
    for purpose in PURPOSES.values():
        assert purpose.notice_version
        assert purpose.notice_version <= PURPOSE_REGISTRY_VERSION
        assert notice_version_for(purpose.id) == purpose.notice_version
    assert notice_version_for("PUR-UNKNOWN") == PURPOSE_REGISTRY_VERSION


def test_existing_decisions_keep_their_validity_at_the_baseline(tmp_path: Path) -> None:
    """Rows recorded with the former single version are current for every unrevised purpose."""
    store = open_store(tmp_path / "rights.db")
    store.record_grant(
        SUBJECT,
        CHANGED,
        BASELINE_NOTICE_VERSION,
        granted=True,
        decision_code="user.choice",
        decision_source="user.explicit_choice",
    )
    assert notice_version_for(CHANGED) == BASELINE_NOTICE_VERSION
    assert _allowed(store, CHANGED) == (True, "allow")


def test_a_revised_notice_voids_only_that_purposes_decision(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The other purpose stays granted; the revised one must be decided again."""
    store = open_store(tmp_path / "rights.db")
    _grant(store, CHANGED)
    _grant(store, UNCHANGED)
    assert _allowed(store, CHANGED) == (True, "allow")
    assert _allowed(store, UNCHANGED) == (True, "allow")

    _revise_notice(monkeypatch, CHANGED, NEW_NOTICE)

    assert _allowed(store, UNCHANGED) == (True, "allow")
    assert _allowed(store, CHANGED) == (False, "missing_grant")
    assert store.grant_status(SUBJECT, CHANGED, NEW_NOTICE) is GrantStatus.MISSING
    assert store.grant_status(SUBJECT, UNCHANGED, notice_version_for(UNCHANGED)) is (
        GrantStatus.GRANTED
    )

    _grant(store, CHANGED)
    assert _allowed(store, CHANGED) == (True, "allow")


def test_a_request_naming_the_earlier_notice_is_refused_as_stale(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A caller that still presents the superseded version is told so, whatever is stored."""
    store = open_store(tmp_path / "rights.db")
    _grant(store, CHANGED)
    earlier = notice_version_for(CHANGED)
    _revise_notice(monkeypatch, CHANGED, NEW_NOTICE)

    decision = ProcessingGate(store).check(
        SUBJECT, CHANGED, earlier, ProcessingAction.COLLECT, requested_subject_id=SUBJECT
    )

    assert (decision.allowed, decision.reason) == (False, "missing_or_stale_notice")


def test_the_listing_reports_a_decision_under_an_earlier_notice_as_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The stored row is still shown with its own version, beside the current one."""
    store = open_store(tmp_path / "rights.db")
    _grant(store, CHANGED)
    _grant(store, UNCHANGED)
    recorded = notice_version_for(CHANGED)
    _revise_notice(monkeypatch, CHANGED, NEW_NOTICE)

    listed = {row["purpose_id"]: row for row in store.latest_grants(SUBJECT)}

    assert listed[CHANGED]["notice_version"] == recorded
    assert listed[CHANGED]["current_notice_version"] == NEW_NOTICE
    assert listed[CHANGED]["state"] is GrantStatus.MISSING
    assert listed[UNCHANGED]["state"] is GrantStatus.GRANTED
    assert listed[UNCHANGED]["current_notice_version"] == notice_version_for(UNCHANGED)


def test_a_withdrawal_under_the_revised_notice_is_a_withdrawal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """After the revision a refusal is recorded against the new notice and reported as such."""
    store = open_store(tmp_path / "rights.db")
    _grant(store, CHANGED)
    _revise_notice(monkeypatch, CHANGED, NEW_NOTICE)

    _grant(store, CHANGED, granted=False)

    assert _allowed(store, CHANGED) == (False, "withdrawn")
    proofs = [proof for proof in store.grant_decisions(SUBJECT) if proof.purpose_id == CHANGED]
    assert [(proof.notice_version, proof.granted) for proof in proofs] == [
        (BASELINE_NOTICE_VERSION, True),
        (NEW_NOTICE, False),
    ]


def test_a_decision_for_a_purpose_no_longer_declared_is_listed_by_its_own_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A retired purpose has no current notice to compare with."""
    store = open_store(tmp_path / "rights.db")
    _grant(store, CHANGED)
    monkeypatch.delitem(PURPOSES, CHANGED)

    [row] = store.latest_grants(SUBJECT)

    assert row["state"] is GrantStatus.GRANTED
    assert row["current_notice_version"] == PURPOSE_REGISTRY_VERSION


def test_the_public_projection_publishes_each_purposes_notice_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A client reads the version to send with a decision from the purpose's own row."""
    _revise_notice(monkeypatch, CHANGED, NEW_NOTICE)

    rows = {row["id"]: row for row in registry_projection()["purposes"]}

    assert rows[CHANGED]["notice_version"] == NEW_NOTICE
    assert rows[UNCHANGED]["notice_version"] == registry.BASELINE_NOTICE_VERSION
