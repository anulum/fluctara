# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test SDK Suite Store
"""The persistent white-label SDK suite store behind ``/api/v1/sdk``.

Runs :class:`ORMSDKSuiteStore` on real SQLite files (and its in-memory fallback):
rows survive a reopen and are shared by separate sessions, every row is owned by
the organisation's registering account and another account reads as missing, the
licence caps hold under concurrent adds, licence keys stop validating when
replaced, and the rows are sealed at rest when a PHI key is configured.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import AuditEntry, Base, GenericStore
from fluctara.sdk.orm_store import ORMSDKSuiteStore
from fluctara.sdk.suite import TIER_FEATURES
from tests.unit._optional import must

OWNER = "owner-account"
OTHER = "other-account"


@pytest.fixture
def sessions(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    """Sessions on one WAL SQLite file; each session stands for one worker."""
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "sdk.db"),
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        """Enable WAL and a busy timeout on every connection."""
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    Base.metadata.create_all(engine)
    try:
        yield sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        engine.dispose()


def _rows(factory: sessionmaker[Session]) -> list[GenericStore]:
    """Return every stored row of the SDK suite engine."""
    with factory() as db:
        return list(
            db.scalars(select(GenericStore).where(GenericStore.engine == "sdk_suite")).all()
        )


def _tenant(store: ORMSDKSuiteStore, tier: str = "basic") -> dict[str, str]:
    """Register an organisation with one clinician, patient and widget; return their ids and key."""
    org = store.register_organization(OWNER, "Acme Health", "ops@acme.test", tier)
    clinician = must(store.add_clinician(OWNER, org["org_id"], "Dr. A", "a@acme.test", "neuro"))
    patient = must(
        store.add_patient(OWNER, org["org_id"], clinician["clinician_id"], "MRN-0001", ["p1"])
    )
    widget = must(store.create_widget(OWNER, org["org_id"], "session_player"))
    return {
        "org_id": org["org_id"],
        "clinician_id": clinician["clinician_id"],
        "patient_id": patient["patient_id"],
        "widget_id": widget["widget_id"],
        "api_key": must(store.get_license(OWNER, org["org_id"]))["api_key"],
    }


class TestPersistence:
    """Rows survive a reopen, are shared, owned, sealed and audited."""

    def test_a_tenant_survives_a_reopen_and_is_shared_by_sessions(
        self, sessions: sessionmaker[Session], tmp_path: Path
    ) -> None:
        """A tenant written through one engine is read whole through another on the same file."""
        with sessions() as db:
            t = _tenant(ORMSDKSuiteStore(db=db))

        # Another engine on the same file: a restarted process or a second worker.
        engine = create_engine(sqlite_url_for_path(tmp_path / "sdk.db"))
        try:
            with Session(engine) as other:
                store = ORMSDKSuiteStore(db=other)
                org = must(store.get_organization(OWNER, t["org_id"]))
                assert org["name"] == "Acme Health"
                assert [o["org_id"] for o in store.list_organizations(OWNER)] == [t["org_id"]]
                assert [c["clinician_id"] for c in store.list_clinicians(OWNER, t["org_id"])] == [
                    t["clinician_id"]
                ]
                assert [p["identifier"] for p in store.list_patients(OWNER, t["org_id"])] == [
                    "MRN-0001"
                ]
                assert [w["widget_id"] for w in store.list_widgets(OWNER, t["org_id"])] == [
                    t["widget_id"]
                ]
                assert store.validate_api_key(t["api_key"]) == {
                    "valid": True,
                    "org_id": t["org_id"],
                    "tier": "basic",
                    "org_name": "Acme Health",
                }
        finally:
            engine.dispose()

    def test_every_row_is_owned_by_the_registering_account(
        self, sessions: sessionmaker[Session]
    ) -> None:
        """Every kind of row carries the registering account in the owner column."""
        with sessions() as db:
            store = ORMSDKSuiteStore(db=db)
            _tenant(store)
            store.record_usage(OWNER, store.list_organizations(OWNER)[0]["org_id"], "session")
        rows = _rows(sessions)
        assert {r.entity_type for r in rows} == {
            "organization",
            "license",
            "license_key",
            "clinician",
            "org_seats",
            "patient",
            "widget",
            "usage_event",
        }
        assert {r.user_id for r in rows} == {OWNER}

    def test_phi_rows_are_sealed_at_rest(
        self, sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With a PHI key, no identifier, email or key is stored in plaintext."""
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "sdk-suite-store-test-key")
        with sessions() as db:
            t = _tenant(ORMSDKSuiteStore(db=db))
        stored = " ".join(r.data_json for r in _rows(sessions))
        assert "MRN-0001" not in stored and "a@acme.test" not in stored
        assert t["api_key"] not in stored
        assert all(r.data_json.startswith("phi1:") for r in _rows(sessions))
        with sessions() as db:
            patients = ORMSDKSuiteStore(db=db).list_patients(OWNER, t["org_id"])
        assert [p["identifier"] for p in patients] == ["MRN-0001"]

    def test_writes_are_audited_with_metadata_only(self, sessions: sessionmaker[Session]) -> None:
        """Each write leaves one metadata-only audit entry, in order."""
        with sessions() as db:
            store = ORMSDKSuiteStore(db=db)
            t = _tenant(store)
            store.deactivate_clinician(OWNER, t["clinician_id"])
            store.assign_protocol(OWNER, t["patient_id"], "p2")
            store.upgrade_license(OWNER, t["org_id"], "professional")
            entries = db.scalars(
                select(AuditEntry).where(AuditEntry.user_id == OWNER).order_by(AuditEntry.id)
            ).all()
        assert [e.action for e in entries] == [
            "sdk.org.create",
            "sdk.clinician.create",
            "sdk.patient.create",
            "sdk.clinician.deactivate",
            "sdk.patient.protocol",
            "sdk.license.upgrade",
        ]
        assert "MRN-0001" not in json.dumps([e.resource_id for e in entries])


