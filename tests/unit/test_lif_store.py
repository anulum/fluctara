# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Single-neuron preference persistence behaviour
"""Exercise real SQL restart, atomic replacement, owner scope and privacy rights."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.api.v1.lif_contracts import LIFEntrainmentRequest, LIFWorkspacePreferences
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.lif_store import LIFWorkspaceStore, LIFWorkspaceUnavailable
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation


def test_restart_replacement_owner_scope_and_privacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A committed maximum seed survives restart, export and owner-only erasure."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "lif-workspace-disposable-test-key")
    url = sqlite_url_for_path(tmp_path / "preferences.db")
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    prefs = LIFWorkspacePreferences(
        simulation=LIFEntrainmentRequest(entrainment_freq_hz=10.0, seed=2**64 - 1)
    )
    with Session(engine) as db:
        store = LIFWorkspaceStore(db)
        assert store.get("alice") is None
        assert store.save("alice", prefs) == prefs
        assert store.save("alice", prefs.model_copy(update={"steps": 5})).steps == 5
        assert store.get("bob") is None
        assert store.delete("bob") is False
        row = db.execute(select(GenericStore)).scalar_one()
        assert row.user_id == "alice" and row.data_json.startswith("phi1:")
    engine.dispose()
    restarted = create_engine(url)
    with Session(restarted) as db:
        store = LIFWorkspaceStore(db)
        loaded = store.get("alice")
        assert loaded is not None
        assert loaded.simulation.seed == 2**64 - 1 and loaded.steps == 5
        store.save("bob", prefs)
        rights = GenericStoreRightsAdapter(db)
        exported = rights.process(RightsOperation.PORTABILITY, "alice", "export-lif")
        assert exported.record_count == 1
        artifact = cast(list[dict[str, object]], exported.artifact)
        data = cast(dict[str, object], artifact[0]["data"])
        assert cast(dict[str, object], data["simulation"])["seed"] == 2**64 - 1
        rights.process(RightsOperation.ERASURE, "alice", "erase-lif")
        assert store.get("alice") is None
        assert store.get("bob") == prefs
        assert store.delete("bob") is True
        assert store.delete("bob") is False
    restarted.dispose()


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        "null",
        "{}",
        '"text"',
        '{"schema_version":"obsolete"}',
        json.dumps({"schema_version": "fluctara.lif.workspace.v1", "simulation": {"seed": "1"}}),
        "phi1:invalid",
    ],
)
def test_corrupt_stored_document_is_unavailable(tmp_path: Path, raw: str) -> None:
    """Corrupt JSON, stale schemas and broken seals cannot become absent/default settings."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "corrupt.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(
            GenericStore(
                engine="lif_workspace",
                entity_type="preferences",
                entity_id="alice",
                user_id="alice",
                data_json=raw,
            )
        )
        db.commit()
        store = LIFWorkspaceStore(db)
        assert store.get("bob") is None
        with pytest.raises(LIFWorkspaceUnavailable):
            store.get("alice")
        assert store.delete("alice") is True
        assert store.get("alice") is None
    engine.dispose()


def test_no_memory_success_and_readmission_before_write(tmp_path: Path) -> None:
    """Mandatory SQL and re-admission reject an invalid document without replacing a row."""
    with pytest.raises(LIFWorkspaceUnavailable):
        LIFWorkspaceStore(cast(Session, None))
    engine = create_engine(sqlite_url_for_path(tmp_path / "admission.db"))
    Base.metadata.create_all(engine)
    prefs = LIFWorkspacePreferences(simulation=LIFEntrainmentRequest(entrainment_freq_hz=10.0))
    with Session(engine) as db:
        store = LIFWorkspaceStore(db)
        store.save("alice", prefs)
        invalid = prefs.model_copy(update={"min_freq": 50.0, "max_freq": 1.0})
        with pytest.raises(ValueError):
            store.save("alice", invalid)
        assert store.get("alice") == prefs
    engine.dispose()
