# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy choices, evidence and hold contracts
"""Grant, restriction, rectification-evidence, tombstone and hold contracts.

Every test drives the real SQLite journal and, where time matters, the store's own
clock parameter. Rows written through a separate connection stand for data an earlier
release or an operator restore left behind; each such test says so.
"""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

from fluctara.privacy.registry import ProcessingAction, notice_version_for
from fluctara.privacy.rights import GrantStatus, ProcessingGate, RightsJobStore, RightsOperation
from tests.unit.privacy_rights_support import (
    START,
    ManualClock,
    execute_sql,
    open_store,
)


def _grant(store: RightsJobStore, *, granted: bool, purpose_id: str = "PUR-DEVICE") -> None:
    """Record one current-notice decision for ``subject-a``."""
    store.record_grant(
        "subject-a",
        purpose_id,
        notice_version_for(purpose_id),
        granted=granted,
        decision_code="test.decision",
    )


def test_grant_for_an_undeclared_purpose_is_refused(tmp_path: Path) -> None:
    """Consent can only be recorded against a purpose the registry declares."""
    store = open_store(tmp_path / "rights.db")
    with pytest.raises(ValueError, match="unknown purpose"):
        store.record_grant(
            "subject-a",
            "PUR-UNDECLARED",
            notice_version_for("PUR-UNDECLARED"),
            granted=True,
            decision_code="test.granted",
        )
    store.close()


def test_grant_expiry_without_a_timezone_is_refused(tmp_path: Path) -> None:
    """An expiry without an offset cannot be compared safely, so it is not stored."""
    store = open_store(tmp_path / "rights.db")
    with pytest.raises(ValueError, match="expires_at must include a timezone"):
        store.record_grant(
            "subject-a",
            "PUR-DEVICE",
            notice_version_for("PUR-DEVICE"),
            granted=True,
            decision_code="test.granted",
            expires_at="2027-01-01T00:00:00",
        )
    store.close()


def test_active_grant_is_true_only_for_a_current_grant(tmp_path: Path) -> None:
    """``active_grant`` follows the latest decision for the current notice."""
    store = open_store(tmp_path / "rights.db")
    assert not store.active_grant("subject-a", "PUR-DEVICE", notice_version_for("PUR-DEVICE"))
    _grant(store, granted=True)
    assert store.active_grant("subject-a", "PUR-DEVICE", notice_version_for("PUR-DEVICE"))
    _grant(store, granted=False)
    assert not store.active_grant("subject-a", "PUR-DEVICE", notice_version_for("PUR-DEVICE"))
    store.close()


def test_grant_state_distinguishes_granted_withdrawn_and_absent(tmp_path: Path) -> None:
    """``grant_state`` is ``True``, ``False`` or ``None`` — never a guess."""
    store = open_store(tmp_path / "rights.db")
    assert store.grant_state("subject-a", "PUR-DEVICE", notice_version_for("PUR-DEVICE")) is None
    _grant(store, granted=True)
    assert store.grant_state("subject-a", "PUR-DEVICE", notice_version_for("PUR-DEVICE")) is True
    _grant(store, granted=False)
    assert store.grant_state("subject-a", "PUR-DEVICE", notice_version_for("PUR-DEVICE")) is False
    assert store.grant_state("subject-a", "PUR-DEVICE", "superseded-notice") is None
    store.close()


def test_grant_expires_when_the_store_clock_passes_its_expiry(tmp_path: Path) -> None:
    """A time-limited grant is honoured until its expiry and refused from then on."""
    clock = ManualClock()
    store = open_store(tmp_path / "rights.db", clock)
    store.record_grant(
        "subject-a",
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        granted=True,
        decision_code="test.granted",
        expires_at=(START + timedelta(hours=1)).isoformat(),
    )
    status = store.grant_status("subject-a", "PUR-DEVICE", notice_version_for("PUR-DEVICE"))
    assert status == GrantStatus.GRANTED
    clock.advance(3600)
    status = store.grant_status("subject-a", "PUR-DEVICE", notice_version_for("PUR-DEVICE"))
    assert status == GrantStatus.EXPIRED
    store.close()


def test_unreadable_stored_grant_expiry_counts_as_expired(tmp_path: Path) -> None:
    """A restored grant row whose expiry cannot be parsed fails closed as expired."""
    path = tmp_path / "rights.db"
    store = open_store(path)
    execute_sql(
        path,
        "INSERT INTO rights_grants(subject_id, purpose_id, notice_version, granted, "
        "decision_code, expires_at, created_at) VALUES(?,?,?,?,?,?,?)",
        (
            "subject-a",
            "PUR-DEVICE",
            notice_version_for("PUR-DEVICE"),
            1,
            "restore.granted",
            "not-a-timestamp",
            START.isoformat(),
        ),
    )
    status = store.grant_status("subject-a", "PUR-DEVICE", notice_version_for("PUR-DEVICE"))
    assert status == GrantStatus.EXPIRED
    store.close()


