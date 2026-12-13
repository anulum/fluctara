# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Hub API Keys
"""Partner API keys are hashed at rest, rotatable and revocable.

Exercises memory storage and SQLite transaction boundaries. The store must never hold a key or its
secret part: only the public key id and an HMAC digest keyed from the auth secret.
Keys issued by the earlier scheme (``fluc_`` + 32 hex, stored in plaintext on the
partner row) keep validating before and after the one-time migration.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.hub.integrations import IntegrationHub, IssuedPartnerKey

SECRET = "hub-key-test-secret-current"
OLD_SECRET = "hub-key-test-secret-previous"
LEGACY_KEY = "fluc_" + "0123456789abcdef" * 2


@pytest.fixture(autouse=True)
def _auth_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate the current signing configuration for each case."""
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", SECRET)
    monkeypatch.delenv("FLUCTARA_AUTH_SECRET_PREVIOUS", raising=False)


def _stored_text(eng: IntegrationHub) -> str:
    """Every stored entity key and payload of the in-memory backend, as one string."""
    return json.dumps({k: v for k, v in eng._mem.items()}, default=str)


def _seed_legacy_partner(
    eng: IntegrationHub, pid: str = "legacy00001", key: str = LEGACY_KEY
) -> None:
    """Write a partner exactly as the earlier scheme did: plaintext key + SHA-256 index."""
    eng._store(
        "partner",
        pid,
        {
            "partner_id": pid,
            "name": "Old",
            "tier": "basic",
            "api_key": key,
            "contact_email": "",
            "rate_limit": 1000,
            "active": True,
            "created_at": "2026-11-01T00:00:00+00:00",
            "webhooks": [],
        },
    )
    eng._store("api_key", hashlib.sha256(key.encode()).hexdigest(), {"partner_id": pid})


@pytest.fixture
def database(tmp_path: Path) -> Iterator[Session]:
    """Use a separate file-backed store for each transaction interleaving."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "partners.db"))
    try:
        Base.metadata.tables[GenericStore.__tablename__].create(engine)
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


def _interrupt_migration(database: Session) -> IntegrationHub:
    """Reject the partner write after SQLite has committed the new digest."""
    hub = IntegrationHub(database)
    _seed_legacy_partner(hub)
    database.execute(
        text(
            "CREATE TRIGGER refuse_partner BEFORE UPDATE ON generic_store "
            "WHEN OLD.entity_type = 'partner' BEGIN SELECT RAISE(ABORT, 'interrupted'); END"
        )
    )
    database.commit()
    with pytest.raises(IntegrityError, match="interrupted"):
        hub.migrate_plaintext_api_keys(apply=True)
    database.rollback()
    database.execute(text("DROP TRIGGER refuse_partner"))
    database.commit()
    assert database.query(GenericStore).filter_by(entity_type="partner_key").count() == 1
    return hub


def _assert_migrated(database: Session) -> None:
    """Check the durable partner and index after a successful retry."""
    rows = database.query(GenericStore).all()
    assert {r.entity_type for r in rows} == {"partner", "partner_key"}
    assert all(LEGACY_KEY not in r.data_json for r in rows)


class TestIssuedKeys:
    """Check disclosure and lookup for newly issued partner keys."""

    def test_a_key_is_shown_once_and_never_stored(self) -> None:
        """Persist only the public ID and digest after issuance."""
        eng = IntegrationHub()
        issued = eng.register_partner("Acme")
        key = issued.api_key
        prefix, key_id, secret = key[:4], key[5:17], key[18:]
        assert (prefix, len(key), key[4], key[17]) == ("fluc", 61, "_", "_")
        assert key_id == issued.partner.api_key_id
        stored = _stored_text(eng)
        assert key not in stored and secret not in stored
        assert key_id in stored  # the public id is the lookup handle
        assert "api_key" not in (eng.get_partner(issued.partner.partner_id) or {})

    def test_the_key_validates_and_each_issue_is_distinct(self) -> None:
        """Resolve each random key to its own account."""
        eng = IntegrationHub()
        a, b = eng.register_partner("A"), eng.register_partner("B")
        assert a.api_key != b.api_key
        found = eng.validate_api_key(a.api_key)
        assert found is not None and found.partner_id == a.partner.partner_id

    @pytest.mark.parametrize(
        "candidate",
        [
            "",
            "invalid_key",
            "fluc_",
            "fluc_0123456789ab_short",
            "fluc_zzzzzzzzzzzz_" + "A" * 43,
            "FLUC_" + "0" * 32,
        ],
    )
    def test_malformed_keys_fold_to_none(self, candidate: str) -> None:
        """Reject malformed material without returning a partner."""
        eng = IntegrationHub()
        eng.register_partner("A")
        assert eng.validate_api_key(candidate) is None

    def test_a_wrong_secret_with_a_real_key_id_fails(self) -> None:
        """Require an exact secret even when the public ID matches."""
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        forged = (
            issued.api_key[:18] + ("B" if issued.api_key[18] != "B" else "C") + issued.api_key[19:]
        )
        assert eng.validate_api_key(forged) is None

    def test_an_inactive_partner_or_a_dangling_entity_folds_to_none(self) -> None:
        """Require an active partner behind every valid digest."""
        eng = IntegrationHub()
        inactive = eng.register_partner("I")
        eng._mutate("partner", inactive.partner.partner_id, lambda r: {**r, "active": False})
        assert eng.validate_api_key(inactive.api_key) is None
        gone = eng.register_partner("G")
        eng._delete("partner", gone.partner.partner_id)
        assert eng.validate_api_key(gone.api_key) is None

    def test_changing_the_auth_secret_without_a_previous_entry_invalidates_keys(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject old digests outside the configured transition window."""
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "a-completely-different-secret")
        assert eng.validate_api_key(issued.api_key) is None


