# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy sessions sealed at rest through the routes, and the re-seal command
"""Therapy conversations sent through the HTTP routes are stored sealed.

The operator command ``fluctara ops phi-reseal`` counts and then seals rows that
were stored in plaintext, on the database the service is configured for.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.cli import main
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import SEALED_PAYLOAD_PREFIX
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.therapy.suite import TherapySuite

KEY_ENV = "FLUCTARA_PHI_ENCRYPTION_KEY"
KEY = "phi-route-test-key-0123456789abcdef"
NOTE = "I have not told anyone about the panic attacks"


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    """A file-backed database with no PHI key and production mode off."""
    monkeypatch.delenv(KEY_ENV, raising=False)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "app.db"), connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    try:
        yield sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        engine.dispose()


def _therapy_payloads(factory: sessionmaker[Session]) -> list[str]:
    with factory() as db:
        rows = db.query(GenericStore).filter(GenericStore.engine == "therapy")
        return [row.data_json for row in rows.order_by(GenericStore.id)]


def _client(factory: sessionmaker[Session]) -> TestClient:
    app = create_app()

    def override() -> Iterator[Any]:
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('owner-a', _AUTH_SECRET)}"
    return client


def test_a_conversation_sent_through_the_routes_is_stored_sealed(
    database: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stored session is ciphertext; the route still returns the message."""
    monkeypatch.setenv(KEY_ENV, KEY)
    client = _client(database)
    started = client.post("/api/v1/therapy/session/start", json={"framework": "cbt"})
    assert started.status_code == 200, started.text
    session_id = started.json()["id"]
    sent = client.post(f"/api/v1/therapy/session/{session_id}/message", json={"text": NOTE})
    assert sent.status_code == 200, sent.text

    payloads = _therapy_payloads(database)
    assert payloads and all(p.startswith(SEALED_PAYLOAD_PREFIX) for p in payloads)
    assert not any("panic" in p for p in payloads)
    read = client.get(f"/api/v1/therapy/session/{session_id}")
    assert read.status_code == 200
    assert any(message["content"] == NOTE for message in read.json()["messages"])


def test_the_operator_command_counts_then_seals_stored_rows(
    database: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Dry run, refused applies (no key; an existing receipt), then an apply that seals."""
    with database() as db:
        therapy = TherapySuite(db)
        session = therapy.start_session("owner-a", "cbt")
        therapy.process_message(session["id"], NOTE, "owner-a")
    stored = len(_therapy_payloads(database))
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(tmp_path / "app.db"))

    assert main(["ops", "phi-reseal", "--receipt", str(tmp_path / "dry.json")]) == 0
    assert f"plaintext_rows={stored} sealed_rows=0" in capsys.readouterr().out
    report = json.loads((tmp_path / "dry.json").read_text("utf-8"))
    assert (report["applied"], report["plaintext_rows"]) == (False, stored)
    assert "therapy" in report["engines"]
    assert not any(p.startswith(SEALED_PAYLOAD_PREFIX) for p in _therapy_payloads(database))

    refused = ["ops", "phi-reseal", "--apply", "--receipt", str(tmp_path / "refused.json")]
    assert main(refused) == 1
    assert f"{KEY_ENV} must be set" in capsys.readouterr().err
    assert not (tmp_path / "refused.json").exists()

    monkeypatch.setenv(KEY_ENV, KEY)
    taken = tmp_path / "taken.json"
    taken.write_text("{}\n", encoding="utf-8")
    assert main(["ops", "phi-reseal", "--apply", "--receipt", str(taken)]) == 1
    assert "refusing to overwrite evidence artefact" in capsys.readouterr().err
    # Refused before any database work: every row is still plaintext.
    assert not any(p.startswith(SEALED_PAYLOAD_PREFIX) for p in _therapy_payloads(database))

    applied = ["ops", "phi-reseal", "--apply", "--receipt", str(tmp_path / "applied.json")]
    assert main(applied) == 0
    assert f"plaintext_rows={stored} sealed_rows={stored}" in capsys.readouterr().out
    assert all(p.startswith(SEALED_PAYLOAD_PREFIX) for p in _therapy_payloads(database))
