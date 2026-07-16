# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardware Integration v2 Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/hardwarev2`` route module.

Drives the real hardware-integration HTTP surface through ``TestClient``
against the live ORM-backed ``WearableIntegrationSuite`` (no mocks): the
five-provider catalogue with exact records, the connect/disconnect/status
lifecycle keyed to the bearer token (token masking, unknown provider -> 404,
disconnect flips the stored status), the connection-gated Oura readiness /
WHOOP recovery reads (no connection -> 403, disconnected -> 403, connected ->
full metric record), the Apple-Watch complication configuration (gated 403,
invalid type -> 400, valid -> exact static fields), the standalone session
record incl. the ``sampling_hz`` config default/override, and the auth
contract (no exempt prefix -> 401 anonymous). Cross-user session isolation
lives in ``test_hardwarev2_authz.py``; this file pins the functional route
contract.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return _app


@pytest.fixture(autouse=True)
def reset_engine() -> Iterator[None]:
    """Each test starts from an empty wearable store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(app: FastAPI, uid: str) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


def _connect(client: TestClient, provider: str, token: str = "abcd1234efgh5678") -> None:
    r = client.post(
        f"/api/v1/hardwarev2/providers/{provider}/connect", json={"access_token": token}
    )
    assert r.status_code == 200, r.text


class TestProviderCatalogue:
    def test_lists_all_five_providers_with_exact_records(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        providers = {
            p["provider_id"]: p
            for p in alice.get("/api/v1/hardwarev2/providers").json()["providers"]
        }
        assert set(providers) == {"oura", "whoop", "apple_watch", "garmin", "polar"}
        oura = providers["oura"]
        assert oura["name"] == "Oura Ring"
        assert oura["features"] == ["hrv", "sleep", "readiness", "activity"]
        assert oura["auth_method"] == "OAuth2"
        assert oura["accuracy"] == 0.99
        assert providers["apple_watch"]["auth_method"] == "HealthKit"
        assert providers["apple_watch"]["extra_caps"] == {"complications": True}


class TestConnectionLifecycle:
    def test_connect_masks_token_and_binds_caller(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        r = alice.post(
            "/api/v1/hardwarev2/providers/oura/connect",
            json={"access_token": "abcd1234efgh5678"},
        )
        assert r.status_code == 200
        body = r.json()
        assert len(body["connection_id"]) == 16
        assert body["provider"] == "oura"
        assert body["user_id"] == "alice-hw"
        assert body["access_token_masked"] == "abcd****5678"
        assert body["status"] == "connected"

    def test_connect_short_token_is_fully_masked(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        r = alice.post(
            "/api/v1/hardwarev2/providers/polar/connect", json={"access_token": "tok123"}
        )
        assert r.json()["access_token_masked"] == "****"

    def test_connect_unknown_provider_is_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        r = alice.post(
            "/api/v1/hardwarev2/providers/fitbit2000/connect", json={"access_token": "x"}
        )
        assert r.status_code == 404
        assert r.json() == {"detail": "Unknown provider: fitbit2000"}

    def test_status_reflects_connection_state(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        before = alice.get("/api/v1/hardwarev2/status/oura")
        assert before.status_code == 200
        assert before.json() == {
            "provider": "oura",
            "user_id": "alice-hw",
            "status": "not_connected",
        }
        _connect(alice, "oura")
        after = alice.get("/api/v1/hardwarev2/status/oura").json()
        assert after["status"] == "connected"
        assert after["provider"] == "oura"

    def test_disconnect_flips_status_and_missing_is_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        _connect(alice, "whoop")
        r = alice.post("/api/v1/hardwarev2/providers/whoop/disconnect")
        assert r.status_code == 200
        assert r.json() == {"disconnected": True, "provider": "whoop"}
        assert alice.get("/api/v1/hardwarev2/status/whoop").json()["status"] == "disconnected"
        assert alice.post("/api/v1/hardwarev2/providers/bogus/disconnect").status_code == 404


class TestConnectionGatedReads:
    def test_oura_readiness_requires_a_live_connection(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        assert alice.get("/api/v1/hardwarev2/oura/readiness").status_code == 403
        _connect(alice, "oura")
        r = alice.get("/api/v1/hardwarev2/oura/readiness")
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "alice-hw"
        assert 65 <= body["readiness_score"] <= 94
        assert 55 <= body["resting_hr"] <= 69
        assert set(body) == {
            "user_id",
            "date",
            "readiness_score",
            "hrv_balance",
            "resting_hr",
            "body_temperature_delta",
            "recovery_index",
            "sleep_balance",
        }
        # a disconnected provider no longer authorises the read
        alice.post("/api/v1/hardwarev2/providers/oura/disconnect")
        assert alice.get("/api/v1/hardwarev2/oura/readiness").status_code == 403

    def test_whoop_recovery_contract(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        assert alice.get("/api/v1/hardwarev2/whoop/recovery").status_code == 403
        _connect(alice, "whoop")
        body = alice.get("/api/v1/hardwarev2/whoop/recovery").json()
        assert body["user_id"] == "alice-hw"
        assert 40 <= body["recovery_score_pct"] <= 94
        expected = "moderate" if body["recovery_score_pct"] < 67 else "optimal"
        assert body["recommendation"] == expected


class TestAppleWatchComplication:
    def test_requires_apple_watch_connection(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        r = alice.post("/api/v1/hardwarev2/apple-watch/complication", json={})
        assert r.status_code == 403

    def test_invalid_complication_type_is_400(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        _connect(alice, "apple_watch")
        r = alice.post(
            "/api/v1/hardwarev2/apple-watch/complication",
            json={"complication_type": "weather"},
        )
        assert r.status_code == 400

    def test_valid_configuration_returns_static_slots(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        _connect(alice, "apple_watch")
        r = alice.post(
            "/api/v1/hardwarev2/apple-watch/complication",
            json={"complication_type": "readiness_ring", "data_source": "oura"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["complication_type"] == "readiness_ring"
        assert body["data_source"] == "oura"
        assert body["watch_face_slot"] == "corner"
        assert body["refresh_rate_minutes"] == 15


class TestStandaloneSession:
    def test_start_returns_full_record_with_sampling_default(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        r = alice.post("/api/v1/hardwarev2/standalone-session", json={"device_type": "polar_h10"})
        assert r.status_code == 200
        body = r.json()
        assert len(body["session_id"]) == 16
        assert body["user_id"] == "alice-hw"
        assert body["device_type"] == "polar_h10"
        assert body["status"] == "active"
        assert body["sampling_hz"] == 4

    def test_config_overrides_sampling_hz(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        r = alice.post(
            "/api/v1/hardwarev2/standalone-session",
            json={"device_type": "polar_h10", "config": {"sampling_hz": 10}},
        )
        assert r.json()["sampling_hz"] == 10

    def test_get_owned_and_missing(self, app: FastAPI) -> None:
        alice = _as(app, "alice-hw")
        sid = alice.post(
            "/api/v1/hardwarev2/standalone-session", json={"device_type": "polar_h10"}
        ).json()["session_id"]
        got = alice.get(f"/api/v1/hardwarev2/standalone-session/{sid}")
        assert got.status_code == 200
        assert got.json()["session_id"] == sid
        assert alice.get("/api/v1/hardwarev2/standalone-session/nope").status_code == 404


class TestAuthContract:
    def test_routes_require_a_token(self, app: FastAPI) -> None:
        anon = TestClient(app)
        assert anon.get("/api/v1/hardwarev2/providers").status_code == 401
        assert anon.get("/api/v1/hardwarev2/oura/readiness").status_code == 401
        assert (
            anon.post(
                "/api/v1/hardwarev2/standalone-session", json={"device_type": "x"}
            ).status_code
            == 401
        )
