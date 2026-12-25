# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar account lifecycle
"""Exercise consent, registration, signed replay and erasure over loopback HTTP."""

from __future__ import annotations

import hmac
import json
import os
from collections.abc import Callable, Iterator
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

from fluctara.api.v1.polar import polar_connection
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import seal, unseal
from fluctara.db.models import Base, GenericStore
from fluctara.health_data.connectors.core import ConnectorRefused
from fluctara.health_data.connectors.polar_connection import PolarConnection
from fluctara.health_data.connectors.polar_oauth import PolarOAuthError
from fluctara.health_data.store import HealthDataStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET, create_app

_ROOT = "/api/v1/health-data/polar"


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Session]:
    """Use real sealed SQLite rows and restore operator settings afterwards."""
    settings = {
        "FLUCTARA_PHI_ENCRYPTION_KEY": uuid4().hex,
        "FLUCTARA_POLAR_CLIENT_SECRET": "test-secret",
        "FLUCTARA_POLAR_CLIENT_ID": "client",
        "FLUCTARA_POLAR_WEBHOOK_SECRET": "local-webhook",
    }
    previous = {name: os.environ.get(name) for name in settings}
    engine = create_engine(sqlite_url_for_path(tmp_path / "polar.db"))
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


@dataclass
class Flow:
    """Exercise v3 registration, delayed corrections and provider refusal."""

    start: datetime = field(
        default_factory=lambda: (datetime.now(UTC) - timedelta(days=3)).replace(hour=0)
    )
    hours: int = 7
    requests: list[str] = field(default_factory=list)
    deny: bool = False
    fail_delete: bool = False
    registration_hook: Callable[[], None] | None = None


@pytest.fixture
def flow() -> Flow:
    """Isolate provider state per account scenario."""
    return Flow()


@pytest.fixture
def provider_client(flow: Flow) -> Iterator[httpx.Client]:
    """Route both Polar hosts to a real loopback HTTP server."""

    class Handler(BaseHTTPRequestHandler):
        """Accept the public v3 request shapes and send a synthetic night."""

        def reply(self, payload: object, status: int = 200) -> None:
            """Return a fixed JSON response."""
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

        def do_POST(self) -> None:
            """Authorize a browser code then associate a random partner member ID."""
            flow.requests.append(self.path)
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/v2/oauth2/token":
                assert self.headers["Authorization"].startswith("Basic ")
                assert parse_qs(body.decode())["grant_type"] == ["authorization_code"]
                self.reply(
                    {
                        "access_token": "sealed-example",
                        "token_type": "bearer",
                        "expires_in": 31535999,
                        "x_user_id": 91234567,
                    }
                )
                return
            assert self.path == "/v3/users"
            assert self.headers["Authorization"] == "Bearer sealed-example"
            member = json.loads(body)["member-id"]
            assert "owner" not in member
            if flow.registration_hook:
                flow.registration_hook()
            self.reply({"polar-user-id": 91234567, "member-id": member}, 409 if flow.deny else 200)

        def do_GET(self) -> None:
            """Return only the selected collection."""
            flow.requests.append(self.path)
            assert self.headers["Authorization"] == "Bearer sealed-example"
            assert self.path == "/v3/users/sleep"
            end = flow.start + timedelta(hours=flow.hours)
            self.reply(
                {
                    "nights": [
                        {
                            "date": end.date().isoformat(),
                            "polar_user": "https://www.polaraccesslink.com/v3/users/91234567",
                            "sleep_start_time": flow.start.isoformat(),
                            "sleep_end_time": end.isoformat(),
                            "total_interruption_duration": 1800,
                        }
                    ]
                }
            )

        def do_DELETE(self) -> None:
            """Revoke only the user named in the original exchange."""
            flow.requests.append(self.path)
            assert self.path == "/v3/users/91234567"
            assert self.headers["Authorization"] == "Bearer sealed-example"
            self.send_response(403 if flow.fail_delete else 204)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            """Keep synthetic OAuth traffic out of the access log."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def local(request: httpx.Request) -> None:
            """Retain the intended host until dispatch to the loopback server."""
            expected = (
                "polarremote.com"
                if request.url.path == "/v2/oauth2/token"
                else "www.polaraccesslink.com"
            )
            assert request.url.scheme == "https" and request.url.host == expected
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            with httpx.Client(
                base_url="https://www.polaraccesslink.com",
                trust_env=False,
                event_hooks={"request": [local]},
            ) as client:
                yield client
        finally:
            server.shutdown()
            thread.join()


def _connect(db: Session, client: httpx.Client) -> PolarConnection:
    """Construct a new connector over the provider transport and the supplied session."""
    return PolarConnection(
        db, client, "client", "test-secret", "https://example.org/static/polar.html"
    )


@pytest.fixture
def service(db: Session, provider_client: httpx.Client) -> PolarConnection:
    """Bind the production connector to the test account store."""
    return _connect(db, provider_client)


def _state(db: Session, service: PolarConnection, owner: str = "owner") -> str:
    """Start from a grant old enough to contain the recorded night."""
    grant = HealthDataStore(db).grant_consent(
        owner, source="polar", scope=["sleep_session", "sleep_duration"]
    )
    grant["granted_at"] = (datetime.now(UTC) - timedelta(days=4)).isoformat()
    row = db.scalars(select(GenericStore).filter_by(entity_id=grant["id"])).one()
    row.data_json = seal(json.dumps(grant))
    db.commit()
    return parse_qs(urlsplit(service.begin(owner, grant["id"])).query)["state"][0]


def test_sleep_replay_withdrawal_and_disconnect(
    db: Session, service: PolarConnection, flow: Flow
) -> None:
    """Reconcile a corrected night while retaining deletion and the original consent boundary."""
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[polar_connection] = lambda: service
    api = TestClient(app)
    headers = {"Authorization": f"Bearer {create_token('owner', _AUTH_SECRET)}"}
    body = {"code": "one-use", "state": _state(db, service)}
    reply = api.post(_ROOT + "/callback", headers=headers, json=body)
    assert reply.status_code == 200
    assert "sealed-example" not in reply.text and "91234567" not in reply.text
    assert api.post(_ROOT + "/callback", headers=headers, json=body).status_code == 400
    assert api.get(_ROOT + "/connection", headers=headers).json() == reply.json()
    assert api.post(_ROOT + "/sync", headers=headers).json()["processed"] == 2
    assert flow.requests == ["/v2/oauth2/token", "/v3/users", "/v3/users/sleep"]
    stored = "".join(str(row.data_json) for row in db.scalars(select(GenericStore)))
    assert "sealed-example" not in stored and "91234567" not in stored
    tracker = HealthDataStore(db)
    rows = {r["type"]: r for r in tracker.list_observations("owner")}
    night = rows["sleep_session"]
    assert night["value"] == 25200 and rows["sleep_duration"]["value"] == 6.5
    assert tracker.delete_observation("owner", rows["sleep_duration"]["id"])
    flow.hours = 8
    notice = json.dumps(
        {
            "event": "SLEEP",
            "user_id": 91234567,
            "date": flow.start.date().isoformat(),
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ).encode()
    delivery = {
        "Polar-Webhook-Event": "SLEEP",
        "Polar-Webhook-Signature": hmac.digest(b"local-webhook", notice, "sha256").hex(),
    }
    for _ in range(2):
        assert api.post(_ROOT + "/webhook", headers=delivery, content=notice).status_code == 200
    receipt = api.post(_ROOT + "/sync", headers=headers).json()
    assert receipt["processed"] == 1 and receipt["skipped"] == 1 and not receipt["has_more"]
    with Session(db.get_bind()) as fresh:
        (corrected,) = HealthDataStore(fresh).list_observations("owner")
    assert corrected == {
        **night,
        "value": 28800,
        "ended_at": (flow.start + timedelta(hours=8)).isoformat(),
    }
    assert tracker.withdraw_consent("owner", reply.json()["consent_id"])
    assert api.post(_ROOT + "/sync", headers=headers).status_code == 400
    assert flow.requests.count("/v3/users/sleep") == 2
    assert api.delete(_ROOT + "/connection", headers=headers).json() == {"disconnected": True}
    assert flow.requests[-1] == "/v3/users/91234567"
    assert service.status("owner", "polar") is None
    assert tracker.count_observations("owner") == 1


def test_conflict_preserves_original_and_erasure_drops_all_local_rows(
    db: Session, service: PolarConnection, flow: Flow
) -> None:
    """A 409 or existing inbox owner must never cause another person's deregistration."""
    service.complete("owner", _state(db, service), "code")
    flow.deny = True
    with pytest.raises(PolarOAuthError):
        service.complete("other", _state(db, service, "other"), "second")
    flow.deny = False
    with pytest.raises(ConnectorRefused, match="identity unavailable"):
        service.complete("other", _state(db, service, "other"), "third")
    assert "/v3/users/91234567" not in flow.requests
    assert service.status("other", "polar") is None
    assert service.sync("owner").processed == 2
    GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, "owner", "erase")
    assert service.status("owner", "polar") is None
    assert HealthDataStore(db).count_observations("owner") == 0
    assert not db.scalars(
        select(GenericStore).filter_by(engine="health_connectors", user_id="owner")
    ).all()


