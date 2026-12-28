# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep journal consent and retention
"""Exercise sleep, dream and morning reports through authenticated HTTP and real SQL."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.engine import get_session, sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.orm_store import ORMUserStore
from fluctara.platform.user_store_provider import reset_user_store
from fluctara.privacy.registry import notice_version_for
from fluctara.sleep.orm_store import ORMSleepStore

_BASE = "/api/v1/sleep"
_CHOICE = "/api/v1/privacy/consent"
_WITHDRAW = _CHOICE + "/withdraw/PUR-BIOMETRIC"
_RECALL = {"recall_notes": "a private memory", "confidence_rating": 4, "sleep_disrupted": True}


def _auth(account: str) -> dict[str, str]:
    """Sign a real request for one disposable account."""
    return {"Authorization": f"Bearer {create_token(account, get_auth_secret())}"}


def _plan(client: TestClient, headers: dict[str, str]) -> str:
    """Create a learning plan without recording health data."""
    reply = client.post(
        _BASE + "/tmr/plans",
        headers=headers,
        json={"cue_id": "soft_chime_c4", "learning_label": "Piano"},
    )
    assert reply.status_code == 200
    return str(reply.json()["plan_id"])


def _refused(client: TestClient, headers: dict[str, str], plan: str) -> None:
    """All journal operations refuse before looking up a record."""
    for path, body in (
        ("/sessions", None),
        ("/sessions/missing", None),
        ("/sessions/start", {}),
        ("/sessions/missing/stage", {"stage": "rem", "duration_min": 3}),
        ("/sessions/missing/stop", {}),
        ("/dreams", None),
        ("/dreams/start", {}),
        ("/dreams/missing/cue", {}),
        ("/dreams/missing/stop", {"dream_report": "private"}),
        (f"/tmr/plans/{plan}/recall", _RECALL),
    ):
        reply = client.request(
            "GET" if body is None else "POST", _BASE + path, headers=headers, json=body
        )
        assert reply.status_code == 403, path
        assert reply.json()["detail"]["code"] == "privacy_choice_required"
        assert reply.json()["detail"]["purpose"] == "PUR-BIOMETRIC"


def test_clocks_and_plan_deletion_are_independent(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A choice on a different account cannot expose the journal or prevent deletion."""
    grant_biometrics("other-journal")
    headers = _auth("no-journal")
    plan = _plan(client, headers)
    _refused(client, headers, plan)
    for path in ("/stages", "/circadian", "/circadian/recommend", "/tmr/plans"):
        assert client.get(_BASE + path, headers=headers).status_code == 200
    assert client.delete(_BASE + "/tmr/plans/" + plan, headers=headers).json()["deleted"] is True


