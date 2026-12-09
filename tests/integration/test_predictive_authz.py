# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive Health Route Authorisation Tests
"""Authorisation for the /api/v1/predictive/* routes.

An intervention is a per-user clinical resource (it carries the owner's private
plan name/description and its lifecycle). The by-id intervention routes
originally resolved a resource by id alone with no owner check, and the listing
accepted a client `?user_id=` (or none, returning every account's records), so
any authenticated caller could read another user's intervention by id, enumerate
theirs, and drive its lifecycle (start/complete/cancel). These tests drive two
real bearer tokens and confirm a non-owner is refused identically to a missing
intervention (404, no existence oracle) while the owner acts normally.

Cohorts had no owner either: any account could define one, read its member ids,
enrol another account and read the population summary. Those routes now require
the operator role, and membership is limited to the caller's own
(``TestCohortConfinement``).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.predictive.orm_store import ORMPredictiveHealthStore
from fluctara.server import _AUTH_SECRET, create_app

OPERATOR = "ops"


def _client(db_url: str, user_id: str) -> TestClient:
    """Initialise the database at ``db_url`` and return a client signed in as ``user_id``."""
    init_db(db_url)
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    """Return a client signed in as ``user_id``."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module")
def db_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Return a file database URL private to this module."""
    db_path = tmp_path_factory.mktemp("predictive-authz") / "predictive.sqlite"
    return sqlite_url_for_path(db_path)


@pytest.fixture(scope="module")
def alice(db_url: str) -> Iterator[TestClient]:
    """Yield a client signed in as ``alice`` on the module database."""
    c = _client(db_url, "alice")
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def reset_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Delete stored predictive records and configure ``OPERATOR`` as the only operator."""
    monkeypatch.setenv(OPERATOR_ENV, OPERATOR)
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == "predictive").delete()
        db.commit()
    finally:
        db.close()


