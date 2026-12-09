# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Hub Partner Key Migration
"""``fluctara ops partner-keys-migrate`` on a file-backed application database.

Seeds partner rows exactly as the earlier scheme stored them (plaintext key on the
row, SHA-256 index entity), then drives the operator command: a dry run only
counts, bounded applies convert, every key keeps validating, and neither the
receipt nor the printed line ever carries a key.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.cli import main
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.hub.integrations import IntegrationHub

KEYS = [f"fluc_{i:032x}" for i in range(3)]


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    """A file-backed application database the CLI resolves through ``FLUCTARA_DB_URL``."""
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "partner-key-migration-test-secret")
    monkeypatch.delenv("FLUCTARA_AUTH_SECRET_PREVIOUS", raising=False)
    url = sqlite_url_for_path(tmp_path / "app.db")
    monkeypatch.setenv("FLUCTARA_DB_URL", url)
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    try:
        yield sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        engine.dispose()


def _seed(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        hub = IntegrationHub(db=db)
        for i, key in enumerate(KEYS):
            pid = f"legacy{i:05d}"
            hub._store(
                "partner",
                pid,
                {
                    "partner_id": pid,
                    "name": f"Old {i}",
                    "tier": "basic",
                    "api_key": key,
                    "contact_email": "",
                    "rate_limit": 1000,
                    "active": True,
                    "created_at": "2026-11-01T00:00:00+00:00",
                    "webhooks": [],
                },
            )
            hub._store("api_key", hashlib.sha256(key.encode()).hexdigest(), {"partner_id": pid})


def _stored(factory: sessionmaker[Session]) -> str:
    with factory() as db:
        rows = db.query(GenericStore).filter(GenericStore.engine == "hub").all()
        return " ".join(f"{row.entity_id} {row.data_json}" for row in rows)


def test_the_operator_command_counts_then_converts_in_batches(
    database: sessionmaker[Session], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _seed(database)
    assert all(key in _stored(database) for key in KEYS)

    assert main(["ops", "partner-keys-migrate", "--receipt", str(tmp_path / "dry.json")]) == 0
    out = capsys.readouterr().out
    assert "(dry run): plaintext_rows=3 converted=0 remaining=3" in out
    dry = json.loads((tmp_path / "dry.json").read_text("utf-8"))
    assert dry == {
        "applied": False,
        "partners_scanned": 3,
        "plaintext_rows": 3,
        "converted": 0,
        "remaining": 3,
    }
    assert all(key in _stored(database) for key in KEYS)

    first = ["ops", "partner-keys-migrate", "--apply", "--batch-size", "2"]
    assert main([*first, "--receipt", str(tmp_path / "first.json")]) == 0
    assert "(applied): plaintext_rows=3 converted=2 remaining=1" in capsys.readouterr().out
    assert main([*first, "--receipt", str(tmp_path / "second.json")]) == 0
    printed = capsys.readouterr().out
    assert "(applied): plaintext_rows=1 converted=1 remaining=0" in printed

    stored = _stored(database)
    receipts = "".join(p.read_text("utf-8") for p in tmp_path.glob("*.json"))
    for key in KEYS:
        assert key not in stored
        assert key not in receipts and key not in out and key not in printed
    with database() as db:
        hub = IntegrationHub(db=db)
        assert all(hub.validate_api_key(key) is not None for key in KEYS)
