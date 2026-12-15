# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body and sensory profile unit tests
"""Contract, policy, expiry, correction, and encrypted-store negative controls."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, BodyProfileRevisionRecord, PersonalDataFieldTombstoneRecord
from fluctara.privacy.registry import notice_version_for
from fluctara.profiles import policy as policy_mod
from fluctara.profiles.codec import unseal_fields
from fluctara.profiles.contracts import (
    ProfileFieldDeletionRequest,
    ProfileFieldInput,
    ProfileRevisionCreate,
)
from fluctara.profiles.policy import (
    PROFILE_SCHEMA_VERSION,
    executable_field,
    field_available,
    field_policies,
    validate_field_value,
    validate_registry_versions,
)
from fluctara.profiles.store import (
    BodyProfileStore,
    ProfileConflictError,
    ProfileKeyUnavailable,
    ProfileNotFoundError,
    ProfilePolicyError,
)

NOW = datetime(2026, 8, 11, 10, tzinfo=UTC)


def _field(**changes: Any) -> dict[str, Any]:
    """Build a valid profile field payload with optional overrides."""
    value: dict[str, Any] = {
        "field_id": "FLD-AUD-BINAURAL",
        "state": "value",
        "value": "avoid",
        "provenance": "self_report",
        "confidence": "declared",
        "effective_at": NOW,
        "expires_at": NOW + timedelta(hours=24),
    }
    value.update(changes)
    return value


def _request(
    *, key: str = "key-1", revision: int = 0, fields: list[dict[str, Any]] | None = None
) -> ProfileRevisionCreate:
    """Build a valid ``ProfileRevisionCreate`` payload."""
    return ProfileRevisionCreate.model_validate(
        {
            "idempotency_key": key,
            "expected_revision": revision,
            "schema_version": PROFILE_SCHEMA_VERSION,
            "notice_version": notice_version_for("PUR-PERSONALISE"),
            "purpose_id": "PUR-PERSONALISE",
            "fields": fields or [_field()],
        }
    )


@pytest.fixture
def profile_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[BodyProfileStore, Session]:
    """Return a real encrypted SQLite store with a deterministic clock."""

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "body-profile-unit-key")
    engine = create_engine(sqlite_url_for_path(tmp_path / "profiles.db"))
    Base.metadata.create_all(engine)
    session = Session(engine)
    return BodyProfileStore(session, now=lambda: NOW), session


@pytest.mark.parametrize(
    "field",
    [
        _field(effective_at=datetime(2026, 8, 11, 10)),
        _field(state="unknown", value="avoid"),
        _field(state="value", value=None),
        _field(expires_at=NOW),
    ],
)
def test_field_contract_rejects_ambiguous_state_and_time(field: dict[str, Any]) -> None:
    """Profile fields require aware ordered times and state-consistent values."""

    with pytest.raises(ValidationError):
        ProfileFieldInput.model_validate(field)


def test_revision_contract_rejects_duplicate_fields() -> None:
    """One snapshot cannot provide two competing values for one field."""

    with pytest.raises(ValidationError, match="unique field_id"):
        _request(fields=[_field(), _field(value="low")])
    without_expiry = ProfileFieldInput.model_validate(_field(expires_at=None))
    assert without_expiry.expires_at is None


def test_policy_versions_authority_and_values_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unknown, gated, cross-purpose, stale, and arbitrary inputs are rejected."""

    assert len(field_policies()) == 59
    assert field_available(field_policies()["FLD-AUD-BINAURAL"])
    assert not field_available(field_policies()["FLD-AUD-OUTPUT"])
    with pytest.raises(ValueError, match="unknown profile field"):
        executable_field("FLD-UNKNOWN", "PUR-PERSONALISE")
    with pytest.raises(ValueError, match="unresolved implementation"):
        executable_field("FLD-AUD-OUTPUT", "PUR-BIOMETRIC")
    with pytest.raises(ValueError, match="value allowlist"):
        executable_field("FLD-AUD-BED", "PUR-PERSONALISE")
    with pytest.raises(ValueError, match="requested purpose"):
        executable_field("FLD-AUD-BINAURAL", "PUR-SESSION")
    with pytest.raises(ValueError, match="schema version"):
        validate_registry_versions(
            "stale", notice_version_for("PUR-PERSONALISE"), "PUR-PERSONALISE"
        )
    with pytest.raises(ValueError, match="notice version"):
        validate_registry_versions(PROFILE_SCHEMA_VERSION, "stale", "PUR-PERSONALISE")
    with pytest.raises(ValueError, match="allowlist"):
        validate_field_value("FLD-AUD-BINAURAL", {"free": "text"})
    validate_field_value("FLD-AUD-BINAURAL", "avoid")

    raw_taxonomy = policy_mod._taxonomy()
    bad_profiles = [dict(item) for item in raw_taxonomy["policy_profiles"]]
    bad_profiles[0]["purpose_id"] = "PUR-UNKNOWN"
    bad_taxonomy = {**raw_taxonomy, "policy_profiles": bad_profiles}
    field_policies.cache_clear()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(policy_mod, "_taxonomy", lambda: bad_taxonomy)
            with pytest.raises(
                RuntimeError, match="profile taxonomy references unknown purpose PUR-UNKNOWN"
            ):
                field_policies()
    finally:
        field_policies.cache_clear()
    assert len(field_policies()) == 59


