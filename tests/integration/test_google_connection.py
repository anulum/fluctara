# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health lifecycle with SQLite and loopback HTTP
"""Exercise account custody, consent and import through the Google connection service."""

from __future__ import annotations

import json
import os
from base64 import urlsafe_b64encode
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.health_data.connectors.core import (
    ConnectorAccountStore,
    ConnectorRefused,
    sync_incremental,
)
from fluctara.health_data.connectors.google_connection import GoogleConnection
from fluctara.health_data.connectors.google_oauth import GoogleOAuthError
from fluctara.health_data.connectors.google_records import GoogleHealthAdapter
from fluctara.health_data.store import HealthDataStore, ObservationSuppressed
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation

_PROVIDER = "google_health"
_SCOPE = "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly"
_POINTS = "/v4/users/me/dataTypes/heart-rate/dataPoints:rollUp"


@dataclass
class Traffic:
    """Record requests at the HTTP boundary, including the OAuth form fields."""

    forms: list[dict[str, list[str]]] = field(default_factory=list)
    reads: list[tuple[str, str]] = field(default_factory=list)
    filters: list[tuple[str, str]] = field(default_factory=list)
    continuations: int = 0
    outlier: bool = False
    measurement: float = 72.0
    night: tuple[int, int] = (1, 8)
    scope: str = _SCOPE
    lifetime: int = 3600
    token_status: int = 200
    revoke_status: int = 200
    identity: str = "google-owner-12"
    identity_status: int = 200
    during_refresh: Callable[[], None] | None = None
    during_identity: Callable[[], None] | None = None


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Session]:
    """Give a store in a temporary file with a key of its own and restore the settings."""
    names = ("FLUCTARA_PHI_ENCRYPTION_KEY", "FLUCTARA_GOOGLE_HEALTH_SUBSCRIPTION")
    previous = {name: os.environ.get(name) for name in names}
    engine = create_engine(sqlite_url_for_path(tmp_path / "google.db"))
    try:
        os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = uuid4().hex
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            yield session
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        engine.dispose()


@pytest.fixture
def traffic() -> Traffic:
    """Give the switches and the record of the loopback provider."""
    return Traffic()


@pytest.fixture
def google_client(traffic: Traffic) -> Iterator[httpx.Client]:
    """Route the service and independent readers to the same loopback server."""

    class Handler(BaseHTTPRequestHandler):
        def respond(self, status: int, body: object) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == _POINTS:
                self.rollup(json.loads(raw))
                return
            form = parse_qs(raw.decode())
            traffic.forms.append(form)
            if self.path == "/token":
                refresh = form["grant_type"] == ["refresh_token"]
                if refresh and traffic.during_refresh:
                    traffic.during_refresh()
                self.respond(
                    traffic.token_status,
                    {
                        "token_type": "Bearer",
                        "access_token": "second-access" if refresh else "initial-access",
                        "refresh_token": "second-refresh" if refresh else "initial-refresh",
                        "expires_in": 3600 if refresh else traffic.lifetime,
                        "scope": traffic.scope,
                    },
                )
            elif self.path == "/revoke":
                self.respond(traffic.revoke_status, {})
            else:
                self.respond(404, {})

        def rollup(self, request: dict[str, Any]) -> None:
            traffic.reads.append((self.path, self.headers.get("Authorization", "")))
            bounds = request["range"]
            lower, upper = bounds["startTime"], bounds["endTime"]
            assert request["windowSize"] == "3600s"
            traffic.filters.append((lower, upper))
            if traffic.continuations:
                traffic.continuations -= 1
                self.respond(200, {"nextPageToken": f"page{traffic.continuations}"})
                return
            start = datetime.fromisoformat(lower)
            points = [
                {
                    "startTime": lower,
                    "endTime": (start + timedelta(hours=1)).isoformat(),
                    "heartRate": {"beatsPerMinuteAvg": traffic.measurement},
                    "additionalField": "kept by provider",
                }
            ]
            if traffic.outlier:
                points.insert(
                    0,
                    {
                        "startTime": (start + timedelta(hours=1)).isoformat(),
                        "endTime": (start + timedelta(hours=2)).isoformat(),
                        "heartRate": {"beatsPerMinuteAvg": 7},
                    },
                )
            self.respond(200, {"rollupDataPoints": points, "extra": True})

        def do_GET(self) -> None:
            target = urlsplit(self.path)
            traffic.reads.append((target.path, self.headers.get("Authorization", "")))
            if target.path == "/v4/users/me/dataTypes/weight/dataPoints":
                lower, upper = parse_qs(target.query)["filter"][0].split('"')[1::2]
                traffic.filters.append((lower, upper))
                point = {
                    "name": "users/123/dataTypes/weight/dataPoints/reading",
                    "weight": {
                        "weightGrams": traffic.measurement * 1000,
                        "sampleTime": {"physicalTime": lower},
                    },
                }
                self.respond(200, {"dataPoints": [point] if lower == traffic.filters[0][0] else []})
            elif target.path == "/v4/users/me/dataTypes/sleep/dataPoints":
                lower, upper = parse_qs(target.query)["filter"][0].split('"')[1::2]
                traffic.filters.append((lower, upper))
                base = datetime.fromisoformat(traffic.filters[0][0])
                start, end = (base + timedelta(hours=h) for h in traffic.night)
                night = {
                    "name": "users/123/dataTypes/sleep/dataPoints/night",
                    "sleep": {
                        "interval": {"startTime": start.isoformat(), "endTime": end.isoformat()},
                        "summary": {"minutesAsleep": 390},
                    },
                }
                within = datetime.fromisoformat(lower) <= end < datetime.fromisoformat(upper)
                self.respond(200, {"dataPoints": [night] if within else []})
            elif target.path == "/v4/users/me/identity":
                if traffic.during_identity:
                    traffic.during_identity()
                self.respond(traffic.identity_status, {"healthUserId": traffic.identity})
            else:
                self.respond(404, {})

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def reroute(request: httpx.Request) -> None:
            assert request.url.scheme == "https"
            assert request.url.host in {"oauth2.googleapis.com", "health.googleapis.com"}
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            with httpx.Client(
                base_url="https://health.googleapis.com",
                event_hooks={"request": [reroute]},
                trust_env=False,
            ) as client:
                yield client
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def service(db: Session, google_client: httpx.Client) -> GoogleConnection:
    """Bind a fresh Google connection to the test database and loopback client."""
    return GoogleConnection(
        db, google_client, "client", "secret", "https://app.example.org/callback"
    )


