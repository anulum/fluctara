# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Complete actual reported journal lifecycle and rights
"""Qualify all recording operations, sealed owner custody and actual data erasure."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET
from tests.integration.test_sleep_observation_runtime import (
    sleep_app as sleep_app,
)
from tests.integration.test_sleep_observation_runtime import (
    sleep_database as sleep_database,
)
from tests.integration.test_sleep_observation_runtime import (
    sleep_runtime as sleep_runtime,
)


def test_complete_reported_journal_and_actual_account_rights(
    sleep_runtime: TestClient,
    sleep_database: sessionmaker[Session],
    grant_biometrics: Callable[[str], None],
) -> None:
    """Exercise every real operation, second-owner isolation and sealed SQL export/erase."""
    grant_biometrics("other-sleep-user")
    client = sleep_runtime
    base = "/api/v1/sleep"
    assert client.get(f"{base}/sessions?limit=100").json() == {"sessions": []}
    assert client.get(f"{base}/dreams?limit=100").json() == {"sessions": []}
    assert client.get(f"{base}/circadian").json() is None
    assert client.get(f"{base}/stages").json()["physiological_measurement"] is False
    created = client.post(f"{base}/sessions/start?target_stage=n3").json()
    sid = created["session_id"]
    stage = client.post(
        f"{base}/sessions/{sid}/stage", json={"stage": "n3", "duration_min": 12.5}
    ).json()
    assert stage["total_deep_min"] == 12.5 and stage["sleep_score"] is None
    assert client.get(f"{base}/sessions/{sid}").json()["stages_history"] == stage["stages_history"]
    closed = client.post(f"{base}/sessions/{sid}/stop").json()
    assert client.post(f"{base}/sessions/{sid}/stop").json() == closed
    dream = client.post(f"{base}/dreams/start?protocol=dream_recall").json()
    did = dream["session_id"]
    cue = client.post(f"{base}/dreams/{did}/cue").json()
    assert cue["output_emitted"] is False and cue["cue_requests"] == 1
    assert cue["cues_sent"] == 0
    report = client.post(
        f"{base}/dreams/{did}/stop", json={"dream_report": "A private lake. 🌙"}
    ).json()
    assert report["dream_report"] == "A private lake. 🌙" and report["ended_at"] is not None
    declared = {"chronotype": "evening", "wake_time": "08:30", "sleep_time": "00:30"}
    profile = client.post(f"{base}/circadian/profile", json=declared).json()
    assert client.get(f"{base}/circadian").json() == profile
    assert client.get(f"{base}/circadian/recommend?hour=0").json()["hour"] == 0
    client.headers["Authorization"] = f"Bearer {create_token('other-sleep-user', _AUTH_SECRET)}"
    assert client.get(f"{base}/sessions/{sid}").status_code == 404
    assert client.post(f"{base}/dreams/{did}/cue").status_code == 404
    assert client.get(f"{base}/sessions?limit=100").json() == {"sessions": []}
    assert client.get(f"{base}/dreams?limit=100").json() == {"sessions": []}
    assert client.get(f"{base}/circadian").json() is None
    other = client.post(f"{base}/sessions/start").json()
    with sleep_database() as db:
        rows = db.scalars(select(GenericStore).where(GenericStore.user_id == "sleep-owner")).all()
        assert len(rows) == 3
        assert all("A private lake" not in row.data_json for row in rows)
        adapter = GenericStoreRightsAdapter(db)
        exported = adapter.process(RightsOperation.PORTABILITY, "sleep-owner", "journal-export")
        assert exported.record_count == 3
        assert isinstance(exported.artifact, list)
        exported_dream = next(
            row for row in exported.artifact if row["entity_type"] == "dream_session"
        )
        assert exported_dream["data"]["dream_report"] == "A private lake. 🌙"
        assert exported_dream["data"]["output_emitted"] is False
        erased = adapter.process(RightsOperation.ERASURE, "sleep-owner", "journal-erase")
        assert erased.record_count == 3
    client.headers["Authorization"] = f"Bearer {create_token('sleep-owner', _AUTH_SECRET)}"
    assert client.get(f"{base}/sessions?limit=100").json() == {"sessions": []}
    assert client.get(f"{base}/dreams?limit=100").json() == {"sessions": []}
    assert client.get(f"{base}/circadian").json() is None
    client.headers["Authorization"] = f"Bearer {create_token('other-sleep-user', _AUTH_SECRET)}"
    assert client.get(f"{base}/sessions/{other['session_id']}").json() == other
