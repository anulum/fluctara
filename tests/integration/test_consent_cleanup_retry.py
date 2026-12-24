# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent cleanup retries
"""Exercise repeat withdrawals after a storage or disconnect failure."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import sessions
from fluctara.api.v1.privacy import device_choice_given, get_rights_store
from fluctara.db.sessions import SessionStore
from fluctara.platform.auth import create_token
from fluctara.privacy.biometric_retention import BIOMETRIC_FORGETTERS, forget_biometric_data
from fluctara.privacy.cleanup_recovery import retry_pending_cleanup
from fluctara.server import _AUTH_SECRET, create_app
from tests.recording_store_support import recording_files

_CHOICE = "/api/v1/privacy/consent"
_OWNER = "retry-recording-owner"
pytestmark = pytest.mark.usefixtures("orm_tenant_storage")


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    """Give the caller separate recording and consent files."""
    with (
        closing(SessionStore(tmp_path / "sessions.db")) as store,
        recording_files(tmp_path, store),
        closing(TestClient(create_app(), raise_server_exceptions=False)) as caller,
    ):
        caller.headers["Authorization"] = f"Bearer {create_token(_OWNER, _AUTH_SECRET)}"
        yield caller


def test_repeat_withdrawal_after_delete_failure(
    client: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The second withdrawal clears the file without recording a second denial."""
    purpose = "PUR-BIOMETRIC"
    withdraw = f"{_CHOICE}/withdraw/{purpose}"
    assert client.post(_CHOICE, json={"purpose": purpose, "granted": True}).status_code == 200
    sid = client.post("/api/v1/sessions", json={}).json()["id"]
    url = f"/api/v1/sessions/{sid}/recording"
    sample = {"samples": [{"t_s": 1.0, "hrv_rmssd": 44.0}]}
    assert client.post(url, json=sample).status_code == 200
    path = tmp_path / "sessions.db"
    with closing(sqlite3.connect(path)) as blocker:
        blocker.execute(
            "CREATE TRIGGER stop_erase BEFORE DELETE ON session_recordings "
            "BEGIN SELECT RAISE(ABORT,'private failure details'); END"
        )
        failed = client.post(withdraw)
        assert failed.status_code == 503
        assert "retry" in failed.json()["detail"]["message"].lower()
        assert "private failure details" not in failed.text + caplog.text
        assert any(
            "forget_session_recordings (IntegrityError)" in r.message and _OWNER not in r.message
            for r in caplog.records
        )
        assert sessions.get_store().recording_sample_count(sid) == 1
        grant = {"purpose": purpose, "granted": True}
        for reply in (
            client.get(url),
            client.get(url + "/summary"),
            client.get("/api/v1/privacy/export"),
            client.post(_CHOICE, json=grant),
        ):
            assert reply.status_code == 503
            assert reply.headers["Retry-After"] == "15"
            assert reply.json()["detail"]["code"] == "consent_cleanup_pending"
        assert client.get("/api/v1/health-data/types").is_success
        assert client.get("/api/v1/genus/results").is_success
        assert client.get(
            "/api/v1/sessions",
            headers={"Authorization": f"Bearer {create_token('other-account', _AUTH_SECRET)}"},
        ).is_success
        assert client.get(_CHOICE).json()[0]["granted"] is False
        blocker.execute("DROP TRIGGER stop_erase")
    assert client.post(url, json=sample).status_code == 403
    assert client.post(withdraw).json() == {"withdrawn": False}
    with closing(SessionStore(str(path))) as reopened:
        assert reopened.recording_sample_count(sid) == 0
    with closing(sqlite3.connect(tmp_path / "rights.db")) as rights:
        assert rights.execute(
            "SELECT granted FROM rights_grants WHERE subject_id=? "
            "AND purpose_id=? ORDER BY sequence",
            (_OWNER, purpose),
        ).fetchall() == [(1,), (0,)]
    from fluctara.db.engine import get_session

    with get_session() as db:
        assert forget_biometric_data(_OWNER, db) == dict.fromkeys(BIOMETRIC_FORGETTERS, 0)


def test_device_retry_after_journal_reopen(client: TestClient, tmp_path: Path) -> None:
    """A repeated disconnect respects the reopened account decision."""
    purpose = "PUR-DEVICE"
    grant = {"purpose": purpose, "granted": True}
    assert client.post(_CHOICE, json=grant).is_success
    assert device_choice_given(_OWNER)
    withdraw = f"{_CHOICE}/withdraw/{purpose}"
    assert client.post(withdraw).json() == {"withdrawn": True}
    other = tmp_path / "second"
    other.mkdir()
    with closing(SessionStore(other / "sessions.db")) as store, recording_files(other, store):
        assert client.post(_CHOICE, json=grant).is_success
        assert device_choice_given(_OWNER)
    assert not device_choice_given(_OWNER)
    assert client.post(withdraw).json() == {"withdrawn": False}


