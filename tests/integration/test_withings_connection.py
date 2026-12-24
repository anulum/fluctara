# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings account lifecycle
"""Exercise consent, refresh, callback replay and erasure over loopback HTTP."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.api.v1.withings import withings_connection
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import seal, unseal
from fluctara.db.models import Base, GenericStore
from fluctara.health_data.connectors.core import ConnectorRefused
from fluctara.health_data.connectors.withings_connection import WithingsConnection, WithingsInbox
from fluctara.health_data.connectors.withings_notifications import WithingsWebhookError
from fluctara.health_data.store import HealthDataStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET, create_app

_ROOT = "/api/v1/health-data/withings"


@dataclass
class Scale:
    """Capture the provider-facing operations and model a late scale correction."""

    start: datetime = field(default_factory=lambda: datetime.now(UTC) - timedelta(days=3))
    grams: int = 72100
    owner: int = 101298732
    callbacks: dict[str, str] = field(default_factory=dict)
    refuse: bool = False
    withdraw: bool = False
    forms: list[dict[str, list[str]]] = field(default_factory=list)
    revoked: list[str] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    fail_refresh: bool = False
    reject_expired: bool = False
    notify_auth: list[str] = field(default_factory=list)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Session]:
    """Use real sealed SQLite rows and restore operator settings afterwards."""
    settings = {
        "FLUCTARA_PHI_ENCRYPTION_KEY": uuid4().hex,
        "FLUCTARA_WITHINGS_CLIENT_SECRET": "test-secret",
    }
    previous = {name: os.environ.get(name) for name in settings}
    engine = create_engine(sqlite_url_for_path(tmp_path / "withings.db"))
    try:
        os.environ.update(settings)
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
def scale() -> Scale:
    """Give each account flow its own remote state."""
    return Scale()


@pytest.fixture
def service(db: Session, scale: Scale) -> Iterator[WithingsConnection]:
    """Use the production connection with a local OAuth and data server."""

    class Handler(BaseHTTPRequestHandler):
        def reply(self, body: object, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_POST(self) -> None:
            form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            if self.path == "/notify":
                self.notify(form)
                return
            if self.path == "/measure":
                self.measure(form)
                return
            assert self.path == "/v2/oauth2"
            scale.forms.append(form)
            refresh = form["grant_type"] == ["refresh_token"]
            if refresh and scale.fail_refresh:
                self.reply({}, 503)
                return
            self.reply(
                {
                    "status": 0,
                    "body": {
                        "userid": scale.owner,
                        "token_type": "Bearer",
                        "access_token": "access-after" if refresh else "access-before",
                        "refresh_token": "rotate-after" if refresh else "rotate-before",
                        "expires_in": 3600 if refresh else 55,
                        "scope": "user.metrics",
                    },
                }
            )

        def notify(self, form: dict[str, list[str]]) -> None:
            scale.notify_auth.append(self.headers["Authorization"])
            action = form["action"][0]
            if action == "list":
                if scale.reject_expired and self.headers["Authorization"] == "Bearer access-before":
                    self.reply({"status": 401})
                    return
                self.reply(
                    {
                        "status": 0,
                        "body": {
                            "profiles": [
                                {"appli": int(group), "callbackurl": url}
                                for group, url in scale.callbacks.items()
                            ]
                        },
                    }
                )
                return
            group = form["appli"][0]
            if action == "subscribe":
                if scale.refuse:
                    self.reply({"status": 401})
                    return
                scale.callbacks[group] = form["callbackurl"][0]
                if scale.withdraw:
                    with Session(db.get_bind()) as other:
                        tracker = HealthDataStore(other)
                        grant = tracker.list_consents("owner")[0]
                        assert tracker.withdraw_consent("owner", grant["id"])
            else:
                assert action == "revoke"
                assert scale.callbacks.pop(group) == form["callbackurl"][0]
                scale.revoked.append(self.headers["Authorization"])
            self.reply({"status": 0})

        def measure(self, form: dict[str, list[str]]) -> None:
            scale.reads.append(self.headers["Authorization"])
            moment = int(scale.start.timestamp())
            visible = int(form["startdate"][0]) <= moment <= int(form["enddate"][0])
            record = {
                "grpid": 73915473,
                "attrib": 0,
                "category": 1,
                "date": moment,
                "measures": [
                    {"type": 1, "unit": -3, "value": scale.grams},
                    {"type": 11, "unit": 0, "value": 70},
                ],
            }
            self.reply(
                {"status": 0, "body": {"measuregrps": [record] if visible else [], "more": 0}}
            )

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def local(request: httpx.Request) -> None:
            assert request.url.host == "wbsapi.withings.net"
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            with httpx.Client(
                base_url="https://wbsapi.withings.net",
                trust_env=False,
                event_hooks={"request": [local]},
            ) as client:
                yield WithingsConnection(
                    db, client, "client", "test-secret", "https://example.org/static/withings.html"
                )
        finally:
            server.shutdown()
            thread.join()


def _state(db: Session, service: WithingsConnection, owner: str = "owner") -> str:
    """Start from a grant old enough to contain the recorded weight."""
    grant = HealthDataStore(db).grant_consent(
        owner, source="withings", scope=["body_mass", "heart_rate"]
    )
    grant["granted_at"] = (datetime.now(UTC) - timedelta(days=4)).isoformat()
    row = db.scalars(select(GenericStore).filter_by(entity_id=grant["id"])).one()
    row.data_json = seal(json.dumps(grant))
    db.commit()
    return parse_qs(urlsplit(service.begin(owner, grant["id"])).query)["state"][0]


def test_bound_measurement_replay_and_disconnect(
    db: Session, service: WithingsConnection, scale: Scale
) -> None:
    """A corrected weight replaces its value while a local heart rate deletion persists."""
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[withings_connection] = lambda: service
    api = TestClient(app)
    headers = {"Authorization": f"Bearer {create_token('owner', _AUTH_SECRET)}"}
    state = _state(db, service)
    body = {"code": "one-use", "state": state}
    reply = api.post(_ROOT + "/callback", headers=headers, json=body)
    assert reply.status_code == 200
    assert "access-before" not in reply.text and str(scale.owner) not in reply.text
    assert api.post(_ROOT + "/callback", headers=headers, json=body).status_code == 400
    assert api.get(_ROOT + "/connection", headers=headers).json() == reply.json()
    assert api.post(_ROOT + "/sync", headers=headers).json()["processed"] == 2
    assert scale.forms[1]["refresh_token"] == ["rotate-before"]
    assert set(scale.callbacks) == {"1", "4"}
    callback = urlsplit(scale.callbacks["1"])
    assert callback.hostname == "example.org" and callback.path == _ROOT + "/webhook"
    token = parse_qs(callback.query)["token"][0]
    assert scale.reads and set(scale.reads) == {"Bearer access-after"}
    stored = "".join(str(row.data_json) for row in db.scalars(select(GenericStore)))
    assert all(
        secret not in stored
        for secret in ("access-after", "rotate-after", str(scale.owner), token, "measure/73915473")
    )
    tracker = HealthDataStore(db)
    records = {row["type"]: row for row in tracker.list_observations("owner")}
    mass = records["body_mass"]
    assert mass["value"] == 72.1 and records["heart_rate"]["value"] == 70
    assert tracker.delete_observation("owner", records["heart_rate"]["id"])
    scale.grams = 72400
    assert api.post(_ROOT + "/sync", headers=headers).json()["processed"] == 0
    stamp = str(int(scale.start.timestamp()))
    notice = {"userid": str(scale.owner), "appli": "1", "startdate": stamp, "enddate": stamp}
    assert api.post(callback.path, params={"token": "wrong"}, data=notice).status_code == 401
    assert api.post(callback.path, params={"token": [token, token]}, data=notice).status_code == 401
    assert (
        api.post(
            callback.path,
            params={"token": token},
            data={**notice, "appli": "16", "date": "2026-01-01"},
        ).status_code
        == 200
    )
    assert api.post(_ROOT + "/sync", headers=headers).json()["processed"] == 0
    for _ in range(2):
        assert api.post(callback.path, params={"token": token}, data=notice).status_code == 200
    receipt = api.post(_ROOT + "/sync", headers=headers).json()
    assert receipt["processed"] == 1 and receipt["skipped"] == 1
    with Session(db.get_bind()) as fresh:
        (corrected,) = HealthDataStore(fresh).list_observations("owner")
    assert corrected == {**mass, "value": 72.4}
    reads = len(scale.reads)
    assert tracker.withdraw_consent("owner", reply.json()["consent_id"])
    assert api.post(_ROOT + "/sync", headers=headers).status_code == 400
    assert len(scale.reads) == reads
    assert api.delete(_ROOT + "/connection", headers=headers).json() == {"disconnected": True}
    assert scale.revoked == ["Bearer access-after"] * 2 and not scale.callbacks
    assert service.status("owner", "withings") is None
    assert tracker.count_observations("owner") == 1
    service.complete("owner", _state(db, service), "new-code")
    assert api.post(callback.path, params={"token": token}, data=notice).status_code == 401


@pytest.mark.parametrize("reason", ["withdraw", "provider"])
def test_subscribe_failure_removes_local_grant_binding(
    db: Session, service: WithingsConnection, scale: Scale, reason: str
) -> None:
    """Neither a remote rejection nor a concurrent withdrawal may leave a link."""
    app = create_app()
    app.dependency_overrides[withings_connection] = lambda: service
    headers = {"Authorization": f"Bearer {create_token('owner', _AUTH_SECRET)}"}
    scale.withdraw = reason == "withdraw"
    scale.refuse = reason == "provider"
    result = TestClient(app).post(
        _ROOT + "/callback", headers=headers, json={"code": "once", "state": _state(db, service)}
    )
    assert result.status_code == (400 if scale.withdraw else 502)
    assert service.status("owner", "withings") is None
    assert not scale.callbacks
    scale.withdraw = scale.refuse = False
    service.complete("other", _state(db, service, "other"), "new")


def test_foreign_identity_and_erasure(
    db: Session, service: WithingsConnection, scale: Scale
) -> None:
    """A second owner cannot take a binding or revoke the original credential."""
    service.complete("owner", _state(db, service), "code")
    with pytest.raises(ConnectorRefused, match="identity unavailable"):
        service.complete("other", _state(db, service, "other"), "second")
    assert not scale.revoked and service.status("other", "withings") is None
    service.sync("owner")
    GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, "owner", "erase")
    assert service.status("owner", "withings") is None
    assert HealthDataStore(db).count_observations("owner") == 0
    assert not db.scalars(
        select(GenericStore).filter_by(engine="health_connectors", user_id="owner")
    ).all()
    service.complete("other", _state(db, service, "other"), "third")


def test_refresh_identity_change_releases_binding(
    db: Session, service: WithingsConnection, scale: Scale
) -> None:
    """Discard the local link without reading or revoking on a different account."""
    service.complete("owner", _state(db, service), "code")
    original = scale.owner
    token = parse_qs(urlsplit(scale.callbacks["1"]).query)["token"][0]
    stamp = int(scale.start.timestamp())
    notice = f"userid={original}&appli=1&startdate={stamp}&enddate={stamp}".encode()
    inbox = WithingsInbox(db)
    inbox.deliver(token, notice)
    scale.notify_auth.clear()
    scale.owner = original + 1
    with pytest.raises(ConnectorRefused, match="identity changed"):
        service.sync("owner")
    assert scale.forms[-1]["grant_type"] == ["refresh_token"]
    assert scale.forms[-1]["refresh_token"] == ["rotate-before"]
    assert not scale.reads and not scale.notify_auth and not scale.revoked
    assert service.status("owner", "withings") is None
    with Session(db.get_bind()) as fresh:
        assert not fresh.scalars(
            select(GenericStore)
            .filter_by(engine="health_connectors", user_id="owner")
            .where(GenericStore.entity_type.in_(("connection", "withings_inbox")))
        ).all()
    with pytest.raises(WithingsWebhookError):
        inbox.deliver(token, notice)

    scale.owner = original
    service.complete("other", _state(db, service, "other"), "new-code")
    assert service.status("other", "withings") is not None
    with pytest.raises(WithingsWebhookError):
        inbox.deliver(token, notice)


def test_failed_rotation_never_reads_data(
    db: Session, service: WithingsConnection, scale: Scale
) -> None:
    """Only a verified refresh permits the next read."""
    service.complete("owner", _state(db, service), "code")
    scale.fail_refresh = True
    with pytest.raises(ConnectorRefused):
        service.sync("owner")
    assert not scale.reads
    assert service.disconnect("owner")
    assert scale.revoked == ["Bearer access-before"] * 2


def _expired_connection(db: Session, service: WithingsConnection, scale: Scale) -> None:
    """Move the sealed expiry into the past and retire the old access token remotely."""
    service.complete("owner", _state(db, service), "code")
    row = db.scalars(
        select(GenericStore).filter_by(
            engine="health_connectors", entity_type="connection", user_id="owner"
        )
    ).one()
    account = json.loads(unseal(row.data_json))
    account["expires_at"] = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    row.data_json = seal(json.dumps(account))
    db.commit()
    scale.reject_expired = True
    scale.forms.clear()
    scale.notify_auth.clear()


def _assert_disconnect_cleanup(db: Session, service: WithingsConnection, scale: Scale) -> None:
    """Check one renewal attempt, no measurements and durable removal of the binding."""
    (form,) = scale.forms
    assert form["grant_type"] == ["refresh_token"]
    assert form["refresh_token"] == ["rotate-before"]
    assert not scale.reads
    assert service.status("owner", "withings") is None
    with Session(db.get_bind()) as fresh:
        assert not fresh.scalars(
            select(GenericStore)
            .filter_by(engine="health_connectors", user_id="owner")
            .where(GenericStore.entity_type.in_(("connection", "withings_inbox")))
        ).all()


def test_expired_disconnect_renews_before_removing_subscriptions(
    db: Session, service: WithingsConnection, scale: Scale
) -> None:
    """List and revoke both subscriptions with the renewed credential."""
    _expired_connection(db, service, scale)
    assert service.disconnect("owner")
    _assert_disconnect_cleanup(db, service, scale)
    assert scale.notify_auth == ["Bearer access-after"] * 3
    assert scale.revoked == ["Bearer access-after"] * 2
    assert not scale.callbacks


def test_expired_disconnect_reports_rejected_fallback(
    db: Session, service: WithingsConnection, scale: Scale
) -> None:
    """An expired fallback cannot clean up remotely but local access still ends."""
    _expired_connection(db, service, scale)
    scale.fail_refresh = True
    with pytest.raises(WithingsWebhookError):
        service.disconnect("owner")
    _assert_disconnect_cleanup(db, service, scale)
    assert scale.notify_auth == ["Bearer access-before"]
    assert not scale.revoked and set(scale.callbacks) == {"1", "4"}


def test_expired_disconnect_rejects_changed_identity(
    db: Session, service: WithingsConnection, scale: Scale
) -> None:
    """A successful refresh for another account must never reach Notify."""
    _expired_connection(db, service, scale)
    scale.owner += 1
    with pytest.raises(ConnectorRefused):
        service.disconnect("owner")
    _assert_disconnect_cleanup(db, service, scale)
    assert not scale.notify_auth and not scale.revoked
    assert set(scale.callbacks) == {"1", "4"}


def test_withings_cannot_consume_space_reserved_for_manual_entries(
    db: Session, service: WithingsConnection
) -> None:
    """A full Google allocation blocks Withings through the API but leaves manual space."""
    from sqlalchemy import insert

    from fluctara.health_data.observations import Provenance, build_observation
    from fluctara.health_data.store import MAX_GOOGLE_OBSERVATIONS

    service.complete("owner", _state(db, service), "code")
    tracker = HealthDataStore(db)
    grant = tracker.grant_consent("owner", source="google_health", scope=["heart_rate"])
    now = datetime.now(UTC)
    for start in range(0, MAX_GOOGLE_OBSERVATIONS, 500):
        rows = []
        for n in range(start, min(start + 500, MAX_GOOGLE_OBSERVATIONS)):
            moment = (now - timedelta(seconds=n)).isoformat()
            observation = build_observation(
                observation_id=f"obs_{n:016x}",
                type_id="heart_rate",
                provenance=Provenance.CONNECTED_APP,
                started_at=moment,
                recorded_at=moment,
                value=70.0,
                source="google_health",
                source_record_id=f"hour/{n}",
                consent_id=grant["id"],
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
    app.dependency_overrides[withings_connection] = lambda: service
    headers = {"Authorization": f"Bearer {create_token('owner', _AUTH_SECRET)}"}
    assert TestClient(app).post(_ROOT + "/sync", headers=headers).status_code == 409
    tracker.record_self_report("owner", type_id="mood", started_at=now.isoformat(), value=5)
    assert tracker.count_observations("owner") == MAX_GOOGLE_OBSERVATIONS + 1