@pytest.mark.parametrize("withdraw", [False, True])
def test_journal_withdrawal(
    client: TestClient, grant_biometrics: Callable[[str], None], withdraw: bool
) -> None:
    """Remove open and closed reports, preserve clock preferences, plans and other users."""
    user = "journal-a" + str(int(withdraw))
    other = "journal-b" + str(int(withdraw))
    me, them = _auth(user), _auth(other)
    for account, headers in ((other, them), (user, me)):
        grant_biometrics(account)
        plan = _plan(client, headers)
        sid = client.post(_BASE + "/sessions/start", headers=headers).json()["session_id"]
        assert (
            client.post(
                _BASE + f"/sessions/{sid}/stage",
                headers=headers,
                json={"stage": "rem", "duration_min": 3},
            ).json()["total_rem_min"]
            == 3
        )
        did = client.post(_BASE + "/dreams/start", headers=headers).json()["session_id"]
        assert (
            client.post(
                _BASE + f"/dreams/{did}/stop", headers=headers, json={"dream_report": "private"}
            ).json()["dream_report"]
            == "private"
        )
        assert (
            client.post(
                _BASE + f"/tmr/plans/{plan}/recall", headers=headers, json=_RECALL
            ).status_code
            == 200
        )
    untouched = _plan(client, me)
    clock = {"chronotype": "evening", "wake_time": "08:00", "sleep_time": "00:00"}
    assert client.post(_BASE + "/circadian/profile", headers=me, json=clock).status_code == 200
    if withdraw:
        assert client.post(_WITHDRAW, headers=me).json() == {"withdrawn": True}
    else:
        assert (
            client.post(
                _CHOICE, headers=me, json={"purpose": "PUR-BIOMETRIC", "granted": False}
            ).json()["granted"]
            is False
        )
    plans = client.get(_BASE + "/tmr/plans", headers=me).json()["plans"]
    assert {p["plan_id"] for p in plans} == {plan, untouched}
    assert all(p["recall_logs"] == [] for p in plans)
    _refused(client, me, plan)
    assert client.get(_BASE + "/circadian", headers=me).json()["wake_time"] == "08:00"
    grant_biometrics(user)
    assert client.get(_BASE + "/sessions", headers=me).json()["sessions"] == []
    assert client.get(_BASE + "/dreams", headers=me).json()["sessions"] == []
    assert all(
        p["recall_logs"] == [] for p in client.get(_BASE + "/tmr/plans", headers=me).json()["plans"]
    )
    assert client.get(_BASE + "/sessions", headers=them).json()["sessions"][0]["total_rem_min"] == 3
    assert (
        client.get(_BASE + "/dreams", headers=them).json()["sessions"][0]["dream_report"]
        == "private"
    )
    assert (
        client.get(_BASE + "/tmr/plans", headers=them).json()["plans"][0]["recall_logs"][0][
            "sleep_disrupted"
        ]
        is True
    )
    assert client.post(_WITHDRAW, headers=them).json() == {"withdrawn": True}


def test_withdrawal_removes_a_write_already_past_consent(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Interleave a genuine database write and HTTP withdrawal before the insert."""
    user = "sleep-overlap"
    headers = _auth(user)
    grant_biometrics(user)
    reached = Event()
    proceed = Event()

    def pause_insert(
        connection: object,
        cursor: object,
        statement: str,
        parameters: Any,
        context: object,
        executemany: bool,
    ) -> None:
        """Pause only this account's first sleep insert on the test database."""
        values = parameters.values() if isinstance(parameters, dict) else parameters
        if "INSERT INTO generic_store" in statement and user in values and not reached.is_set():
            reached.set()
            assert proceed.wait(timeout=120)

    event.listen(Engine, "before_cursor_execute", pause_insert)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(client.post, _BASE + "/sessions/start", headers=headers)
            try:
                assert reached.wait(timeout=120)
                check = "/api/v1/privacy/processing/check"
                body = {"purpose": "PUR-BIOMETRIC", "action": "collect"}
                decision = client.post(check, json=body, headers=headers).json()
                assert decision["allowed"] is True
                withdrawal = pool.submit(client.post, _WITHDRAW, headers=headers)
                deadline = monotonic() + 120
                while decision["reason"] != "withdrawn":
                    assert monotonic() < deadline, "The choice was never withdrawn"
                    decision = client.post(check, json=body, headers=headers).json()
                assert decision["allowed"] is False
            finally:
                proceed.set()
            assert writer.result(timeout=120).status_code == 200
            assert withdrawal.result(timeout=120).json() == {"withdrawn": True}
    finally:
        event.remove(Engine, "before_cursor_execute", pause_insert)
    grant_biometrics(user)
    assert client.get(_BASE + "/sessions", headers=headers).json()["sessions"] == []


def test_sqlite_plan_deletion_can_follow_reserved_recall(tmp_path: Path) -> None:
    """A delete waiting for SQLite must not block the reserved writer in Python."""
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "journal.db"), connect_args={"timeout": 120}
    )
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        Base.metadata.create_all(connection)
    with Session(engine) as db:
        plan = ORMSleepStore(db).create_tmr_plan(
            cue_id="soft_chime_c4", learning_label="Piano", owner="learner"
        )
    key = plan["plan_id"]
    deleting = Event()

    @event.listens_for(engine, "before_cursor_execute")
    def mark_delete(
        connection: object,
        cursor: object,
        statement: str,
        parameters: Any,
        context: object,
        executemany: bool,
    ) -> None:
        """Signal only once the competing thread has reached its actual DELETE."""
        if statement.startswith("DELETE FROM generic_store"):
            deleting.set()

    def delete_plan() -> bool:
        """Use an independent real database connection and the owner's deletion API."""
        with Session(engine) as session:
            return ORMSleepStore(session).delete_tmr_plan(key, owner="learner")

    try:
        with ThreadPoolExecutor(max_workers=1) as pool, Session(engine) as db:
            store = ORMSleepStore(db)
            store.reserve("learner")
            deletion = pool.submit(delete_plan)
            assert deleting.wait(120)
            saved = store.log_tmr_recall(
                key, recall_notes="Report", confidence_rating=4, owner="learner"
            )
            assert saved and saved["recall_logs"][0]["recall_notes"] == "Report"
            assert deletion.result(timeout=120)
        with Session(engine) as db:
            assert ORMSleepStore(db).get_tmr_plan(key, owner="learner") is None
    finally:
        engine.dispose()