@pytest.fixture
def consent(db: Session) -> str:
    """Grant the heart rate of the owner, dated back so that complete hours exist."""
    return _historical_grant(db, "heart_rate")


def _historical_grant(db: Session, kind: str) -> str:
    grant = HealthDataStore(db).grant_consent("owner", source=_PROVIDER, scope=[kind])
    # Seed an existing grant with several complete hours of eligible history.
    from fluctara.db.field_seal import seal

    grant["granted_at"] = (
        (datetime.now(UTC) - timedelta(days=4))
        .replace(minute=0, second=0, microsecond=0)
        .isoformat()
    )
    row = db.scalars(select(GenericStore).filter_by(entity_id=grant["id"])).one()
    row.data_json = seal(json.dumps(grant))
    db.commit()
    return str(grant["id"])


def _state(service: GoogleConnection, consent: str) -> str:
    return parse_qs(urlsplit(service.begin("owner", consent)).query)["state"][0]


def _export(db: Session) -> str:
    artifact = (
        GenericStoreRightsAdapter(db)
        .process(RightsOperation.PORTABILITY, "owner", "export")
        .artifact
    )
    assert artifact is not None
    return json.dumps(artifact, default=str)


@pytest.mark.parametrize("refresh", [True, False])
def test_bound_pkce_import_and_disconnect(
    db: Session, service: GoogleConnection, traffic: Traffic, consent: str, refresh: bool
) -> None:
    """A bound code brings readings once, and a disconnect drops the access."""
    traffic.lifetime = 45 if refresh else 3600
    store = HealthDataStore(db)
    accounts = ConnectorAccountStore(db)
    params = parse_qs(urlsplit(service.begin("owner", consent)).query)
    assert params["scope"] == [_SCOPE]
    state = params["state"][0]
    pending = _export(db)
    assert state not in pending
    with pytest.raises(ConnectorRefused):
        service.complete("other", state, "other-code")
    assert not traffic.forms
    status = service.complete("owner", state, "grant-code")
    assert status == accounts.status("owner", _PROVIDER)
    assert status["consent_id"] == consent
    assert status["has_cursor"] is False
    with pytest.raises(ConnectorRefused):
        service.begin("owner", consent)
    assert traffic.forms[0]["code"] == ["grant-code"]
    verifier = traffic.forms[0]["code_verifier"][0]
    assert verifier not in pending
    challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
    assert params["code_challenge"] == [challenge]
    assert traffic.reads == [("/v4/users/me/identity", "Bearer initial-access")]
    with pytest.raises(ConnectorRefused):
        service.complete("owner", state, "grant-code")
    assert len(traffic.forms) == 1

    receipt = service.sync("owner")
    assert (receipt.provider, receipt.processed, receipt.pages) == (_PROVIDER, 1, 1)
    assert service.sync("owner").processed == 0
    lower, upper = traffic.filters[0]
    assert datetime.fromisoformat(lower) == datetime.fromisoformat(
        store.list_consents("owner")[0]["granted_at"]
    )
    assert all(
        datetime.fromisoformat(a) >= datetime.fromisoformat(upper) for a, _ in traffic.filters[1:]
    )
    assert datetime.fromisoformat(upper) <= datetime.now(UTC)
    (row,) = store.list_observations("owner")
    assert (row["source"], row["consent_id"], row["type"], row["value"]) == (
        _PROVIDER,
        consent,
        "heart_rate",
        72,
    )
    if refresh:
        assert traffic.forms[1]["refresh_token"] == ["initial-refresh"]
    assert len(traffic.forms) == (2 if refresh else 1)
    access = "second-access" if refresh else "initial-access"
    assert traffic.reads[-1] == (_POINTS, f"Bearer {access}")
    raw = db.scalars(
        select(GenericStore.data_json).where(GenericStore.engine == "health_connectors")
    ).all()
    assert raw and all(value.startswith("phi1:") for value in raw)
    exported = _export(db)
    assert "health_connectors" in exported
    for secret in (
        "initial-access",
        "second-access",
        "initial-refresh",
        "second-refresh",
        "cursor_token",
    ):
        assert secret not in exported
        assert secret not in repr(status)
        assert secret not in repr(raw)
    assert service.disconnect("other") is False
    assert service.disconnect("owner") is True
    assert traffic.forms[-1] == {"token": ["second-refresh" if refresh else "initial-refresh"]}
    assert accounts.status("owner", _PROVIDER) is None
    assert store.count_observations("owner") == 1
    with pytest.raises(ConnectorRefused):
        service.sync("owner")


