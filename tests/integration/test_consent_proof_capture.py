# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent proofs captured from the real consent stores before an erasure
"""Each store that holds consent decisions yields its minimised proofs, without personal content."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.datacollection.orm_store import ORMDataCollectionStore
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, ConsentRecord, GenericStore, User
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.privacy.adapters import (
    GenericStoreRightsAdapter,
    SQLAlchemyRightsAdapter,
    SQLiteMailRightsAdapter,
)
from fluctara.privacy.registry import COMPONENTS, MANIFEST_VERSION
from fluctara.privacy.rights import (
    AdapterResult,
    ComponentStatus,
    RightsAdapter,
    RightsCoordinator,
    RightsJobStore,
    RightsOperation,
)

SUBJECT = "subject-cp"
EMAIL = "subject-cp@example.test"


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """Open a file-backed application database with a real seal key."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "consent-proof-capture-test-key")
    engine = create_engine(sqlite_url_for_path(tmp_path / "app.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(User(id=SUBJECT, email=EMAIL, display_name="s", password_hash="h"))
        session.commit()
        yield session
    engine.dispose()


def test_orm_consent_records_yield_proofs_without_the_ip_address(db: Session) -> None:
    """``consent_records`` rows keep purpose, text hash and times, never the IP address."""
    db.add(
        ConsentRecord(
            user_id=SUBJECT,
            purpose="research",
            granted=True,
            consent_text_hash="9f2c1a",
            ip_address="198.51.100.4",
            created_at=datetime(2026, 3, 4, 5, 6, tzinfo=UTC),
            withdrawn_at=datetime(2026, 4, 4, 5, 6, tzinfo=UTC),
        )
    )
    db.commit()
    (proof,) = SQLAlchemyRightsAdapter(db).consent_proofs(SUBJECT)
    assert proof.component_id == "CMP-ORM"
    assert (proof.purpose_id, proof.notice_version, proof.granted) == ("research", "9f2c1a", True)
    assert proof.decided_at == "2026-03-04T05:06:00+00:00"
    assert proof.withdrawn_at == "2026-04-04T05:06:00+00:00"
    assert "198.51.100.4" not in repr(proof)
    assert SQLAlchemyRightsAdapter(db).consent_proofs("someone-else") == []


def test_sealed_data_collection_consents_yield_their_proofs(db: Session) -> None:
    """Both kinds of sealed data-collection consent are read back and reduced."""
    store = ORMDataCollectionStore(db)
    store.grant_consent(SUBJECT, "research", ip_address="203.0.113.9")
    store.record_consent(SUBJECT, "study-7", scope="full", version="2.0")
    store.grant_consent("someone-else", "research")
    proofs = GenericStoreRightsAdapter(db).consent_proofs(SUBJECT)
    assert sorted((p.purpose_id, p.notice_version, p.granted) for p in proofs) == [
        ("research", "notice.unversioned", True),
        ("study:study-7:full", "2.0", True),
    ]
    assert {p.component_id for p in proofs} == {"CMP-GENERIC"}
    assert all("203.0.113.9" not in repr(p) for p in proofs)


def test_an_unreadable_data_collection_consent_is_skipped(db: Session) -> None:
    """A consent row that cannot be unsealed or parsed yields no proof; the others still do."""
    ORMDataCollectionStore(db).grant_consent(SUBJECT, "research")
    for index, raw in enumerate(("phi1:not-a-valid-seal", "[1, 2]", "{not json")):
        db.add(
            GenericStore(
                engine="datacollection",
                entity_type="consent",
                entity_id=f"broken-{index}",
                user_id=SUBJECT,
                data_json=raw,
            )
        )
    db.commit()
    proofs = GenericStoreRightsAdapter(db).consent_proofs(SUBJECT)
    assert [(p.purpose_id, p.granted) for p in proofs] == [("research", True)]


def test_mail_consents_yield_proofs_without_the_email_address(tmp_path: Path) -> None:
    """``mail_consents`` keeps no address; an inactive or empty mail store yields nothing."""
    path = tmp_path / "mail.db"
    store = SQLiteMailStore(str(path))
    try:
        store.record_consent(
            user_id=SUBJECT,
            email=EMAIL,
            purpose="marketing",
            granted=True,
            source="settings",
            consent_text_hash="c0ffee",
        )
        store.record_consent(
            user_id="someone-else",
            email="other@example.test",
            purpose="marketing",
            granted=True,
            source="settings",
        )
    finally:
        store.close()
    (proof,) = SQLiteMailRightsAdapter(str(path)).consent_proofs(SUBJECT)
    assert (proof.component_id, proof.purpose_id, proof.notice_version, proof.granted) == (
        "CMP-MAIL",
        "marketing",
        "c0ffee",
        True,
    )
    assert EMAIL not in repr(proof)
    assert SQLiteMailRightsAdapter(str(tmp_path / "absent.db")).consent_proofs(SUBJECT) == []
    bare = tmp_path / "bare.db"
    sqlite3.connect(bare).close()
    assert SQLiteMailRightsAdapter(str(bare)).consent_proofs(SUBJECT) == []


class _Done:
    """Any component that completes without data."""

    manifest_version = MANIFEST_VERSION

    def __init__(self, component_id: str) -> None:
        """Serve ``component_id``."""
        self.component_id = component_id

    def process(self, operation: RightsOperation, subject_id: str, job_id: str) -> AdapterResult:
        """Complete."""
        del operation, subject_id, job_id
        return AdapterResult(ComponentStatus.COMPLETED, "stub.completed")


def test_an_erasure_keeps_proofs_from_every_real_store_and_no_personal_content(
    db: Session, tmp_path: Path
) -> None:
    """A real erasure keeps the proofs of the ORM, data-collection and mail stores, then erases."""
    db.add(ConsentRecord(user_id=SUBJECT, purpose="research", granted=True, ip_address="1.2.3.4"))
    db.commit()
    ORMDataCollectionStore(db).grant_consent(SUBJECT, "research", ip_address="203.0.113.9")
    mail_path = tmp_path / "mail.db"
    mail = SQLiteMailStore(str(mail_path))
    try:
        mail.record_consent(
            user_id=SUBJECT, email=EMAIL, purpose="marketing", granted=True, source="settings"
        )
    finally:
        mail.close()
    rights = RightsJobStore(str(tmp_path / "rights.db"), hmac_key=b"capture-key")
    real: dict[str, RightsAdapter] = {
        "CMP-ORM": SQLAlchemyRightsAdapter(db, rights),
        "CMP-GENERIC": GenericStoreRightsAdapter(db),
        "CMP-MAIL": SQLiteMailRightsAdapter(str(mail_path)),
    }
    adapters: list[RightsAdapter] = [
        real.get(component.id) or _Done(component.id) for component in COMPONENTS
    ]
    coordinator = RightsCoordinator(rights, adapters)
    job = coordinator.create_job(SUBJECT, RightsOperation.ERASURE, "erase-real")
    assert coordinator.run_job(SUBJECT, job["job_id"]) is not None
    kept = rights.consent_proofs(SUBJECT)
    assert sorted((p["component_id"], p["purpose_id"]) for p in kept) == [
        ("CMP-GENERIC", "research"),
        ("CMP-MAIL", "marketing"),
        ("CMP-ORM", "research"),
    ]
    rights.close()
    with closing(sqlite3.connect(tmp_path / "rights.db")) as conn, conn:
        stored = repr(conn.execute("SELECT * FROM rights_consent_proofs").fetchall())
    for personal in (SUBJECT, EMAIL, "1.2.3.4", "203.0.113.9"):
        assert personal not in stored
    assert SQLiteMailRightsAdapter(str(mail_path)).consent_proofs(SUBJECT) == []