def test_store_replay_conflict_missing_and_policy_controls(
    profile_store: tuple[BodyProfileStore, Session],
) -> None:
    """Store errors preserve idempotency, revision, and minimisation invariants."""

    store, _ = profile_store
    with pytest.raises(ProfileNotFoundError):
        store.latest("absent")
    first = store.append("owner", _request())
    assert store.append("owner", _request()) == first
    assert store.disclose("owner", "PUR-PERSONALISE").fields[0].value == "avoid"
    audit = store.audit("owner")
    assert audit[0].field_ids == ("FLD-AUD-BINAURAL",)
    assert "avoid" not in str(audit)
    with pytest.raises(ProfileConflictError, match="different input"):
        store.append("owner", _request(fields=[_field(value="low")]))
    with pytest.raises(ProfileConflictError, match="expected revision"):
        store.append("owner", _request(key="stale", revision=0))
    with pytest.raises(ProfilePolicyError, match="provenance"):
        store.append("other", _request(key="bad-prov", fields=[_field(provenance="derived")]))
    with pytest.raises(ProfilePolicyError, match="confidence"):
        store.append(
            "other",
            _request(key="bad-confidence", fields=[_field(confidence="not_applicable")]),
        )
    with pytest.raises(ProfilePolicyError, match="measurement method"):
        store.append(
            "other",
            _request(key="bad-method", fields=[_field(provenance="calibration")]),
        )
    with pytest.raises(ProfilePolicyError, match="freshness ceiling"):
        store.append(
            "other",
            _request(key="long", fields=[_field(expires_at=NOW + timedelta(days=31))]),
        )
    with pytest.raises(ProfilePolicyError, match="already expired"):
        store.append(
            "other",
            _request(
                key="expired",
                fields=[
                    _field(
                        effective_at=NOW - timedelta(hours=25),
                        expires_at=NOW - timedelta(hours=1),
                    )
                ],
            ),
        )
    implicit_expiry = store.append(
        "implicit-expiry",
        _request(key="implicit", fields=[_field(expires_at=None)]),
    )
    assert implicit_expiry.fields[0].expires_at == NOW + timedelta(hours=720)


def test_disclosure_expiry_clearing_and_correction_ancestry(
    profile_store: tuple[BodyProfileStore, Session],
) -> None:
    """Disclosure omits expired/cleared values and corrections require exact ancestry."""

    store, session = profile_store
    store.append("owner", _request())
    with pytest.raises(ProfilePolicyError, match="future profile revision"):
        store.append(
            "owner",
            _request(
                key="future",
                revision=1,
                fields=[_field(correction_of_revision=2)],
            ),
        )
    with pytest.raises(ProfilePolicyError, match="without that field"):
        store.append(
            "owner",
            _request(
                key="wrong-ancestor",
                revision=1,
                fields=[
                    _field(
                        field_id="FLD-VIS-MOTION",
                        value="reduce",
                        correction_of_revision=1,
                    )
                ],
            ),
        )
    cleared = _field(state="cleared", value=None, correction_of_revision=1)
    store.append("owner", _request(key="clear", revision=1, fields=[cleared]))
    assert store.disclose("owner", "PUR-PERSONALISE").fields == ()
    assert store.disclose("owner", "PUR-SESSION").fields == ()
    later = BodyProfileStore(session, now=lambda: NOW + timedelta(days=2))
    disclosure = later.disclose("owner", "PUR-PERSONALISE")
    assert disclosure.omitted_expired == ("FLD-AUD-BINAURAL",)


