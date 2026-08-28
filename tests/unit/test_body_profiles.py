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
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.models import Base, BodyProfileRevisionRecord, PersonalDataFieldTombstoneRecord
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION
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
    ProfileNotFoundError,
    ProfilePolicyError,
)

NOW = datetime(2026, 8, 11, 10, tzinfo=UTC)


def _field(**changes: Any) -> dict[str, Any]:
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
    return ProfileRevisionCreate.model_validate(
        {
            "idempotency_key": key,
            "expected_revision": revision,
            "schema_version": PROFILE_SCHEMA_VERSION,
            "notice_version": PURPOSE_REGISTRY_VERSION,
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
    engine = create_engine(f"sqlite:///{tmp_path / 'profiles.db'}")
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


def test_policy_versions_authority_and_values_fail_closed() -> None:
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
        validate_registry_versions("stale", PURPOSE_REGISTRY_VERSION)
    with pytest.raises(ValueError, match="notice version"):
        validate_registry_versions(PROFILE_SCHEMA_VERSION, "stale")
    with pytest.raises(ValueError, match="allowlist"):
        validate_field_value("FLD-AUD-BINAURAL", {"free": "text"})
    validate_field_value("FLD-AUD-BINAURAL", "avoid")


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
    engine = create_engine(f"sqlite:///{tmp_path / 'plain.db'}")
    Base.metadata.create_all(engine)
    with pytest.raises(ProfilePolicyError, match="encryption key"):
        BodyProfileStore(Session(engine), now=lambda: NOW).append("owner", _request())


def test_field_deletion_contract_rejects_duplicate_targets() -> None:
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
