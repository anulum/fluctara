# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Email-change record tests
"""Real SQLite recovery checks for the email-change identity boundary."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.platform.email_change_records import (
    approve_email_change_authority,
    issue_email_change,
)
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.store import UserStore


def test_confirmation_holds_both_rights_and_revokes_refresh(tmp_path: Path) -> None:
    """One commit changes identity, reserves the old address and burns sessions."""
    db = tmp_path / "auth.db"
    users = UserStore(db)
    refresh = RefreshTokenStore(db)
    account = users.create_user("old@example.test", "Owner", "valid-password")
    refresh.issue(account.id, "prior-refresh")
    issued = users.request_email_change(account.id, "NEW@example.test")
    assert issued is not None
    assert issued.new_email == "new@example.test"
    assert users.get_user(account.id) == account

    result = users.confirm_email_change(account.id, issued.new_email, issued.token)
    assert result is not None
    assert result.old_email == "old@example.test"
    assert result.security_epoch == 1
    assert users.session_epoch(account.id) == 1
    assert users.has_operator_suspension(account.id)
    assert users.has_grant_suspension(account.id)
    assert not refresh.is_active("prior-refresh")
    assert users.verify_password("new@example.test", "valid-password") is not None
    assert users.verify_password("old@example.test", "valid-password") is None
    assert users.confirm_email_change(account.id, issued.new_email, issued.token) is None
    with pytest.raises(ValueError, match="unavailable"):
        users.create_user("OLD@example.test", "Other", "valid-password")

    users.close()
    reopened = UserStore(db)
    assert reopened.session_epoch(account.id) == 1
    assert reopened.has_operator_suspension(account.id)
    assert reopened.has_grant_suspension(account.id)
    with pytest.raises(ValueError, match="unavailable"):
        reopened.create_user("old@example.test", "Other", "valid-password")


def test_reissued_proof_and_address_collision_are_refused(tmp_path: Path) -> None:
    """A replacement proof invalidates its predecessor; occupied email stays private."""
    users = UserStore(tmp_path / "auth.db")
    owner = users.create_user("old@example.test", "Owner", "valid-password")
    users.create_user("occupied@example.test", "Other", "valid-password")
    first = users.request_email_change(owner.id, "new@example.test")
    replacement = users.request_email_change(owner.id, "new@example.test")
    assert first is not None and replacement is not None
    assert users.confirm_email_change(owner.id, first.new_email, first.token) is None
    assert users.request_email_change(owner.id, "occupied@example.test") is None
    assert users.confirm_email_change(owner.id, replacement.new_email, replacement.token)


def test_failed_commit_keeps_proof_and_identity_unchanged(tmp_path: Path) -> None:
    """A reservation conflict rolls the entire auth transition back."""
    db = tmp_path / "auth.db"
    users = UserStore(db)
    owner = users.create_user("old@example.test", "Owner", "valid-password")
    proof = users.request_email_change(owner.id, "new@example.test")
    assert proof is not None
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "INSERT INTO email_change_reservations "
            "(email, user_id, change_id, created_at) VALUES (?, ?, ?, ?)",
            (owner.email, owner.id, "conflict", "2026-01-01T00:00:00+00:00"),
        )
    with pytest.raises(sqlite3.IntegrityError):
        users.confirm_email_change(owner.id, proof.new_email, proof.token)
    assert users.get_user(owner.id) == owner
    assert users.session_epoch(owner.id) == 0
    assert not users.has_grant_suspension(owner.id)
    assert not users.has_operator_suspension(owner.id)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("DELETE FROM email_change_reservations WHERE change_id = ?", ("conflict",))
    assert users.confirm_email_change(owner.id, proof.new_email, proof.token)


def test_unverified_and_expired_proofs_do_not_change_identity(tmp_path: Path) -> None:
    """Verification and expiry gates prevent a stale proof from taking the account."""
    db = tmp_path / "auth.db"
    users = UserStore(db)
    unverified = users.create_user(
        "unverified@example.test", "Unverified", "valid-password", email_verified=False
    )
    assert users.request_email_change(unverified.id, "other@example.test") is None
    owner = users.create_user("old@example.test", "Owner", "valid-password")
    assert users.request_email_change(owner.id, owner.email) is None
    proof = users.request_email_change(owner.id, "new@example.test")
    assert proof is not None
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "UPDATE email_change_requests SET expires_at = ? WHERE id = ?",
            ("2020-01-01T00:00:00+00:00", proof.id),
        )
    assert users.confirm_email_change(owner.id, proof.new_email, proof.token) is None
    assert users.get_user(owner.id) == owner
    assert users.session_epoch(owner.id) == 0


def test_independent_approvals_are_durable_and_idempotent(tmp_path: Path) -> None:
    """No self-approval or stale transition can clear either identity hold."""
    db = tmp_path / "auth.db"
    users = UserStore(db)
    owner = users.create_user("old@example.test", "Owner", "valid-password")
    approver = users.create_user("approver@example.test", "Approver", "valid-password")
    assert users.pending_email_change(approver.id) is None
    proof = users.request_email_change(owner.id, "new@example.test")
    assert proof is not None
    transition = users.confirm_email_change(owner.id, proof.new_email, proof.token)
    assert transition is not None
    assert users.pending_email_change(owner.id) == transition
    assert not users.approve_email_change_authority(
        user_id=owner.id,
        approver_user_id=owner.id,
        change_id=transition.id,
        authority="grant",
    )
    assert not users.approve_email_change_authority(
        user_id=owner.id,
        approver_user_id=approver.id,
        change_id="wrong-change",
        authority="grant",
    )
    assert users.approve_email_change_authority(
        user_id=owner.id,
        approver_user_id=approver.id,
        change_id=transition.id,
        authority="operator",
    )
    assert not users.has_operator_suspension(owner.id)
    assert users.has_grant_suspension(owner.id)
    assert users.approve_email_change_authority(
        user_id=owner.id,
        approver_user_id=approver.id,
        change_id=transition.id,
        authority="operator",
    )
    assert users.approve_email_change_authority(
        user_id=owner.id,
        approver_user_id=approver.id,
        change_id=transition.id,
        authority="grant",
    )
    assert not users.has_grant_suspension(owner.id)
    users.close()
    reopened = UserStore(db)
    assert reopened.pending_email_change(owner.id) == transition
    assert not reopened.has_operator_suspension(owner.id)
    assert not reopened.has_grant_suspension(owner.id)
    with pytest.raises(ValueError, match="unavailable"):
        reopened.create_user("old@example.test", "Other", "valid-password")

    next_proof = reopened.request_email_change(owner.id, "later@example.test")
    assert next_proof is not None
    next_transition = reopened.confirm_email_change(
        owner.id, next_proof.new_email, next_proof.token
    )
    assert next_transition is not None
    assert reopened.pending_email_change(owner.id) == next_transition
    assert not reopened.approve_email_change_authority(
        user_id=owner.id,
        approver_user_id=approver.id,
        change_id=transition.id,
        authority="grant",
    )
    assert reopened.approve_email_change_authority(
        user_id=owner.id,
        approver_user_id=approver.id,
        change_id=next_transition.id,
        authority="grant",
    )


def test_proof_collision_rolls_back_reissue_without_burning_first_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed proof insert cannot consume a previously deliverable proof."""
    users = UserStore(tmp_path / "auth.db")
    owner = users.create_user("old@example.test", "Owner", "valid-password")
    monkeypatch.setattr(
        "fluctara.platform.email_change_records.secrets.token_urlsafe",
        lambda _size: "same-proof-material",
    )
    first = users.request_email_change(owner.id, "first@example.test")
    assert first is not None
    with pytest.raises(sqlite3.IntegrityError):
        users.request_email_change(owner.id, "second@example.test")
    assert users.confirm_email_change(owner.id, first.new_email, first.token) is not None


