# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura account lifecycle
"""Exercise consent, refresh, signed replay and erasure over loopback HTTP."""

from __future__ import annotations

import hmac
import json
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.api.v1.oura import oura_connection
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import seal
from fluctara.db.models import Base, GenericStore
from fluctara.health_data.connectors.core import ConnectorRefused
from fluctara.health_data.connectors.oura_connection import OuraConnection
from fluctara.health_data.store import HealthDataStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET, create_app

_ROOT = "/api/v1/health-data/oura"


@dataclass
class Ring:
    """Capture the provider-facing operations and model a late sleep correction."""

    start: datetime = field(default_factory=lambda: datetime.now(UTC) - timedelta(days=3))
    hours: int = 7
    owner: str = "oura-owner"
    forms: list[dict[str, list[str]]] = field(default_factory=list)
    revoked: list[str] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    fail_refresh: bool = False


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Session]:
    """Use real sealed SQLite rows and restore operator settings afterwards."""
    settings = {
        "FLUCTARA_PHI_ENCRYPTION_KEY": uuid4().hex,
        "FLUCTARA_OURA_CLIENT_SECRET": "test-secret",
        "FLUCTARA_OURA_VERIFICATION_TOKEN": "verify",
    }
    previous = {name: os.environ.get(name) for name in settings}
    engine = create_engine(sqlite_url_for_path(tmp_path / "oura.db"))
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
def ring() -> Ring:
    """Give each account flow its own remote state."""
    return Ring()


