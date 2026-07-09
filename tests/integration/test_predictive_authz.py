# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive Health Route Authorisation Tests
"""Ownership authorisation for the /api/v1/predictive/interventions/* routes.

An intervention is a per-user clinical resource (it carries the owner's private
plan name/description and its lifecycle). The by-id intervention routes
originally resolved a resource by id alone with no owner check, and the listing
accepted a client `?user_id=` (or none, returning every account's records), so
any authenticated caller could read another user's intervention by id, enumerate
theirs, and drive its lifecycle (start/complete/cancel). These tests drive two
real bearer tokens and confirm a non-owner is refused identically to a missing
intervention (404, no existence oracle) while the owner acts normally.

The cohort + population surface (a research construct with no owner) remains an
architectural gap; its intended end-state is pinned by the ``xfail`` at the foot
of this file.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _client(db_url: str, user_id: str) -> TestClient:
    init_db(db_url)
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module")
def db_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    db_path = tmp_path_factory.mktemp("predictive-authz") / "predictive.sqlite"
    return f"sqlite:///{db_path}"


@pytest.fixture(scope="module")
def alice(db_url: str) -> Iterator[TestClient]:
    c = _client(db_url, "alice")
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def reset_state() -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == "predictive").delete()
        db.commit()
    finally:
        db.close()


def _make_intervention(caller: TestClient) -> dict[str, Any]:
    r = caller.post(
        "/api/v1/predictive/interventions",
        json={"name": "Alice's CBT plan", "description": "private clinical plan"},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


class TestInterventionOwnerConfinement:
    def test_outsider_cannot_read_a_foreign_intervention(self, alice: TestClient) -> None:
        iid = _make_intervention(alice)["intervention_id"]
        r = _as("bob").get(f"/api/v1/predictive/interventions/{iid}")
        assert r.status_code == 404

    def test_foreign_intervention_matches_a_genuinely_missing_one(self, alice: TestClient) -> None:
        iid = _make_intervention(alice)["intervention_id"]
        bob = _as("bob")
        foreign = bob.get(f"/api/v1/predictive/interventions/{iid}")
        missing = bob.get("/api/v1/predictive/interventions/does_not_exist")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()

    def test_outsider_cannot_drive_a_foreign_intervention_lifecycle(
        self, alice: TestClient
    ) -> None:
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
        _make_intervention(alice)
        bob = _as("bob")
        # bob sees none of alice's; a forged ?user_id=alice cannot cross accounts.
        assert bob.get("/api/v1/predictive/interventions").json()["interventions"] == []
        assert (
            bob.get("/api/v1/predictive/interventions?user_id=alice").json()["interventions"] == []
        )
        # alice sees exactly her own.
        alice_list = alice.get("/api/v1/predictive/interventions").json()["interventions"]
        assert len(alice_list) == 1
        assert alice_list[0]["user_id"] == "alice"

    def test_owner_reads_and_drives_own_intervention(self, alice: TestClient) -> None:
        iid = _make_intervention(alice)["intervention_id"]
        assert alice.get(f"/api/v1/predictive/interventions/{iid}").status_code == 200
        assert (
            alice.post(f"/api/v1/predictive/interventions/{iid}/start").json()["status"] == "active"
        )
        assert (
            alice.post(
                f"/api/v1/predictive/interventions/{iid}/complete",
                json={"effectiveness": 0.8},
            ).json()["effectiveness"]
            == 0.8
        )

    def test_owner_can_cancel_own_intervention(self, alice: TestClient) -> None:
        iid = _make_intervention(alice)["intervention_id"]
        r = alice.post(f"/api/v1/predictive/interventions/{iid}/cancel")
        assert r.status_code == 200
        assert r.json()["status"] == "cancelled"

    def test_unauthenticated_is_refused(self, alice: TestClient) -> None:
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
        alice.post("/api/v1/predictive/metrics", json={"metric_type": "evs", "value": 50.0})
        bob = _as("bob")
        # bob names alice in the path but only sees his own metrics (none).
        assert bob.get("/api/v1/predictive/metrics/alice").json()["metrics"] == []
        assert len(alice.get("/api/v1/predictive/metrics/alice").json()["metrics"]) == 1

    def test_forecast_alias_serves_token_user_not_path(self, alice: TestClient) -> None:
        bob = _as("bob")
        body = bob.get("/api/v1/predictive/forecast/alice/evs").json()
        assert body["user_id"] == "bob"

    def test_trend_alias_serves_token_user_not_path(self, alice: TestClient) -> None:
        for value in (10.0, 20.0):
            alice.post("/api/v1/predictive/metrics", json={"metric_type": "evs", "value": value})
        bob = _as("bob")
        # bob's token-scoped trend over alice's path id has no samples.
        assert bob.get("/api/v1/predictive/trends/alice/evs").json()["sample_size"] == 0
        assert alice.get("/api/v1/predictive/trends/alice/evs").json()["sample_size"] == 2

    def test_risk_alias_serves_token_user_not_path(self, alice: TestClient) -> None:
        alice.post("/api/v1/predictive/risk")  # assess + store alice's risk profile
        bob = _as("bob")
        # bob names alice in the path but reads his own (unassessed) risk, not hers.
        assert bob.get("/api/v1/predictive/risk/alice").json() is None
        assert "overall_risk" in alice.get("/api/v1/predictive/risk/alice").json()


class TestCohortSurfaceConfirmedPending:
    """The cohort/population surface is an operator-role architectural gap.

    A cohort has no owner: any authenticated caller can create one, read its
    membership by id, and enrol an arbitrary ``user_id``. Gating this needs a
    researcher/operator role. The ``xfail`` pins the intended end-state (an
    outsider cannot enrol another account into a cohort) so it fails loudly the
    moment a role model lands.
    """

    @pytest.mark.xfail(
        reason="cohort membership needs a researcher/operator role — architectural, "
        "tracked with the operator-surface BFLA work",
        strict=True,
    )
    def test_outsider_should_not_enrol_an_arbitrary_user(self, alice: TestClient) -> None:
        cohort = _as("bob").post("/api/v1/predictive/cohorts", json={"name": "high-risk"}).json()
        r = _as("bob").post(
            f"/api/v1/predictive/cohorts/{cohort['cohort_id']}/members",
            json={"user_id": "alice"},
        )
        assert r.status_code in (403, 404)
