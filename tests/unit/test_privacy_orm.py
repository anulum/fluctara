# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM privacy store tests
"""Behavioural tests for the ORM-backed privacy store — the store actually
wired behind ``/api/v1/privacy``. The in-memory ``PrivacySuite`` is covered by
``test_privacy.py``; this file exercises the SQLAlchemy path end-to-end against a
real in-memory database with foreign keys enforced, so consent-state ordering,
per-subject scoping, erasure counts and the access-export profile section are
verified against durable rows rather than a dict.

It also pins the subject-anchoring invariant: a consent row carries a foreign key
to ``users``, so the store anchors the auth-store subject in the ORM database
before writing. Without that anchor the row's integrity would depend on the
connection carrying ``PRAGMA foreign_keys=ON`` — enforced it raises, unenforced it
silently orphans consent evidence from its subject, which is the defect class
behind the pre-existing production orphan.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base, Profile, User
from fluctara.platform import user_store_provider
from fluctara.privacy.orm_store import ORMPrivacyStore
from fluctara.privacy.suite import AnonymizationLevel
from tests.unit._optional import must


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _: Any) -> Any:
        # ConsentRecord/Profile carry FKs to users.id; enforce them so tests
        # exercise the same integrity rules as production SQLite.
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


@pytest.fixture
def db_without_fk(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """A session whose connection does not enforce foreign keys.

    Alembic opens the ORM database this way, so the store must not rely on the
    PRAGMA to keep consent evidence attached to a subject.
    """
    monkeypatch.setenv("FLUCTARA_DB_PATH", ":memory:")
    user_store_provider.reset_user_store()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()
    user_store_provider.reset_user_store()


def _orphan_count(db: Session) -> int:
    return int(
        must(
            db.execute(
                text(
                    "SELECT count(*) FROM consent_records c "
                    "LEFT JOIN users u ON u.id = c.user_id WHERE u.id IS NULL"
                )
            ).scalar()
        )
    )


def _make_user(db: Session, user_id: str, email: str) -> User:
    user = User(id=user_id, email=email, display_name=email.split("@")[0], password_hash="x")
    db.add(user)
    db.commit()
    return user


def _eng(db: Session) -> ORMPrivacyStore:
    return ORMPrivacyStore(db=db)


# ── consent state machine ────────────────────────────────────────────


def test_record_consent_persists_and_hashes_text(db: Session) -> None:
    _make_user(db, "u1", "u1@x.com")
    status = _eng(db).record_consent("u1", "data_processing", True, "I agree to the terms")
    assert status.granted is True
    assert status.consent_hash is not None
    assert status.timestamp  # ISO timestamp echoed from the persisted row


def test_record_consent_without_text_leaves_hash_none(db: Session) -> None:
    _make_user(db, "u1", "u1@x.com")
    status = _eng(db).record_consent("u1", "marketing", True)
    assert status.consent_hash is None


def test_check_consent_reflects_latest_grant(db: Session) -> None:
    _make_user(db, "u1", "u1@x.com")
    eng = _eng(db)
    eng.record_consent("u1", "marketing", True)
    assert eng.check_consent("u1", "marketing") is True


def test_withdraw_flips_check_to_false(db: Session) -> None:
    # Append-only history: withdrawal writes a fresh granted=False row and the
    # later timestamp must win, so a subsequent check reports withdrawn.
    _make_user(db, "u1", "u1@x.com")
    eng = _eng(db)
    eng.record_consent("u1", "marketing", True)
    assert eng.withdraw_consent("u1", "marketing") is True
    assert eng.check_consent("u1", "marketing") is False


def test_regrant_after_withdraw_reflects_latest(db: Session) -> None:
    _make_user(db, "u1", "u1@x.com")
    eng = _eng(db)
    eng.record_consent("u1", "marketing", True)
    eng.withdraw_consent("u1", "marketing")
    eng.record_consent("u1", "marketing", True)
    assert eng.check_consent("u1", "marketing") is True


def test_check_consent_unknown_purpose_is_false(db: Session) -> None:
    _make_user(db, "u1", "u1@x.com")
    assert _eng(db).check_consent("u1", "never_recorded") is False


def test_withdraw_nonexistent_consent_returns_false(db: Session) -> None:
    # Exercises the record-is-None branch: no row to supersede, no write.
    _make_user(db, "u1", "u1@x.com")
    assert _eng(db).withdraw_consent("u1", "nope") is False


def test_get_consents_dedupes_to_latest_per_purpose(db: Session) -> None:
    _make_user(db, "u1", "u1@x.com")
    eng = _eng(db)
    eng.record_consent("u1", "marketing", True)
    eng.withdraw_consent("u1", "marketing")
    eng.record_consent("u1", "research_participation", True)
    consents = {c.purpose: c.granted for c in eng.get_consents("u1")}
    assert consents == {"marketing": False, "research_participation": True}


# ── per-subject scoping (no cross-user leakage) ──────────────────────


def test_get_consents_scoped_to_subject(db: Session) -> None:
    _make_user(db, "alice", "alice@x.com")
    _make_user(db, "bob", "bob@x.com")
    eng = _eng(db)
    eng.record_consent("alice", "marketing", True)
    eng.record_consent("bob", "marketing", True)
    alice_purposes = [c.user_id for c in eng.get_consents("alice")]
    assert alice_purposes == ["alice"]


def test_check_consent_does_not_read_another_subject(db: Session) -> None:
    _make_user(db, "alice", "alice@x.com")
    _make_user(db, "bob", "bob@x.com")
    eng = _eng(db)
    eng.record_consent("alice", "marketing", True)
    assert eng.check_consent("bob", "marketing") is False


# ── data-access export ───────────────────────────────────────────────


def test_export_contains_only_own_consents(db: Session) -> None:
    _make_user(db, "alice", "alice@x.com")
    _make_user(db, "bob", "bob@x.com")
    eng = _eng(db)
    eng.record_consent("alice", "marketing", True)
    eng.record_consent("bob", "marketing", True)
    export = eng.export_user_data("alice")
    assert export.user_id == "alice"
    assert all(c["user_id"] == "alice" for c in export.sections["consents"])


def test_export_includes_profile_pii_and_health_flags(db: Session) -> None:
    # The fix: the access export must carry the subject's profile — the birth
    # quadruple plus the special-category health flags — not just consents.
    _make_user(db, "u1", "u1@x.com")
    db.add(
        Profile(
            user_id="u1",
            birth_date="1990-05-01",
            birth_time="12:30:00",
            birth_lat=48.2,
            birth_lon=17.1,
            has_epilepsy=True,
            is_pregnant=True,
        )
    )
    db.commit()
    export = _eng(db).export_user_data("u1")
    profile = export.sections["profile"]
    assert must(profile)["birth_date"] == "1990-05-01"
    assert must(profile)["birth_lat"] == 48.2
    assert must(profile)["has_epilepsy"] is True
    assert must(profile)["is_pregnant"] is True
    assert must(profile)["updated_at"]  # datetime rendered ISO-8601, JSON-serialisable
    assert "id" not in profile and "user_id" not in profile  # internal keys withheld


def test_export_omits_profile_section_when_absent(db: Session) -> None:
    _make_user(db, "u1", "u1@x.com")
    export = _eng(db).export_user_data("u1")
    assert "profile" not in export.sections


def test_export_profile_of_one_subject_never_leaks_another(db: Session) -> None:
    _make_user(db, "alice", "alice@x.com")
    _make_user(db, "bob", "bob@x.com")
    db.add(Profile(user_id="alice", birth_date="1990-05-01"))
    db.commit()
    # Bob has no profile → his export must not borrow Alice's.
    assert "profile" not in _eng(db).export_user_data("bob").sections


def test_export_explicit_profile_argument_overrides_lookup(db: Session) -> None:
    _make_user(db, "u1", "u1@x.com")
    db.add(Profile(user_id="u1", birth_date="1990-05-01"))
    db.commit()
    export = _eng(db).export_user_data("u1", profile={"supplied": "by-caller"})
    assert export.sections["profile"] == {"supplied": "by-caller"}


# ── erasure ──────────────────────────────────────────────────────────


def test_delete_removes_consents_and_audit_with_counts(db: Session) -> None:
    _make_user(db, "u1", "u1@x.com")
    eng = _eng(db)
    eng.record_consent("u1", "marketing", True)
    eng.record_consent("u1", "research_participation", True)
    result = eng.delete_user_data("u1")
    assert result["consents"] == 2
    assert result["audit_entries"] >= 2  # the two consent_recorded events
    assert eng.get_consents("u1") == []


def test_delete_is_scoped_and_leaves_other_subjects_intact(db: Session) -> None:
    _make_user(db, "alice", "alice@x.com")
    _make_user(db, "bob", "bob@x.com")
    eng = _eng(db)
    eng.record_consent("alice", "marketing", True)
    eng.record_consent("bob", "marketing", True)
    eng.delete_user_data("alice")
    assert eng.get_consents("alice") == []
    assert eng.check_consent("bob", "marketing") is True


# ── anonymisation ────────────────────────────────────────────────────


def test_anonymize_identified_returns_copy_unchanged(db: Session) -> None:
    record = {"email": "a@x.com", "score": 5}
    out = _eng(db).anonymize_record(record, AnonymizationLevel.IDENTIFIED)
    assert out == record and out is not record


def test_anonymize_pseudonymized_hashes_pii_only(db: Session) -> None:
    out = _eng(db).anonymize_record(
        {"email": "a@x.com", "score": 5}, AnonymizationLevel.PSEUDONYMIZED
    )
    assert out["email"] != "a@x.com"
    assert len(out["email"]) == 12
    assert out["score"] == 5


def test_anonymize_full_redacts_pii(db: Session) -> None:
    out = _eng(db).anonymize_record(
        {"email": "a@x.com", "birth_date": "1990-01-01", "score": 5},
        AnonymizationLevel.ANONYMIZED,
    )
    assert out["email"] == "[REDACTED]"
    assert out["birth_date"] == "[REDACTED]"
    assert out["score"] == 5


# ── audit log ────────────────────────────────────────────────────────


def test_audit_log_filtered_reverse_chronological(db: Session) -> None:
    _make_user(db, "u1", "u1@x.com")
    eng = _eng(db)
    eng.record_consent("u1", "marketing", True)
    eng.export_user_data("u1")
    log = eng.get_audit_log("u1")
    actions = [entry.action for entry in log]
    assert actions == ["consent_recorded", "data_exported"]


def test_audit_log_unfiltered_spans_all_subjects(db: Session) -> None:
    _make_user(db, "alice", "alice@x.com")
    _make_user(db, "bob", "bob@x.com")
    eng = _eng(db)
    eng.record_consent("alice", "marketing", True)
    eng.record_consent("bob", "marketing", True)
    subjects = {entry.user_id for entry in eng.get_audit_log()}
    assert {"alice", "bob"} <= subjects


# ── subject anchoring: consent evidence never detaches from its subject ──


def test_consent_for_an_unmirrored_subject_anchors_the_user(db: Session) -> None:
    """An auth-store account with no ORM shadow row must still record consent.

    Before the store anchored the subject this raised IntegrityError under the
    enforced foreign key, so a first-time subject could not consent at all.
    """
    status = _eng(db).record_consent("newcomer", "marketing", True)

    assert status.granted is True
    assert must(db.get(User, "newcomer")).id == "newcomer"
    assert _orphan_count(db) == 0


def test_consent_creates_no_orphan_when_the_connection_omits_the_pragma(
    db_without_fk: Session,
) -> None:
    """The anchor, not the PRAGMA, is what keeps consent attached to a subject."""
    _eng(db_without_fk).record_consent("newcomer", "marketing", True)

    assert _orphan_count(db_without_fk) == 0
    assert must(db_without_fk.get(User, "newcomer")).id == "newcomer"


def test_withdrawal_for_an_unmirrored_subject_creates_no_orphan(
    db_without_fk: Session,
) -> None:
    """Withdrawal writes a second consent row and must anchor it too."""
    engine = _eng(db_without_fk)
    engine.record_consent("newcomer", "marketing", True)
    db_without_fk.query(User).filter(User.id == "newcomer").delete()
    db_without_fk.commit()

    assert engine.withdraw_consent("newcomer", "marketing") is True
    assert _orphan_count(db_without_fk) == 0


def test_anchoring_reuses_an_existing_subject_row(db: Session) -> None:
    """A subject already mirrored keeps its own email; the anchor is idempotent."""
    _make_user(db, "u1", "real@example.test")
    _eng(db).record_consent("u1", "marketing", True)

    assert must(db.get(User, "u1")).email == "real@example.test"
    assert db.query(User).count() == 1
