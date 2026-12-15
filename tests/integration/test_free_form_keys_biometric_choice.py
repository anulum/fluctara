# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Caller-keyed dictionaries that keep body readings follow the biometric choice
"""Free-form dictionaries that are kept: a key named like a body reading needs ``PUR-BIOMETRIC``.

Sent notifications keep their context, metadata or template variables, and a fired v3 alert
keeps the metric values it was evaluated with. A key named like a reading, at any depth of
objects and lists, needs the choice, and withdrawing the choice deletes such notifications
while the others stay. A session record's parameters and modality scores are settings and
ratings, so a key named like a reading is refused there.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.notifications as notifications
import fluctara.db.engine as engine_mod
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"
_V3 = "/api/v3/notifications"
_OPERATOR = "v3-template-operator"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """The application on a private database and rights store, with a named operator.

    v3 templates are tenant-global configuration that only operators write, so the
    operator creates the template that the account under test then sends.
    """
    saved_engine, saved_factory = engine_mod._engine, engine_mod._SessionLocal
    monkeypatch.setenv(OPERATOR_ENV, _OPERATOR)
    app_db = tmp_path / "app.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    notifications._inmem = None
    engine_mod.init_db(sqlite_url_for_path(app_db))
    try:
        yield create_app()
    finally:
        engine_mod._engine, engine_mod._SessionLocal = saved_engine, saved_factory
        notifications._inmem = None
        reset_rights_store()


def _as(app: Any, user_id: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _grant(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _v3_inbox(client: TestClient, user_id: str) -> list[dict[str, Any]]:
    listed = client.get(f"{_V3}/user/{user_id}")
    assert listed.status_code == 200, listed.text
    items: list[dict[str, Any]] = listed.json()["notifications"]
    return items


def test_a_sent_context_with_a_nested_reading_needs_the_choice_and_leaves_with_it(
    app: Any,
) -> None:
    """A pulse inside a list inside the context is refused, then kept, then deleted."""
    alice = _as(app, "context-reading")
    nested = {"template_id": "none", "context": {"title": "Check-in", "vitals": [{"Pulse": 61}]}}
    plain = {"template_id": "none", "context": {"title": "Plain", "mood": "calm"}}
    assert alice.post("/api/v1/notifications/send", json=nested).status_code == 403
    assert alice.post("/api/v1/notifications/send", json=plain).status_code == 200

    _grant("context-reading")
    assert alice.post("/api/v1/notifications/send", json=nested).status_code == 200
    assert len(alice.get("/api/v1/notifications").json()["notifications"]) == 2
    assert alice.post(_WITHDRAW).json() == {"withdrawn": True}

    kept = alice.get("/api/v1/notifications").json()["notifications"]
    assert [item["metadata"] for item in kept] == [{"title": "Plain", "mood": "calm"}]


def test_v3_metadata_and_template_variables_with_a_reading_leave_with_the_choice(
    app: Any,
) -> None:
    """Nested SpO2 metadata and a heart-rate variable need the choice and are deleted with it."""
    bob = _as(app, "v3-reading")
    send = {"title": "Session", "body": "Done", "metadata": {"session": {"SpO2": 97}}}
    assert bob.post(f"{_V3}/send", json=send).status_code == 403
    operator = _as(app, _OPERATOR)
    template = operator.post(
        f"{_V3}/templates",
        json={"name": "Pulse", "subject": "Pulse", "body": "HR {{heart_rate}}"},
    ).json()
    variables = {"template_id": template["id"], "variables": {"heart_rate": "70"}}
    assert bob.post(f"{_V3}/send-template", json=variables).status_code == 403
    neutral = {"title": "Session", "body": "Done", "metadata": {"source": "app"}}
    assert bob.post(f"{_V3}/send", json=neutral).status_code == 200

    _grant("v3-reading")
    assert bob.post(f"{_V3}/send", json=send).status_code == 200
    assert bob.post(f"{_V3}/send-template", json=variables).status_code == 200
    assert len(_v3_inbox(bob, "v3-reading")) == 3
    assert bob.post(_WITHDRAW).json() == {"withdrawn": True}

    assert [item["metadata"] for item in _v3_inbox(bob, "v3-reading")] == [{"source": "app"}]


def test_a_v3_alert_fired_from_a_reading_keeps_its_values_and_leaves_with_the_choice(
    app: Any,
) -> None:
    """The fired alert names its metric values in its metadata, so withdrawal finds it."""
    carol = _as(app, "v3-alert")

    def rule(metric: str) -> str:
        created = carol.post(
            f"{_V3}/rules",
            json={
                "name": f"{metric} alert",
                "conditions": [{"metric": metric, "operator": "gt", "threshold": 10}],
                "cooldown_minutes": 0,
            },
        )
        assert created.status_code == 200, created.text
        rule_id: str = created.json()["id"]
        return rule_id

    heart, streak = rule("heart_rate"), rule("streak_days")
    reading = {"metric_values": {"heart_rate": 120.0}}
    assert carol.post(f"{_V3}/rules/{heart}/evaluate", json=reading).status_code == 403
    fired = carol.post(
        f"{_V3}/rules/{streak}/evaluate", json={"metric_values": {"streak_days": 12}}
    )
    assert fired.json()["triggered"] is True

    _grant("v3-alert")
    alert = carol.post(f"{_V3}/rules/{heart}/evaluate", json=reading).json()
    assert alert["triggered"] is True
    assert alert["notifications"][0]["metadata"] == {
        "rule_id": heart,
        "metric_values": {"heart_rate": 120.0},
    }
    assert carol.post(_WITHDRAW).json() == {"withdrawn": True}

    kept = _v3_inbox(carol, "v3-alert")
    assert [item["metadata"]["rule_id"] for item in kept] == [streak]


@pytest.mark.parametrize(
    "change",
    [
        {"parameters": {"heart_rate": 70.0}},
        {"parameters": {"intensity": 0.5, "restingHR": 58}},
        {"parameters": {"custom": {"heart_rate": 72.0}}},
        {"parameters": {"extra": [{"note": "calm"}, {"hrv": 45.0}]}},
        {"modality_scores": {"audio": 60.0, "HRV": 50.0}},
    ],
)
def test_a_session_record_refuses_keys_named_like_readings(
    app: Any, change: dict[str, Any]
) -> None:
    """Parameters are settings and modality scores rate modalities: readings are refused."""
    dana = _as(app, "session-keys")
    record = {
        "session_id": "s-1",
        "protocol_name": "alpha",
        "duration_seconds": 600.0,
        "phases_completed": 3,
        "total_phases": 3,
        "peak_entrainment": 80.0,
        "average_entrainment": 70.0,
        "final_entrainment": 75.0,
        "peak_coherence": 60.0,
        "average_coherence": 55.0,
        "modality_scores": {"audio": 60.0},
        "parameters": {"intensity": 0.5, "theme": "forest"},
    }
    path = "/api/v2/phase14/adaptive/record-session"
    assert dana.post(path, json=record).status_code == 200
    refused = dana.post(path, json={**record, **change})
    assert refused.status_code == 422
    assert "body readings are not" in refused.text