def test_store_requires_encryption_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A direct store caller cannot bypass mandatory at-rest encryption."""

    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    engine = create_engine(sqlite_url_for_path(tmp_path / "plain.db"))
    Base.metadata.create_all(engine)
    with pytest.raises(ProfilePolicyError, match="encryption key"):
        BodyProfileStore(Session(engine), now=lambda: NOW).append("owner", _request())


def test_field_deletion_contract_rejects_duplicate_targets() -> None:
    """Duplicate field identifiers in a deletion request fail schema validation."""
    with pytest.raises(ValidationError, match="field_ids must be unique"):
        ProfileFieldDeletionRequest(
            idempotency_key="duplicate-delete-target",
            expected_revision=1,
            field_ids=("FLD-AUD-BINAURAL", "FLD-AUD-BINAURAL"),
        )


def test_selective_deletion_redacts_history_and_replays_without_values(
    profile_store: tuple[BodyProfileStore, Session],
) -> None:
    """Field deletion rewrites retained snapshots and keeps only value-free evidence."""

    store, session = profile_store
    first = store.append(
        "owner",
        _request(
            fields=[
                _field(),
                _field(field_id="FLD-VIS-MOTION", value="reduce"),
            ]
        ),
    )
    store.append(
        "owner",
        _request(
            key="key-2",
            revision=1,
            fields=[
                _field(value="low", correction_of_revision=1),
                _field(field_id="FLD-VIS-MOTION", value="reduce"),
            ],
        ),
    )
    request = ProfileFieldDeletionRequest(
        idempotency_key="delete-binaural",
        expected_revision=2,
        field_ids=("FLD-AUD-BINAURAL",),
    )
    result = store.delete_fields("owner", request)

    assert result.previous_revision == 2
    assert result.revision == 3
    assert result.redacted_revisions == 2
    assert result.prior_digest != result.digest
    assert store.delete_fields("owner", request) == result
    revisions = store.revisions("owner")
    assert [revision.revision for revision in revisions] == [1, 2, 3]
    assert all(
        "FLD-AUD-BINAURAL" not in {field.field_id for field in revision.fields}
        for revision in revisions
    )
    assert all(
        "FLD-VIS-MOTION" in {field.field_id for field in revision.fields} for revision in revisions
    )
    assert revisions[0].digest != first.digest
    row = session.query(PersonalDataFieldTombstoneRecord).one()
    assert row.field_ids_json == '["FLD-AUD-BINAURAL"]'
    assert "avoid" not in str(row.__dict__)
    assert "low" not in str(row.__dict__)
    ciphertexts = [
        row.fields_ciphertext
        for row in session.query(BodyProfileRevisionRecord)
        .filter(BodyProfileRevisionRecord.owner_id == "owner")
        .all()
    ]
    # Every retained snapshot is sealed, and decrypting it proves the deleted
    # values were rewritten out of storage rather than merely filtered on read.
    #
    # Do not substitute a substring probe for the decode. Searching the sealed
    # payload for "avoid" or "low" tests random url-safe base64 for a plaintext
    # word: `l`, `o`, and `w` are all in that alphabet, and a fresh nonce per
    # write makes the match a coin flip rather than a property. Measured on this
    # fixture it fails roughly once in every three hundred runs — which is how
    # it reached CI as an unreproducible red.
    assert all(ciphertext.startswith("phi1:") for ciphertext in ciphertexts)
    stored_values = {
        field.value for ciphertext in ciphertexts for field in unseal_fields(ciphertext)
    }
    assert "avoid" not in stored_values
    assert "low" not in stored_values
    assert stored_values == {"reduce"}

    with pytest.raises(ProfileConflictError, match="different input"):
        store.delete_fields(
            "owner",
            ProfileFieldDeletionRequest(
                idempotency_key="delete-binaural",
                expected_revision=2,
                field_ids=("FLD-VIS-MOTION",),
            ),
        )
    with pytest.raises(ProfileConflictError, match="expected revision"):
        store.delete_fields(
            "owner",
            ProfileFieldDeletionRequest(
                idempotency_key="stale-delete",
                expected_revision=2,
                field_ids=("FLD-VIS-MOTION",),
            ),
        )
    with pytest.raises(ProfilePolicyError, match="unknown profile fields"):
        store.delete_fields(
            "owner",
            ProfileFieldDeletionRequest(
                idempotency_key="unknown-delete",
                expected_revision=3,
                field_ids=("FLD-UNKNOWN",),
            ),
        )


def test_missing_profile_revisions_key_and_partial_redaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing profiles/revisions, unset keys on deletion, and partial redaction fail or count."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "body-profile-unit-key")
    db_url = sqlite_url_for_path(tmp_path / "edge.db")
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    session = Session(engine)
    store = BodyProfileStore(session, now=lambda: NOW)

    with pytest.raises(ProfileNotFoundError, match="profile not found"):
        store.revisions("absent")
    with pytest.raises(ProfileNotFoundError, match="profile not found"):
        store.delete_fields(
            "absent",
            ProfileFieldDeletionRequest(
                idempotency_key="del-absent",
                expected_revision=1,
                field_ids=("FLD-AUD-BINAURAL",),
            ),
        )

    # Revision 1 has only FLD-AUD-BINAURAL; revision 2 adds FLD-VIS-MOTION.
    # Deleting FLD-VIS-MOTION should redact only 1 of the 2 retained revisions.
    store.append("owner", _request(key="r1", revision=0, fields=[_field()]))
    store.append(
        "owner",
        _request(
            key="r2",
            revision=1,
            fields=[_field(field_id="FLD-VIS-MOTION", value="reduce")],
        ),
    )
    partial = store.delete_fields(
        "owner",
        ProfileFieldDeletionRequest(
            idempotency_key="del-motion-only",
            expected_revision=2,
            field_ids=("FLD-VIS-MOTION",),
        ),
    )
    assert partial.redacted_revisions == 1

    # Unset PHI key refuses field deletion before touching storage.
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    with pytest.raises(ProfileKeyUnavailable, match="profile encryption key is required"):
        store.delete_fields(
            "owner",
            ProfileFieldDeletionRequest(
                idempotency_key="del-no-key",
                expected_revision=3,
                field_ids=("FLD-AUD-BINAURAL",),
            ),
        )

    # Orphaned profile header whose revision rows were removed fails closed on read and delete.
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "body-profile-unit-key")
    session.query(BodyProfileRevisionRecord).filter(
        BodyProfileRevisionRecord.owner_id == "owner"
    ).delete()
    session.commit()
    with pytest.raises(ProfileNotFoundError, match="profile revision not found"):
        store.latest("owner")
    with pytest.raises(ProfileNotFoundError, match="profile revisions not found"):
        store.delete_fields(
            "owner",
            ProfileFieldDeletionRequest(
                idempotency_key="del-orphaned",
                expected_revision=3,
                field_ids=("FLD-AUD-BINAURAL",),
            ),
        )
    session.close()
    engine.dispose()


def test_cross_worker_races_on_append_and_delete_roll_back_with_conflict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Interleaved commits from a second worker raise ProfileConflictError cleanly."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "body-profile-unit-key")
    db_url = sqlite_url_for_path(tmp_path / "races.db")
    engine1 = create_engine(db_url)
    engine2 = create_engine(db_url)
    with engine1.begin() as conn:
        conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine1)

    # Race 1: two workers create revision 1 concurrently -> IntegrityError on body_profiles insert.
    race1_fired = False

    def _race_initial_insert(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        nonlocal race1_fired
        if not race1_fired and "INSERT INTO body_profiles" in statement:
            race1_fired = True
            with Session(engine2) as other:
                BodyProfileStore(other, now=lambda: NOW).append(
                    "race-init",
                    _request(key="other-init", revision=0, fields=[_field(value="low")]),
                )

    event.listen(engine1, "before_cursor_execute", _race_initial_insert)
    with (
        Session(engine1) as s1,
        pytest.raises(ProfileConflictError, match="profile changed concurrently"),
    ):
        BodyProfileStore(s1, now=lambda: NOW).append(
            "race-init", _request(key="first-init", revision=0, fields=[_field(value="avoid")])
        )
    event.remove(engine1, "before_cursor_execute", _race_initial_insert)
    assert race1_fired is True

    # Race 2: worker 2 advances revision 1->2 before worker 1's conditional UPDATE executes.
    with Session(engine2) as setup_s:
        BodyProfileStore(setup_s, now=lambda: NOW).append(
            "race-update", _request(key="u1", revision=0, fields=[_field(value="avoid")])
        )
    race2_fired = False

    def _race_conditional_update(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        nonlocal race2_fired
        if not race2_fired and "UPDATE body_profiles SET current_revision=" in statement:
            race2_fired = True
            with Session(engine2) as other:
                BodyProfileStore(other, now=lambda: NOW).append(
                    "race-update",
                    _request(key="u2-other", revision=1, fields=[_field(value="low")]),
                )

    event.listen(engine1, "before_cursor_execute", _race_conditional_update)
    with (
        Session(engine1) as s1,
        pytest.raises(ProfileConflictError, match="profile changed concurrently"),
    ):
        BodyProfileStore(s1, now=lambda: NOW).append(
            "race-update", _request(key="u2-first", revision=1, fields=[_field(value="high")])
        )
    event.remove(engine1, "before_cursor_execute", _race_conditional_update)
    assert race2_fired is True

    # Race 3: worker 2 commits revision 2 while worker 1's delete_fields is about to commit.
    with Session(engine2) as setup_s:
        BodyProfileStore(setup_s, now=lambda: NOW).append(
            "race-del", _request(key="d1", revision=0, fields=[_field(value="avoid")])
        )
    race3_fired = False

    def _race_delete_commit(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        nonlocal race3_fired
        if not race3_fired and "FROM body_profile_revisions" in statement:
            race3_fired = True
            with Session(engine2) as other:
                BodyProfileStore(other, now=lambda: NOW).append(
                    "race-del", _request(key="d2-other", revision=1, fields=[_field(value="low")])
                )

    event.listen(engine1, "after_cursor_execute", _race_delete_commit)
    with (
        Session(engine1) as s1,
        pytest.raises(ProfileConflictError, match="profile changed concurrently"),
    ):
        BodyProfileStore(s1, now=lambda: NOW).delete_fields(
            "race-del",
            ProfileFieldDeletionRequest(
                idempotency_key="d2-del",
                expected_revision=1,
                field_ids=("FLD-AUD-BINAURAL",),
            ),
        )
    event.remove(engine1, "after_cursor_execute", _race_delete_commit)
    assert race3_fired is True

    with Session(engine2) as check_s:
        assert BodyProfileStore(check_s, now=lambda: NOW).latest("race-del").revision == 2

    engine1.dispose()
    engine2.dispose()


def test_a_revision_is_judged_by_the_notice_of_its_own_purpose(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Revising another purpose's notice does not make a personalisation revision stale."""
    from dataclasses import replace

    from fluctara.privacy.registry import PURPOSES, notice_version_for

    earlier = notice_version_for("PUR-PERSONALISE")
    monkeypatch.setitem(
        PURPOSES, "PUR-BIOMETRIC", replace(PURPOSES["PUR-BIOMETRIC"], notice_version="2026-12-15.1")
    )
    validate_registry_versions(PROFILE_SCHEMA_VERSION, earlier, "PUR-PERSONALISE")

    monkeypatch.setitem(
        PURPOSES,
        "PUR-PERSONALISE",
        replace(PURPOSES["PUR-PERSONALISE"], notice_version="2026-12-15.2"),
    )
    with pytest.raises(ValueError, match="notice version"):
        validate_registry_versions(PROFILE_SCHEMA_VERSION, earlier, "PUR-PERSONALISE")
    validate_registry_versions(PROFILE_SCHEMA_VERSION, "2026-12-15.2", "PUR-PERSONALISE")
