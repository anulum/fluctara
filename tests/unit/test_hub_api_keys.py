# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Hub API Keys
"""Partner API keys are hashed at rest, rotatable and revocable.

Runs on the mixin's in-memory backend. The store must never hold a key or its
secret part: only the public key id and an HMAC digest keyed from the auth secret.
Keys issued by the earlier scheme (``fluc_`` + 32 hex, stored in plaintext on the
partner row) keep validating before and after the one-time migration.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from fluctara.hub.integrations import IntegrationHub

SECRET = "hub-key-test-secret-current"
OLD_SECRET = "hub-key-test-secret-previous"
LEGACY_KEY = "fluc_" + "0123456789abcdef" * 2


@pytest.fixture(autouse=True)
def _auth_secret(monkeypatch: pytest.MonkeyPatch) -> None:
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


class TestIssuedKeys:
    def test_a_key_is_shown_once_and_never_stored(self) -> None:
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
        eng = IntegrationHub()
        eng.register_partner("A")
        assert eng.validate_api_key(candidate) is None

    def test_a_wrong_secret_with_a_real_key_id_fails(self) -> None:
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        forged = (
            issued.api_key[:18] + ("B" if issued.api_key[18] != "B" else "C") + issued.api_key[19:]
        )
        assert eng.validate_api_key(forged) is None

    def test_an_inactive_partner_or_a_dangling_entity_folds_to_none(self) -> None:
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
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "a-completely-different-secret")
        assert eng.validate_api_key(issued.api_key) is None


class TestRotationAndRevocation:
    def test_rotation_invalidates_the_old_key_and_returns_a_new_one(self) -> None:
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
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        assert eng.revoke_api_key(issued.partner.partner_id) is True
        assert eng.validate_api_key(issued.api_key) is None
        record = eng.get_partner(issued.partner.partner_id) or {}
        assert (record["api_key_id"], record["api_key_issued_at"]) == (None, None)

    def test_unknown_partners_are_refused(self) -> None:
        eng = IntegrationHub()
        assert eng.rotate_api_key("nope") is None
        assert eng.revoke_api_key("nope") is False

    def test_a_stale_entity_the_partner_no_longer_points_at_never_validates(self) -> None:
        # Defence in depth: even if the old entity survived a rotation, it is not trusted.
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        kept = dict(eng._load("partner_key", str(issued.partner.api_key_id)) or {})
        eng.rotate_api_key(issued.partner.partner_id)
        eng._store("partner_key", str(issued.partner.api_key_id), kept)
        assert eng.validate_api_key(issued.api_key) is None

    def test_a_partner_deleted_mid_rotation_gets_no_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        eng = IntegrationHub()
        issued = eng.register_partner("A")
        pid = issued.partner.partner_id
        monkeypatch.setattr(eng, "_mutate", lambda *args, **kwargs: None)
        before = {k for k in eng._mem if k.startswith("partner_key:")}
        assert eng.rotate_api_key(pid) is None
        assert {k for k in eng._mem if k.startswith("partner_key:")} == before
        assert eng.revoke_api_key(pid) is False


class TestAuthSecretRotation:
    def test_a_key_made_under_the_previous_secret_validates_and_is_rekeyed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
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
    def test_an_unmigrated_row_still_validates_and_is_never_exported(self) -> None:
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        found = eng.validate_api_key(LEGACY_KEY)
        assert found is not None and found.partner_id == "legacy00001"
        assert "api_key" not in (eng.get_partner("legacy00001") or {})
        assert all("api_key" not in p for p in eng.list_partners())
        assert eng.validate_api_key("fluc_" + "f" * 32) is None

    def test_a_dangling_or_mismatched_legacy_index_folds_to_none(self) -> None:
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        eng._delete("partner", "legacy00001")
        assert eng.validate_api_key(LEGACY_KEY) is None
        other = IntegrationHub()
        _seed_legacy_partner(other)
        other._mutate("partner", "legacy00001", lambda r: {**r, "api_key": "fluc_" + "e" * 32})
        assert other.validate_api_key(LEGACY_KEY) is None

    def test_dry_run_counts_and_apply_converts_in_bounded_batches(self) -> None:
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
        with pytest.raises(ValueError, match="at least 1"):
            IntegrationHub().migrate_plaintext_api_keys(apply=True, batch_size=0)

    def test_a_migrated_key_can_be_rotated_and_revoked(self) -> None:
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        eng.migrate_plaintext_api_keys(apply=True)
        rotated = eng.rotate_api_key("legacy00001")
        assert rotated is not None
        assert eng.validate_api_key(LEGACY_KEY) is None
        assert eng.validate_api_key(rotated.api_key) is not None

    def test_rotating_an_unmigrated_row_drops_its_plaintext_key(self) -> None:
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        assert eng.revoke_api_key("legacy00001") is True
        assert LEGACY_KEY not in _stored_text(eng)
        assert eng.validate_api_key(LEGACY_KEY) is None

    def test_an_interrupted_migration_keeps_the_key_valid_until_the_rerun(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The entity is written but the partner row is not updated (crash between writes).
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        real_mutate = eng._mutate
        monkeypatch.setattr(eng, "_mutate", lambda *args, **kwargs: None)
        eng.migrate_plaintext_api_keys(apply=True)
        monkeypatch.setattr(eng, "_mutate", real_mutate)
        assert eng.validate_api_key(LEGACY_KEY) is not None
        assert eng.migrate_plaintext_api_keys(apply=True).converted == 1
        assert eng.validate_api_key(LEGACY_KEY) is not None
        assert LEGACY_KEY not in _stored_text(eng)

    def test_a_row_rotated_during_the_pass_is_left_as_it_is(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        # Copies: the in-memory backend hands back live records, which the rotation edits.
        stale: list[dict[str, Any]] = [dict(r) for r in eng._list_entities("partner", limit=None)]
        rotated = eng.rotate_api_key("legacy00001")
        assert rotated is not None
        monkeypatch.setattr(eng, "_list_entities", lambda *args, **kwargs: stale)
        eng.migrate_plaintext_api_keys(apply=True)
        assert (eng.get_partner("legacy00001") or {})["api_key_id"] == rotated.partner.api_key_id
        assert eng.validate_api_key(rotated.api_key) is not None
        assert eng.validate_api_key(LEGACY_KEY) is None

    def test_a_migrated_key_made_under_the_previous_secret_is_rekeyed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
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
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Entity written under the previous secret, row never updated: re-keying the
        # entity must not point the row at it; the plaintext keeps the key valid.
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET", OLD_SECRET)
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        real_mutate = eng._mutate
        monkeypatch.setattr(eng, "_mutate", lambda *args, **kwargs: None)
        eng.migrate_plaintext_api_keys(apply=True)
        monkeypatch.setattr(eng, "_mutate", real_mutate)
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET", SECRET)
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET_PREVIOUS", OLD_SECRET)
        assert eng.validate_api_key(LEGACY_KEY) is not None
        assert "api_key_id" not in (eng._load("partner", "legacy00001") or {})
        assert eng.migrate_plaintext_api_keys(apply=True).converted == 1
        monkeypatch.delenv("FLUCTARA_AUTH_SECRET_PREVIOUS")
        assert eng.validate_api_key(LEGACY_KEY) is not None
        assert LEGACY_KEY not in _stored_text(eng)

    def test_a_forged_entity_under_a_migrated_id_is_not_trusted(self) -> None:
        eng = IntegrationHub()
        _seed_legacy_partner(eng)
        eng.migrate_plaintext_api_keys(apply=True)
        entity = str((eng.get_partner("legacy00001") or {})["api_key_id"])
        eng._mutate("partner_key", entity, lambda r: {**r, "digest": "0" * 64})
        assert eng.validate_api_key(LEGACY_KEY) is None