class TestRotationAndRevocation:
    """Verify replacement, revocation and stale entity handling."""

    def test_rotation_invalidates_the_old_key_and_returns_a_new_one(self) -> None:
        """Accept only the replacement and remove the original digest."""
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        pid = issued.partner.partner_id
        rotated = eng.rotate_api_key(pid)
        assert rotated is not None
        assert rotated.partner.api_key_id != issued.partner.api_key_id
        assert eng.validate_api_key(issued.api_key) is None
        found = eng.validate_api_key(rotated.api_key)
        assert found is not None and found.partner_id == pid
        assert eng._load("partner_key", str(issued.partner.api_key_id)) is None
        stored = _stored_text(eng)
        assert rotated.api_key not in stored and issued.api_key not in stored

    def test_revocation_leaves_no_valid_key(self) -> None:
        """Clear issuance metadata and refuse the revoked key."""
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        assert eng.revoke_api_key(issued.partner.partner_id) is True
        assert eng.validate_api_key(issued.api_key) is None
        record = eng.get_partner(issued.partner.partner_id) or {}
        assert (record["api_key_id"], record["api_key_issued_at"]) == (None, None)

    def test_unknown_partners_are_refused(self) -> None:
        """Return absence for both operations on an unknown partner."""
        eng = IntegrationHub()
        assert eng.rotate_api_key("nope") is None
        assert eng.revoke_api_key("nope") is False

    def test_a_stale_entity_the_partner_no_longer_points_at_never_validates(self) -> None:
        # Defence in depth: even if the old entity survived a rotation, it is not trusted.
        """Refuse a surviving old entity after a successful replacement."""
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        kept = dict(eng._load("partner_key", str(issued.partner.api_key_id)) or {})
        eng.rotate_api_key(issued.partner.partner_id)
        eng._store("partner_key", str(issued.partner.api_key_id), kept)
        assert eng.validate_api_key(issued.api_key) is None

    def test_two_rotations_retire_the_displaced_key(self, database: Session) -> None:
        """A second issuer can finish first without leaving its digest behind."""
        hub = IntegrationHub(database)
        issued = hub.register_partner("Two writers")
        pid = issued.partner.partner_id
        earlier: list[IssuedPartnerKey] = []

        def finish_rotation(session: Session) -> None:
            """Complete another rotation between key creation and assignment."""
            with Session(session.get_bind()) as other:
                replacement = IntegrationHub(other).rotate_api_key(pid)
                assert replacement is not None
                earlier.append(replacement)

        event.listen(database, "after_commit", finish_rotation, once=True)
        latest = hub.rotate_api_key(pid)
        assert latest is not None
        assert hub.validate_api_key(issued.api_key) is None
        assert hub.validate_api_key(earlier[0].api_key) is None
        assert hub.validate_api_key(latest.api_key) is not None
        remaining = database.query(GenericStore).filter_by(entity_type="partner_key").one()
        assert remaining.entity_id == latest.partner.api_key_id

    def test_a_partner_deleted_mid_rotation_gets_no_key(self, database: Session) -> None:
        """A committed deletion between issuance and assignment retires the pending key."""
        eng = IntegrationHub(database)
        issued = eng.register_partner("A")
        pid = issued.partner.partner_id

        def remove_partner(session: Session) -> None:
            """Commit the competing deletion on an independent connection."""
            with Session(session.get_bind()) as other:
                other.query(GenericStore).filter_by(entity_type="partner", entity_id=pid).delete()
                other.commit()

        event.listen(database, "after_commit", remove_partner, once=True)
        assert eng.rotate_api_key(pid) is None
        keys = database.query(GenericStore).filter_by(entity_type="partner_key").all()
        assert [row.entity_id for row in keys] == [issued.partner.api_key_id]
        assert eng.revoke_api_key(pid) is False