def _make_intervention(caller: TestClient) -> dict[str, Any]:
    """Create an intervention as ``caller`` and return it."""
    r = caller.post(
        "/api/v1/predictive/interventions",
        json={"name": "Alice's CBT plan", "description": "private clinical plan"},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _make_cohort(name: str = "high-risk") -> str:
    """Define a cohort as the operator and return its id."""
    r = _as(OPERATOR).post("/api/v1/predictive/cohorts", json={"name": name})
    assert r.status_code == 200, r.text
    cohort_id: str = r.json()["cohort_id"]
    return cohort_id


def _members(cohort_id: str) -> list[str]:
    """Return a cohort's member ids as the operator sees them."""
    members: list[str] = (
        _as(OPERATOR).get(f"/api/v1/predictive/cohorts/{cohort_id}").json()["member_ids"]
    )
    return members


class TestInterventionOwnerConfinement:
    """A non-owner cannot read, list or drive another account's intervention."""

    def test_outsider_cannot_read_a_foreign_intervention(self, alice: TestClient) -> None:
        """Another account's intervention is a 404."""
        iid = _make_intervention(alice)["intervention_id"]
        r = _as("bob").get(f"/api/v1/predictive/interventions/{iid}")
        assert r.status_code == 404

    def test_foreign_intervention_matches_a_genuinely_missing_one(self, alice: TestClient) -> None:
        """A foreign id answers exactly like a missing one."""
        iid = _make_intervention(alice)["intervention_id"]
        bob = _as("bob")
        foreign = bob.get(f"/api/v1/predictive/interventions/{iid}")
        missing = bob.get("/api/v1/predictive/interventions/does_not_exist")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()

    def test_outsider_cannot_drive_a_foreign_intervention_lifecycle(
        self, alice: TestClient
    ) -> None:
        """Start, complete and cancel of another account's intervention are 404s."""
        iid = _make_intervention(alice)["intervention_id"]
        bob = _as("bob")
        assert bob.post(f"/api/v1/predictive/interventions/{iid}/start").status_code == 404
        assert (
            bob.post(
                f"/api/v1/predictive/interventions/{iid}/complete",
                json={"effectiveness": 0.9},
            ).status_code
            == 404
        )
        assert bob.post(f"/api/v1/predictive/interventions/{iid}/cancel").status_code == 404
        # alice's intervention is untouched — still in its initial proposed state.
        assert alice.get(f"/api/v1/predictive/interventions/{iid}").json()["status"] == "proposed"

    def test_listing_is_scoped_to_the_caller(self, alice: TestClient) -> None:
        """The listing holds every caller intervention and pre-filters status before any cap."""
        iv = _make_intervention(alice)
        alice.post(f"/api/v1/predictive/interventions/{iv['intervention_id']}/start")
        db = get_session()
        try:
            store = ORMPredictiveHealthStore(db=db)
            for i in range(105):
                store.create_intervention("alice", f"Proposed {i}")
        finally:
            db.close()
        bob = _as("bob")
        assert bob.get("/api/v1/predictive/interventions").json()["interventions"] == []
        assert (
            bob.get("/api/v1/predictive/interventions?user_id=alice").json()["interventions"] == []
        )
        alice_list = alice.get("/api/v1/predictive/interventions").json()["interventions"]
        assert len(alice_list) == 106
        assert alice_list[0]["user_id"] == "alice"
        active = alice.get("/api/v1/predictive/interventions?status=active").json()["interventions"]
        assert [row["intervention_id"] for row in active] == [iv["intervention_id"]]

    def test_owner_reads_and_drives_own_intervention(self, alice: TestClient) -> None:
        """The owner reads, starts and completes its intervention."""
        iid = _make_intervention(alice)["intervention_id"]
        assert alice.get(f"/api/v1/predictive/interventions/{iid}").status_code == 200
        assert (
            alice.post(f"/api/v1/predictive/interventions/{iid}/start").json()["status"] == "active"
        )
        for bad_bool in (True, False):
            assert (
                alice.post(
                    f"/api/v1/predictive/interventions/{iid}/complete",
                    json={"effectiveness": bad_bool},
                ).status_code
                == 422
            )
        assert (
            alice.post(
                f"/api/v1/predictive/interventions/{iid}/complete",
                json={"effectiveness": 0.8},
            ).json()["effectiveness"]
            == 0.8
        )

    def test_owner_can_cancel_own_intervention(self, alice: TestClient) -> None:
        """The owner cancels its intervention."""
        iid = _make_intervention(alice)["intervention_id"]
        r = alice.post(f"/api/v1/predictive/interventions/{iid}/cancel")
        assert r.status_code == 200
        assert r.json()["status"] == "cancelled"

    def test_unauthenticated_is_refused(self, alice: TestClient) -> None:
        """Without a token an intervention read is a 401."""
        iid = _make_intervention(alice)["intervention_id"]
        anon = TestClient(create_app())
        assert anon.get(f"/api/v1/predictive/interventions/{iid}").status_code == 401


class TestFrontendAliasReadsTokenNotPath:
    """The `/{path_user_id}` frontend aliases discard the path id (no IDOR).

    The SvelteKit frontend embeds the caller's own id in the URL; each alias
    reads identity from the JWT, so an outsider who names another account in the
    path still only ever sees their own (empty) data.
    """

    def test_metrics_alias_serves_token_user_not_path(self, alice: TestClient) -> None:
        """Naming another account in the metrics path returns the caller's metrics."""
        for bad_bool in (True, False):
            assert (
                alice.post(
                    "/api/v1/predictive/metrics",
                    json={"metric_type": "hrv_rmssd", "value": bad_bool},
                ).status_code
                == 422
            )
        assert alice.get("/api/v1/predictive/metrics/alice").json()["metrics"] == []
        assert (
            alice.post(
                "/api/v1/predictive/metrics", json={"metric_type": "evs_score", "value": 50}
            ).status_code
            == 200
        )
        bob = _as("bob")
        assert bob.get("/api/v1/predictive/metrics/alice").json()["metrics"] == []
        assert len(alice.get("/api/v1/predictive/metrics/alice").json()["metrics"]) == 1

    def test_forecast_alias_serves_token_user_not_path(self, alice: TestClient) -> None:
        """Naming another account in the forecast path forecasts for the caller."""
        bob = _as("bob")
        body = bob.get("/api/v1/predictive/forecast/alice/evs_score").json()
        assert body["user_id"] == "bob"

    def test_trend_alias_serves_token_user_not_path(self, alice: TestClient) -> None:
        """Naming another account in the trend path uses the caller's samples."""
        for value in (10.0, 20.0):
            alice.post(
                "/api/v1/predictive/metrics", json={"metric_type": "evs_score", "value": value}
            )
        bob = _as("bob")
        assert bob.get("/api/v1/predictive/trends/alice/evs_score").json()["sample_size"] == 0
        assert alice.get("/api/v1/predictive/trends/alice/evs_score").json()["sample_size"] == 2

    def test_risk_alias_serves_token_user_not_path(self, alice: TestClient) -> None:
        """Naming another account in the risk path reads the caller's profile."""
        alice.post("/api/v1/predictive/risk")
        bob = _as("bob")
        assert bob.get("/api/v1/predictive/risk/alice").json() is None
        assert "overall_risk" in alice.get("/api/v1/predictive/risk/alice").json()


class TestCohortConfinement:
    """Cohort definitions and the population are operator-only; membership is self-only."""

    def test_non_operator_cannot_define_or_read_cohorts(self, alice: TestClient) -> None:
        """Defining, listing and reading cohorts and the population are 403 for accounts."""
        cohort_id = _make_cohort()
        assert alice.post("/api/v1/predictive/cohorts", json={"name": "x"}).status_code == 403
        assert alice.get("/api/v1/predictive/cohorts").status_code == 403
        assert alice.get(f"/api/v1/predictive/cohorts/{cohort_id}").status_code == 403
        assert alice.get("/api/v1/predictive/population").status_code == 403
        listed = _as(OPERATOR).get("/api/v1/predictive/cohorts").json()["cohorts"]
        assert [c["cohort_id"] for c in listed] == [cohort_id]
        db = get_session()
        try:
            store = ORMPredictiveHealthStore(db=db)
            for i in range(105):
                store.create_cohort(f"extra-{i}")
        finally:
            db.close()
        assert len(_as(OPERATOR).get("/api/v1/predictive/cohorts").json()["cohorts"]) == 106

    def test_without_configured_operators_nobody_defines_cohorts(
        self, alice: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With no operator configured the operator routes refuse everyone."""
        monkeypatch.delenv(OPERATOR_ENV)
        assert (
            _as(OPERATOR).post("/api/v1/predictive/cohorts", json={"name": "x"}).status_code == 403
        )
        assert _as(OPERATOR).get("/api/v1/predictive/population").status_code == 403

    def test_outsider_cannot_enrol_another_account(self, alice: TestClient) -> None:
        """Naming another account as the member is a 403 and enrols nobody."""
        cohort_id = _make_cohort()
        r = _as("bob").post(
            f"/api/v1/predictive/cohorts/{cohort_id}/members",
            json={"user_id": "alice"},
        )
        assert r.status_code == 403
        assert _members(cohort_id) == []

    def test_operator_cannot_enrol_another_account(self, alice: TestClient) -> None:
        """The operator role does not enrol an account without that account's request."""
        cohort_id = _make_cohort()
        r = _as(OPERATOR).post(
            f"/api/v1/predictive/cohorts/{cohort_id}/members",
            json={"user_id": "alice"},
        )
        assert r.status_code == 403
        assert _members(cohort_id) == []

    def test_membership_answer_hides_other_members(self, alice: TestClient) -> None:
        """Enrolling and withdrawing answer with a count, never with other members' ids."""
        cohort_id = _make_cohort()
        assert alice.post(f"/api/v1/predictive/cohorts/{cohort_id}/members").status_code == 200
        bob = _as("bob")
        joined = bob.post(f"/api/v1/predictive/cohorts/{cohort_id}/members")
        assert joined.json()["member_count"] == 2
        assert "alice" not in joined.text
        left = bob.request("DELETE", f"/api/v1/predictive/cohorts/{cohort_id}/members")
        assert left.json()["member_count"] == 1
        assert "alice" not in left.text
        assert _members(cohort_id) == ["alice"]

    def test_withdrawal_removes_only_the_caller(self, alice: TestClient) -> None:
        """A withdrawal by one account leaves another account's membership in place."""
        cohort_id = _make_cohort()
        alice.post(f"/api/v1/predictive/cohorts/{cohort_id}/members")
        _as("bob").request("DELETE", f"/api/v1/predictive/cohorts/{cohort_id}/members")
        assert _members(cohort_id) == ["alice"]