class TestOwnership:
    """Another account's records read exactly like missing ones."""

    def test_another_account_reads_every_record_as_missing(self) -> None:
        """Every method folds a foreign account into the not-found answer and changes nothing."""
        store = ORMSDKSuiteStore()
        t = _tenant(store)
        oid = t["org_id"]
        assert store.get_organization(OTHER, oid) is None
        assert store.list_organizations(OTHER) == []
        assert store.update_branding(OTHER, oid, {"app_name": "X"}) is None
        assert store.get_license(OTHER, oid) is None
        assert store.upgrade_license(OTHER, oid, "unlimited") is None
        assert store.add_clinician(OTHER, oid, "Dr. X", "x@x.test") is None
        assert store.list_clinicians(OTHER, oid) == []
        assert store.deactivate_clinician(OTHER, t["clinician_id"]) is None
        assert store.add_patient(OTHER, oid, t["clinician_id"], "MRN-X") is None
        assert store.list_patients(OTHER, oid) == []
        assert store.assign_protocol(OTHER, t["patient_id"], "p9") is None
        assert store.record_usage(OTHER, oid, "session") is None
        assert store.usage_summary(OTHER, oid) is None
        assert store.create_widget(OTHER, oid, "quick_start") is None
        assert store.list_widgets(OTHER, oid) == []
        assert store.embed_code(OTHER, t["widget_id"]) is None
        # The owner's records are untouched.
        assert must(store.get_license(OWNER, oid))["tier"] == "basic"
        assert [c["active"] for c in store.list_clinicians(OWNER, oid)] == [True]

        # Intra-owner multi-organisation isolation: a second org under OWNER never leaks across.
        second_org = store.register_organization(OWNER, "Second Health", "s@second.test", "basic")
        sid = second_org["org_id"]
        second_c = must(store.add_clinician(OWNER, sid, "Dr. S", "s@second.test"))
        second_p = must(store.add_patient(OWNER, sid, second_c["clinician_id"], "MRN-S1"))
        second_w = must(store.create_widget(OWNER, sid, "quick_start"))
        store.record_usage(OWNER, oid, "org1_evt")
        store.record_usage(OWNER, sid, "org2_evt")
        assert [c["clinician_id"] for c in store.list_clinicians(OWNER, oid)] == [t["clinician_id"]]
        assert [c["clinician_id"] for c in store.list_clinicians(OWNER, sid)] == [
            second_c["clinician_id"]
        ]
        assert [p["patient_id"] for p in store.list_patients(OWNER, oid)] == [t["patient_id"]]
        assert [p["patient_id"] for p in store.list_patients(OWNER, sid)] == [
            second_p["patient_id"]
        ]
        assert [w["widget_id"] for w in store.list_widgets(OWNER, oid)] == [t["widget_id"]]
        assert [w["widget_id"] for w in store.list_widgets(OWNER, sid)] == [second_w["widget_id"]]
        assert must(store.usage_summary(OWNER, oid))["by_type"] == {"org1_evt": 1}
        assert must(store.usage_summary(OWNER, sid))["by_type"] == {"org2_evt": 1}