def test_failed_stores_do_not_prevent_other_deletions(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Refuse fNIRS and questionnaire deletion on either side of a real recording purge."""
    from sqlalchemy import text

    from fluctara.db.engine import get_engine

    engine = get_engine()
    assert client.post(_CHOICE, json={"purpose": "PUR-BIOMETRIC", "granted": True}).is_success
    assert client.post("/api/v1/fnirs/session/start", json={"device": "generic"}).is_success
    sid = client.post("/api/v1/sessions", json={}).json()["id"]
    assert client.post(
        f"/api/v1/sessions/{sid}/recording", json={"samples": [{"t_s": 1, "heart_rate": 63}]}
    ).is_success
    assert client.post(
        "/api/v1/personalization/questionnaires/responses",
        json={
            "template_id": "pre_session_v1",
            "session_id": sid,
            "responses": {"mood_baseline": 7},
        },
    ).is_success

    def counts() -> tuple[int, int, int]:
        """Check durable data independently of the route's visibility filter."""
        with engine.connect() as connection:
            params = {"owner": _OWNER}
            answers = connection.scalar(
                text("SELECT count(*) FROM questionnaire_responses WHERE user_id=:owner"), params
            )
            recordings = connection.scalar(
                text("SELECT count(*) FROM generic_store WHERE engine='fnirs' AND user_id=:owner"),
                params,
            )
        return int(recordings), sessions.get_store().recording_sample_count(sid), int(answers)

    assert counts() == (1, 1, 1)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TRIGGER block_first BEFORE DELETE ON generic_store "
            "WHEN OLD.engine='fnirs' "
            "BEGIN SELECT RAISE(ABORT, 'private first'); END"
        )
        conn.exec_driver_sql(
            "CREATE TRIGGER block_last BEFORE DELETE ON questionnaire_responses "
            "BEGIN SELECT RAISE(ABORT, 'private last'); END"
        )
    withdraw = f"{_CHOICE}/withdraw/PUR-BIOMETRIC"
    try:
        failed = client.post(withdraw)
        assert failed.status_code == 503
        assert counts() == (1, 0, 1)
        assert "forget_fnirs_readings" in caplog.text
        assert "forget_questionnaire_responses" in caplog.text
        for detail in ("private first", "private last"):
            assert detail not in caplog.text + failed.text
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TRIGGER block_first")
            conn.exec_driver_sql("DROP TRIGGER block_last")
    assert client.post(withdraw).json() == {"withdrawn": False}
    assert counts() == (0, 0, 0)


@pytest.mark.parametrize("explicit_denial", [False, True])
def test_retry_cognitive_cleanup(client: TestClient, explicit_denial: bool) -> None:
    """A failed denial or withdrawal leaves the decision in force until cleanup succeeds."""
    from fluctara.db.engine import get_engine, get_session
    from fluctara.db.models import GenericStore

    purpose = "PUR-COGNITIVE"
    withdraw = f"{_CHOICE}/withdraw/{purpose}"
    assert client.post(_CHOICE, json={"purpose": purpose, "granted": True}).status_code == 200
    score = "/api/v1/genus/score/face-name"
    payload = {"correct": 6, "total": 8}
    assert client.post(score, json=payload).status_code == 200
    engine = get_engine()
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TRIGGER stop_cognitive BEFORE DELETE ON generic_store "
            "WHEN OLD.engine='cognitive_results' "
            "BEGIN SELECT RAISE(ABORT, 'private cognitive error'); END"
        )
    try:
        failed = (
            client.post(_CHOICE, json={"purpose": purpose, "granted": False})
            if explicit_denial
            else client.post(withdraw)
        )
        assert failed.status_code == 503
        assert "private cognitive error" not in failed.text
        assert client.get("/api/v1/genus/results").status_code == 503
        assert client.get("/api/v1/sessions").is_success
        assert client.post(score, json=payload).status_code == 403
        with get_session() as db:
            assert (
                db.query(GenericStore).filter_by(engine="cognitive_results", user_id=_OWNER).count()
                == 1
            )
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TRIGGER stop_cognitive")
    assert client.post(withdraw).json() == {"withdrawn": False}
    assert client.post(withdraw).json() == {"withdrawn": False}
    with get_session() as db:
        assert (
            db.query(GenericStore).filter_by(engine="cognitive_results", user_id=_OWNER).count()
            == 0
        )


def test_new_grant_finishes_earlier_deletion_before_admission(
    client: TestClient, tmp_path: Path
) -> None:
    """A new grant never revives old samples or requires another acknowledgement."""
    grant = {"purpose": "PUR-BIOMETRIC", "granted": True}
    assert client.post(_CHOICE, json=grant).is_success
    sid = client.post("/api/v1/sessions", json={}).json()["id"]
    url = f"/api/v1/sessions/{sid}/recording"
    assert client.post(url, json={"samples": [{"t_s": 1, "heart_rate": 73}]}).is_success
    with closing(sqlite3.connect(tmp_path / "sessions.db")) as db:
        db.execute(
            "CREATE TRIGGER fail_delete BEFORE DELETE ON session_recordings "
            "BEGIN SELECT RAISE(ABORT,'failed'); END"
        )
        assert client.post(_CHOICE, json={**grant, "granted": False}).status_code == 503
        assert client.post(_CHOICE, json=grant).status_code == 503
        [earlier_request] = get_rights_store().pending_cleanups()
        assert earlier_request == (_OWNER, "PUR-BIOMETRIC")
        db.execute("DROP TRIGGER fail_delete")
    assert client.post(_CHOICE, json=grant).is_success
    assert client.get(url).json()["samples"] == []
    assert client.post(url, json={"samples": [{"t_s": 2, "heart_rate": 61}]}).is_success
    retry_pending_cleanup(*earlier_request)
    assert client.get(url).json()["sample_count"] == 1


def test_repeat_personalisation_withdrawal_has_no_erasure_job(client: TestClient) -> None:
    """A choice without an erasure policy never enters the recovery queue."""
    purpose = "PUR-PERSONALISE"
    assert client.post(_CHOICE, json={"purpose": purpose, "granted": True}).is_success
    url = f"{_CHOICE}/withdraw/{purpose}"
    assert client.post(url).json() == {"withdrawn": True}
    assert client.post(url).json() == {"withdrawn": False}
    assert get_rights_store().pending_cleanups() == []
