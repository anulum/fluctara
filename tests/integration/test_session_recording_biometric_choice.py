# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session recordings of readings need the biometric choice and leave with it
"""Recording samples that carry readings need ``PUR-BIOMETRIC``; protocol-only samples do not.

Withdrawing the choice deletes the recording samples of the caller's sessions; the sessions and
other accounts' recordings stay.
"""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from types import CodeType

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store
from fluctara.db.sessions import SessionStore
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from tests.recording_store_support import recording_files

_READING = {"t_s": 1.0, "hrv_rmssd": 44.0, "eeg_alpha": 12.0}
_PROTOCOL_ONLY = {"t_s": 2.0, "phase_name": "induction", "target_hz": 10.0}


@pytest.fixture(autouse=True)
def recording_store(tmp_path: Path) -> Iterator[SessionStore]:
    """A fresh session store, a fresh rights store and a private database per test."""
    with (
        closing(SessionStore(tmp_path / "sessions.sqlite")) as store,
        recording_files(tmp_path, store),
    ):
        yield store


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _record(client: TestClient, session_id: str, sample: Mapping[str, object]) -> int:
    response = client.post(
        f"/api/v1/sessions/{session_id}/recording", json={"samples": [dict(sample)]}
    )
    return int(response.status_code)


def test_readings_are_refused_and_protocol_samples_stay_open() -> None:
    """A sample with readings answers 403; a protocol-only sample is recorded."""
    alice = _as("recording-consent")
    session_id = alice.post("/api/v1/sessions", json={}).json()["id"]
    refused = alice.post(f"/api/v1/sessions/{session_id}/recording", json={"samples": [_READING]})
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert _record(alice, session_id, _PROTOCOL_ONLY) == 200


def test_recording_extensions_follow_the_biometric_choice(recording_store: SessionStore) -> None:
    """Protect unknown and nested fields even in a mixed batch or an unattributed session."""
    legacy = recording_store.create().id
    with closing(_as("extension-owner")) as client:
        owned = client.post("/api/v1/sessions", json={}).json()["id"]
        url = f"/api/v1/sessions/{owned}/recording"
        reading = {"t_s": 1.0, "extra": {"heart_rate": 61}}
        nested = {"t_s": 2.0, "extra": {"opaque": [{"hrv": 37}]}}
        assert _record(client, legacy, reading) == 403
        assert _record(client, owned, reading) == 403
        assert client.post(url, json={"samples": [_PROTOCOL_ONLY, nested]}).status_code == 403
        assert recording_store.recording_sample_count(owned) == 0
        for empty in (dict[str, object](), None):
            assert _record(client, legacy, {**_PROTOCOL_ONLY, "extra": empty}) == 200
        choice = "/api/v1/privacy/consent"
        assert client.post(choice, json={"purpose": "PUR-BIOMETRIC", "granted": True}).is_success
        assert _record(client, legacy, reading) == 404
        assert client.post(url, json={"samples": [reading, nested]}).status_code == 200
        assert [row.extra for row in recording_store.get_recording(owned)] == [
            reading["extra"],
            nested["extra"],
        ]
        assert client.post(f"{choice}/withdraw/PUR-BIOMETRIC").json() == {"withdrawn": True}
        assert recording_store.recording_sample_count(owned) == 0
        assert _record(client, owned, nested) == 403


def test_withdrawal_deletes_the_callers_recordings_only() -> None:
    """The caller's samples go; the session and another account's samples stay."""
    for user_id in ("recording-withdraw", "recording-other"):
        get_rights_store().record_grant(
            user_id,
            "PUR-BIOMETRIC",
            notice_version_for("PUR-BIOMETRIC"),
            granted=True,
            decision_code="test.granted",
        )
    alice = _as("recording-withdraw")
    bob = _as("recording-other")
    mine = alice.post("/api/v1/sessions", json={}).json()["id"]
    theirs = bob.post("/api/v1/sessions", json={}).json()["id"]
    assert _record(alice, mine, _READING) == 200
    assert _record(bob, theirs, _READING) == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert alice.get(f"/api/v1/sessions/{mine}/recording").json()["sample_count"] == 0
    assert alice.get(f"/api/v1/sessions/{mine}").status_code == 200
    assert bob.get(f"/api/v1/sessions/{theirs}/recording").json()["sample_count"] == 1


def test_reading_requires_an_attributed_session(recording_store: SessionStore) -> None:
    """A reading needs a session that withdrawal can find by owner."""
    with closing(_as("legacy-recorder")) as client:
        legacy = recording_store.create().id
        assert client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
        ).is_success
        assert _record(client, legacy, _READING) == 404
        assert _record(client, legacy, _PROTOCOL_ONLY) == 200


def test_withdrawal_orders_an_admitted_recording_before_purge(tmp_path: Path) -> None:
    """Hold an admitted HTTP upload while a second request withdraws consent."""
    path = tmp_path / "sessions.sqlite"
    owner = _as("recording-overlap")
    writer = TestClient(owner.app, headers=dict(owner.headers))
    ready, resume, purging = Event(), Event(), Event()

    def observe(code: CodeType, offset: int) -> None:
        """Pause real append at entry and signal when real withdrawal reaches the store."""
        if code == SessionStore.add_recording_batch.__code__:
            ready.set()
            assert resume.wait(120)
        else:
            purging.set()

    monitor = sys.monitoring
    tool = next(i for i in (3, 4) if monitor.get_tool(i) is None)
    monitor.use_tool_id(tool, "session recording order")
    try:
        assert owner.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
        ).is_success
        sid = owner.post("/api/v1/sessions", json={}).json()["id"]
        monitor.register_callback(tool, monitor.events.PY_START, observe)
        for method in (SessionStore.add_recording_batch, SessionStore.forget_recordings):
            monitor.set_local_events(tool, method.__code__, monitor.events.PY_START)
        with ThreadPoolExecutor(max_workers=2) as pool:
            append = pool.submit(_record, writer, sid, _READING)
            try:
                assert ready.wait(120)
                with (
                    closing(sqlite3.connect(path, timeout=0)) as independent,
                    pytest.raises(sqlite3.OperationalError, match="locked"),
                ):
                    independent.execute("BEGIN IMMEDIATE")
                withdrawal = pool.submit(
                    owner.post, "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"
                )
                assert purging.wait(120)
            finally:
                resume.set()
            assert append.result(timeout=120) == 200
            assert withdrawal.result(timeout=120).json() == {"withdrawn": True}
        assert owner.get(f"/api/v1/sessions/{sid}/recording").json()["sample_count"] == 0
        assert _record(owner, sid, _READING) == 403
    finally:
        monitor.clear_tool_id(tool)
        monitor.free_tool_id(tool)
        owner.close()
        writer.close()