def test_failed_exchange_consumes_state(
    service: GoogleConnection, traffic: Traffic, consent: str
) -> None:
    """A state that failed at the provider cannot be used a second time."""
    state = _state(service, consent)
    traffic.token_status = 400
    with pytest.raises(GoogleOAuthError):
        service.complete("owner", state, "invalid")
    with pytest.raises(ConnectorRefused):
        service.complete("owner", state, "retry")
    assert len(traffic.forms) == 1
    assert not traffic.reads


def test_withdrawal_before_callback(
    db: Session, service: GoogleConnection, traffic: Traffic, consent: str
) -> None:
    """Another account, another source or a withdrawn consent cannot connect."""
    with pytest.raises(ConnectorRefused):
        service.begin("other", consent)
    wrong = HealthDataStore(db).grant_consent("owner", source="oura", scope=["heart_rate"])
    with pytest.raises(ConnectorRefused):
        service.begin("owner", wrong["id"])
    state = _state(service, consent)
    assert HealthDataStore(db).withdraw_consent("owner", consent)
    with pytest.raises(ConnectorRefused):
        service.complete("owner", state, "grant-code")
    assert not traffic.forms
    assert ConnectorAccountStore(db).status("owner", _PROVIDER) is None


def test_withdrawal_blocks_refresh_and_failed_revocation_still_disconnects(
    db: Session, service: GoogleConnection, traffic: Traffic, consent: str
) -> None:
    """After a withdrawal nothing is asked; local access goes although revocation fails."""
    traffic.lifetime = 45
    service.complete("owner", _state(service, consent), "grant-code")
    assert HealthDataStore(db).withdraw_consent("owner", consent)
    with pytest.raises(ConnectorRefused):
        service.sync("owner")
    assert len(traffic.forms) == 1 and not traffic.filters
    traffic.revoke_status = 503
    with pytest.raises(GoogleOAuthError):
        service.disconnect("owner")
    assert traffic.forms[-1] == {"token": ["initial-refresh"]}
    assert ConnectorAccountStore(db).status("owner", _PROVIDER) is None


