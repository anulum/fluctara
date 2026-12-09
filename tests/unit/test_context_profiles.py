# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Context profile unit tests
"""Contracts, policy, expiry, conflicts, safety dominance, and encrypted storage."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from fluctara.context import policy as policy_mod
from fluctara.context.contracts import (
    ContextEventCreate,
    ContextFieldDeletionRequest,
    ContextFieldInput,
    ReadinessInputRequest,
)
from fluctara.context.policy import (
    CONTEXT_SCHEMA_VERSION,
    context_policies,
    context_policy,
    required_purposes,
    validate_value,
    validate_versions,
)
from fluctara.context.store import (
    ContextConflictError,
    ContextKeyUnavailable,
    ContextNotFoundError,
    ContextPolicyError,
    ContextProfileStore,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
    ContextEventRecord,
    ContextProfileRecord,
    PersonalDataFieldTombstoneRecord,
)
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION

NOW = datetime(2026, 8, 11, 10, tzinfo=UTC)


def _field(field_id: str = "CTX-SELF-REPORT", **changes: Any) -> dict[str, Any]:
    """Build one valid short-lived context field."""

    values: dict[str, dict[str, Any]] = {
        "CTX-SELF-REPORT": {
            "value": "ready",
            "source": "self_report",
            "quality": "declared",
        },
        "CTX-ACTIVITY": {
            "value": "resting",
            "source": "self_report",
            "quality": "declared",
        },
        "CTX-SENSOR-QUALITY": {
            "value": "good",
            "source": "device_import",
            "quality": "measured_with_quality",
            "method": "quality-gate-v1",
            "frame_id": "frame-1",
        },
    }
    field: dict[str, Any] = {
        "field_id": field_id,
        "state": "value",
        "observed_at": NOW,
        "expires_at": NOW + timedelta(minutes=30),
        "uncertainty": 0.1,
        **values[field_id],
    }
    field.update(changes)
    return field


def _request(
    *,
    key: str = "context-1",
    revision: int = 0,
    fields: list[dict[str, Any]] | None = None,
) -> ContextEventCreate:
    """Build one valid event request."""

    return ContextEventCreate.model_validate(
        {
            "idempotency_key": key,
            "expected_revision": revision,
            "schema_version": CONTEXT_SCHEMA_VERSION,
            "notice_version": PURPOSE_REGISTRY_VERSION,
            "fields": fields or [_field()],
        }
    )


@pytest.fixture
def context_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ContextProfileStore, Session]:
    """Return a real encrypted SQLite context store with a fixed clock."""

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "context-unit-key")
    engine = create_engine(sqlite_url_for_path(tmp_path / "context.db"))
    Base.metadata.create_all(engine)
    session = Session(engine)
    return ContextProfileStore(session, now=lambda: NOW), session


@pytest.mark.parametrize(
    "field",
    [
        _field(observed_at=datetime(2026, 8, 11, 10)),
        _field(state="unknown", value="ready"),
        _field(state="value", value=None),
        _field(expires_at=NOW),
    ],
)
def test_field_contract_rejects_ambiguous_state_and_time(field: dict[str, Any]) -> None:
    """Context fields require aware ordered times and state-consistent values."""

    with pytest.raises(ValidationError):
        ContextFieldInput.model_validate(field)


def test_request_and_readiness_contracts_reject_duplicates() -> None:
    """Events and safety inputs cannot contain competing duplicate identifiers."""

    with pytest.raises(ValidationError, match="unique field_id"):
        _request(fields=[_field(), _field(value="unsure")])
    with pytest.raises(ValidationError, match="must be unique"):
        ReadinessInputRequest(
            context_revision=1,
            user_stop_active=False,
            contraindication_refs=("constraint-1", "constraint-1"),
        )
    assert ContextFieldInput.model_validate(_field(expires_at=None)).expires_at is None


def test_policy_versions_purposes_and_shapes_fail_closed() -> None:
    """Unknown, stale, cross-shape, and narrative-like values are rejected."""

    assert len(context_policies()) == 12
    assert required_purposes({"CTX-ACTIVITY", "CTX-SENSOR-QUALITY"}) == (
        "PUR-DEVICE",
        "PUR-SESSION",
    )
    with pytest.raises(ValueError, match="unknown context field"):
        context_policy("CTX-UNKNOWN")
    with pytest.raises(ValueError, match="schema version"):
        validate_versions("stale", PURPOSE_REGISTRY_VERSION)
    with pytest.raises(ValueError, match="notice version"):
        validate_versions(CONTEXT_SCHEMA_VERSION, "stale")
    with pytest.raises(ValueError, match="allowlist"):
        validate_value(context_policy("CTX-ACTIVITY"), {"narrative": "running"})
    with pytest.raises(ValueError, match="SHA-256"):
        validate_value(context_policy("CTX-DEVICE-CAPABILITIES"), "device-serial")
    with pytest.raises(ValueError, match="offset"):
        validate_value(context_policy("CTX-TIME-ZONE-OFFSET"), True)
    with pytest.raises(ValueError, match="finite minutes"):
        validate_value(context_policy("CTX-RECENT-EXPOSURE"), float("inf"))
    with pytest.raises(ValueError, match="unique"):
        validate_value(
            context_policy("CTX-ACCESSIBILITY-MODE"),
            ["captions", "captions"],
        )
    with pytest.raises(ValueError, match="cannot be combined"):
        validate_value(
            context_policy("CTX-ACCESSIBILITY-MODE"),
            ["standard", "captions"],
        )
    validate_value(
        context_policy("CTX-DEVICE-CAPABILITIES"),
        "sha256:" + "a" * 64,
    )
    validate_value(context_policy("CTX-TIME-ZONE-OFFSET"), 120)
    validate_value(context_policy("CTX-RECENT-EXPOSURE"), 30.5)
    validate_value(
        context_policy("CTX-ACCESSIBILITY-MODE"),
        ["captions", "screen_reader"],
    )
    with pytest.raises(ValueError, match="non-empty bounded list"):
        validate_value(context_policy("CTX-ACCESSIBILITY-MODE"), [])
    with pytest.raises(ValueError, match="outside its allowlist"):
        validate_value(context_policy("CTX-ACCESSIBILITY-MODE"), ["diagnosis_mode"])
    unsupported = replace(context_policy("CTX-ACTIVITY"), value_kind="unsupported")
    with pytest.raises(RuntimeError, match="unsupported context value"):
        validate_value(unsupported, "resting")


def test_policy_detects_unknown_purpose_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    """A registry mismatch is an internal failure, never silent authorization."""

    monkeypatch.setattr(policy_mod, "PURPOSES", {})
    with pytest.raises(RuntimeError, match="unknown purpose"):
        required_purposes({"CTX-ACTIVITY"})


def test_store_replay_conflict_order_and_policy_controls(
    context_store: tuple[ContextProfileStore, Session],
) -> None:
    """Store errors preserve idempotency, revisions, ordering, and minimisation."""

    store, _ = context_store
    with pytest.raises(ContextNotFoundError):
        store.snapshot("absent")
    first = store.append("owner", _request())
    assert store.append("owner", _request()) == first
    assert store.events("owner") == (first,)
    with pytest.raises(ContextConflictError, match="different input"):
        store.append("owner", _request(fields=[_field(value="unsure")]))
    with pytest.raises(ContextConflictError, match="expected revision"):
        store.append("owner", _request(key="stale", revision=0))
    with pytest.raises(ContextConflictError, match="not newer"):
        store.append("owner", _request(key="same-time", revision=1))
    with pytest.raises(ContextPolicyError, match="source"):
        store.append(
            "other",
            _request(key="source", fields=[_field(source="device_import")]),
        )
    with pytest.raises(ContextPolicyError, match="quality"):
        store.append(
            "other",
            _request(key="quality", fields=[_field(quality="not_applicable")]),
        )
    with pytest.raises(ContextPolicyError, match="frame_id and method"):
        store.append(
            "other",
            _request(
                key="method",
                fields=[_field("CTX-SENSOR-QUALITY", frame_id=None, method=None)],
            ),
        )
    with pytest.raises(ContextPolicyError, match="future"):
        store.append(
            "other",
            _request(
                key="future",
                fields=[_field(observed_at=NOW + timedelta(minutes=6))],
            ),
        )
    with pytest.raises(ContextPolicyError, match="explicit normalized uncertainty"):
        store.append(
            "other",
            _request(key="uncertainty", fields=[_field(uncertainty=None)]),
        )
    with pytest.raises(ContextPolicyError, match="freshness ceiling"):
        store.append(
            "other",
            _request(
                key="long",
                fields=[_field(expires_at=NOW + timedelta(hours=2))],
            ),
        )
    with pytest.raises(ContextPolicyError, match="already expired"):
        store.append(
            "other",
            _request(
                key="expired",
                fields=[
                    _field(
                        observed_at=NOW - timedelta(hours=2),
                        expires_at=NOW - timedelta(hours=1),
                    )
                ],
            ),
        )


def test_snapshot_is_minimised_and_encrypted(
    context_store: tuple[ContextProfileStore, Session],
) -> None:
    """The live projection merges fields while the database retains ciphertext only."""

    store, session = context_store
    fields = [_field(), _field("CTX-ACTIVITY"), _field("CTX-SENSOR-QUALITY")]
    event = store.append("owner", _request(fields=fields))
    snapshot = store.snapshot("owner")
    assert snapshot.revision == 1
    assert [field.field_id for field in snapshot.fields] == [
        "CTX-ACTIVITY",
        "CTX-SELF-REPORT",
        "CTX-SENSOR-QUALITY",
    ]
    assert "CTX-POSTURE" in snapshot.missing_field_ids
    assert snapshot.expired_field_ids == ()
    row = session.query(ContextEventRecord).one()
    assert row.fields_ciphertext.startswith("phi1:")
    assert "ready" not in row.fields_ciphertext
    assert event.expires_at == NOW + timedelta(minutes=30)


def test_readiness_inputs_make_safety_dominance_and_uncertainty_explicit(
    context_store: tuple[ContextProfileStore, Session],
) -> None:
    """No context state can override stop/constraint inputs or become an opaque score."""

    store, _ = context_store
    complete = [_field(), _field("CTX-ACTIVITY"), _field("CTX-SENSOR-QUALITY")]
    store.append("owner", _request(fields=complete))
    available = store.readiness(
        "owner", ReadinessInputRequest(context_revision=1, user_stop_active=False)
    )
    assert (available.state, available.score) == ("available", None)
    assert available.reasons == ("live_context_inputs_available",)
    stopped = store.readiness(
        "owner", ReadinessInputRequest(context_revision=1, user_stop_active=True)
    )
    assert stopped.state == "blocked"
    constrained = store.readiness(
        "owner",
        ReadinessInputRequest(
            context_revision=1,
            user_stop_active=False,
            contraindication_refs=("profile-constraint-1",),
        ),
    )
    assert constrained.state == "blocked"
    assert constrained.reasons == ("contraindication_present",)
    with pytest.raises(ContextConflictError, match="requested context revision"):
        store.readiness("owner", ReadinessInputRequest(context_revision=2, user_stop_active=False))


def test_readiness_reports_insufficient_caution_and_self_report_stop(
    context_store: tuple[ContextProfileStore, Session],
) -> None:
    """Missing, degraded, active, and owner-declined states remain distinguishable."""

    store, _ = context_store
    store.append("missing", _request(fields=[_field()]))
    insufficient = store.readiness(
        "missing", ReadinessInputRequest(context_revision=1, user_stop_active=False)
    )
    assert insufficient.state == "insufficient"

    caution_fields = [
        _field(),
        _field("CTX-ACTIVITY", value="walking"),
        _field("CTX-SENSOR-QUALITY", value="degraded"),
    ]
    store.append("caution", _request(key="caution", fields=caution_fields))
    caution = store.readiness(
        "caution", ReadinessInputRequest(context_revision=1, user_stop_active=False)
    )
    assert caution.state == "caution"

    declined = [
        _field(value="prefer_rest"),
        _field("CTX-ACTIVITY"),
        _field("CTX-SENSOR-QUALITY"),
    ]
    store.append("declined", _request(key="declined", fields=declined))
    result = store.readiness(
        "declined", ReadinessInputRequest(context_revision=1, user_stop_active=False)
    )
    assert (result.state, result.reasons) == ("blocked", ("self_report_not_ready",))

    invalid_sensor = [
        _field(),
        _field("CTX-ACTIVITY"),
        _field("CTX-SENSOR-QUALITY", value="invalid"),
    ]
    store.append("invalid", _request(key="invalid", fields=invalid_sensor))
    invalid = store.readiness(
        "invalid", ReadinessInputRequest(context_revision=1, user_stop_active=False)
    )
    assert invalid.state == "insufficient"


def test_cleared_event_removes_field_from_live_projection(
    context_store: tuple[ContextProfileStore, Session],
) -> None:
    """An explicit newer clear tombstone removes, rather than empties, a value."""

    store, _ = context_store
    store.append("owner", _request())
    store.append(
        "owner",
        _request(
            key="clear",
            revision=1,
            fields=[
                _field(
                    state="cleared",
                    value=None,
                    observed_at=NOW + timedelta(minutes=1),
                    expires_at=NOW + timedelta(minutes=20),
                )
            ],
        ),
    )
    snapshot = store.snapshot("owner")
    assert snapshot.fields == ()
    assert "CTX-SELF-REPORT" in snapshot.missing_field_ids


def test_expiry_physically_purges_and_preserves_revision_chain(
    context_store: tuple[ContextProfileStore, Session],
) -> None:
    """Expired events disappear physically and cannot silently re-enter projection."""

    store, session = context_store
    first = store.append("owner", _request())
    later = ContextProfileStore(session, now=lambda: NOW + timedelta(minutes=31))
    snapshot = later.snapshot("owner")
    assert snapshot.fields == ()
    assert snapshot.expired_field_ids == ("CTX-SELF-REPORT",)
    assert session.query(ContextEventRecord).count() == 0
    assert session.query(ContextProfileRecord).one().current_revision == 1

    observed = NOW + timedelta(minutes=31)
    replacement = later.append(
        "owner",
        _request(
            key="replacement",
            revision=1,
            fields=[
                _field(
                    observed_at=observed,
                    expires_at=observed + timedelta(minutes=20),
                )
            ],
        ),
    )
    assert replacement.revision == 2
    assert replacement.previous_digest == first.digest


def test_clear_is_owner_scoped_and_idempotent(
    context_store: tuple[ContextProfileStore, Session],
) -> None:
    """Owners can delete their context without touching another stream."""

    store, _ = context_store
    store.append("owner-a", _request(key="a"))
    store.append("owner-b", _request(key="b"))
    assert store.clear("owner-a").deleted_events == 1
    assert store.clear("owner-a").deleted_events == 0
    with pytest.raises(ContextNotFoundError):
        store.snapshot("owner-a")
    assert store.snapshot("owner-b").revision == 1


def test_store_requires_encryption_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A direct store caller cannot persist transient context as plaintext."""

    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    engine = create_engine(sqlite_url_for_path(tmp_path / "plain.db"))
    Base.metadata.create_all(engine)
    with pytest.raises(ContextPolicyError, match="encryption key"):
        ContextProfileStore(Session(engine), now=lambda: NOW).append("owner", _request())


