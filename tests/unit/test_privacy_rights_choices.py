# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Grant and restriction decisions in the SQLite journal
"""Grant and restriction decisions in the SQLite journal."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from fluctara.privacy.registry import ProcessingAction, notice_version_for
from fluctara.privacy.rights import GrantStatus, ProcessingGate, RightsJobStore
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


def test_biometric_write_uses_uninterrupted_consent(tmp_path: Path) -> None:
    """Same-time decisions, renewals and other purposes cannot mask a withdrawal."""
    purpose = "PUR-BIOMETRIC"
    version = notice_version_for(purpose)
    user = "subject-a"
    path = tmp_path / "rights.db"
    with closing(open_store(path, ManualClock())) as store:
        gate = ProcessingGate(store)
        assert gate.biometric_write(user, "stale")[0].reason == "missing_or_stale_notice"
        assert gate.biometric_write(user, version)[0].reason == "missing_grant"
        _grant(store, granted=True, purpose_id=purpose)
        _grant(store, granted=False)
        assert gate.biometric_write(user, version)[1] is None
        _grant(store, granted=False, purpose_id=purpose)
        blocked, boundary = gate.biometric_write(user, version)
        assert blocked.reason == "withdrawn" and boundary is not None
        for _ in range(2):
            _grant(store, granted=True, purpose_id=purpose)
            allowed, latest = gate.biometric_write(user, version)
            assert allowed.allowed and latest == boundary
        for scope, kind, active, reason in [
            ("*", "objection", True, "objected"),
            (purpose, "restriction", True, "restricted"),
            (purpose, "restriction", False, "objected"),
            ("*", "objection", False, "allow"),
        ]:
            store.set_restriction(user, scope, kind, active=active, decision_code="user.choice")
            decision, latest = gate.biometric_write(user, version)
            assert decision.reason == reason and latest == boundary
            assert decision == gate.check(user, purpose, version, ProcessingAction.COLLECT)
    with closing(open_store(path)) as reopened:
        _grant(reopened, granted=False, purpose_id=purpose)
        _grant(reopened, granted=True, purpose_id=purpose)
        allowed, latest = ProcessingGate(reopened).biometric_write(user, version)
        assert allowed.allowed and latest is not None and latest > boundary
