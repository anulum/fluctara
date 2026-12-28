# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real sleep observation contract regressions
"""Exercise mounted sleep recording routes against actual isolated SQLite."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

BASE = "/api/v1/sleep"


@pytest.fixture(scope="module")
def sleep_app() -> FastAPI:
    """Build the actual mounted application once for this owner suite."""
    return create_app()


@pytest.fixture
def sleep_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    """Create an actual sealed SQL runtime, with no production or shared fixture DB."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "sleep-observation-disposable-fixture-key")
    url = os.environ.get(
        "FLUCTARA_SLEEP_TEST_DB_URL", sqlite_url_for_path(tmp_path / "sleep.sqlite")
    )
    if url.startswith("postgresql"):
        assert (make_url(url).database or "").startswith("sleep_observation_"), (
            "Owned test DB required"
        )
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    if url.startswith("postgresql"):
        Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def sleep_runtime(
    sleep_app: FastAPI,
    sleep_database: sessionmaker[Session],
    grant_biometrics: Callable[[str], None],
) -> Iterator[TestClient]:
    """Give each workflow actual request SQL sessions and an authenticated caller."""

    def database() -> Iterator[Session]:
        """Provide request-scoped real SQL sessions."""
        with sleep_database() as db:
            yield db

    grant_biometrics("sleep-owner")
    sleep_app.dependency_overrides[get_db] = database
    with TestClient(sleep_app, raise_server_exceptions=False) as client:
        client.headers["Authorization"] = f"Bearer {create_token('sleep-owner', _AUTH_SECRET)}"
        yield client
    sleep_app.dependency_overrides.pop(get_db)


def test_reported_minutes_do_not_create_a_sleep_measurement(sleep_runtime: TestClient) -> None:
    """A genuine posted stage record cannot become a measured quality score."""
    client = sleep_runtime
    started = client.post(f"{BASE}/sessions/start").json()
    sid = started["session_id"]
    assert (
        client.post(
            f"{BASE}/sessions/{sid}/stage", json={"stage": "n3", "duration_min": 30}
        ).status_code
        == 200
    )
    ended = client.post(f"{BASE}/sessions/{sid}/stop").json()
    assert ended["sleep_score"] is None
    assert ended["measurement_source"] == "user_report"
    assert ended["total_deep_min"] == 30


def test_clock_preferences_do_not_fabricate_hormones(sleep_runtime: TestClient) -> None:
    """Stored HH:MM preferences supply no melatonin or light measurement."""
    client = sleep_runtime
    response = client.post(
        f"{BASE}/circadian/profile", json={"wake_time": "07:45", "sleep_time": "23:15"}
    )
    assert response.status_code == 200
    profile = response.json()
    assert profile["melatonin_onset_est"] is None
    assert profile["light_exposure_min"] is None
    assert profile["measurement_source"] == "user_report"
    assert client.get(f"{BASE}/circadian").json() == profile


def test_cue_request_is_not_emitted_output(sleep_runtime: TestClient) -> None:
    """Actual cue intent recording must identify the absent output transport."""
    client = sleep_runtime
    sid = client.post(f"{BASE}/dreams/start").json()["session_id"]
    cue = client.post(f"{BASE}/dreams/{sid}/cue").json()
    assert cue["output_emitted"] is False
    assert cue["cues_sent"] == 0
    assert cue["cue_requests"] == 1
    assert client.get(f"{BASE}/dreams").json()["sessions"][0]["rem_detected"] is None


def test_suggestion_read_does_not_create_a_profile(sleep_runtime: TestClient) -> None:
    """Default editorial suggestion inputs remain ephemeral on a GET."""
    client = sleep_runtime
    assert client.get(f"{BASE}/circadian").json() is None
    response = client.get(f"{BASE}/circadian/recommend", params={"hour": 0})
    assert response.status_code == 200
    assert response.json()["hour"] == 0
    assert client.get(f"{BASE}/circadian").json() is None