def test_restriction_for_an_undeclared_purpose_is_refused(tmp_path: Path) -> None:
    """Restrictions name a declared purpose or the ``*`` wildcard."""
    store = open_store(tmp_path / "rights.db")
    with pytest.raises(ValueError, match="unknown purpose"):
        store.set_restriction(
            "subject-a", "PUR-UNDECLARED", "restriction", active=True, decision_code="test.set"
        )
    store.close()


def test_restriction_kind_must_be_restriction_or_objection(tmp_path: Path) -> None:
    """No other restriction kind exists in the rights model."""
    store = open_store(tmp_path / "rights.db")
    with pytest.raises(ValueError, match="unsupported restriction kind"):
        store.set_restriction("subject-a", "*", "pause", active=True, decision_code="test.set")
    store.close()


def test_wildcard_objection_denies_a_required_purpose_as_objected(tmp_path: Path) -> None:
    """An objection to all purposes stops even non-optional processing with its own reason."""
    store = open_store(tmp_path / "rights.db")
    store.set_restriction("subject-a", "*", "objection", active=True, decision_code="test.objected")
    decision = ProcessingGate(store).check(
        "subject-a", "PUR-SESSION", notice_version_for("PUR-SESSION"), ProcessingAction.USE
    )
    assert (decision.allowed, decision.reason) == (False, "objected")
    store.close()


def test_latest_restrictions_report_only_the_newest_decision_per_purpose_and_kind(
    tmp_path: Path,
) -> None:
    """Lifting a restriction replaces it in the value-free listing."""
    store = open_store(tmp_path / "rights.db")
    store.set_restriction(
        "subject-a", "PUR-DEVICE", "restriction", active=True, decision_code="test.set"
    )
    store.set_restriction(
        "subject-a", "PUR-DEVICE", "restriction", active=False, decision_code="test.lifted"
    )
    store.set_restriction("subject-a", "*", "objection", active=True, decision_code="test.objected")

    listing = store.latest_restrictions("subject-a")

    assert [
        (row["purpose_id"], row["kind"], row["active"], row["decision_code"]) for row in listing
    ] == [
        ("*", "objection", True, "test.objected"),
        ("PUR-DEVICE", "restriction", False, "test.lifted"),
    ]
    assert store.latest_restrictions("subject-b") == []
    store.close()


def test_rejected_choice_purge_keeps_grants_and_restrictions_together(tmp_path: Path) -> None:
    """If SQLite rejects part of an erasure purge, neither grants nor restrictions are lost."""
    path = tmp_path / "rights.db"
    store = open_store(path)
    _grant(store, granted=True)
    store.set_restriction("subject-a", "*", "objection", active=True, decision_code="test.objected")
    execute_sql(
        path,
        "CREATE TRIGGER reject_purge BEFORE DELETE ON rights_restrictions "
        "BEGIN SELECT RAISE(ABORT, 'purge rejected'); END",
    )

    with pytest.raises(sqlite3.IntegrityError, match="purge rejected"):
        store.purge_subject_choices("subject-a")

    assert len(store.latest_grants("subject-a")) == 1
    assert len(store.latest_restrictions("subject-a")) == 1
    store.close()


def test_rectification_evidence_requires_matching_non_empty_fields(tmp_path: Path) -> None:
    """Before and after must describe the same, non-empty set of fields."""
    store = open_store(tmp_path / "rights.db")
    job = store.create_job("subject-a", RightsOperation.RECTIFICATION, "rectify-1")
    with pytest.raises(ValueError, match="non-empty and identical"):
        store.record_rectification_evidence("subject-a", job["job_id"], {}, {})
    with pytest.raises(ValueError, match="non-empty and identical"):
        store.record_rectification_evidence(
            "subject-a", job["job_id"], {"display_name": "A"}, {"locale": "sk"}
        )
    store.close()


def test_rectification_evidence_needs_the_subjects_rectification_job(tmp_path: Path) -> None:
    """Evidence cannot be attached to a foreign job or to a job of another operation."""
    store = open_store(tmp_path / "rights.db")
    rectify = store.create_job("subject-a", RightsOperation.RECTIFICATION, "rectify-1")
    access = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    with pytest.raises(ValueError, match="rectification job not found"):
        store.record_rectification_evidence(
            "subject-b", rectify["job_id"], {"locale": "en"}, {"locale": "sk"}
        )
    with pytest.raises(ValueError, match="rectification job not found"):
        store.record_rectification_evidence(
            "subject-a", access["job_id"], {"locale": "en"}, {"locale": "sk"}
        )
    assert store.rectification_evidence("subject-a", rectify["job_id"]) is None
    store.close()


def test_rectification_evidence_is_bound_to_the_first_recorded_values(tmp_path: Path) -> None:
    """Replaying a rectification job with different values is refused, not overwritten."""
    store = open_store(tmp_path / "rights.db")
    job = store.create_job("subject-a", RightsOperation.RECTIFICATION, "rectify-1")
    first = store.record_rectification_evidence(
        "subject-a", job["job_id"], {"locale": "en"}, {"locale": "sk"}
    )
    assert (
        store.record_rectification_evidence(
            "subject-a", job["job_id"], {"locale": "en"}, {"locale": "sk"}
        )
        == first
    )
    with pytest.raises(ValueError, match="bound to different rectification values"):
        store.record_rectification_evidence(
            "subject-a", job["job_id"], {"locale": "en"}, {"locale": "de"}
        )
    assert store.rectification_evidence("subject-a", job["job_id"]) == first
    store.close()


