# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatic persistent write admission
"""Actual store admission prevents memory success and replacement by invalid controls."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.cymatics.store import CymaticsWorkspaceStore, CymaticsWorkspaceUnavailable
from fluctara.cymatics.workspace import CymaticsWorkspacePreferences
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base


def test_mandatory_sql_and_readmission_before_atomic_write(tmp_path: Path) -> None:
    """A bypassed invalid model cannot destroy previously committed admitted controls."""
    with pytest.raises(CymaticsWorkspaceUnavailable):
        CymaticsWorkspaceStore(cast(Session, None))
    engine = create_engine(sqlite_url_for_path(tmp_path / "workspace.db"))
    Base.metadata.create_all(engine)
    controls = CymaticsWorkspacePreferences.model_validate(
        {
            "schema_version": "fluctara.cymatics-workspace.v1",
            "image": {
                "schema_version": "fluctara.cymatics-image.v1",
                "study": {"kind": "chladni", "resolution": 9},
            },
        }
    )
    with Session(engine) as db:
        store = CymaticsWorkspaceStore(db)
        store.save("alice", controls)
        invalid = controls.model_copy(
            update={"image": controls.image.model_copy(update={"width": 1025})}
        )
        with pytest.raises(ValidationError):
            store.save("alice", invalid)
        assert store.get("alice") == controls
        changed = controls.model_copy(
            update={"image": controls.image.model_copy(update={"height": 17})}
        )
        assert store.save("alice", changed).image.height == 17
        assert store.get("alice") == changed
    engine.dispose()