def _legacy_journal(user: str) -> str:
    """Write a sealed journal through the storage API used before consent was required."""
    with get_session() as db:
        store = ORMSleepStore(db)
        sid = store.start_sleep_session(owner=user)["session_id"]
        assert store.update_stage(sid, "n3", 21, owner=user)
        did = store.start_dream_session(owner=user)["session_id"]
        assert store.send_lucidity_cue(did, owner=user)
        assert store.stop_dream_session(did, "Earlier dream", owner=user)
        store.set_circadian_profile(user, wake_time="06:30")
        plan = store.create_tmr_plan(
            cue_id="soft_chime_c4", learning_label="Earlier plan", owner=user
        )
        key = str(plan["plan_id"])
        assert store.log_tmr_recall(
            key, recall_notes="Earlier recall", confidence_rating=3, owner=user
        )
        return key


@pytest.fixture
def journal_account_stores(tmp_path: Path) -> Iterator[None]:
    """Keep account erasure and the active session on the same disposable stores."""
    settings = {
        f"FLUCTARA_{key}_DB_PATH": str(tmp_path / f"{key}.db")
        for key in ("AUTH", "BILLING", "MAIL", "DELIVERY", "EVIDENCE_GRAPH", "CLAIM_LIFECYCLE")
    }
    settings["FLUCTARA_DB_PATH"] = str(tmp_path / "auxiliary.db")
    settings["FLUCTARA_PHI_ENCRYPTION_KEY"] = "disposable-journal-sealing"
    previous = {key: os.environ[key] for key in settings if key in os.environ}
    reset_user_store()
    os.environ.update(settings)
    try:
        yield
    finally:
        reset_user_store()
        for key in settings:
            os.environ.pop(key, None)
        os.environ.update(previous)


@pytest.mark.usefixtures("journal_account_stores", "grant_biometrics")
@pytest.mark.parametrize("past_refusal", [False, True])
def test_hidden_legacy_journal_remains_exportable_and_erasable(
    client: TestClient,
    past_refusal: bool,
) -> None:
    """Upgrading keeps older rows until a choice or a whole-account deletion."""
    with get_session() as db:
        user = (
            ORMUserStore(db)
            .create_user(
                f"journal-{past_refusal}@example.org", "Sleeper", "disposable-journal-password"
            )
            .id
        )
    headers = _auth(user)
    plan = _legacy_journal(user)
    if past_refusal:
        get_rights_store().record_grant(
            user,
            "PUR-BIOMETRIC",
            notice_version_for("PUR-BIOMETRIC"),
            granted=False,
            decision_code="user.choice",
        )
    reset_rights_store()
    _refused(client, headers, plan)
    listed = client.get(_BASE + "/tmr/plans", headers=headers).json()["plans"]
    assert len(listed) == 1 and listed[0]["learning_label"] == "Earlier plan"
    assert listed[0]["recall_logs"] == []
    assert client.get(_BASE + "/circadian", headers=headers).json()["wake_time"] == "06:30"
    export = client.get("/api/v1/privacy/export?idempotency_key=old-sleep", headers=headers)
    assert export.status_code == 200
    assert export.json()["receipt"]["status"] == "completed"
    exported = {
        row["entity_type"]: row["data"]
        for row in export.json()["artifacts"]["CMP-GENERIC"]
        if row["engine"] == "sleep"
    }
    assert exported["sleep_session"]["total_deep_min"] == 21
    assert exported["dream_session"]["dream_report"] == "Earlier dream"
    assert exported["tmr_plan"]["recall_logs"][0]["recall_notes"] == "Earlier recall"
    erased = client.delete("/api/v1/privacy/data?idempotency_key=old-sleep-erase", headers=headers)
    assert erased.status_code == 200
    assert erased.json()["receipt"]["status"] == "completed"
    with get_session() as db:
        assert db.query(GenericStore).filter_by(user_id=user).count() == 0
    assert client.get(_BASE + "/circadian", headers=headers).status_code == 401