def test_erasure_disables_import(db: Session, service: GoogleConnection, consent: str) -> None:
    """Erasure removes the readings and access of one owner and leaves the other alone."""
    service.complete("owner", _state(service, consent), "grant-code")
    assert service.sync("owner").processed == 1
    store = HealthDataStore(db)
    other = store.grant_consent("other", source=_PROVIDER, scope=["heart_rate"])
    GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, "owner", "erase")
    assert ConnectorAccountStore(db).status("owner", _PROVIDER) is None
    assert store.count_observations("owner") == 0
    assert store.list_consents("other") == [other]
    with pytest.raises(ConnectorRefused):
        service.sync("owner")


def test_no_phi_key(service: GoogleConnection, consent: str) -> None:
    """Without the encryption key no connection starts."""
    del os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"]
    with pytest.raises(ConnectorRefused):
        service.begin("owner", consent)


def test_identity_failure_revokes_unbound_grant(
    db: Session, service: GoogleConnection, consent: str, traffic: Traffic
) -> None:
    """A grant without an identity is revoked and never stored."""
    traffic.identity = ""
    with pytest.raises(GoogleOAuthError):
        service.complete("owner", _state(service, consent), "grant-code")
    assert traffic.forms[-1] == {"token": ["initial-refresh"]}
    assert ConnectorAccountStore(db).status("owner", _PROVIDER) is None


@pytest.mark.parametrize("retry", [True, False])
def test_refresh_identity_outage(
    db: Session,
    service: GoogleConnection,
    consent: str,
    traffic: Traffic,
    google_client: httpx.Client,
    retry: bool,
) -> None:
    """Keep rotated credentials for verification or revocation across service restarts."""
    traffic.lifetime = 45
    service.complete("owner", _state(service, consent), "grant-code")
    traffic.identity_status = 503
    with pytest.raises(GoogleOAuthError):
        service.sync("owner")
    identity = ("/v4/users/me/identity", "Bearer second-access")
    assert traffic.reads == [("/v4/users/me/identity", "Bearer initial-access"), identity]
    assert traffic.forms[1]["refresh_token"] == ["initial-refresh"]
    traffic.identity_status = 200

    with Session(db.get_bind()) as fresh:
        tracker = HealthDataStore(fresh)
        end = datetime.now(UTC)
        reader = GoogleHealthAdapter(google_client, ("heart_rate",), end - timedelta(days=1), end)
        with pytest.raises(ConnectorRefused):
            sync_incremental(
                "owner", reader, connections=ConnectorAccountStore(fresh), observations=tracker
            )
        assert len(traffic.reads) == 2 and not traffic.filters
        assert tracker.count_observations("owner") == 0
        restarted = GoogleConnection(
            fresh, google_client, "client", "secret", "https://app.example.org/callback"
        )
        if retry:
            assert restarted.sync("owner").processed == 1
            assert traffic.reads[2:] == [identity, (_POINTS, "Bearer second-access")]
            assert tracker.count_observations("owner") == 1
        assert restarted.disconnect("owner")
        assert restarted.status("owner", _PROVIDER) is None
    assert traffic.forms[2:] == [{"token": ["second-refresh"]}]


def test_withdrawal_during_refresh(
    db: Session, service: GoogleConnection, consent: str, traffic: Traffic
) -> None:
    """A withdrawal committed before the token response prevents rotation and import."""
    traffic.lifetime = 45
    service.complete("owner", _state(service, consent), "grant-code")
    engine = db.get_bind()
    withdrawn: list[bool] = []

    def withdraw() -> None:
        """Commit the owner's withdrawal on an independent provider-side thread."""
        with Session(engine) as other:
            withdrawn.append(HealthDataStore(other).withdraw_consent("owner", consent) is not None)

    traffic.during_refresh = withdraw
    with pytest.raises(ConnectorRefused):
        service.sync("owner")
    assert withdrawn == [True]
    assert traffic.forms[1]["refresh_token"] == ["initial-refresh"]
    assert traffic.reads == [("/v4/users/me/identity", "Bearer initial-access")]
    assert HealthDataStore(db).count_observations("owner") == 0
    assert service.disconnect("owner")
    assert traffic.forms[2:] == [{"token": ["initial-refresh"]}]