def test_registration_loses_consent(db: Session, service: PolarConnection, flow: Flow) -> None:
    """A withdrawal during registration cancels the fresh upstream grant."""
    state = _state(db, service)
    grant = HealthDataStore(db).list_consents("owner")[0]

    def withdraw() -> None:
        """Commit the user's decision on a second connection."""
        with Session(db.get_bind()) as fresh:
            assert HealthDataStore(fresh).withdraw_consent("owner", grant["id"])

    flow.registration_hook = withdraw
    with pytest.raises(ConnectorRefused, match="withdrawn during authorization"):
        service.complete("owner", state, "code")
    assert flow.requests[-1] == "/v3/users/91234567"
    assert service.status("owner", "polar") is None


def test_expired_access_requires_new_authorization(
    db: Session, service: PolarConnection, flow: Flow
) -> None:
    """Never submit an invented refresh grant or retain access after refused deletion."""
    service.complete("owner", _state(db, service), "code")
    row = db.scalars(
        select(GenericStore).filter_by(engine="health_connectors", entity_type="connection")
    ).one()
    stored = json.loads(unseal(row.data_json))
    stored["expires_at"] = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    row.data_json = seal(json.dumps(stored))
    db.commit()
    with pytest.raises(ConnectorRefused, match="reauthorization"):
        service.sync("owner")
    flow.fail_delete = True
    with pytest.raises(PolarOAuthError):
        service.disconnect("owner")
    assert flow.requests == ["/v2/oauth2/token", "/v3/users", "/v3/users/91234567"]
    assert service.status("owner", "polar") is None


def test_polar_cannot_consume_space_reserved_for_manual_entries(
    db: Session, service: PolarConnection
) -> None:
    """A full Google allocation blocks Polar through the API but leaves manual space."""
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
    app.dependency_overrides[polar_connection] = lambda: service
    headers = {"Authorization": f"Bearer {create_token('owner', _AUTH_SECRET)}"}
    assert TestClient(app).post(_ROOT + "/sync", headers=headers).status_code == 409
    tracker.record_self_report("owner", type_id="mood", started_at=now.isoformat(), value=5)
    assert tracker.count_observations("owner") == MAX_GOOGLE_OBSERVATIONS + 1