def test_field_deletion_contract_rejects_duplicate_targets() -> None:
    with pytest.raises(ValidationError, match="field_ids must be unique"):
        ContextFieldDeletionRequest(
            idempotency_key="duplicate-delete-target",
            expected_revision=1,
            field_ids=("CTX-SELF-REPORT", "CTX-SELF-REPORT"),
        )


def test_selective_deletion_redacts_context_history_and_survives_replay(
    context_store: tuple[ContextProfileStore, Session],
) -> None:
    """A selected transient field disappears from all retained events and snapshots."""

    store, session = context_store
    store.append(
        "owner",
        _request(fields=[_field(), _field("CTX-ACTIVITY")]),
    )
    store.append(
        "owner",
        _request(
            key="context-2",
            revision=1,
            fields=[
                _field(observed_at=NOW + timedelta(minutes=1), value="unsure"),
                _field(
                    "CTX-ACTIVITY",
                    observed_at=NOW + timedelta(minutes=1),
                    value="walking",
                ),
            ],
        ),
    )
    request = ContextFieldDeletionRequest(
        idempotency_key="delete-self-report",
        expected_revision=2,
        field_ids=("CTX-SELF-REPORT",),
    )
    result = store.delete_fields("owner", request)

    assert result.previous_revision == 2
    assert result.revision == 3
    assert result.redacted_events == 2
    assert store.delete_fields("owner", request) == result
    events = store.events("owner")
    assert [event.revision for event in events] == [1, 2, 3]
    assert all(
        "CTX-SELF-REPORT" not in {field.field_id for field in event.fields} for event in events
    )
    assert store.snapshot("owner").fields[0].field_id == "CTX-ACTIVITY"
    row = session.query(PersonalDataFieldTombstoneRecord).one()
    assert row.field_ids_json == '["CTX-SELF-REPORT"]'
    assert "ready" not in str(row.__dict__)
    assert "unsure" not in str(row.__dict__)
    assert all(
        "ready" not in event.fields_ciphertext and "unsure" not in event.fields_ciphertext
        for event in session.query(ContextEventRecord).all()
    )

    with pytest.raises(ContextConflictError, match="different input"):
        store.delete_fields(
            "owner",
            ContextFieldDeletionRequest(
                idempotency_key="delete-self-report",
                expected_revision=2,
                field_ids=("CTX-ACTIVITY",),
            ),
        )
    with pytest.raises(ContextConflictError, match="expected revision"):
        store.delete_fields(
            "owner",
            ContextFieldDeletionRequest(
                idempotency_key="stale-delete",
                expected_revision=2,
                field_ids=("CTX-ACTIVITY",),
            ),
        )
    with pytest.raises(ContextPolicyError, match="unknown context field"):
        store.delete_fields(
            "owner",
            ContextFieldDeletionRequest(
                idempotency_key="unknown-delete",
                expected_revision=3,
                field_ids=("CTX-UNKNOWN",),
            ),
        )