def test_refresh_cannot_substitute_a_different_health_account(
    db: Session, service: GoogleConnection, consent: str, traffic: Traffic
) -> None:
    """Remove a mismatched binding before any data request or later retry."""
    traffic.lifetime = 45
    service.complete("owner", _state(service, consent), "grant-code")
    traffic.identity = "somebody-else"
    with pytest.raises(ConnectorRefused):
        service.sync("owner")
    assert traffic.reads[-1] == ("/v4/users/me/identity", "Bearer second-access")
    assert service.status("owner", _PROVIDER) is None
    with pytest.raises(ConnectorRefused):
        service.sync("owner")
    assert not service.disconnect("owner")
    assert not traffic.filters
    assert HealthDataStore(db).count_observations("owner") == 0


def test_withdrawal_during_identity_lookup(
    db: Session, service: GoogleConnection, consent: str, traffic: Traffic
) -> None:
    """Prove a separately committed withdrawal wins before the credential write."""
    engine = db.get_bind()

    def withdraw() -> None:
        with Session(engine) as other:
            HealthDataStore(other).withdraw_consent("owner", consent)

    traffic.during_identity = withdraw
    with pytest.raises(ConnectorRefused, match="withdrawn during"):
        service.complete("owner", _state(service, consent), "code")
    assert traffic.forms[-1] == {"token": ["initial-refresh"]}
    assert service.status("owner", _PROVIDER) is None


def test_two_accounts_cannot_share_one_google_identity(
    db: Session, service: GoogleConnection, consent: str, traffic: Traffic
) -> None:
    """A duplicate owner may neither replace the route nor keep the refused connection."""
    service.complete("owner", _state(service, consent), "first")
    another = HealthDataStore(db).grant_consent("other", source=_PROVIDER, scope=["heart_rate"])
    url = service.begin("other", another["id"])
    state = parse_qs(urlsplit(url).query)["state"][0]
    with pytest.raises(ConnectorRefused, match="identity unavailable"):
        service.complete("other", state, "second")
    assert service.status("other", _PROVIDER) is None
    assert service.status("owner", _PROVIDER) is not None
    assert not any("token" in form for form in traffic.forms)
    assert service.sync("owner").processed == 1