class TestLicences:
    """Licence keys, upgrades and branding."""

    def test_an_upgrade_retires_the_replaced_key(self) -> None:
        """An upgrade deactivates the old licence and drops its key index row."""
        store = ORMSDKSuiteStore()
        t = _tenant(store)
        old_id = must(store.get_license(OWNER, t["org_id"]))["license_id"]
        new = must(store.upgrade_license(OWNER, t["org_id"], "professional"))
        assert new["tier"] == "professional"
        assert new["features"] == {
            "max_clinicians": 10,
            "max_patients": 200,
            "custom_branding": True,
            "api_access": True,
            "white_label": True,
            "analytics": True,
            "priority_support": False,
        }
        assert store.validate_api_key(t["api_key"]) == {"valid": False}
        assert store.validate_api_key(new["api_key"])["tier"] == "professional"
        assert must(store.get_license(OWNER, t["org_id"]))["license_id"] == new["license_id"]
        assert must(store._load("license", old_id))["active"] is False
        old_index = hashlib.sha256(t["api_key"].encode()).hexdigest()
        assert store._load("license_key", old_index) is None

    def test_an_upgrade_over_a_missing_licence_row(self) -> None:
        """An upgrade still works when the replaced licence row is gone."""
        store = ORMSDKSuiteStore()
        t = _tenant(store)
        store._delete("license", must(store.get_organization(OWNER, t["org_id"]))["license_id"])
        new = must(store.upgrade_license(OWNER, t["org_id"], "enterprise"))
        assert store.validate_api_key(new["api_key"])["tier"] == "enterprise"

    def test_only_the_current_active_licence_validates(self) -> None:
        """Unknown keys and a licence the organisation does not point at are invalid."""
        store = ORMSDKSuiteStore()
        t = _tenant(store)
        assert store.validate_api_key("sdk_" + "0" * 32) == {"valid": False}
        assert store.validate_api_key("") == {"valid": False}
        # A licence the organisation does not point at (an interrupted upgrade) is not valid.
        stray = store._issue_license(OWNER, t["org_id"], "unlimited")
        assert stray["active"] is True
        assert store.validate_api_key(stray["api_key"]) == {"valid": False}
        assert store.validate_api_key(t["api_key"])["valid"] is True

    def test_branding_merges(self) -> None:
        """Branding settings merge into the defaults."""
        store = ORMSDKSuiteStore()
        t = _tenant(store)
        merged = must(store.update_branding(OWNER, t["org_id"], {"app_name": "Acme"}))
        assert merged["app_name"] == "Acme" and merged["primary_color"] == "#6366f1"
        assert must(store.get_organization(OWNER, t["org_id"]))["branding"] == merged