def test_active_purposes_partial_redaction_missing_events_and_delete_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """active_purposes, partial redaction, unset delete key and missing events behave cleanly."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "context-profile-unit-key")
    engine = create_engine(sqlite_url_for_path(tmp_path / "context_edges.db"))
    Base.metadata.create_all(engine)
    session = Session(engine)
    store = ContextProfileStore(session, now=lambda: NOW)

    store.append("owner", _request(key="e1", revision=0, fields=[_field()]))
    store.append(
        "owner",
        _request(
            key="e2",
            revision=1,
            fields=[_field("CTX-ACTIVITY", observed_at=NOW + timedelta(minutes=1))],
        ),
    )
    purposes = store.active_purposes("owner")
    assert purposes == ("PUR-SESSION",)

    # Deleting CTX-ACTIVITY redacts only event 2 (event 1 did not carry CTX-ACTIVITY).
    partial = store.delete_fields(
        "owner",
        ContextFieldDeletionRequest(
            idempotency_key="del-activity-only",
            expected_revision=2,
            field_ids=("CTX-ACTIVITY",),
        ),
    )
    assert partial.redacted_events == 1

    # Unset PHI key refuses field deletion before touching storage.
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    with pytest.raises(ContextKeyUnavailable, match="context encryption key is required"):
        store.delete_fields(
            "owner",
            ContextFieldDeletionRequest(
                idempotency_key="del-no-key",
                expected_revision=3,
                field_ids=("CTX-SELF-REPORT",),
            ),
        )

    # After all events expire, active_purposes purges them and returns empty; delete fails closed.
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "context-profile-unit-key")
    later = ContextProfileStore(session, now=lambda: NOW + timedelta(days=2))
    assert later.active_purposes("owner") == ()
    with pytest.raises(ContextNotFoundError, match="context events not found"):
        later.delete_fields(
            "owner",
            ContextFieldDeletionRequest(
                idempotency_key="del-after-expiry",
                expected_revision=3,
                field_ids=("CTX-SELF-REPORT",),
            ),
        )
    session.close()
    engine.dispose()


def test_cross_worker_races_on_context_append_and_delete_roll_back_with_conflict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Interleaved commits from a second worker raise ContextConflictError cleanly."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "context-profile-unit-key")
    db_url = sqlite_url_for_path(tmp_path / "context_races.db")
    engine1 = create_engine(db_url)
    engine2 = create_engine(db_url)
    with engine1.begin() as conn:
        conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine1)

    # Race 1: two workers create revision 1 concurrently -> IntegrityError on insert.
    race1_fired = False

    def _race_initial_insert(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        nonlocal race1_fired
        if not race1_fired and "INSERT INTO context_profiles" in statement:
            race1_fired = True
            with Session(engine2) as other:
                ContextProfileStore(other, now=lambda: NOW).append(
                    "ctx-race-init", _request(key="other-init", revision=0)
                )

    event.listen(engine1, "before_cursor_execute", _race_initial_insert)
    with (
        Session(engine1) as s1,
        pytest.raises(ContextConflictError, match="context changed concurrently"),
    ):
        ContextProfileStore(s1, now=lambda: NOW).append(
            "ctx-race-init", _request(key="first-init", revision=0)
        )
    event.remove(engine1, "before_cursor_execute", _race_initial_insert)
    assert race1_fired is True

    # Race 2: worker 2 advances revision 1->2 before worker 1's conditional UPDATE executes.
    with Session(engine2) as setup_s:
        ContextProfileStore(setup_s, now=lambda: NOW).append(
            "ctx-race-upd", _request(key="u1", revision=0)
        )
    race2_fired = False

    def _race_conditional_update(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        nonlocal race2_fired
        if not race2_fired and "UPDATE context_profiles SET current_revision=" in statement:
            race2_fired = True
            with Session(engine2) as other:
                ContextProfileStore(other, now=lambda: NOW).append(
                    "ctx-race-upd",
                    _request(
                        key="u2-other",
                        revision=1,
                        fields=[_field(observed_at=NOW + timedelta(minutes=1), value="unsure")],
                    ),
                )

    event.listen(engine1, "before_cursor_execute", _race_conditional_update)
    with (
        Session(engine1) as s1,
        pytest.raises(ContextConflictError, match="context changed concurrently"),
    ):
        ContextProfileStore(s1, now=lambda: NOW).append(
            "ctx-race-upd",
            _request(
                key="u2-first",
                revision=1,
                fields=[_field(observed_at=NOW + timedelta(minutes=2), value="not_ready")],
            ),
        )
    event.remove(engine1, "before_cursor_execute", _race_conditional_update)
    assert race2_fired is True

    # Race 3: worker 2 commits revision 2 while worker 1's delete_fields is about to write.
    with Session(engine2) as setup_s:
        ContextProfileStore(setup_s, now=lambda: NOW).append(
            "ctx-race-del", _request(key="d1", revision=0)
        )
    race3_fired = False

    def _race_delete_commit(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        nonlocal race3_fired
        if not race3_fired and "FROM context_events" in statement:
            race3_fired = True
            with Session(engine2) as other:
                ContextProfileStore(other, now=lambda: NOW).append(
                    "ctx-race-del",
                    _request(
                        key="d2-other",
                        revision=1,
                        fields=[_field(observed_at=NOW + timedelta(minutes=1), value="unsure")],
                    ),
                )

    event.listen(engine1, "after_cursor_execute", _race_delete_commit)
    with (
        Session(engine1) as s1,
        pytest.raises(ContextConflictError, match="context changed concurrently"),
    ):
        ContextProfileStore(s1, now=lambda: NOW).delete_fields(
            "ctx-race-del",
            ContextFieldDeletionRequest(
                idempotency_key="d2-del",
                expected_revision=1,
                field_ids=("CTX-SELF-REPORT",),
            ),
        )
    event.remove(engine1, "after_cursor_execute", _race_delete_commit)
    assert race3_fired is True

    with Session(engine2) as check_s:
        assert ContextProfileStore(check_s, now=lambda: NOW).snapshot("ctx-race-del").revision == 2

    engine1.dispose()
    engine2.dispose()