def test_rectification_evidence_is_unreadable_after_the_hmac_key_changes(tmp_path: Path) -> None:
    """Evidence is bound to the pseudonymous reference; a different key cannot rebind it."""
    path = tmp_path / "rights.db"
    original = open_store(path)
    job = original.create_job("subject-a", RightsOperation.RECTIFICATION, "rectify-1")
    recorded = original.record_rectification_evidence(
        "subject-a", job["job_id"], {"locale": "en"}, {"locale": "sk"}
    )
    assert original.rectification_evidence("subject-a", job["job_id"]) == recorded
    original.close()

    rotated = RightsJobStore(str(path), hmac_key=b"a-different-rights-key")
    assert rotated.rectification_evidence("subject-a", job["job_id"]) is None
    with pytest.raises(RuntimeError, match="rectification evidence write failed"):
        rotated.record_rectification_evidence(
            "subject-a", job["job_id"], {"locale": "en"}, {"locale": "sk"}
        )
    rotated.close()


def test_tombstone_for_an_undeclared_component_is_refused(tmp_path: Path) -> None:
    """Restore suppression only exists for declared manifest components."""
    store = open_store(tmp_path / "rights.db")
    with pytest.raises(ValueError, match="unknown manifest component"):
        store.add_tombstone("subject-a", "CMP-UNDECLARED", "job-a")
    store.close()


def _hold(
    store: RightsJobStore,
    *,
    component_id: str = "CMP-ORM",
    review_at: str,
    expires_at: str | None = None,
) -> str:
    """Record a coded hold for ``subject-a`` on ``component_id``."""
    return store.record_hold(
        "subject-a",
        component_id,
        reason_code="billing.statutory_record",
        authority_code="privacy.owner",
        authority_version="2026-07-30.1",
        review_at=review_at,
        expires_at=expires_at,
    )


def test_hold_for_an_undeclared_component_is_refused(tmp_path: Path) -> None:
    """A hold must name a declared manifest component."""
    store = open_store(tmp_path / "rights.db", ManualClock())
    with pytest.raises(ValueError, match="unknown manifest component"):
        _hold(
            store, component_id="CMP-UNDECLARED", review_at=(START + timedelta(days=1)).isoformat()
        )
    store.close()


def test_hold_review_without_a_timezone_is_refused(tmp_path: Path) -> None:
    """Review and expiry instants must carry an offset."""
    store = open_store(tmp_path / "rights.db", ManualClock())
    with pytest.raises(ValueError, match="must include a timezone"):
        _hold(store, review_at="2026-10-01T00:00:00")
    store.close()


def test_hold_that_has_already_expired_is_refused(tmp_path: Path) -> None:
    """A hold cannot be created with an expiry at or before the store clock."""
    store = open_store(tmp_path / "rights.db", ManualClock())
    with pytest.raises(ValueError, match="hold expiry must be in the future"):
        _hold(
            store,
            review_at=(START + timedelta(days=1)).isoformat(),
            expires_at=START.isoformat(),
        )
    store.close()


def test_hold_review_in_the_past_is_refused(tmp_path: Path) -> None:
    """A hold's first review must still lie ahead."""
    store = open_store(tmp_path / "rights.db", ManualClock())
    with pytest.raises(ValueError, match="hold review must be in the future"):
        _hold(store, review_at=(START - timedelta(seconds=1)).isoformat())
    store.close()


def test_hold_review_after_its_expiry_is_refused(tmp_path: Path) -> None:
    """A hold must be reviewed before it lapses."""
    store = open_store(tmp_path / "rights.db", ManualClock())
    with pytest.raises(ValueError, match="hold review cannot be after expiry"):
        _hold(
            store,
            review_at=(START + timedelta(days=2)).isoformat(),
            expires_at=(START + timedelta(days=1)).isoformat(),
        )
    store.close()


def test_expired_newer_hold_gives_way_to_an_older_open_ended_hold(tmp_path: Path) -> None:
    """Once a newer hold lapses, the older hold that is still in force governs erasure."""
    clock = ManualClock()
    store = open_store(tmp_path / "rights.db", clock)
    open_ended = _hold(store, review_at=(START + timedelta(days=30)).isoformat())
    clock.advance(60)
    lapsing = _hold(
        store,
        review_at=(clock() + timedelta(minutes=30)).isoformat(),
        expires_at=(clock() + timedelta(hours=1)).isoformat(),
    )
    active = store.active_hold("subject-a", "CMP-ORM")
    assert active is not None
    assert active["hold_id"] == lapsing

    clock.advance(3600)
    active = store.active_hold("subject-a", "CMP-ORM")
    assert active is not None
    assert active["hold_id"] == open_ended
    store.close()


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
