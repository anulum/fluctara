# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Grant authority store tests
"""Exercise atomic grant conflicts and identity binding on an isolated SQLite file."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from fluctara.billing.grant_authority_store import GrantAction, GrantAuthorityStore, GrantConflict
from fluctara.billing.sqlite_store import SQLiteBillingStore


def _action(operation_id: str, *, action: str = "apply", user_id: str = "owner-1") -> GrantAction:
    """Construct one deterministic action on a synthetic account and address."""
    if action not in ("apply", "revoke"):
        raise ValueError("Unsupported test action")
    return GrantAction(
        operation_id=operation_id,
        action="apply" if action == "apply" else "revoke",
        target_user_id=user_id,
        email="owner@example.test",
        tier="ENTERPRISE" if action == "apply" else "FREE",
        reason="owner lifetime access",
        operator_user_id="independent-operator",
        preview_sha256="a" * 64,
    )


def test_atomic_replay_conflict_revoke_and_regrant(tmp_path: Path) -> None:
    """One key has one meaning; a binding cannot be stolen by another user."""
    billing = SQLiteBillingStore(str(tmp_path / "billing.db"))
    authority = GrantAuthorityStore(billing)
    first = _action("grant-owner-operation-1001")
    receipt, replayed = authority.apply(first)
    assert receipt["operation_id"] == first.operation_id
    assert replayed is False
    bound = authority.read_grant(first.email)
    assert bound is not None and bound["bound_user_id"] == "owner-1"
    assert authority.apply(first)[1] is True
    with pytest.raises(GrantConflict, match="Operation ID"):
        authority.apply(replace(first, tier="PRO"))
    with pytest.raises(GrantConflict, match="different account"):
        authority.apply(_action("grant-owner-operation-1002", user_id="owner-2"))
    with pytest.raises(GrantConflict, match="different terms"):
        authority.apply(replace(_action("grant-owner-operation-1003"), tier="PRO"))
    assert authority.apply(_action("grant-owner-operation-1004"))[1] is False

    with pytest.raises(GrantConflict, match="different account"):
        authority.apply(_action("grant-owner-operation-1005", action="revoke", user_id="owner-2"))
    revoked = _action("grant-owner-operation-1006", action="revoke")
    assert authority.apply(revoked)[1] is False
    assert authority.read_grant(first.email) is None
    tombstone = authority.read_revocation(first.email)
    assert tombstone is not None and tombstone["user_id"] == "owner-1"
    assert authority.apply(revoked)[1] is True
    with pytest.raises(GrantConflict, match="different account"):
        authority.apply(_action("grant-owner-operation-1007", action="revoke", user_id="owner-2"))
    assert authority.apply(_action("grant-owner-operation-1008"))[1] is False
    assert authority.read_revocation(first.email) is None
    restored = authority.read_grant(first.email)
    assert restored is not None and restored["bound_user_id"] == "owner-1"
    billing.close()


def test_configured_grant_can_bind_and_transfer_without_losing_user_id(tmp_path: Path) -> None:
    """A legacy row is bound once and the binding follows an approved transfer."""
    billing = SQLiteBillingStore(str(tmp_path / "billing.db"))
    billing.upsert_grants(
        [
            {
                "email": "owner@example.test",
                "tier": "ENTERPRISE",
                "reason": "owner lifetime access",
                "expires_at": None,
                "created_at": "2026-09-19T00:00:00+00:00",
            }
        ]
    )
    authority = GrantAuthorityStore(billing)
    legacy = authority.read_grant("owner@example.test")
    assert legacy is not None and legacy["bound_user_id"] is None
    assert not authority.is_retired("owner@example.test")
    assert authority.apply(_action("grant-owner-operation-1009"))[1] is False
    assert billing.transfer_grant(
        "owner@example.test", "new-owner@example.test", "identity-change-1"
    )
    assert authority.read_grant("owner@example.test") is None
    moved = authority.read_grant("new-owner@example.test")
    assert moved is not None and moved["bound_user_id"] == "owner-1"
    assert authority.is_retired("owner@example.test")
    assert billing.transfer_grant(
        "owner@example.test", "new-owner@example.test", "identity-change-1"
    )
    assert not billing.transfer_grant(
        "owner@example.test", "new-owner@example.test", "wrong-change-id"
    )
    with pytest.raises(GrantConflict, match="retired"):
        authority.apply(_action("grant-owner-operation-1010"))
    billing.close()


def test_transfer_grant_rolls_back_atomically_on_retirement_insert_failure(tmp_path: Path) -> None:
    """A failure inserting the retirement tombstone rolls back the entire grant transfer."""
    db_path = tmp_path / "billing.db"
    billing = SQLiteBillingStore(str(db_path))
    try:
        billing.upsert_grants(
            [
                {
                    "email": "rollback@example.test",
                    "tier": "PRO",
                    "reason": "rollback test",
                    "expires_at": None,
                    "created_at": "2026-09-19T00:00:00+00:00",
                }
            ]
        )
        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.execute(
                "CREATE TRIGGER reject_grant_retirement "
                "BEFORE INSERT ON grant_retirements "
                "BEGIN SELECT RAISE(ABORT, 'retirement blocked'); END"
            )
        with pytest.raises(sqlite3.IntegrityError, match="retirement blocked"):
            billing.transfer_grant("rollback@example.test", "moved@example.test", "change-rb")
        assert billing.get_grant("rollback@example.test") is not None
        assert billing.get_grant("moved@example.test") is None
    finally:
        billing.close()

    missing_db = tmp_path / "missing_receipt.db"
    missing_billing = SQLiteBillingStore(str(missing_db))
    try:
        with closing(sqlite3.connect(missing_db)) as conn, conn:
            conn.execute(
                "CREATE TRIGGER drop_committed_grant_action "
                "AFTER INSERT ON grant_actions "
                "BEGIN "
                "DELETE FROM grant_actions WHERE operation_id = NEW.operation_id; "
                "END"
            )
        with pytest.raises(RuntimeError, match="Committed grant action has no receipt"):
            GrantAuthorityStore(missing_billing).apply(_action("grant-missing-receipt-1"))
    finally:
        missing_billing.close()