def test_report_lifecycle_freezes_completion_and_cue_requests(sleep_runtime: TestClient) -> None:
    """Completed records keep timestamps/narratives and reject additional reports."""
    client = sleep_runtime
    sid = client.post(f"{BASE}/sessions/start").json()["session_id"]
    update = client.post(f"{BASE}/sessions/{sid}/stage", json={"stage": "rem", "duration_min": 0})
    assert update.status_code == 200
    assert update.json()["total_rem_min"] == 0
    assert update.json()["frequency_source"] == "editorial_catalogue"
    ended = client.post(f"{BASE}/sessions/{sid}/stop").json()
    assert client.post(f"{BASE}/sessions/{sid}/stop").json() == ended
    late_stage = client.post(
        f"{BASE}/sessions/{sid}/stage", json={"stage": "n3", "duration_min": 10}
    )
    assert (late_stage.status_code, late_stage.json()) == (
        409,
        {"detail": "Record has already ended"},
    )
    assert client.get(f"{BASE}/sessions/{sid}").json() == ended
    did = client.post(f"{BASE}/dreams/start", params={"protocol": "dream_recall"}).json()[
        "session_id"
    ]
    report = {"dream_report": "Remembered a lake. This is my report."}
    frozen = client.post(f"{BASE}/dreams/{did}/stop", json=report).json()
    assert client.post(f"{BASE}/dreams/{did}/stop", json=report).json() == frozen
    late_cue = client.post(f"{BASE}/dreams/{did}/cue")
    assert (late_cue.status_code, late_cue.json()) == (409, {"detail": "Record has already ended"})
    rewritten = client.post(f"{BASE}/dreams/{did}/stop", json={"dream_report": "changed"})
    assert (rewritten.status_code, rewritten.json()) == (
        409,
        {"detail": "Completed dream report is already frozen"},
    )
    assert client.get(f"{BASE}/dreams").json()["sessions"] == [frozen]


@pytest.mark.parametrize(
    "body",
    [
        {"stage": "invented"},
        {"stage": "n3", "duration_min": -1},
        {"stage": "rem", "duration_min": 1441},
        {"stage": "n1", "duration_min": "NaN"},
        {"stage": "n3", "user_id": "someone-else"},
    ],
)
def test_invalid_stage_report_preserves_prior_state(
    sleep_runtime: TestClient, body: dict[str, object]
) -> None:
    """Malformed declarations return422 before touching an existing valid record."""
    client = sleep_runtime
    before = client.post(f"{BASE}/sessions/start").json()
    sid = before["session_id"]
    assert client.post(f"{BASE}/sessions/{sid}/stage", json=body).status_code == 422
    assert client.get(f"{BASE}/sessions/{sid}").json() == before


@pytest.mark.parametrize(
    "body",
    [
        {"wake_time": "24:00"},
        {"sleep_time": "07:60"},
        {"chronotype": "unsupported"},
        {"wake_time": "07:00", "sleep_time": "07:00"},
        {"user_id": "foreign"},
    ],
)
def test_invalid_preferences_do_not_replace_an_owned_profile(
    sleep_runtime: TestClient, body: dict[str, str]
) -> None:
    """Bad clocks, equal times and unknown fields preserve previously stored preferences."""
    client = sleep_runtime
    prior = client.post(
        f"{BASE}/circadian/profile", json={"wake_time": "22:30", "sleep_time": "07:15"}
    ).json()
    assert client.post(f"{BASE}/circadian/profile", json=body).status_code == 422
    assert client.get(f"{BASE}/circadian").json() == prior


