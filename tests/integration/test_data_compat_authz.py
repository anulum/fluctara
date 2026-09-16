# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Data Collection Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v3/data/* research data.

Consent and outcome records are keyed by the calling account. The consent
check/revoke, outcome read and GDPR delete routes ignore their decorative
`path_user_id` segment and act only on the caller's own data. Before the
ownership fix ``GET /export`` took no caller identity and pooled **every**
account's individual outcome rows (``user_id`` + measurement value + free-form
``context``) into its response — a bulk cross-user disclosure of health-research
data returned to any authenticated caller. These tests pin the boundary: a
caller's export sees only its own outcomes, a foreign account's rows never leak
through export or the per-user reads, and the aggregate ``/statistics`` /
``/population/statistics`` counts expose no per-account rows.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.datacompat as data_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v3/data"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    data_module._consents.clear()
    data_module._outcomes.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _seed(client: TestClient, uid: str, value: float, note: str) -> None:
    """Grant research consent and record one outcome as ``uid``."""
    r = client.post(
        f"{_E}/consent",
        json={"consent_type": "research", "granted": True},
        headers=_auth(uid),
    )
    assert r.status_code == 200
    r = client.post(
        f"{_E}/outcomes",
        json={"measurement_type": "mood", "value": value, "context": {"note": note}},
        headers=_auth(uid),
    )
    assert r.status_code == 200
    assert r.json()["recorded"] is True


class TestExportConfinement:
    def test_export_only_returns_callers_own_outcomes(self, app_client: TestClient) -> None:
        _seed(app_client, "alice", 2.0, "alice private crisis")
        _seed(app_client, "bob", 9.0, "bob note")
        r = app_client.get(f"{_E}/export", headers=_auth("bob"))
        assert r.status_code == 200
        body = r.json()
        assert body["outcome_count"] == 1
        rows = body["outcomes"]
        assert [o["user_id"] for o in rows] == ["bob"]
        # alice's private row and context never appear in bob's export
        assert all(o["user_id"] != "alice" for o in rows)
        assert all(o["context"].get("note") != "alice private crisis" for o in rows)

    def test_export_without_consent_or_data_is_empty(self, app_client: TestClient) -> None:
        _seed(app_client, "alice", 2.0, "alice private crisis")
        # mallory has recorded nothing; her export must not spill alice's rows
        r = app_client.get(f"{_E}/export", headers=_auth("mallory"))
        assert r.status_code == 200
        assert r.json()["outcome_count"] == 0
        assert r.json()["outcomes"] == []

    def test_export_requires_a_token(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/export").status_code == 401


class TestOutcomeReadConfinement:
    def test_get_outcomes_scoped_to_caller(self, app_client: TestClient) -> None:
        _seed(app_client, "alice", 2.0, "alice private crisis")
        _seed(app_client, "bob", 9.0, "bob note")
        # bob names alice in the path but only ever sees his own outcomes
        r = app_client.get(f"{_E}/outcomes/alice", headers=_auth("bob"))
        assert r.status_code == 200
        body = r.json()
        assert body["count"] == 1
        assert all(o["user_id"] == "bob" for o in body["outcomes"])


class TestConsentConfinement:
    def test_consent_check_and_revoke_scoped_to_caller(self, app_client: TestClient) -> None:
        _seed(app_client, "alice", 2.0, "alice private crisis")
        # bob checking alice's path sees his own (absent) consent, not alice's
        r = app_client.get(f"{_E}/consent/alice?consent_type=research", headers=_auth("bob"))
        assert r.status_code == 200
        assert r.json()["user_id"] == "bob"
        assert r.json()["granted"] is False
        # bob revoking on alice's path cannot touch alice's consent
        r = app_client.delete(f"{_E}/consent/alice?consent_type=research", headers=_auth("bob"))
        assert r.json()["revoked"] is False
        # alice's research consent is intact — she can still record outcomes
        r = app_client.post(
            f"{_E}/outcomes",
            json={"measurement_type": "focus", "value": 5.0},
            headers=_auth("alice"),
        )
        assert r.json()["recorded"] is True


class TestDeletionConfinement:
    def test_delete_scoped_to_caller(self, app_client: TestClient) -> None:
        _seed(app_client, "alice", 2.0, "alice private crisis")
        _seed(app_client, "bob", 9.0, "bob note")
        # bob deleting on alice's path erases only his own data
        r = app_client.delete(f"{_E}/user/alice", headers=_auth("bob"))
        assert r.status_code == 200
        assert r.json()["user_id"] == "bob"
        assert r.json()["outcomes_removed"] == 1
        # alice's outcome survives
        r = app_client.get(f"{_E}/outcomes/alice", headers=_auth("alice"))
        assert r.json()["count"] == 1


class TestAggregateExposesNoRows:
    def test_statistics_are_counts_only(
        self, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Even for an operator the answer carries counts, never a row or an account id."""
        _seed(app_client, "alice", 2.0, "alice private crisis")
        _seed(app_client, "bob", 9.0, "bob note")
        monkeypatch.setenv(OPERATOR_ENV, "data-platform-operator")
        r = app_client.get(f"{_E}/statistics", headers=_auth("data-platform-operator"))
        assert r.status_code == 200
        body = r.json()
        assert body["accounts_with_outcomes"] == 2
        assert body["total_outcomes"] == 2
        assert set(body.keys()) == {
            "accounts_with_outcomes",
            "total_outcomes",
            "measurement_distribution",
            "storage_note",
        }
        assert "alice" not in r.text
        assert "private crisis" not in r.text


class TestAggregatesAreOperatorOnly:
    """`/status`, `/statistics` and `/population/statistics` report counts across every
    account that recorded here. They served that to any caller, then to any authenticated
    caller; they now require the operator role."""

    @pytest.mark.parametrize(
        "path",
        [f"{_E}/status", f"{_E}/statistics", f"{_E}/population/statistics"],
    )
    def test_anonymous_is_401(self, app_client: TestClient, path: str) -> None:
        assert app_client.get(path).status_code == 401

    @pytest.mark.parametrize(
        "path",
        [f"{_E}/status", f"{_E}/statistics", f"{_E}/population/statistics"],
    )
    def test_authenticated_without_the_role_is_403(self, app_client: TestClient, path: str) -> None:
        assert app_client.get(path, headers=_auth("someone")).status_code == 403

    @pytest.mark.parametrize(
        "path",
        [f"{_E}/status", f"{_E}/statistics", f"{_E}/population/statistics"],
    )
    def test_operator_is_200(
        self, app_client: TestClient, path: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(OPERATOR_ENV, "data-platform-operator")
        assert app_client.get(path, headers=_auth("data-platform-operator")).status_code == 200