class TestSeats:
    """The licence caps on clinicians and patients."""

    def test_the_clinician_cap_holds_and_a_deactivation_frees_a_seat(self) -> None:
        """The trial cap of one clinician holds, and a deactivation frees exactly one seat."""
        store = ORMSDKSuiteStore()
        org = store.register_organization(OWNER, "Trial Org", "t@t.test", "trial")
        first = must(store.add_clinician(OWNER, org["org_id"], "Dr. 1", "1@t.test"))
        assert store.add_clinician(OWNER, org["org_id"], "Dr. 2", "2@t.test") is None
        off = must(store.deactivate_clinician(OWNER, first["clinician_id"]))
        assert off["active"] is False
        # Deactivating again changes nothing and frees nothing more.
        assert must(store.deactivate_clinician(OWNER, first["clinician_id"]))["active"] is False
        assert store.add_clinician(OWNER, org["org_id"], "Dr. 2", "2@t.test") is not None
        assert store.add_clinician(OWNER, org["org_id"], "Dr. 3", "3@t.test") is None

    def test_deactivating_twice_frees_one_seat_only(self) -> None:
        """On a basic org (cap 3) a repeated deactivation frees no second seat."""
        store = ORMSDKSuiteStore()
        org = store.register_organization(OWNER, "Basic", "b@b.test", "basic")
        first = must(store.add_clinician(OWNER, org["org_id"], "Dr. 1", "1@b.test"))
        for i in (2, 3):
            must(store.add_clinician(OWNER, org["org_id"], f"Dr. {i}", f"{i}@b.test"))
        store.deactivate_clinician(OWNER, first["clinician_id"])
        store.deactivate_clinician(OWNER, first["clinician_id"])
        added = [
            store.add_clinician(OWNER, org["org_id"], f"Dr. n{i}", f"n{i}@b.test") for i in range(2)
        ]
        assert [a is not None for a in added] == [True, False]
        active = [c for c in store.list_clinicians(OWNER, org["org_id"]) if c["active"]]
        assert len(active) == 3

    def test_the_patient_cap_holds(self) -> None:
        """The trial cap of five patients holds."""
        store = ORMSDKSuiteStore()
        org = store.register_organization(OWNER, "Trial Org", "t@t.test", "trial")
        cid = must(store.add_clinician(OWNER, org["org_id"], "Dr. 1", "1@t.test"))["clinician_id"]
        cap = TIER_FEATURES["trial"].max_patients
        for i in range(cap):
            assert store.add_patient(OWNER, org["org_id"], cid, f"MRN-{i}") is not None
        assert store.add_patient(OWNER, org["org_id"], cid, "MRN-over") is None
        summary = must(store.usage_summary(OWNER, org["org_id"]))
        assert (summary["clinician_count"], summary["patient_count"]) == (1, cap)

    def test_a_patient_needs_an_active_clinician_of_the_same_org(self) -> None:
        """A patient is refused under a foreign, unknown or deactivated clinician."""
        store = ORMSDKSuiteStore()
        t = _tenant(store)
        other_org = store.register_organization(OWNER, "Second", "s@s.test", "basic")
        assert store.add_patient(OWNER, other_org["org_id"], t["clinician_id"], "MRN-2") is None
        assert store.add_patient(OWNER, t["org_id"], "missing", "MRN-2") is None
        store.deactivate_clinician(OWNER, t["clinician_id"])
        assert store.add_patient(OWNER, t["org_id"], t["clinician_id"], "MRN-2") is None

    def test_concurrent_adds_never_exceed_the_cap(self, sessions: sessionmaker[Session]) -> None:
        """Twelve concurrent adds on separate sessions take exactly the capped number of seats."""
        with sessions() as db:
            org = ORMSDKSuiteStore(db=db).register_organization(OWNER, "Basic", "b@b.test", "basic")
        cap = TIER_FEATURES["basic"].max_clinicians

        def _add(i: int) -> bool:
            """Add one clinician on a session of its own; report whether it was admitted."""
            with sessions() as db:
                added = ORMSDKSuiteStore(db=db).add_clinician(
                    OWNER, org["org_id"], f"Dr. {i}", f"{i}@b.test"
                )
            return added is not None

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(_add, range(12)))
        assert sum(results) == cap
        with sessions() as db:
            assert len(ORMSDKSuiteStore(db=db).list_clinicians(OWNER, org["org_id"])) == cap

    def test_a_failed_write_gives_its_seat_back(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A clinician write that fails returns its seat."""
        store = ORMSDKSuiteStore()
        org = store.register_organization(OWNER, "Trial Org", "t@t.test", "trial")
        real_store = store._store

        def _failing(entity_type: str, *args: Any, **kwargs: Any) -> None:
            """Fail clinician writes and pass every other write through."""
            if entity_type == "clinician":
                raise RuntimeError("disk full")
            real_store(entity_type, *args, **kwargs)

        monkeypatch.setattr(store, "_store", _failing)
        with pytest.raises(RuntimeError, match="disk full"):
            store.add_clinician(OWNER, org["org_id"], "Dr. 1", "1@t.test")
        monkeypatch.setattr(store, "_store", real_store)
        assert store.add_clinician(OWNER, org["org_id"], "Dr. 1", "1@t.test") is not None

    def test_a_failed_uncapped_write_has_no_seat_to_give_back(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without a licence row nothing is reserved, so a failure releases nothing."""
        store = ORMSDKSuiteStore()
        org = store.register_organization(OWNER, "Trial Org", "t@t.test", "trial")
        store._delete("license", org["license_id"])
        real_store = store._store

        def _failing(entity_type: str, *args: Any, **kwargs: Any) -> None:
            """Fail clinician writes and pass every other write through."""
            if entity_type == "clinician":
                raise RuntimeError("disk full")
            real_store(entity_type, *args, **kwargs)

        monkeypatch.setattr(store, "_store", _failing)
        with pytest.raises(RuntimeError, match="disk full"):
            store.add_clinician(OWNER, org["org_id"], "Dr. 1", "1@t.test")
        assert store._load("org_seats", org["org_id"]) is None

    def test_a_missing_counter_is_rebuilt_from_the_rows(self) -> None:
        """A lost seat counter is rebuilt from the active rows, never double-counted."""
        store = ORMSDKSuiteStore()
        org = store.register_organization(OWNER, "Basic", "b@b.test", "basic")
        for i in range(2):
            must(store.add_clinician(OWNER, org["org_id"], f"Dr. {i}", f"{i}@b.test"))
        assert store._delete("org_seats", org["org_id"]) is True
        # A deactivation with no counter row frees nothing to double-count later.
        first = store.list_clinicians(OWNER, org["org_id"])[0]
        store.deactivate_clinician(OWNER, first["clinician_id"])
        assert store._load("org_seats", org["org_id"]) is None
        added = [
            store.add_clinician(OWNER, org["org_id"], f"Dr. n{i}", "n@b.test") for i in range(3)
        ]
        assert [a is not None for a in added] == [True, True, False]

    def test_a_licence_without_its_row_imposes_no_cap(self) -> None:
        """An organisation whose licence row is gone is not capped."""
        store = ORMSDKSuiteStore()
        org = store.register_organization(OWNER, "Trial Org", "t@t.test", "trial")
        store._delete("license", org["license_id"])
        assert [
            store.add_clinician(OWNER, org["org_id"], f"Dr. {i}", f"{i}@t.test") is not None
            for i in range(3)
        ] == [True, True, True]
        assert store._load("org_seats", org["org_id"]) is None


class TestRecords:
    """Usage, protocols, widgets and embed codes."""

    def test_usage_protocols_widgets_and_embed_code(self) -> None:
        """Usage summaries, protocol assignment, widgets and embed codes."""
        store = ORMSDKSuiteStore()
        t = _tenant(store)
        oid = t["org_id"]
        assert must(store.record_usage(OWNER, oid, "session", {"m": 1}))["metadata"] == {"m": 1}
        assert must(store.record_usage(OWNER, oid, "session"))["metadata"] == {}
        store.record_usage(OWNER, oid, "login")
        summary = must(store.usage_summary(OWNER, oid))
        assert summary == {
            "org_id": oid,
            "total_events": 3,
            "by_type": {"session": 2, "login": 1},
            "clinician_count": 1,
            "patient_count": 1,
        }
        assert must(store.assign_protocol(OWNER, t["patient_id"], "p2"))["protocol_ids"] == [
            "p1",
            "p2",
        ]
        assert must(store.assign_protocol(OWNER, t["patient_id"], "p2"))["protocol_ids"] == [
            "p1",
            "p2",
        ]
        assert (
            store.list_patients(OWNER, oid, t["clinician_id"])[0]["patient_id"] == t["patient_id"]
        )
        assert store.list_patients(OWNER, oid, "someone-else") == []
        widget = must(store.create_widget(OWNER, oid, "quick_start", "Go", {"k": "v"}))
        assert (widget["title"], widget["config"]) == ("Go", {"k": "v"})
        assert must(store.create_widget(OWNER, oid, "outcomes_chart"))["title"] == "Outcomes Chart"
        code = must(store.embed_code(OWNER, t["widget_id"]))
        assert code["widget_id"] == t["widget_id"]
        assert f'data-key="{t["api_key"]}"' in code["html"]

    def test_a_protocol_assignment_on_a_vanished_patient_is_not_audited(
        self, sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An assignment that writes nothing leaves no audit entry."""
        with sessions() as db:
            store = ORMSDKSuiteStore(db=db)
            t = _tenant(store)

            def _vanished(*_args: Any, **_kwargs: Any) -> None:
                """Behave as if the patient row disappeared before the write."""
                return None

            monkeypatch.setattr(store, "_mutate", _vanished)
            assert store.assign_protocol(OWNER, t["patient_id"], "p2") is None
            actions = db.scalars(select(AuditEntry.action)).all()
        assert "sdk.patient.protocol" not in actions

    def test_an_embed_code_without_its_licence_carries_no_key(self) -> None:
        """An embed code carries an empty key when the licence or organisation is gone."""
        store = ORMSDKSuiteStore()
        t = _tenant(store)
        org = must(store.get_organization(OWNER, t["org_id"]))
        store._delete("license", org["license_id"])
        assert 'data-key=""' in must(store.embed_code(OWNER, t["widget_id"]))["html"]
        store._delete("organization", t["org_id"])
        assert 'data-key=""' in must(store.embed_code(OWNER, t["widget_id"]))["html"]