@pytest.mark.parametrize(
    ("kind", "data_type", "delete", "night"),
    [
        ("heart_rate", "heart-rate", False, None),
        ("heart_rate", "heart-rate", True, None),
        ("body_mass", "weight", False, None),
        ("body_mass", "weight", True, None),
        ("sleep_session", "sleep", False, (1, 9)),
        ("sleep_session", "sleep", False, (2, 9)),
        ("sleep_duration", "sleep", False, (2, 9)),
    ],
)
def test_signed_notification_reopens_history_once(
    db: Session,
    service: GoogleConnection,
    kind: str,
    data_type: str,
    traffic: Traffic,
    delete: bool,
    night: tuple[int, int] | None,
) -> None:
    """Exercise the HTTP callback, signed raw body, inbox and bounded import together."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from fastapi.testclient import TestClient

    from fluctara.api.v1.google_health import google_connection, google_receiver
    from fluctara.db.deps import get_db
    from fluctara.health_data.connectors.google_notifications import GoogleHealthWebhook
    from fluctara.platform.auth import create_token
    from fluctara.server import _AUTH_SECRET, create_app
    from tests.google_health_support import public_entry, sign_notice

    key = ec.generate_private_key(ec.SECP256R1())
    receiver = GoogleHealthWebhook("Bearer synthetic", keyset={"key": [public_entry(key, 500)]})
    os.environ["FLUCTARA_GOOGLE_HEALTH_SUBSCRIPTION"] = "sleep, pulse"
    app = create_app()
    app.dependency_overrides[google_connection] = lambda: service
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[google_receiver] = lambda: receiver
    api = TestClient(app)
    root = "/api/v1/health-data/google-health"
    account = {"Authorization": f"Bearer {create_token('owner', _AUTH_SECRET)}"}
    if night:
        traffic.scope = "https://www.googleapis.com/auth/googlehealth.sleep.readonly"
    state = _state(service, _historical_grant(db, kind))
    assert (
        api.post(
            root + "/callback", headers=account, json={"state": state, "code": "code"}
        ).status_code
        == 200
    )
    assert api.post(root + "/sync", headers=account).json()["processed"] == 1
    start, end = traffic.filters[0]
    (row,) = HealthDataStore(db).list_observations("owner")
    assert row["type"] == kind
    expected = row.copy()
    if night:
        traffic.night = night
        base = datetime.fromisoformat(start)
        assert row["started_at"] == (base + timedelta(hours=1)).isoformat()
        expected["started_at"] = (base + timedelta(hours=night[0])).isoformat()
        if kind == "sleep_session":
            assert row["value"] == 7 * 3600
            assert row["ended_at"] == (base + timedelta(hours=8)).isoformat()
            expected["ended_at"] = (base + timedelta(hours=night[1])).isoformat()
            expected["value"] = (night[1] - night[0]) * 3600
        else:
            assert row["value"] == 6.5 and row["ended_at"] is None
    else:
        assert row["value"] == 72
        traffic.measurement = 73.5
        expected["value"] = 73.5
    if delete:
        reply = api.delete(f"/api/v1/health-data/observations/{row['id']}", headers=account)
        assert reply.status_code == 200 and reply.json()["deleted"]
    body = json.dumps(
        [
            {
                "data": {
                    "version": "1",
                    "clientProvidedSubscriptionName": "sleep" if night else "pulse",
                    "operation": "UPSERT",
                    "dataType": data_type,
                    "healthUserId": traffic.identity,
                    "intervals": [{"physicalTimeInterval": {"startTime": start, "endTime": end}}],
                }
            }
        ]
    ).encode()
    headers = {
        "Authorization": "Bearer synthetic",
        "GOOGLE-HEALTH-API-SIGNATURE": sign_notice(key, body),
    }
    for attempt in range(2):
        assert api.post(root + "/webhook", headers=headers, content=body).status_code == 204
        receipt = api.post(root + "/sync", headers=account).json()
        assert receipt["processed"] == int(not delete and attempt == 0)
        assert receipt["skipped"] == int(delete and attempt == 0)
    assert HealthDataStore(db).count_observations("owner") == int(not delete)
    assert traffic.filters[1][0] == start
    assert len(traffic.filters) == (2 if kind == "heart_rate" else 3)
    if not delete:
        with Session(db.get_bind()) as fresh:
            (updated,) = HealthDataStore(fresh).list_observations("owner")
        assert updated == expected


def test_pending_notice_waits_for_running_scan(
    db: Session, service: GoogleConnection, consent: str, traffic: Traffic
) -> None:
    """Finish an active scan before restarting near a late notice."""
    from fluctara.health_data.connectors.google_inbox import GoogleInbox
    from fluctara.health_data.connectors.google_notifications import GoogleHealthEvent

    traffic.continuations = 20
    service.complete("owner", _state(service, consent), "code")
    first = service.sync("owner")
    assert first.has_more and first.pages == 20
    moment = datetime.fromisoformat(traffic.filters[0][0]) + timedelta(days=3)
    GoogleInbox(db).deliver(
        (
            GoogleHealthEvent(
                traffic.identity,
                "pulse",
                "UPSERT",
                "heart-rate",
                None,
                ((moment, moment + timedelta(hours=1)),),
            ),
        )
    )
    traffic.outlier = True
    second = service.sync("owner")
    assert second.has_more and second.processed == second.skipped == 1
    assert traffic.filters[20] == traffic.filters[0]
    final = service.sync("owner")
    assert not final.has_more and final.processed == final.skipped == 1
    assert datetime.fromisoformat(traffic.filters[21][0]) == moment - timedelta(days=1)


def test_history_scan_count_and_deletion_during_import(db: Session, consent: str) -> None:
    """Measure full history reads and prove the index cannot revive deleted data."""

    from sqlalchemy import event

    tracker = HealthDataStore(db)
    scans: list[str] = []
    engine = db.get_bind()
    start = (datetime.now(UTC) - timedelta(hours=1)).isoformat()

    def count_read(
        conn: object,
        cursor: object,
        statement: str,
        params: tuple[object, ...],
        context: object,
        many: bool,
    ) -> None:
        if "ORDER BY generic_store.created_at" in statement and "observation" in params:
            scans.append(statement)

    def add(key: str) -> str:
        item = tracker.import_observation(
            "owner",
            type_id="heart_rate",
            source=_PROVIDER,
            source_record_id=key,
            consent_id=consent,
            value=72,
            started_at=start,
        )
        return str(item["id"])

    event.listen(engine, "before_cursor_execute", count_read)
    try:
        original = [add(str(i)) for i in range(10)]
        assert len(scans) == 10
        scans.clear()
        with tracker.index_import("owner", _PROVIDER):
            assert [add(str(i)) for i in range(10)] == original
            new = add("late")
            assert add("late") == new
            with Session(engine) as other:
                assert HealthDataStore(other).delete_observation("owner", new)
            with pytest.raises(ObservationSuppressed):
                add("late")
            assert len(scans) == 1
        assert add("0") == original[0]
        assert len(scans) == 2
    finally:
        event.remove(engine, "before_cursor_execute", count_read)


def test_parallel_worker_is_refused_and_reservation_released(
    db: Session, service: GoogleConnection, consent: str, traffic: Traffic
) -> None:
    """An independent worker cannot start a second grant during provider I/O."""
    engine = db.get_bind()
    refused: list[str] = []

    def attempt() -> None:
        with Session(engine) as other, httpx.Client(trust_env=False) as client:
            peer = GoogleConnection(
                other, client, "client", "secret", "https://app.example.org/callback"
            )
            try:
                peer.begin("owner", consent)
            except ConnectorRefused as exc:
                refused.append(str(exc))

    traffic.during_identity = attempt
    service.complete("owner", _state(service, consent), "code")
    assert refused == ["Google Health operation in progress"]
    assert service.disconnect("owner")
    assert _state(service, consent)


@pytest.mark.parametrize("during_identity", [True, False])
def test_new_connection_wins_during_refresh(
    db: Session, service: GoogleConnection, consent: str, traffic: Traffic, during_identity: bool
) -> None:
    """A replacement binding must never receive a previous grant's access token."""
    traffic.lifetime = 40
    service.complete("owner", _state(service, consent), "code")
    engine = db.get_bind()

    def replace_connection() -> None:
        """Commit a new binding independently of the in-flight request."""
        with Session(engine) as other:
            ConnectorAccountStore(other).bind(
                "owner",
                _PROVIDER,
                consent_id=consent,
                access_token="replacement",
                refresh_token="replacement-refresh",
                health_user_id="other-health-id",
            )

    if during_identity:
        traffic.during_identity = replace_connection
    else:
        traffic.during_refresh = replace_connection
    with pytest.raises(ConnectorRefused, match="changed during refresh"):
        service.sync("owner")
    assert not traffic.filters
    assert service.disconnect("owner")
    assert traffic.forms[-1] == {"token": ["replacement-refresh"]}


