# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent journal transaction boundaries
"""Check durability, rollback and account erasure through the rights store."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.privacy.cleanup_recovery import consent_change
from fluctara.privacy.registry import notice_version_for
from tests.unit.privacy_rights_support import open_store


def test_denial_and_cleanup_cannot_commit_apart(tmp_path: Path) -> None:
    """A failed insert must leave the last committed choice and no partial work."""
    path = tmp_path / "rights.db"
    purpose = "PUR-BIOMETRIC"
    version = notice_version_for(purpose)
    with closing(open_store(path)) as store, closing(sqlite3.connect(path)) as db:
        store.record_grant("alice", purpose, version, granted=True, decision_code="user.choice")
        db.execute(
            "CREATE TRIGGER unavailable BEFORE INSERT ON rights_pending_cleanup "
            "BEGIN SELECT RAISE(ABORT, 'unavailable'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="unavailable"):
            store.record_grant(
                "alice",
                purpose,
                version,
                granted=False,
                decision_code="user.withdrawal",
                erase_on_denial=True,
            )
        assert store.active_grant("alice", purpose, version)
        assert store.pending_cleanups() == []
        db.execute("DROP TRIGGER unavailable")
        store.record_grant(
            "alice",
            purpose,
            version,
            granted=False,
            decision_code="user.withdrawal",
            erase_on_denial=True,
        )
        assert [
            column[1] for column in db.execute("PRAGMA table_info(rights_pending_cleanup)")
        ] == ["subject_id", "purpose_id", "requested_at"]
    with closing(open_store(path)) as reopened:
        assert reopened.grant_state("alice", purpose, version) is False
        assert reopened.pending_cleanups() == [("alice", purpose)]
        reopened.repeat_cleanup("alice", purpose)
        reopened.repeat_cleanup("bob", purpose)
        assert reopened.purge_subject_choices("alice") == 2
        assert reopened.pending_cleanups() == [("bob", purpose)]


def test_ephemeral_consent_journal() -> None:
    """A memory-only service needs no sidecar files for its choices."""
    with closing(open_store(Path(":memory:"))) as store:
        with consent_change(store, "alice", "PUR-DEVICE"):
            store.repeat_cleanup("alice", "PUR-DEVICE")
        assert store.pending_purposes("alice") == {"PUR-DEVICE"}