def test_exhausted_security_epoch_cannot_partially_change_identity(tmp_path: Path) -> None:
    """Epoch exhaustion keeps the proof and old account state intact."""
    db = tmp_path / "auth.db"
    users = UserStore(db)
    owner = users.create_user("old@example.test", "Owner", "valid-password")
    proof = users.request_email_change(owner.id, "new@example.test")
    assert proof is not None
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE users SET security_epoch = ? WHERE id = ?", (2**63 - 1, owner.id))
    with pytest.raises(RuntimeError, match="exhausted"):
        users.confirm_email_change(owner.id, proof.new_email, proof.token)
    assert users.get_user(owner.id) == owner
    with closing(sqlite3.connect(db)) as conn, conn:
        assert conn.execute(
            "SELECT consumed_at FROM email_change_requests WHERE id = ?", (proof.id,)
        ).fetchone() == (None,)
        conn.execute("UPDATE users SET security_epoch = 0 WHERE id = ?", (owner.id,))
    assert users.confirm_email_change(owner.id, proof.new_email, proof.token) is not None


def test_email_change_validation_unsuspended_noop_and_approval_rollback(tmp_path: Path) -> None:
    """Invalid TTL/authority raise; cleared hold returns False; failed insert rolls back."""
    db = tmp_path / "auth.db"
    users = UserStore(db)
    owner = users.create_user("old@example.test", "Owner", "valid-password")
    approver = users.create_user("approver@example.test", "Approver", "valid-password")
    assert users.pending_email_change(approver.id) is None
    proof = users.request_email_change(owner.id, "new@example.test")
    assert proof is not None
    transition = users.confirm_email_change(owner.id, proof.new_email, proof.token)
    assert transition is not None

    with closing(sqlite3.connect(db)) as conn, conn:
        conn.row_factory = sqlite3.Row
        with pytest.raises(ValueError, match="lifetime must be positive"):
            issue_email_change(conn, user_id=owner.id, new_email="x@example.test", ttl_seconds=0)
        # An unknown authority breaks the typed signature on purpose, so it is called untyped.
        approve_untyped: Callable[..., object] = approve_email_change_authority
        with pytest.raises(ValueError, match="Unknown email-change authority"):
            approve_untyped(
                conn,
                user_id=owner.id,
                approver_user_id=approver.id,
                change_id=transition.id,
                authority="unknown",
            )
        conn.execute("UPDATE users SET grant_suspended = 0 WHERE id = ?", (owner.id,))
        conn.commit()
    assert not users.approve_email_change_authority(
        user_id=owner.id,
        approver_user_id=approver.id,
        change_id=transition.id,
        authority="grant",
    )

    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "CREATE TRIGGER reject_email_approval "
            "BEFORE INSERT ON email_change_approvals "
            "BEGIN SELECT RAISE(ABORT, 'approval blocked'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="approval blocked"):
        users.approve_email_change_authority(
            user_id=owner.id,
            approver_user_id=approver.id,
            change_id=transition.id,
            authority="operator",
        )
    assert users.has_operator_suspension(owner.id)
