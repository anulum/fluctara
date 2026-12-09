# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sealing of stored plaintext PHI rows
"""Therapy and fNIRS rows are sealed at rest, and stored plaintext rows can be sealed.

Rows are written through the stores' public methods on a real SQLite file. The one
damaged payload, and the one concurrent rewrite, are injected at the table, the way a
damaged file or another worker would produce them.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db import field_seal
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import SEALED_PAYLOAD_PREFIX
from fluctara.db.models import Base, GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.db.phi_reseal import (
    ResealRefused,
    engine_seal_policies,
    reseal_plaintext_rows,
    sealed_engine_names,
    sealed_engines_from,
)
from fluctara.fnirs.suite import FNIRSSuite
from fluctara.therapy.suite import TherapySuite

KEY_ENV = "FLUCTARA_PHI_ENCRYPTION_KEY"
KEY = "phi-reseal-test-key-0123456789abcdef"
NOTE = "a private worry about my sister"


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    """A file-backed application database with no PHI key and production mode off."""
    monkeypatch.delenv(KEY_ENV, raising=False)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    engine = create_engine(sqlite_url_for_path(tmp_path / "app.db"))
    Base.metadata.create_all(engine)
    try:
        yield sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        engine.dispose()


def _payloads(factory: sessionmaker[Session], *engines: str) -> list[str]:
    with factory() as db:
        rows = db.query(GenericStore).filter(GenericStore.engine.in_(engines))
        return [row.data_json for row in rows.order_by(GenericStore.id)]


def _updated_at(factory: sessionmaker[Session]) -> list[Any]:
    with factory() as db:
        rows = db.query(GenericStore).filter(GenericStore.engine.in_(("therapy", "fnirs")))
        return [row.updated_at for row in rows.order_by(GenericStore.id)]


def _seed(factory: sessionmaker[Session]) -> str:
    """One therapy session with a message and one fNIRS recording, by the stores' methods."""
    with factory() as db:
        therapy = TherapySuite(db)
        session = therapy.start_session("owner-a", "cbt")
        therapy.process_message(session["id"], NOTE, "owner-a")
        FNIRSSuite(db).start_session("owner-a", "mendi")
        return str(session["id"])


def test_every_engine_declares_one_policy_and_the_phi_engines_seal() -> None:
    """No engine is shared by sealing and plaintext classes; therapy and fNIRS seal."""
    policies = engine_seal_policies()
    assert all(len(values) == 1 for values in policies.values())
    sealed = sealed_engine_names()
    assert {"therapy", "fnirs"} <= set(sealed)
    assert policies["gamification"] == frozenset({False})
    assert "gamification" not in sealed