def test_bounded_routes_and_owner_isolation(
    sleep_runtime: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Actual authentication/limits reject malformed and foreign operations."""
    client = sleep_runtime
    sid = client.post(f"{BASE}/sessions/start").json()["session_id"]
    did = client.post(f"{BASE}/dreams/start").json()["session_id"]
    for path, enum_params in [
        ("sessions/start", {"target_stage": "unknown"}),
        ("dreams/start", {"protocol": "unknown"}),
    ]:
        assert client.post(f"{BASE}/{path}", params=enum_params).status_code == 422
    for path, bound_params in [
        ("sessions", {"limit": 0}),
        ("dreams", {"limit": 101}),
        ("circadian/recommend", {"hour": -1}),
        ("circadian/recommend", {"hour": 24}),
    ]:
        assert client.get(f"{BASE}/{path}", params=bound_params).status_code == 422
    assert (
        client.post(f"{BASE}/dreams/{did}/stop", json={"dream_report": "a" * 8001}).status_code
        == 422
    )
    grant_biometrics("foreign-owner")
    client.headers["Authorization"] = f"Bearer {create_token('foreign-owner', _AUTH_SECRET)}"
    assert client.get(f"{BASE}/sessions/{sid}").status_code == 404
    assert client.post(f"{BASE}/sessions/{sid}/stage", json={"stage": "rem"}).status_code == 404
    assert client.post(f"{BASE}/sessions/{sid}/stop").status_code == 404
    assert client.post(f"{BASE}/dreams/{did}/cue").status_code == 404
    assert client.post(f"{BASE}/dreams/{did}/stop", json={}).status_code == 404
    assert client.get(f"{BASE}/sessions").json() == {"sessions": []}
    assert client.get(f"{BASE}/dreams").json() == {"sessions": []}
    client.headers.pop("Authorization")
    assert client.get(f"{BASE}/stages").status_code == 401


def test_real_legacy_sql_rows_read_without_rewriting_measurements(
    sleep_runtime: TestClient,
    sleep_database: sessionmaker[Session],
) -> None:
    """All historical record kinds keep exact raw bytes and unknown field/source values."""
    client = sleep_runtime
    originals: dict[str, dict[str, Any]] = {
        "sleep_session": {
            "session_id": "historical",
            "sleep_score": 100,
            "total_deep_min": 30,
            "stages_history": [],
            "opaque": {"retain": [1]},
        },
        "circadian_profile": {
            "user_id": "sleep-owner",
            "wake_time": "07:45",
            "sleep_time": "23:15",
            "melatonin_onset_est": "21:30",
            "light_exposure_min": 45,
            "opaque": {"retain": [2]},
        },
        "dream_session": {
            "session_id": "historical-dream",
            "protocol": "dream_recall",
            "target_frequency": 5.0,
            "rem_detected": True,
            "lucidity_cues_sent": 5,
            "opaque": {"retain": [3]},
        },
    }
    with sleep_database() as db:
        for kind, data in originals.items():
            entity_id = "sleep-owner" if kind == "circadian_profile" else str(data["session_id"])
            db.add(
                GenericStore(
                    engine="sleep",
                    entity_type=kind,
                    entity_id=entity_id,
                    user_id="sleep-owner",
                    data_json=json.dumps(data),
                )
            )
        db.commit()
    session = client.get(f"{BASE}/sessions/historical").json()
    profile = client.get(f"{BASE}/circadian").json()
    dream = client.get(f"{BASE}/dreams").json()["sessions"][0]
    for kind, projected in [
        ("sleep_session", session),
        ("circadian_profile", profile),
        ("dream_session", dream),
    ]:
        assert projected["measurement_source"] == "legacy_unknown"
        assert projected["opaque"] == originals[kind]["opaque"]
    assert session["sleep_score"] is None
    assert profile["melatonin_onset_est"] is None and profile["light_exposure_min"] is None
    assert dream["rem_detected"] is None and dream["lucidity_cues_sent"] == 0
    assert client.get(f"{BASE}/circadian/recommend").json()["profile_source"] == "legacy_unknown"
    with sleep_database() as db:
        rows = db.scalars(select(GenericStore).where(GenericStore.engine == "sleep")).all()
        assert {row.entity_type: row.data_json for row in rows} == {
            kind: json.dumps(data) for kind, data in originals.items()
        }
    updated = client.post(
        f"{BASE}/circadian/profile", json={"wake_time": "08:00", "sleep_time": "23:30"}
    ).json()
    assert updated["measurement_source"] == "user_report"
    assert updated["melatonin_onset_est"] is None
    from fluctara.db.field_seal import unseal

    with sleep_database() as db:
        row = db.scalars(
            select(GenericStore).where(GenericStore.entity_type == "circadian_profile")
        ).one()
        raw_profile = json.loads(unseal(row.data_json))
        assert raw_profile["melatonin_onset_est"] == "21:30"
        assert raw_profile["light_exposure_min"] == 45
        assert raw_profile["opaque"] == {"retain": [2]}


def test_new_records_are_sealed_and_restore_with_real_sql(
    sleep_runtime: TestClient, sleep_database: sessionmaker[Session]
) -> None:
    """The actual HTTP path seals a narrative and a fresh SQL session restores it."""
    client = sleep_runtime
    did = client.post(f"{BASE}/dreams/start").json()["session_id"]
    saved = client.post(
        f"{BASE}/dreams/{did}/stop", json={"dream_report": "private remembered lake"}
    ).json()
    with sleep_database() as db:
        row = db.scalars(select(GenericStore).where(GenericStore.entity_id == did)).one()
        assert row.user_id == "sleep-owner" and row.data_json.startswith("phi1:")
        assert "private remembered lake" not in row.data_json
    assert client.get(f"{BASE}/dreams").json()["sessions"] == [saved]


@pytest.mark.parametrize("raw", ["{", "[]", "null", "phi1:invalid"])
def test_corrupt_real_database_never_becomes_absent_personal_data(
    sleep_runtime: TestClient,
    sleep_database: sessionmaker[Session],
    raw: str,
) -> None:
    """Malformed persisted data raises an actual failed read, without false empty success."""
    with sleep_database() as db:
        db.add(
            GenericStore(
                engine="sleep",
                entity_type="circadian_profile",
                entity_id="sleep-owner",
                user_id="sleep-owner",
                data_json=raw,
            )
        )
        db.commit()
    assert sleep_runtime.get(f"{BASE}/circadian").status_code == 500
    assert sleep_runtime.get(f"{BASE}/circadian/recommend").status_code == 500