def test_sync_with_full_encrypted_history(
    db: Session, service: GoogleConnection, consent: str
) -> None:
    """Return conflict at the real quota and leave the failed page uncommitted."""

    from fastapi.testclient import TestClient
    from sqlalchemy import insert

    from fluctara.api.v1.google_health import google_connection
    from fluctara.db.field_seal import seal
    from fluctara.health_data.observations import Provenance, build_observation
    from fluctara.health_data.store import MAX_OBSERVATIONS_PER_ACCOUNT
    from fluctara.platform.auth import create_token
    from fluctara.server import _AUTH_SECRET, create_app

    service.complete("owner", _state(service, consent), "code")
    now = datetime.now(UTC)
    for start in range(0, MAX_OBSERVATIONS_PER_ACCOUNT, 500):
        rows = []
        for n in range(start, min(start + 500, MAX_OBSERVATIONS_PER_ACCOUNT)):
            moment = (now - timedelta(seconds=n)).isoformat()
            observation = build_observation(
                observation_id=f"obs_{n:016x}",
                type_id="mood",
                provenance=Provenance.SELF_REPORT,
                started_at=moment,
                recorded_at=moment,
                value=5.0,
            )
            rows.append(
                {
                    "engine": "health_data",
                    "entity_type": "observation",
                    "entity_id": observation["id"],
                    "user_id": "owner",
                    "data_json": seal(json.dumps(observation)),
                }
            )
        db.execute(insert(GenericStore), rows)
    db.commit()
    app = create_app()
    app.dependency_overrides[google_connection] = lambda: service
    headers = {"Authorization": f"Bearer {create_token('owner', _AUTH_SECRET)}"}
    response = TestClient(app).post("/api/v1/health-data/google-health/sync", headers=headers)
    assert response.status_code == 409
    status = service.status("owner", _PROVIDER)
    assert status and status["has_cursor"] is False
    assert HealthDataStore(db).count_observations("owner") == MAX_OBSERVATIONS_PER_ACCOUNT


