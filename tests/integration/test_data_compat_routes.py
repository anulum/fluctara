# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Data Collection Compat Routes Tests
"""Integration tests for the 10 /api/v3/data/* standalone-compat routes."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from types import FrameType

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.datacompat as data_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _client_as(app_client: TestClient, user_id: str) -> TestClient:
    """A second client on the same app authenticated as ``user_id``.

    Consent and outcomes are attributed from the bearer token, so population
    statistics spanning several users must be driven by distinct callers.
    """
    c = TestClient(app_client.app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    data_module._consents.clear()
    data_module._outcomes.clear()


class TestStatus:
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The counts span accounts, so only an operator reads them."""
        assert client.get("/api/v3/data/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "data-operator")
        body = _client_as(client, "data-operator").get("/api/v3/data/status").json()
        assert body["service"] == "data-collection"
        assert body["users_with_consent"] == 0
        assert "research" in body["supported_consent_types"]
        assert "lost on restart" in body["storage_note"]


class TestConsent:
    def test_record_consent(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/data/consent",
            json={"user_id": "alice", "consent_type": "research", "granted": True},
        )
        assert r.status_code == 200
        assert r.json()["granted"] is True

    def test_record_consent_with_duration(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/data/consent",
            json={
                "user_id": "alice",
                "consent_type": "analytics",
                "granted": True,
                "duration_days": 30,
            },
        )
        assert r.status_code == 200

    def test_record_invalid_consent_type(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/data/consent",
            json={"user_id": "alice", "consent_type": "BOGUS", "granted": True},
        )
        assert r.status_code == 400

    def test_check_consent_granted(self, client: TestClient) -> None:
        client.post(
            "/api/v3/data/consent",
            json={"user_id": "alice", "consent_type": "research", "granted": True},
        )
        r = client.get("/api/v3/data/consent/alice?consent_type=research")
        assert r.json()["granted"] is True

    def test_check_consent_not_granted(self, client: TestClient) -> None:
        r = client.get("/api/v3/data/consent/ghost?consent_type=research")
        assert r.json()["granted"] is False

    def test_check_consent_invalid_type(self, client: TestClient) -> None:
        r = client.get("/api/v3/data/consent/alice?consent_type=BOGUS")
        assert r.status_code == 400

    def test_check_consent_denied(self, client: TestClient) -> None:
        client.post(
            "/api/v3/data/consent",
            json={"user_id": "alice", "consent_type": "research", "granted": False},
        )
        r = client.get("/api/v3/data/consent/alice?consent_type=research")
        assert r.json()["granted"] is False

    def test_check_consent_expired(self, client: TestClient) -> None:
        """Expired consent returns granted=False."""
        from datetime import UTC, datetime, timedelta

        expired_time = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        data_module._consents["alice"] = {
            "research": {
                "consent_type": "research",
                "granted": True,
                "granted_at": (datetime.now(UTC) - timedelta(days=31)).isoformat(),
                "expires_at": expired_time,
            }
        }
        r = client.get("/api/v3/data/consent/alice?consent_type=research")
        assert r.json()["granted"] is False

    def test_revoke_consent(self, client: TestClient) -> None:
        client.post(
            "/api/v3/data/consent",
            json={"user_id": "alice", "consent_type": "research", "granted": True},
        )
        r = client.delete("/api/v3/data/consent/alice?consent_type=research")
        assert r.json()["revoked"] is True

    def test_revoke_consent_not_on_record(self, client: TestClient) -> None:
        r = client.delete("/api/v3/data/consent/ghost?consent_type=research")
        assert r.json()["revoked"] is False

    def test_revoke_consent_invalid_type(self, client: TestClient) -> None:
        r = client.delete("/api/v3/data/consent/alice?consent_type=BOGUS")
        assert r.status_code == 400


class TestOutcomes:
    def _seed_consent(self, client: TestClient, user: str = "alice") -> None:
        client.post(
            "/api/v3/data/consent",
            json={"user_id": user, "consent_type": "research", "granted": True},
        )

    def test_record_without_consent(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/data/outcomes",
            json={"user_id": "ghost", "measurement_type": "mood", "value": 7.0},
        )
        assert r.json()["recorded"] is False

    def test_record_with_consent(self, client: TestClient) -> None:
        self._seed_consent(client)
        r = client.post(
            "/api/v3/data/outcomes",
            json={"user_id": "alice", "measurement_type": "mood", "value": 7.0},
        )
        assert r.json()["recorded"] is True
        assert "outcome_id" in r.json()

    def test_get_outcomes_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/data/outcomes/ghost")
        assert r.json()["count"] == 0

    def test_get_outcomes_filtered_by_type(self, client: TestClient) -> None:
        self._seed_consent(client)
        client.post(
            "/api/v3/data/outcomes",
            json={"user_id": "alice", "measurement_type": "mood", "value": 7.0},
        )
        client.post(
            "/api/v3/data/outcomes",
            json={"user_id": "alice", "measurement_type": "stress", "value": 4.0},
        )
        r = client.get("/api/v3/data/outcomes/alice?measurement_type=mood")
        assert r.json()["count"] == 1

    def test_outcomes_isolated_from_other_users(self, client: TestClient) -> None:
        # A victim records a research outcome; an attacker who knows the victim's
        # id cannot read it back through the path — the path segment is ignored
        # and each caller only ever sees their own data.
        victim = _client_as(client, "victim")
        victim.post(
            "/api/v3/data/consent",
            json={"consent_type": "research", "granted": True},
        )
        victim.post(
            "/api/v3/data/outcomes",
            json={"measurement_type": "mood", "value": 9.0},
        )
        attacker = _client_as(client, "attacker")
        r = attacker.get("/api/v3/data/outcomes/victim")
        assert r.status_code == 200
        assert r.json()["count"] == 0

    def test_get_outcomes_with_malformed_timestamp(self, client: TestClient) -> None:
        data_module._outcomes["u"] = [
            {
                "outcome_id": "o1",
                "user_id": "u",
                "measurement_type": "mood",
                "value": 7.0,
                "scale_min": 1.0,
                "scale_max": 10.0,
                "context": {},
                "recorded_at": "garbage",
            }
        ]
        r = client.get("/api/v3/data/outcomes/u")
        # Malformed timestamp entries are skipped
        assert r.json()["count"] == 0

    def test_get_outcomes_outside_cutoff(self, client: TestClient) -> None:
        """Outcome older than days window is skipped."""
        from datetime import UTC, datetime, timedelta

        old_time = (datetime.now(UTC) - timedelta(days=100)).isoformat()
        data_module._outcomes["u"] = [
            {
                "outcome_id": "old",
                "user_id": "u",
                "measurement_type": "mood",
                "value": 7.0,
                "scale_min": 1.0,
                "scale_max": 10.0,
                "context": {},
                "recorded_at": old_time,
            }
        ]
        r = client.get("/api/v3/data/outcomes/u?days=30")
        assert r.json()["count"] == 0


class TestStatisticsExport:
    def test_statistics_empty(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        """With nothing recorded the operator statistics count nothing."""
        monkeypatch.setenv(OPERATOR_ENV, "data-operator")
        operator = _client_as(client, "data-operator")
        assert operator.get("/api/v3/data/statistics").json()["accounts_with_outcomes"] == 0

    def test_statistics_with_data_are_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Measurement counts span accounts, so only an operator reads them."""
        client.post(
            "/api/v3/data/consent",
            json={"user_id": "alice", "consent_type": "research", "granted": True},
        )
        client.post(
            "/api/v3/data/outcomes",
            json={"user_id": "alice", "measurement_type": "mood", "value": 7.0},
        )
        assert client.get("/api/v3/data/statistics").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "data-operator")
        body = _client_as(client, "data-operator").get("/api/v3/data/statistics").json()
        assert body["accounts_with_outcomes"] == 1
        assert body["measurement_distribution"]["mood"] == 1

    def test_export_default(self, client: TestClient) -> None:
        client.post(
            "/api/v3/data/consent",
            json={"user_id": "alice", "consent_type": "research", "granted": True},
        )
        client.post(
            "/api/v3/data/outcomes",
            json={"user_id": "alice", "measurement_type": "mood", "value": 7.0},
        )
        r = client.get("/api/v3/data/export")
        assert r.status_code == 200
        assert r.json()["outcome_count"] == 1

    def test_export_invalid_format_defaults(self, client: TestClient) -> None:
        r = client.get("/api/v3/data/export?format=BOGUS")
        assert r.status_code == 200
        assert r.json()["format"] == "json"

    def test_export_exclude_outcomes(self, client: TestClient) -> None:
        client.post(
            "/api/v3/data/consent",
            json={"user_id": "alice", "consent_type": "research", "granted": True},
        )
        client.post(
            "/api/v3/data/outcomes",
            json={"user_id": "alice", "measurement_type": "mood", "value": 7.0},
        )
        r = client.get("/api/v3/data/export?include_outcomes=false")
        assert r.json()["outcome_count"] == 0

    def test_export_malformed_outcome_skipped(self, client: TestClient) -> None:
        # Seeded under the caller's own id so the caller-scoped export reaches
        # the malformed-recorded_at skip branch.
        data_module._outcomes["test_user"] = [
            {
                "outcome_id": "o1",
                "user_id": "test_user",
                "measurement_type": "mood",
                "value": 7.0,
                "scale_min": 1.0,
                "scale_max": 10.0,
                "context": {},
                "recorded_at": "garbage",
            }
        ]
        r = client.get("/api/v3/data/export")
        assert r.json()["outcome_count"] == 0

    def test_export_outcome_outside_window(self, client: TestClient) -> None:
        from datetime import UTC, datetime, timedelta

        old_time = (datetime.now(UTC) - timedelta(days=500)).isoformat()
        # Seeded under the caller's own id so the caller-scoped export reaches
        # the outside-window filter branch.
        data_module._outcomes["test_user"] = [
            {
                "outcome_id": "old",
                "user_id": "test_user",
                "measurement_type": "mood",
                "value": 7.0,
                "scale_min": 1.0,
                "scale_max": 10.0,
                "context": {},
                "recorded_at": old_time,
            }
        ]
        r = client.get("/api/v3/data/export?days=90")
        assert r.json()["outcome_count"] == 0


class TestDeletion:
    def test_delete_user_data(self, client: TestClient) -> None:
        client.post(
            "/api/v3/data/consent",
            json={"user_id": "alice", "consent_type": "research", "granted": True},
        )
        client.post(
            "/api/v3/data/outcomes",
            json={"user_id": "alice", "measurement_type": "mood", "value": 7.0},
        )
        r = client.delete("/api/v3/data/user/alice")
        body = r.json()
        assert body["deleted"] is True
        assert body["consents_removed"] == 1
        assert body["outcomes_removed"] == 1

    def test_delete_unknown_user(self, client: TestClient) -> None:
        r = client.delete("/api/v3/data/user/ghost")
        body = r.json()
        assert body["deleted"] is True
        assert body["consents_removed"] == 0
        assert body["outcomes_removed"] == 0


class TestPopulationStats:
    def test_population_empty(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        """Nothing recorded means nothing counted, and no invented session figures."""
        monkeypatch.setenv(OPERATOR_ENV, "data-operator")
        operator = _client_as(client, "data-operator")
        body = operator.get("/api/v3/data/population/statistics").json()
        assert body["accounts_with_outcomes"] == 0
        assert body["mean_outcomes_per_account"] == 0.0
        assert not {"avg_session_duration", "most_used_protocols"} & set(body)

    def test_population_with_data_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What every account recorded is visible to operators alone."""
        for user in ("a", "b"):
            uc = _client_as(client, user)
            uc.post(
                "/api/v3/data/consent",
                json={"consent_type": "research", "granted": True},
            )
            uc.post(
                "/api/v3/data/outcomes",
                json={"measurement_type": "mood", "value": 7.0},
            )
        assert client.get("/api/v3/data/population/statistics").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "data-operator")
        body = _client_as(client, "data-operator").get("/api/v3/data/population/statistics").json()
        assert body["accounts_with_outcomes"] == 2
        assert body["mean_outcomes_per_account"] == 1.0


class TestConsentExpiry:
    def test_consent_with_future_duration_is_active(self, client: TestClient) -> None:
        # A consent carrying a (future) expiry reaches the time-comparison path.
        client.post(
            "/api/v3/data/consent",
            json={"consent_type": "research", "granted": True, "duration_days": 30},
        )
        r = client.get("/api/v3/data/consent/test_user?consent_type=research")
        assert r.json()["granted"] is True

    def test_consent_with_past_expiry_is_inactive(self, client: TestClient) -> None:
        from datetime import UTC, datetime, timedelta

        past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        data_module._consents["test_user"] = {
            "research": {
                "consent_type": "research",
                "granted": True,
                "granted_at": past,
                "expires_at": past,
            }
        }
        r = client.get("/api/v3/data/consent/test_user?consent_type=research")
        assert r.json()["granted"] is False


class TestGetOutcomesEdges:
    def test_get_outcomes_malformed_recorded_at_skipped(self, client: TestClient) -> None:
        data_module._outcomes["test_user"] = [
            {
                "outcome_id": "bad",
                "user_id": "test_user",
                "measurement_type": "mood",
                "value": 7.0,
                "scale_min": 1.0,
                "scale_max": 10.0,
                "context": {},
                "recorded_at": "not-a-date",
            }
        ]
        r = client.get("/api/v3/data/outcomes/test_user")
        assert r.json()["count"] == 0

    def test_get_outcomes_outside_window_filtered(self, client: TestClient) -> None:
        from datetime import UTC, datetime, timedelta

        old_time = (datetime.now(UTC) - timedelta(days=500)).isoformat()
        data_module._outcomes["test_user"] = [
            {
                "outcome_id": "old",
                "user_id": "test_user",
                "measurement_type": "mood",
                "value": 7.0,
                "scale_min": 1.0,
                "scale_max": 10.0,
                "context": {},
                "recorded_at": old_time,
            }
        ]
        r = client.get("/api/v3/data/outcomes/test_user?days=90")
        assert r.json()["count"] == 0


class TestStorageHonesty:
    """What this surface stores, and what deleting here does."""

    def test_consent_says_it_is_not_the_registered_record(self, client: TestClient) -> None:
        """A consent recorded here is process state and points at the registry."""
        body = client.post(
            "/api/v3/data/consent",
            json={"consent_type": "research", "granted": True},
        ).json()
        assert body["durable"] is False
        assert "/api/v1/privacy/consent" in body["storage_note"]
        checked = client.get(
            "/api/v3/data/consent/self", params={"consent_type": "research"}
        ).json()
        assert checked["durable"] is False

    def test_deletion_names_its_scope_and_the_erasure_route(self, client: TestClient) -> None:
        """Clearing these records is not an account erasure, and no longer claims to be."""
        client.post("/api/v3/data/consent", json={"consent_type": "research", "granted": True})
        client.post("/api/v3/data/outcomes", json={"measurement_type": "mood", "value": 7.0})
        body = client.delete("/api/v3/data/user/self").json()
        assert body["deleted"] is True
        assert body["consents_removed"] == 1
        assert body["outcomes_removed"] == 1
        assert body["scope"] == "data_collection_records_in_this_process"
        assert body["account_erasure_route"] == "/api/v1/privacy/rights/jobs"

        alice = _client_as(client, "erase_alice")
        bob = _client_as(client, "erase_bob")
        assert (
            alice.post(
                "/api/v3/data/consent", json={"consent_type": "research", "granted": True}
            ).status_code
            == 200
        )
        assert (
            alice.post(
                "/api/v3/data/outcomes", json={"measurement_type": "mood", "value": 6.0}
            ).status_code
            == 200
        )
        assert (
            alice.post(
                "/api/v3/data/outcomes", json={"measurement_type": "focus", "value": 8.0}
            ).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v3/data/consent", json={"consent_type": "research", "granted": True}
            ).status_code
            == 200
        )
        assert (
            bob.post(
                "/api/v3/data/outcomes", json={"measurement_type": "mood", "value": 9.0}
            ).status_code
            == 200
        )
        assert data_module.erase_user_data("erase_alice") == 3
        assert "erase_alice" not in data_module._consents
        assert "erase_alice" not in data_module._outcomes
        assert "erase_bob" in data_module._consents
        assert len(data_module._outcomes["erase_bob"]) == 1
        assert data_module.erase_user_data("erase_alice") == 0

    def test_outcomes_are_bounded(self, client: TestClient) -> None:
        """Two authenticated writers compete for the last available outcome."""
        owner = "bounded_concurrent"
        account = _client_as(client, owner)
        granted = account.post(
            "/api/v3/data/consent", json={"consent_type": "research", "granted": True}
        )
        assert granted.status_code == 200
        endpoint = "/api/v3/data/outcomes"
        limit = data_module.MAX_OUTCOMES_PER_ACCOUNT
        sample = data_module.OutcomeRequest(
            measurement_type="mood", value=7.0, scale_min=1.0, scale_max=10.0
        )
        for _ in range(limit - 1):
            assert data_module.record_outcome(sample, user_id=owner)["recorded"] is True

        # Observe the real CPython lock and containers. Record entry only after
        # acquiring and exit before releasing so the order follows ownership.
        events: list[tuple[int, str]] = []

        def observe(frame: FrameType, event: str, arg: object) -> None:
            if (
                event not in ("c_call", "c_return")
                or frame.f_code.co_filename != data_module.__file__
            ):
                return
            target = getattr(arg, "__self__", None)
            name = getattr(arg, "__name__", "")
            if target is data_module._LOCK:
                if (event, name) == ("c_return", "__enter__"):
                    events.append((threading.get_ident(), "acquired"))
                elif (event, name) == ("c_call", "__exit__"):
                    events.append((threading.get_ident(), "releasing"))
            elif event == "c_call":
                if target is data_module._consents and name == "get":
                    events.append((threading.get_ident(), "consent"))
                elif target is data_module._outcomes and name == "get":
                    events.append((threading.get_ident(), "capacity"))
                elif name == "append" and target is data_module._outcomes[owner]:
                    events.append((threading.get_ident(), "append"))

        barrier = threading.Barrier(2)

        def submit(value: float) -> tuple[int, str | None]:
            local = _client_as(client, owner)
            barrier.wait(timeout=120)
            response = local.post(endpoint, json={"measurement_type": "mood", "value": value})
            return response.status_code, response.json().get("outcome_id")

        previous = threading.getprofile()
        # A request may run in a worker thread that an earlier request left waiting.
        threading.setprofile_all_threads(observe)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = sorted(pool.map(submit, (8.0, 9.0)))
        finally:
            threading.setprofile_all_threads(previous)

        # CPython can unwind the refusing writer without a C call event
        # for __exit__. Check release directly from a different thread.
        assert data_module._LOCK.acquire(timeout=120)
        data_module._LOCK.release()
        assert [status for status, _ in results] == [200, 409]
        assert account.post(endpoint, json=sample.model_dump()).status_code == 409
        saved = account.get(f"{endpoint}/{owner}").json()
        assert saved["count"] == limit
        assert saved["outcomes"][-1]["outcome_id"] == results[0][1]
        assert saved["outcomes"][-1]["value"] in (8.0, 9.0)

        # Consent uses a nested acquisition. Releasing the outer lock at
        # any point before append would split the first writer's sequence.
        checks = ["acquired", "acquired", "consent", "releasing", "capacity"]
        accepted = [*checks, "append", "releasing"]
        steps = [step for _, step in events]
        assert steps in (accepted + checks, accepted + checks + ["releasing"])
        assert len({tid for tid, _ in events[: len(accepted)]}) == 1
        assert len({tid for tid, _ in events[len(accepted) :]}) == 1

    def test_nested_context_is_refused(self, client: TestClient) -> None:
        """Context is flat, so a nested map never reaches the store."""
        client.post("/api/v3/data/consent", json={"consent_type": "research", "granted": True})
        refused = client.post(
            "/api/v3/data/outcomes",
            json={"measurement_type": "mood", "value": 7.0, "context": {"where": {"a": 1}}},
        )
        assert refused.status_code == 422
