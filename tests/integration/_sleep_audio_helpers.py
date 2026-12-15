# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared integration test fixtures for sleep audio and TMR suites

"""Shared TestClient and biometric-choice helpers for sleep audio and TMR integration tests."""

from __future__ import annotations

import base64
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.api.v1.sleep import router as sleep_router
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.privacy.registry import notice_version_for


def _sleep_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    user_holder: dict[str, str],
    seal_key: bool = False,
) -> tuple[TestClient, sessionmaker[Session], Any]:
    """Create a real FastAPI TestClient wired to SQLite, sleep router, and optional PHI seal."""
    if seal_key:
        raw_key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", raw_key)
    else:
        monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    db_file = tmp_path / "sleep_tmr.db"
    engine = create_engine(
        sqlite_url_for_path(db_file),
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    app = FastAPI()
    app.include_router(sleep_router)

    def _override_db() -> Iterator[Session]:
        """Yield one isolated SQLAlchemy session per HTTP request."""
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user_id] = lambda: user_holder["user_id"]
    return TestClient(app), factory, engine


def _grant_biometric_choice(user_id: str, granted: bool) -> None:
    """Persist an explicit PUR-BIOMETRIC choice in the active RightsJobStore."""
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=granted,
        decision_code="user_granted" if granted else "user_withdrawn",
        decision_source="user.explicit_choice",
    )
