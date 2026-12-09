# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Health Analytics Compat Cohort/Intervention Ownership Authorisation Tests
"""Two-real-token authorisation tests for /api/v3/health-analytics/*.

The per-user surface (metrics, risk profile, forecasts) is confined to the
bearer-token subject — the `{path_user_id}` segment is vestigial. These tests
lock that in, and cover the fix that binds cohorts and interventions to their
creator: ported from the single-user standalone, the researcher surface had no
owner concept, so any authenticated caller could read another researcher's cohort
membership and criteria, enumerate every cohort / intervention, and tamper with
them by id.

The tests drive an owner and a separate attacker (two distinct bearer tokens) and
assert cohort / intervention objects are confined to their creator (foreign reads
404, lists exclude foreign objects, foreign mutations refused with the owner's
object intact), and that one caller's metrics / risk profile are invisible to
another.

NOTE — a residual is deliberately NOT asserted as fixed here: because the summary
/ effectiveness aggregates read whichever `user_ids` the owner names and singleton
member lists are contract-locked, an owner can still infer a named user's derived
health data. Closing that needs a participant-consent / researcher-role model (a
rebuild); it is tracked in the E2E ledger, not papered over with a test.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app

_ENGINE = "healthanalytics_compat"


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module", autouse=True)
def _ha_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    # State persists in the sealed GenericStore; isolate this suite in its own
    # SQLite file so ownership checks run against real rows.
    db_path = tmp_path_factory.mktemp("healthanalytics-compat-authz") / "ha.sqlite"
    db_url = sqlite_url_for_path(db_path)
    init_db(db_url)
    yield db_url


@pytest.fixture(autouse=True)
def reset_state(_ha_db: str) -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == _ENGINE).delete()
        db.commit()
    finally:
        db.close()


@pytest.fixture
def owner() -> TestClient:
    return _as("researcher_alice")


@pytest.fixture
def attacker() -> TestClient:
    return _as("outsider_bob")


# -----------------------------------------------------------------------------
# The tenant-wide aggregate routes require identity
# -----------------------------------------------------------------------------


class TestAggregateRoutesAreOperatorOnly:
    """`/status`, `/risk/distribution` and `/population/summary` report counts and the
    risk distribution of every account on the platform. They served that to any caller,
    then to any authenticated caller; they now require the operator role, as the
    equivalent predictive population route does. An anonymous request is refused before
    the role is even considered."""

    AGGREGATE_ROUTES = (
        "/api/v3/health-analytics/status",
        "/api/v3/health-analytics/risk/distribution",
        "/api/v3/health-analytics/population/summary",
    )

    @pytest.fixture
    def anon(self) -> TestClient:
        # Explicitly token-less — the two-token fixtures above always carry a token.
        return TestClient(create_app())

    @pytest.mark.parametrize("route", AGGREGATE_ROUTES)
    def test_anonymous_is_401(self, anon: TestClient, route: str) -> None:
        assert anon.get(route).status_code == 401

    @pytest.mark.parametrize("route", AGGREGATE_ROUTES)
    def test_authenticated_without_the_role_is_403(self, owner: TestClient, route: str) -> None:
        assert owner.get(route).status_code == 403

    @pytest.mark.parametrize("route", AGGREGATE_ROUTES)
    def test_operator_is_200(self, route: str, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(OPERATOR_ENV, "platform_operator")
        assert _as("platform_operator").get(route).status_code == 200


def _create_cohort(client: TestClient) -> str:
    value: str = client.post(
        "/api/v3/health-analytics/cohorts",
        json={
            "name": "Confidential Cohort",
            "cohort_type": "clinical",
            "member_ids": ["secret_subject"],
        },
    ).json()["cohort_id"]
    return value


def _create_intervention(client: TestClient) -> str:
    value: str = client.post(
        "/api/v3/health-analytics/interventions",
        json={
            "name": "Confidential Trial",
            "protocol_type": "alpha",
            "user_ids": ["secret_subject"],
        },
    ).json()["intervention_id"]
    return value


# -----------------------------------------------------------------------------
# Cohorts are confined to their creator
# -----------------------------------------------------------------------------


class TestCohortOwnership:
    def test_attacker_cannot_read_cohort(self, owner: TestClient, attacker: TestClient) -> None:
        cid = _create_cohort(owner)
        r = attacker.get(f"/api/v3/health-analytics/cohorts/{cid}")
        assert r.status_code == 404
        # Neither the cohort name nor its membership may leak.
        assert "secret_subject" not in r.text
        assert "Confidential Cohort" not in r.text

    def test_list_cohorts_excludes_foreign(self, owner: TestClient, attacker: TestClient) -> None:
        _create_cohort(owner)
        assert attacker.get("/api/v3/health-analytics/cohorts").json()["cohorts"] == []
        assert len(owner.get("/api/v3/health-analytics/cohorts").json()["cohorts"]) == 1

    def test_attacker_cannot_add_member(self, owner: TestClient, attacker: TestClient) -> None:
        cid = _create_cohort(owner)
        assert (
            attacker.post(
                f"/api/v3/health-analytics/cohorts/{cid}/members", json={"user_id": "planted"}
            ).status_code
            == 404
        )
        # The owner's cohort still holds only its original member.
        assert owner.get(f"/api/v3/health-analytics/cohorts/{cid}").json()["member_ids"] == [
            "secret_subject"
        ]

    def test_attacker_cannot_read_cohort_summary(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        cid = _create_cohort(owner)
        assert attacker.get(f"/api/v3/health-analytics/cohorts/{cid}/summary").status_code == 404


# -----------------------------------------------------------------------------
# Interventions are confined to their creator
# -----------------------------------------------------------------------------


class TestInterventionOwnership:
    def test_attacker_cannot_read_intervention(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        iid = _create_intervention(owner)
        r = attacker.get(f"/api/v3/health-analytics/interventions/{iid}")
        assert r.status_code == 404
        assert "secret_subject" not in r.text

    def test_list_interventions_excludes_foreign(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _create_intervention(owner)
        assert attacker.get("/api/v3/health-analytics/interventions").json()["interventions"] == []
        assert len(owner.get("/api/v3/health-analytics/interventions").json()["interventions"]) == 1

    def test_attacker_cannot_complete_intervention(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        iid = _create_intervention(owner)
        assert (
            attacker.post(f"/api/v3/health-analytics/interventions/{iid}/complete").status_code
            == 400
        )
        # The owner's intervention is still active.
        assert (
            owner.get(f"/api/v3/health-analytics/interventions/{iid}").json()["status"] == "active"
        )

    def test_attacker_cannot_read_effectiveness(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        iid = _create_intervention(owner)
        assert (
            attacker.get(f"/api/v3/health-analytics/interventions/{iid}/effectiveness").status_code
            == 404
        )


# -----------------------------------------------------------------------------
# Per-user metrics / risk are confined to the bearer-token subject
# -----------------------------------------------------------------------------


class TestPerUserIsolation:
    def test_metrics_are_per_caller(self, owner: TestClient, attacker: TestClient) -> None:
        owner.post("/api/v3/health-analytics/metrics", json={"category": "hrv", "value": 55.0})
        # The attacker reads their OWN metrics (path segment ignored) — empty.
        assert attacker.get("/api/v3/health-analytics/metrics/researcher_alice").json() == {
            "metrics": []
        }
        assert len(owner.get("/api/v3/health-analytics/metrics/x").json()["metrics"]) == 1

    def test_attacker_cannot_read_owner_risk_profile(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        owner.post("/api/v3/health-analytics/metrics", json={"category": "hrv", "value": 55.0})
        owner.post("/api/v3/health-analytics/risk/researcher_alice/assess")
        # The attacker's own risk profile does not exist; the path id is ignored.
        assert attacker.get("/api/v3/health-analytics/risk/researcher_alice").status_code == 404
        assert owner.get("/api/v3/health-analytics/risk/x").status_code == 200


# -----------------------------------------------------------------------------
# Owner access is unaffected by the ownership gate
# -----------------------------------------------------------------------------


class TestOwnerAccessUnaffected:
    def test_owner_reads_own_cohort_and_intervention(self, owner: TestClient) -> None:
        cid = _create_cohort(owner)
        iid = _create_intervention(owner)
        assert owner.get(f"/api/v3/health-analytics/cohorts/{cid}").status_code == 200
        assert owner.get(f"/api/v3/health-analytics/cohorts/{cid}/summary").status_code == 200
        assert owner.get(f"/api/v3/health-analytics/interventions/{iid}").status_code == 200
        assert (
            owner.get(f"/api/v3/health-analytics/interventions/{iid}/effectiveness").status_code
            == 200
        )


# -----------------------------------------------------------------------------
# Documented residual — NOT a fix (tracked in the E2E ledger)
# -----------------------------------------------------------------------------


class TestResidualAggregateInferenceIsAKnownGap:
    """Pins the current *accepted* behaviour — it does NOT assert the leak closed.

    The cohort ``summary`` aggregates over whichever ``user_ids`` the owner names,
    and singleton member lists are contract-locked, so an owner can still infer a
    named subject's derived health data (here, their risk level). Closing this
    needs a participant-consent / researcher-role model (an architectural rebuild,
    like the enterprise surface), not request scoping. The ownership fix in this
    module confines cohort *objects* to their creator; it does not — and cannot,
    without breaking the contract — stop an owner aggregating over named users.
    """

    def test_owner_can_still_infer_named_subject_risk_via_summary(self, owner: TestClient) -> None:
        # A subject records their own health data and assesses their own risk.
        subject = _as("subject_carol")
        subject.post("/api/v3/health-analytics/metrics", json={"category": "hrv", "value": 70.0})
        subject.post("/api/v3/health-analytics/risk/subject_carol/assess")
        # The owner names that subject in their OWN cohort and reads the summary;
        # the singleton distribution reveals the subject's (low) risk level.
        cid = owner.post(
            "/api/v3/health-analytics/cohorts",
            json={
                "name": "probe",
                "cohort_type": "research",
                "member_ids": ["subject_carol"],
            },
        ).json()["cohort_id"]
        summary = owner.get(f"/api/v3/health-analytics/cohorts/{cid}/summary").json()
        assert summary["member_count"] == 1
        # Exactly one member is counted at their risk level — the residual leak.
        assert sum(summary["risk_distribution"].values()) == 1