def test_older_journal_opens_on_grant_and_stays_hidden_during_cleanup(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Even an otherwise current grant cannot expose reports pending erasure."""
    user = "legacy-pending"
    headers = _auth(user)
    plan = _legacy_journal(user)
    _refused(client, headers, plan)
    grant_biometrics(user)
    assert (
        client.get(_BASE + "/sessions", headers=headers).json()["sessions"][0]["total_deep_min"]
        == 21
    )
    assert (
        client.get(_BASE + "/dreams", headers=headers).json()["sessions"][0]["dream_report"]
        == "Earlier dream"
    )
    reports = client.get(_BASE + "/tmr/plans", headers=headers).json()["plans"][0]["recall_logs"]
    assert reports[0]["recall_notes"] == "Earlier recall"
    get_rights_store().repeat_cleanup(user, "PUR-BIOMETRIC")
    for path in ("/sessions", "/dreams"):
        reply = client.get(_BASE + path, headers=headers)
        assert reply.status_code == 503
        assert reply.json()["detail"]["code"] == "consent_cleanup_pending"
    plans = client.get(_BASE + "/tmr/plans", headers=headers).json()["plans"]
    assert plans[0]["plan_id"] == plan and plans[0]["recall_logs"] == []
    assert client.post(_WITHDRAW, headers=headers).json() == {"withdrawn": True}
    grant_biometrics(user)
    assert client.get(_BASE + "/dreams", headers=headers).json()["sessions"] == []


@pytest.mark.parametrize("withdraw", [False, True])
def test_explicit_denial_erases_even_unseen_reports_outside_the_first_page(
    client: TestClient, grant_biometrics: Callable[[str], None], withdraw: bool
) -> None:
    """Erase legacy reports on a new refusal or withdrawal even without an earlier grant."""
    user = "old-sleep-" + str(withdraw)
    headers = _auth(user)
    plan = _legacy_journal(user)
    with get_session() as db:
        store = ORMSleepStore(db)
        for index in range(33):
            created = store.create_tmr_plan(
                cue_id="soft_chime_c4", learning_label=f"Practice {index}", owner=user
            )
            assert store.log_tmr_recall(
                created["plan_id"], recall_notes="Practice", confidence_rating=2, owner=user
            )
    assert plan not in {
        p["plan_id"] for p in client.get(_BASE + "/tmr/plans", headers=headers).json()["plans"]
    }
    if withdraw:
        assert client.post(_WITHDRAW, headers=headers).json() == {"withdrawn": False}
    else:
        reply = client.post(
            _CHOICE, headers=headers, json={"purpose": "PUR-BIOMETRIC", "granted": False}
        )
        assert reply.status_code == 200 and reply.json()["granted"] is False
    grant_biometrics(user)
    for path in ("/sessions", "/dreams"):
        assert client.get(_BASE + path, headers=headers).json()["sessions"] == []
    plans = client.get(_BASE + "/tmr/plans?limit=100", headers=headers).json()["plans"]
    assert len(plans) == 34 and all(p["recall_logs"] == [] for p in plans)
    assert next(p for p in plans if p["plan_id"] == plan)["learning_label"] == "Earlier plan"
    assert client.get(_BASE + "/circadian", headers=headers).json()["wake_time"] == "06:30"
