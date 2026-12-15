# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometric consent for voice analysis and the Lazarus WebSocket tests
"""Verify biometric consent, input bounds and forgetting for voice analysis and Lazarus."""

from __future__ import annotations

import struct
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.coherencehealing.persistence import (
    LazarusSessionStore,
    PersistedHealingSessions,
)
from fluctara.coherencehealing.simulator import reset_shared_engine, shared_engine
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
)
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.privacy.biometric_retention import forget_biometric_data
from fluctara.privacy.registry import notice_version_for
from fluctara.server import create_app
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED, biometric_choice_required_frame


@pytest.fixture
def orm_db(tmp_path: Path) -> Iterator[Session]:
    """Provide an isolated SQLAlchemy SQLite session with all ORM tables created."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "orm.db"))
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        yield session
    engine.dispose()


def test_voice_analysis_and_lazarus_ws_enforce_biometric_consent_bounds_and_forgetting(
    tmp_path: Path,
    orm_db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Voice analysis and /ws/lazarus gate biometric consent, bound inputs, and forget cleanly."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_user_store()
    reset_rights_store()
    reset_shared_engine()
    try:
        app = create_app()
        client = TestClient(app, base_url="https://localhost")
        user = get_user_store().create_user("bio@example.test", "Bio", "password-1234")
        token = create_token(user.id, get_auth_secret(), token_type="access")
        headers = {"Authorization": f"Bearer {token}"}
        pcm = struct.pack("<256h", *([0] * 256))

        # 1. /api/v3/ai-voice/analyze-voice refuses without PUR-BIOMETRIC grant.
        denied = client.post(
            "/api/v3/ai-voice/analyze-voice?analysis_type=stress",
            content=pcm,
            headers={**headers, "Content-Type": "application/octet-stream"},
        )
        assert denied.status_code == 403

        # 2. /ws/lazarus/{id} validates dt and biometric_coherence bounds and enforces consent.
        with client.websocket_connect(f"/ws/lazarus/test?token={token}") as ws:
            ws.send_json({"action": "start", "target": "stress_reduction"})
            started = ws.receive_json()
            assert started["type"] == "started"

            ws.send_json({"action": "update", "dt": -1.0, "biometric_coherence": 0.5})
            assert ws.receive_json()["type"] == "error"

            ws.send_json({"action": "update", "dt": 999.0, "biometric_coherence": 0.5})
            assert ws.receive_json()["type"] == "error"

            ws.send_json({"action": "update", "dt": 0.1, "biometric_coherence": 2.5})
            assert ws.receive_json()["type"] == "error"

            ws.send_json({"action": "update", "dt": True, "biometric_coherence": 0.5})
            assert ws.receive_json()["type"] == "error"

            # Valid numeric bounds without PUR-BIOMETRIC grant return BIOMETRIC_CHOICE_REQUIRED.
            ws.send_json({"action": "update", "dt": 0.1, "biometric_coherence": 0.7})
            assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED

        # 3. Grant PUR-BIOMETRIC -> both voice analysis and /ws/lazarus update succeed.
        grant = client.post(
            "/api/v1/privacy/consent",
            json={
                "purpose": "PUR-BIOMETRIC",
                "granted": True,
                "notice_version": notice_version_for("PUR-BIOMETRIC"),
                "policy_region": "ch",
                "source": "user.explicit_choice",
            },
            headers=headers,
        )
        assert grant.status_code == 200
        allowed_voice = client.post(
            "/api/v3/ai-voice/analyze-voice?analysis_type=stress",
            content=pcm,
            headers={**headers, "Content-Type": "application/octet-stream"},
        )
        assert allowed_voice.status_code == 200

        with client.websocket_connect(f"/ws/lazarus/test?token={token}") as ws:
            ws.send_json({"action": "update", "dt": 0.1, "biometric_coherence": 0.7})
            state = ws.receive_json()
            assert state["type"] == "state"

        # 3b. Withdraw PUR-BIOMETRIC -> /ws/lazarus update reports ``withdrawn``.
        withdrawn = client.post(
            "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC",
            headers=headers,
        )
        assert withdrawn.status_code == 200
        assert withdrawn.json() == {"withdrawn": True}
        with client.websocket_connect(f"/ws/lazarus/test?token={token}") as ws:
            ws.send_json({"action": "update", "dt": 0.1, "biometric_coherence": 0.7})
            refused_after = ws.receive_json()
            assert refused_after == biometric_choice_required_frame("withdrawn")
            assert refused_after["reason"] == "withdrawn"

        # 4. coherencehealing forgetter removes both persisted DB row and live in-memory session.
        svc = PersistedHealingSessions(shared_engine(), orm_db)
        svc.start("stress_reduction", user.id)
        svc.update(0.1, 0.8, user.id)
        assert LazarusSessionStore(orm_db).load(user.id) is not None
        assert shared_engine().session_of(user.id) is not None

        removed = forget_biometric_data(user.id, orm_db)
        forgetter_key = "fluctara.coherencehealing.persistence:forget_coherence_healing_biometrics"
        assert removed[forgetter_key] == 2
        assert LazarusSessionStore(orm_db).load(user.id) is None
        assert shared_engine().session_of(user.id) is None
    finally:
        reset_shared_engine()
        reset_rights_store()
        reset_user_store()