class TestAuthSecretRotation:
    """Check lazy digest upgrades during signing secret changes."""

    def test_a_key_made_under_the_previous_secret_validates_and_is_rekeyed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Keep the key valid after retiring the previous signing secret."""
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET", OLD_SECRET)
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        entity = str(issued.partner.api_key_id)
        old_digest = (eng._load("partner_key", entity) or {})["digest"]
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET", SECRET)
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET_PREVIOUS", OLD_SECRET)
        assert eng.validate_api_key(issued.api_key) is not None
        new_digest = (eng._load("partner_key", entity) or {})["digest"]
        assert new_digest != old_digest
        monkeypatch.delenv("FLUCTARA_AUTH_SECRET_PREVIOUS")
        assert eng.validate_api_key(issued.api_key) is not None


class TestLegacyKeys:
    """Exercise old partner records across migration and recovery."""

    def test_an_unmigrated_row_still_validates_and_is_never_exported(self) -> None:
        """Keep legacy credentials usable and absent from partner views."""
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        found = eng.validate_api_key(LEGACY_KEY)
        assert found is not None and found.partner_id == "legacy00001"
        assert "api_key" not in (eng.get_partner("legacy00001") or {})
        assert all("api_key" not in p for p in eng.list_partners())
        assert eng.validate_api_key("fluc_" + "f" * 32) is None

    def test_a_dangling_or_mismatched_legacy_index_folds_to_none(self) -> None:
        """Check the original partner row before trusting its index."""
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        eng._delete("partner", "legacy00001")
        assert eng.validate_api_key(LEGACY_KEY) is None
        other = IntegrationHub()
        _seed_legacy_partner(other)
        other._mutate("partner", "legacy00001", lambda r: {**r, "api_key": "fluc_" + "e" * 32})
        assert other.validate_api_key(LEGACY_KEY) is None

    def test_dry_run_counts_and_apply_converts_in_bounded_batches(self) -> None:
        """Compare receipt counts with the remaining stored legacy records."""
        eng = IntegrationHub()
        keys = [f"fluc_{i:032x}" for i in range(3)]
        for i, key in enumerate(keys):
            _seed_legacy_partner(eng, pid=f"legacy{i:05d}", key=key)
        eng.register_partner("Modern")
        dry = eng.migrate_plaintext_api_keys()
        assert dry.to_json() == {
            "applied": False,
            "partners_scanned": 4,
            "plaintext_rows": 3,
            "converted": 0,
            "remaining": 3,
        }
        assert all(key in _stored_text(eng) for key in keys)
        first = eng.migrate_plaintext_api_keys(apply=True, batch_size=2)
        assert (first.converted, first.remaining) == (2, 1)
        second = eng.migrate_plaintext_api_keys(apply=True, batch_size=2)
        assert (second.plaintext_rows, second.converted, second.remaining) == (1, 1, 0)
        stored = _stored_text(eng)
        assert not any(key in stored for key in keys)
        assert all(eng.validate_api_key(key) is not None for key in keys)
        assert eng._load("api_key", hashlib.sha256(keys[0].encode()).hexdigest()) is None
        assert eng.migrate_plaintext_api_keys(apply=True).plaintext_rows == 0

    def test_the_batch_size_must_be_positive(self) -> None:
        """Reject migration requests that cannot make progress."""
        with pytest.raises(ValueError, match="at least 1"):
            IntegrationHub().migrate_plaintext_api_keys(apply=True, batch_size=0)

    def test_a_migrated_key_can_be_rotated_and_revoked(self) -> None:
        """Replace a migrated key with a fresh credential."""
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        eng.migrate_plaintext_api_keys(apply=True)
        rotated = eng.rotate_api_key("legacy00001")
        assert rotated is not None
        assert eng.validate_api_key(LEGACY_KEY) is None
        assert eng.validate_api_key(rotated.api_key) is not None

    def test_rotating_an_unmigrated_row_drops_its_plaintext_key(self) -> None:
        """Remove the plaintext credential when revoking before migration."""
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        assert eng.revoke_api_key("legacy00001") is True
        assert LEGACY_KEY not in _stored_text(eng)
        assert eng.validate_api_key(LEGACY_KEY) is None

    def test_an_interrupted_migration_keeps_the_key_valid_until_the_rerun(
        self, database: Session
    ) -> None:
        """A failed row write leaves the legacy key usable before and after retry."""
        eng = _interrupt_migration(database)
        assert eng.validate_api_key(LEGACY_KEY) is not None
        assert eng.migrate_plaintext_api_keys(apply=True).converted == 1
        assert eng.validate_api_key(LEGACY_KEY) is not None
        _assert_migrated(database)

    def test_a_row_rotated_during_the_pass_is_left_as_it_is(self, database: Session) -> None:
        """A concurrent rotation wins without being counted as a conversion."""
        eng = IntegrationHub(database)
        _seed_legacy_partner(eng)
        replacement: list[IssuedPartnerKey] = []

        def rotate(session: Session) -> None:
            """Rotate from a second session after the migration stores its digest."""
            with Session(session.get_bind()) as other:
                rotated = IntegrationHub(other).rotate_api_key("legacy00001")
                assert rotated is not None
                replacement.append(rotated)

        event.listen(database, "after_commit", rotate, once=True)
        report = eng.migrate_plaintext_api_keys(apply=True)
        assert (report.plaintext_rows, report.converted, report.remaining) == (1, 0, 0)
        rotated = replacement[0]
        assert (eng.get_partner("legacy00001") or {})["api_key_id"] == rotated.partner.api_key_id
        assert eng.validate_api_key(rotated.api_key) is not None
        assert eng.validate_api_key(LEGACY_KEY) is None
        assert database.query(GenericStore).filter_by(entity_type="partner_key").count() == 1

    def test_concurrent_migration_preserves_the_winning_digest(self, database: Session) -> None:
        """Two migrating sessions can share one digest but only one converts the row."""
        eng = IntegrationHub(database)
        _seed_legacy_partner(eng)

        def finish_first(session: Session) -> None:
            """Complete migration on another connection after the digest commit."""
            with Session(session.get_bind()) as other:
                assert IntegrationHub(other).migrate_plaintext_api_keys(apply=True).converted == 1

        event.listen(database, "after_commit", finish_first, once=True)
        report = eng.migrate_plaintext_api_keys(apply=True)
        assert (report.converted, report.remaining) == (0, 0)
        assert eng.validate_api_key(LEGACY_KEY) is not None
        _assert_migrated(database)

    def test_a_migrated_key_made_under_the_previous_secret_is_rekeyed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Move a migrated key and its partner reference to the new digest."""
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET", OLD_SECRET)
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        eng.migrate_plaintext_api_keys(apply=True)
        old_id = (eng.get_partner("legacy00001") or {})["api_key_id"]
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET", SECRET)
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET_PREVIOUS", OLD_SECRET)
        assert eng.validate_api_key(LEGACY_KEY) is not None
        new_id = (eng.get_partner("legacy00001") or {})["api_key_id"]
        assert new_id != old_id and eng._load("partner_key", old_id) is None
        monkeypatch.delenv("FLUCTARA_AUTH_SECRET_PREVIOUS")
        assert eng.validate_api_key(LEGACY_KEY) is not None

    def test_rekeying_an_interrupted_migration_leaves_the_row_for_the_rerun(
        self, monkeypatch: pytest.MonkeyPatch, database: Session
    ) -> None:
        """Rekey the surviving digest without committing the interrupted partner update."""
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET", OLD_SECRET)
        eng = _interrupt_migration(database)
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET", SECRET)
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET_PREVIOUS", OLD_SECRET)
        assert eng.validate_api_key(LEGACY_KEY) is not None
        assert "api_key_id" not in (eng._load("partner", "legacy00001") or {})
        assert eng.migrate_plaintext_api_keys(apply=True).converted == 1
        monkeypatch.delenv("FLUCTARA_AUTH_SECRET_PREVIOUS")
        assert eng.validate_api_key(LEGACY_KEY) is not None
        _assert_migrated(database)

    def test_a_forged_entity_under_a_migrated_id_is_not_trusted(self) -> None:
        """Reject an altered digest even at a known migration ID."""
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        eng.migrate_plaintext_api_keys(apply=True)
        entity = str((eng.get_partner("legacy00001") or {})["api_key_id"])
        eng._mutate("partner_key", entity, lambda r: {**r, "digest": "0" * 64})
        assert eng.validate_api_key(LEGACY_KEY) is None