@pytest.mark.parametrize("persisted", [True, False])
def test_deleted_source_identity_is_private(db: Session, persisted: bool) -> None:
    """Suppress repeated imports only for the original source and account."""
    from fluctara.db.field_seal import unseal
    from fluctara.health_data.store import ObservationSuppressed

    tracker = HealthDataStore(db if persisted else None)
    for owner, source in (("owner", _PROVIDER), ("owner", "oura"), ("other", _PROVIDER)):
        tracker.grant_consent(owner, source=source, scope=["heart_rate"])

    def add(owner: str, source: str) -> str:
        record = tracker.import_observation(
            owner,
            type_id="heart_rate",
            source=source,
            source_record_id="external-identifier",
            value=72,
            started_at=datetime.now(UTC).isoformat(),
        )
        return str(record["id"])

    original = add("owner", _PROVIDER)
    assert not tracker.delete_observation("other", original)
    assert tracker.delete_observation("owner", original)
    assert not tracker.delete_observation("owner", original)
    with pytest.raises(ObservationSuppressed):
        add("owner", _PROVIDER)
    assert tracker.count_observations("owner") == 0
    assert add("other", _PROVIDER)
    assert add("owner", "oura")
    if persisted:
        marker = db.scalars(
            select(GenericStore).filter_by(
                engine="health_data", user_id="owner", entity_type="suppression"
            )
        ).one()
        plain = unseal(marker.data_json)
        assert plain != marker.data_json and "external-identifier" not in plain
        assert set(json.loads(plain)) == {"digest"}
        GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, "owner", "erase")
        assert db.scalar(select(GenericStore).filter_by(user_id="owner")) is None
        assert tracker.count_observations("other") == 1


def test_google_limit_keeps_room_for_self_reports() -> None:
    """Exercise the actual source ceiling, duplicate and self-report paths."""
    from fluctara.health_data.store import MAX_GOOGLE_OBSERVATIONS, ObservationLimitReached

    tracker = HealthDataStore()
    grant = tracker.grant_consent("owner", source=_PROVIDER, scope=["heart_rate"])
    moment = datetime.now(UTC).isoformat()

    def add(index: int) -> str:
        item = tracker.import_observation(
            "owner",
            type_id="heart_rate",
            source=_PROVIDER,
            source_record_id=str(index),
            value=72,
            started_at=moment,
            consent_id=grant["id"],
        )
        return str(item["id"])

    with tracker.index_import("owner", _PROVIDER):
        first = add(0)
        for i in range(1, MAX_GOOGLE_OBSERVATIONS):
            add(i)
        assert add(0) == first
        with pytest.raises(ObservationLimitReached):
            add(MAX_GOOGLE_OBSERVATIONS)
        tracker.record_self_report("owner", type_id="mood", started_at=moment, value=5)
    other = tracker.grant_consent("owner", source="oura", scope=["heart_rate"])
    with pytest.raises(ObservationLimitReached):
        tracker.import_observation(
            "owner",
            type_id="heart_rate",
            source="oura",
            source_record_id="0",
            value=70,
            started_at=moment,
            consent_id=other["id"],
        )
    assert tracker.count_observations("owner") == MAX_GOOGLE_OBSERVATIONS + 1


def test_google_correction_requires_original_grant_and_valid_value(
    db: Session, consent: str
) -> None:
    """Keep the first grant, validate changes and reject withdrawn permission."""
    from fluctara.health_data.observations import ObservationRefused
    from fluctara.health_data.store import ConsentMissing

    tracker = HealthDataStore(db)
    another = tracker.grant_consent("owner", source=_PROVIDER, scope=["heart_rate"])
    moment = datetime.now(UTC).isoformat()

    def submit(grant: str, value: float) -> dict[str, Any]:
        return tracker.import_observation(
            "owner",
            type_id="heart_rate",
            source=_PROVIDER,
            source_record_id="hour",
            started_at=moment,
            consent_id=grant,
            value=value,
            note="keep",
        )

    original = submit(consent, 71)
    assert submit(consent, 71) == original
    assert submit(another["id"], 75) == original
    with pytest.raises(ObservationRefused):
        submit(consent, 300)
    assert tracker.list_observations("owner") == [original]
    corrected = submit(consent, 76)
    assert corrected == {**original, "value": 76.0}
    assert tracker.withdraw_consent("owner", consent)
    with pytest.raises(ConsentMissing):
        submit(consent, 74)
    assert tracker.list_observations("owner") == [corrected]