@pytest.fixture
def service(db: Session, ring: Ring) -> Iterator[OuraConnection]:
    """Use the production connection with a local OAuth and data server."""

    class Handler(BaseHTTPRequestHandler):
        def reply(self, body: object, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_POST(self) -> None:
            assert self.path == "/oauth/token"
            form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            ring.forms.append(form)
            refresh = form["grant_type"] == ["refresh_token"]
            if refresh and ring.fail_refresh:
                self.reply({}, 503)
                return
            self.reply(
                {
                    "token_type": "bearer",
                    "access_token": "access-after" if refresh else "access-before",
                    "refresh_token": "rotate-after" if refresh else "rotate-before",
                    "expires_in": 3600 if refresh else 55,
                    "scope": "personal daily",
                }
            )

        def do_GET(self) -> None:
            target = urlsplit(self.path)
            if target.path == "/oauth/revoke":
                ring.revoked.extend(parse_qs(target.query)["access_token"])
                self.reply({})
            elif target.path == "/v2/usercollection/personal_info":
                self.reply({"id": ring.owner, "weight": 87})
            elif target.path == "/v2/usercollection/sleep":
                ring.reads.append(self.headers["Authorization"])
                self.reply(
                    {
                        "data": [
                            {
                                "id": "night-1",
                                "type": "long_sleep",
                                "bedtime_start": ring.start.isoformat(),
                                "bedtime_end": (
                                    ring.start + timedelta(hours=ring.hours)
                                ).isoformat(),
                                "total_sleep_duration": 21600,
                            }
                        ]
                    }
                )
            else:
                self.reply({}, 404)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def local(request: httpx.Request) -> None:
            assert request.url.host == "api.ouraring.com"
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            with httpx.Client(
                base_url="https://api.ouraring.com",
                trust_env=False,
                event_hooks={"request": [local]},
            ) as client:
                yield OuraConnection(
                    db, client, "client", "test-secret", "https://example.org/static/oura.html"
                )
        finally:
            server.shutdown()
            thread.join()


def _state(db: Session, service: OuraConnection, owner: str = "owner") -> str:
    """Start from a grant old enough to contain the recorded night."""
    grant = HealthDataStore(db).grant_consent(
        owner, source="oura", scope=["sleep_session", "sleep_duration"]
    )
    grant["granted_at"] = (datetime.now(UTC) - timedelta(days=4)).isoformat()
    row = db.scalars(select(GenericStore).filter_by(entity_id=grant["id"])).one()
    row.data_json = seal(json.dumps(grant))
    db.commit()
    return parse_qs(urlsplit(service.begin(owner, grant["id"])).query)["state"][0]


def test_signed_sleep_replay_and_disconnect(
    db: Session, service: OuraConnection, ring: Ring
) -> None:
    """A late night changes both duration and end while a local deletion persists."""
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[oura_connection] = lambda: service
    api = TestClient(app)
    headers = {"Authorization": f"Bearer {create_token('owner', _AUTH_SECRET)}"}
    state = _state(db, service)
    body = {"code": "one-use", "state": state}
    reply = api.post(_ROOT + "/callback", headers=headers, json=body)
    assert reply.status_code == 200
    assert "access-before" not in reply.text and ring.owner not in reply.text
    assert api.post(_ROOT + "/callback", headers=headers, json=body).status_code == 400
    assert api.get(_ROOT + "/connection", headers=headers).json() == reply.json()
    assert api.post(_ROOT + "/sync", headers=headers).json()["processed"] == 2
    assert ring.forms[1]["refresh_token"] == ["rotate-before"]
    assert ring.reads == ["Bearer access-after"]
    stored = "".join(str(row.data_json) for row in db.scalars(select(GenericStore)))
    assert all(
        secret not in stored for secret in ("access-after", "rotate-after", ring.owner, "night-1")
    )
    tracker = HealthDataStore(db)
    records = {row["type"]: row for row in tracker.list_observations("owner")}
    night = records["sleep_session"]
    assert night["value"] == 25200 and records["sleep_duration"]["value"] == 6
    assert tracker.delete_observation("owner", records["sleep_duration"]["id"])
    ring.hours = 8
    stamp = str(int(time()))
    notice = json.dumps(
        {
            "user_id": ring.owner,
            "data_type": "sleep",
            "event_type": "update",
            "object_id": "night-1",
            "event_time": datetime.now(UTC).isoformat(),
        }
    ).encode()
    signature = hmac.digest(b"test-secret", stamp.encode() + notice, "sha256").hex().upper()
    delivery = {"x-oura-timestamp": stamp, "x-oura-signature": signature}
    for _ in range(2):
        assert api.post(_ROOT + "/webhook", headers=delivery, content=notice).status_code == 200
    receipt = api.post(_ROOT + "/sync", headers=headers).json()
    assert receipt["processed"] == 1 and receipt["skipped"] == 1
    with Session(db.get_bind()) as fresh:
        (corrected,) = HealthDataStore(fresh).list_observations("owner")
    assert corrected == {
        **night,
        "value": 28800,
        "ended_at": (ring.start + timedelta(hours=8)).isoformat(),
    }
    assert tracker.withdraw_consent("owner", reply.json()["consent_id"])
    assert api.post(_ROOT + "/sync", headers=headers).status_code == 400
    assert len(ring.reads) == 2
    assert api.delete(_ROOT + "/connection", headers=headers).json() == {"disconnected": True}
    assert ring.revoked == ["access-after"]
    assert service.status("owner", "oura") is None
    assert tracker.count_observations("owner") == 1


def test_foreign_identity_and_erasure(db: Session, service: OuraConnection, ring: Ring) -> None:
    """A second owner cannot take a binding or revoke the original credential."""
    service.complete("owner", _state(db, service), "code")
    with pytest.raises(ConnectorRefused, match="identity unavailable"):
        service.complete("other", _state(db, service, "other"), "second")
    assert not ring.revoked and service.status("other", "oura") is None
    service.sync("owner")
    GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, "owner", "erase")
    assert service.status("owner", "oura") is None
    assert HealthDataStore(db).count_observations("owner") == 0
    assert not db.scalars(
        select(GenericStore).filter_by(engine="health_connectors", user_id="owner")
    ).all()
    service.complete("other", _state(db, service, "other"), "third")


def test_failed_rotation_never_reads_data(db: Session, service: OuraConnection, ring: Ring) -> None:
    """Only a verified refresh permits the next read."""
    service.complete("owner", _state(db, service), "code")
    ring.fail_refresh = True
    with pytest.raises(ConnectorRefused):
        service.sync("owner")
    assert not ring.reads
    assert service.disconnect("owner")
    assert ring.revoked == ["access-before"]


def test_oura_cannot_consume_space_reserved_for_manual_entries(
    db: Session, service: OuraConnection
) -> None:
    """A full Google allocation blocks Oura through the API but leaves manual space."""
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
    app.dependency_overrides[oura_connection] = lambda: service
    headers = {"Authorization": f"Bearer {create_token('owner', _AUTH_SECRET)}"}
    assert TestClient(app).post(_ROOT + "/sync", headers=headers).status_code == 409
    tracker.record_self_report("owner", type_id="mood", started_at=now.isoformat(), value=5)
    assert tracker.count_observations("owner") == MAX_GOOGLE_OBSERVATIONS + 1
