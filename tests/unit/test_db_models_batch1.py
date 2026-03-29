# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Db Models Batch1

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import (
    AnalyticsEvent,
    AuditEntry,
    Base,
    ConsentRecord,
    GroupSession,
    Notification,
    Report,
    ResearchStudy,
    Tenant,
    TenantMember,
    User,
)


@pytest.fixture
def db() -> Session:
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


def _user(db: Session, email: str = "t@t.com") -> User:
    u = User(email=email, display_name="T", password_hash="h")
    db.add(u)
    db.commit()
    return u


def test_consent_record(db: Session):
    u = _user(db)
    c = ConsentRecord(user_id=u.id, purpose="data_processing", granted=True)
    db.add(c)
    db.commit()
    assert c.id is not None


def test_audit_entry(db: Session):
    a = AuditEntry(action="login", user_id="u1", resource_type="session")
    db.add(a)
    db.commit()
    assert a.id is not None


def test_notification(db: Session):
    u = _user(db)
    n = Notification(user_id=u.id, title="Session complete")
    db.add(n)
    db.commit()
    assert n.is_read is False


def test_tenant_and_member(db: Session):
    u = _user(db)
    t = Tenant(name="Clinic A", slug="clinic-a", plan="pro")
    db.add(t)
    db.commit()
    m = TenantMember(tenant_id=t.id, user_id=u.id, role="admin")
    db.add(m)
    db.commit()
    assert m.role == "admin"


def test_research_study(db: Session):
    s = ResearchStudy(title="Gamma 40Hz RCT", pi_name="Dr. Smith", irb_number="IRB-2026-001")
    db.add(s)
    db.commit()
    assert s.phase == "design"


def test_report(db: Session):
    u = _user(db)
    r = Report(user_id=u.id, report_type="clinical", title="Monthly Progress")
    db.add(r)
    db.commit()
    assert r.format == "json"


def test_group_session(db: Session):
    u = _user(db)
    gs = GroupSession(host_user_id=u.id, protocol_id="instant_calm", max_participants=5)
    db.add(gs)
    db.commit()
    assert gs.status == "waiting"


def test_analytics_event(db: Session):
    u = _user(db)
    ae = AnalyticsEvent(user_id=u.id, event_type="session_complete", value=85.0)
    db.add(ae)
    db.commit()
    assert ae.id is not None


def test_all_new_tables_exist(db: Session):
    tables = Base.metadata.tables.keys()
    new_tables = {
        "consent_records",
        "audit_entries",
        "notifications",
        "tenants",
        "tenant_members",
        "research_studies",
        "reports",
        "group_sessions",
        "analytics_events",
    }
    assert new_tables.issubset(tables)
