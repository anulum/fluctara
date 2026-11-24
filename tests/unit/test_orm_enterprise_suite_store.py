# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Enterprise Suite Store Unit Tests
"""Unit tests for :class:`ORMEnterpriseSuiteStore`.

Exercise the ``db=None`` in-memory fallback: owner-scoped organisations,
providers, telehealth sessions and EHR connections, the reachable HIPAA-BAA
guard, org analytics, and the audit write reduced to a no-op when no database
session is bound. The sealed DB path is covered end-to-end by the enterprise
route contract suite.
"""

from __future__ import annotations

from typing import cast

import pytest

from fluctara.enterprise.orm_suite_store import ORMEnterpriseSuiteStore


def _org(store: ORMEnterpriseSuiteStore, owner: str, *, baa: bool = False) -> str:
    return cast(
        "str",
        store.create_organization(owner, "Clinic", "clinic", "a@c.example", baa, 10)["org_id"],
    )


class TestOrganisationsAndOwnerScoping:
    def test_org_round_trip_is_owner_scoped(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        org_id = _org(store, "alice")
        assert store.get_organization("alice", org_id) is not None
        assert store.get_organization("mallory", org_id) is None
        assert store.get_organization("alice", "missing") is None

    def test_baa_org_gets_baa_features(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        org = store.create_organization("alice", "C", "clinic", "a@c.example", True, 5)
        assert "ehr_integration" in org["features"]
        plain = store.create_organization("alice", "C", "clinic", "a@c.example", False, 5)
        assert "ehr_integration" not in plain["features"]


class TestProvidersAndSessions:
    def test_provider_requires_owned_org(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        org_id = _org(store, "alice")
        p = store.create_provider("alice", org_id, "Dr X", "x@c.example", [])
        assert store.get_provider("alice", p["provider_id"]) is not None
        # A foreign caller cannot see it, nor create a provider under alice's org.
        assert store.get_provider("mallory", p["provider_id"]) is None
        with pytest.raises(ValueError, match="not found"):
            store.create_provider("mallory", org_id, "Dr Y", "y@c.example", [])

    def test_telehealth_lifecycle(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        pid = store.create_provider("alice", _org(store, "alice"), "Dr X", "x@c.example", [])[
            "provider_id"
        ]
        sched = "2026-12-01T15:00:00+00:00"
        s = store.create_telehealth_session("alice", pid, "patient-1", scheduled_time=sched)
        s2 = store.create_telehealth_session("alice", pid, "patient-1", scheduled_time=sched)
        assert s["status"] == "scheduled"
        # Room URLs must be unguessable 128-bit CSPRNG tokens (never deterministic PHI hashes).
        room_token = s["video_room_url"].removeprefix("https://telehealth.fluctara.io/room/")
        assert len(room_token) == 32
        assert s["video_room_url"] != s2["video_room_url"]
        started = store.start_telehealth("alice", s["session_id"])
        assert started["status"] == "active"
        assert started["started_at"] is not None

    def test_telehealth_requires_owned_provider(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        with pytest.raises(ValueError, match="Provider"):
            store.create_telehealth_session("alice", "nope", "p1")

    def test_start_unknown_session_raises(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        with pytest.raises(ValueError, match="Session"):
            store.start_telehealth("alice", "nope")


class TestEhrBaaGate:
    def test_connect_requires_baa(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        org_id = _org(store, "alice", baa=False)
        with pytest.raises(PermissionError, match="BAA"):
            store.connect_ehr("alice", org_id, "epic", "c", "s", "https://fhir.example")

    def test_connect_unknown_org_raises(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        with pytest.raises(ValueError, match="Organization"):
            store.connect_ehr("alice", "nope", "epic", "c", "s", "https://fhir.example")

    def test_connect_unsupported_system_raises(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        org_id = _org(store, "alice", baa=True)
        with pytest.raises(ValueError, match="Unsupported"):
            store.connect_ehr("alice", org_id, "bogus", "c", "s", "https://fhir.example")

    def test_connect_succeeds_on_baa_org(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        org_id = _org(store, "alice", baa=True)
        conn = store.connect_ehr("alice", org_id, "epic", "c", "s", "https://fhir.example")
        assert conn["status"] == "connected"
        assert "patient" in conn["capabilities"]


class TestAnalyticsAndAudit:
    def test_analytics_aggregates_owned_org(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        org_id = _org(store, "alice", baa=True)
        pid = store.create_provider("alice", org_id, "Dr X", "x@c.example", [])["provider_id"]
        sid = store.create_telehealth_session("alice", pid, "p1")["session_id"]
        store.start_telehealth("alice", sid)
        store.connect_ehr("alice", org_id, "epic", "c", "s", "https://fhir.example")
        dash = store.get_org_analytics("alice", org_id)
        assert dash["total_providers"] == 1
        assert dash["total_sessions"] == 1
        assert dash["active_sessions"] == 1
        assert dash["ehr_connections"] == 1
        assert dash["hipaa_compliant"] is True

    def test_analytics_unknown_org_raises(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        with pytest.raises(ValueError, match="Organization"):
            store.get_org_analytics("alice", "nope")

    def test_record_audit_is_a_noop_without_a_db(self) -> None:
        store = ORMEnterpriseSuiteStore(db=None)
        store.record_audit(
            "enterprise.org.create", "alice", "enterprise_org", "o1"
        )  # skipped write must not raise