def test_therapy_and_fnirs_rows_are_sealed_when_the_key_is_set(
    database: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a key, every therapy and fNIRS row is ciphertext and still reads back."""
    monkeypatch.setenv(KEY_ENV, KEY)
    session_id = _seed(database)
    payloads = _payloads(database, "therapy", "fnirs")
    assert payloads and all(p.startswith(SEALED_PAYLOAD_PREFIX) for p in payloads)
    assert not any("sister" in p for p in payloads)
    with database() as db:
        messages = TherapySuite(db).get_session(session_id, "owner-a")["messages"]
    assert any(message["content"] == NOTE for message in messages)


def test_the_pass_counts_then_seals_rows_stored_before_the_key(
    database: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dry run changes nothing; applying seals every row once; reads keep working."""
    session_id = _seed(database)
    before = _payloads(database, "therapy", "fnirs")
    assert before and not any(p.startswith(SEALED_PAYLOAD_PREFIX) for p in before)
    stamps = _updated_at(database)
    monkeypatch.setenv(KEY_ENV, KEY)
    engines = sealed_engine_names()

    with database() as db:
        dry = reseal_plaintext_rows(db, engines)
    assert (dry.applied, dry.plaintext_rows, dry.sealed_rows) == (False, len(before), 0)
    assert _payloads(database, "therapy", "fnirs") == before

    with database() as db:
        applied = reseal_plaintext_rows(db, engines, apply=True, batch_size=1)
    assert (applied.plaintext_rows, applied.sealed_rows) == (len(before), len(before))
    assert applied.to_json() == {
        "schema": "fluctara.phi-reseal-report.v1",
        "engines": list(engines),
        "plaintext_rows": len(before),
        "sealed_rows": len(before),
        "applied": True,
    }
    after = _payloads(database, "therapy", "fnirs")
    assert all(p.startswith(SEALED_PAYLOAD_PREFIX) for p in after)
    assert _updated_at(database) == stamps
    assert not any("sister" in p for p in after)
    with database() as db:
        messages = TherapySuite(db).get_session(session_id, "owner-a")["messages"]
        assert any(message["content"] == NOTE for message in messages)
        again = reseal_plaintext_rows(db, engines, apply=True)
    assert (again.plaintext_rows, again.sealed_rows) == (0, 0)


def test_a_row_rewritten_during_the_pass_keeps_the_new_payload(
    database: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The compare-and-set update leaves a row that changed after it was read."""
    _seed(database)
    total = len(_payloads(database, "therapy", "fnirs"))
    monkeypatch.setenv(KEY_ENV, KEY)
    rewritten = field_seal.seal(json.dumps({"rewritten": True}))
    bind = database.kw["bind"]
    touched: list[int] = []

    def rewrite_first_row(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        if statement.startswith("UPDATE generic_store") and not touched:
            touched.append(int(parameters[1]))
            cursor.execute(
                "UPDATE generic_store SET data_json = ? WHERE id = ?", (rewritten, parameters[1])
            )

    event.listen(bind, "before_cursor_execute", rewrite_first_row)
    try:
        with database() as db:
            report = reseal_plaintext_rows(db, ("therapy", "fnirs"), apply=True)
    finally:
        event.remove(bind, "before_cursor_execute", rewrite_first_row)
    assert (report.plaintext_rows, report.sealed_rows) == (total, total - 1)
    with database() as db:
        row = db.get(GenericStore, touched[0])
        assert row is not None and row.data_json == rewritten


def test_a_damaged_plaintext_row_stops_the_pass_before_its_batch_commits(
    database: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A payload that is not JSON is never sealed, and its batch is not committed."""
    _seed(database)
    with database() as db:
        db.add(
            GenericStore(
                engine="therapy",
                entity_type="session",
                entity_id="damaged",
                user_id="owner-a",
                data_json="{not json",
            )
        )
        db.commit()
    monkeypatch.setenv(KEY_ENV, KEY)
    with database() as db:
        with pytest.raises(json.JSONDecodeError):
            reseal_plaintext_rows(db, ("therapy",), apply=True)
        db.rollback()
    assert not any(p.startswith(SEALED_PAYLOAD_PREFIX) for p in _payloads(database, "therapy"))


def test_the_pass_refuses_what_would_break_or_skip_a_store(
    database: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bad batch size, an engine that does not seal, and applying without a key."""
    with database() as db:
        with pytest.raises(ResealRefused, match="batch_size"):
            reseal_plaintext_rows(db, ("therapy",), batch_size=0)
        with pytest.raises(ResealRefused, match="gamification"):
            reseal_plaintext_rows(db, ("therapy", "gamification"))
        with pytest.raises(ResealRefused, match=KEY_ENV):
            reseal_plaintext_rows(db, ("therapy",), apply=True)


class _EngineOutsideThePackage(PersistentEngineMixin):
    """A store defined outside the package, as a test or plug-in would define one."""

    _engine_name = "engine_outside_the_package"
    _seal_at_rest = True


def test_a_caller_naming_an_engine_twice_gets_it_counted_and_reported_once(
    database: sessionmaker[Session],
) -> None:
    """Duplicate engine names change neither the counts nor the report's engine list."""
    _seed(database)
    stored = len(_payloads(database, "therapy", "fnirs"))
    with database() as db:
        report = reseal_plaintext_rows(db, ("therapy", "fnirs", "therapy"))
    assert report.engines == ("fnirs", "therapy")
    assert report.plaintext_rows == stored


def test_engines_outside_the_package_are_not_counted() -> None:
    """Only the package's own stores define which engines the pass may seal."""
    assert _EngineOutsideThePackage.__subclasses__() == []
    assert "engine_outside_the_package" not in engine_seal_policies()


def test_an_engine_with_mixed_policies_is_refused_by_name() -> None:
    """A mixed engine stops the pass; uniform engines are split into sealing and not."""
    uniform = {"sealed": frozenset({True}), "plain": frozenset({False})}
    assert sealed_engines_from(uniform) == ("sealed",)
    with pytest.raises(ResealRefused, match="shared_engine"):
        sealed_engines_from({**uniform, "shared_engine": frozenset({True, False})})
