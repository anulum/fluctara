# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Metrics named like body readings follow the biometric choice
"""Caller-named metrics that look like body readings need ``PUR-BIOMETRIC`` and leave with it.

Alert-rule evaluation and session outcomes take a free-form ``metrics`` dictionary and keep
it. A metric named like a reading (``hrv_rmssd``, ``heart_rate`` …) needs the choice; other
metrics do not. Withdrawing the choice deletes the notifications fired from such metrics and
removes such metrics from the outcomes. Temporal channels refuse names like readings, because
that surface is not covered by the choice. Names are compared in field form, so capitals,
outer spaces, hyphens and camel case do not hide a reading.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.notifications as notifications
import fluctara.db.engine as engine_mod
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.privacy.biometric_routes import is_biometric_name
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """The application on a private database and rights store."""
    saved_engine, saved_factory = engine_mod._engine, engine_mod._SessionLocal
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


def _rule(client: TestClient, metric: str) -> None:
    created = client.post(
        "/api/v1/notifications/rules",
        json={
            "name": f"{metric} alert",
            "conditions": [{"metric": metric, "operator": "lt", "threshold": 30}],
            "template_id": "evs_milestone",
            "channels": ["in_app"],
            "cooldown_seconds": 0,
        },
    )
    assert created.status_code == 200, created.text


@pytest.mark.parametrize(
    "name",
    [
        "Heart_Rate",
        "HeartRate",
        "heart-rate",
        " heart_rate ",
        "SpO2",
        "HRV_RMSSD",
        "EEG alpha",
        "hr",
        "restingHR",
        "bpm",
        "\uff28\uff32\uff36",
    ],
)
def test_a_caller_chosen_reading_name_is_recognised_in_any_spelling(name: str) -> None:
    """Capitals, outer spaces, separators, camel case and full-width letters hide nothing."""
    assert is_biometric_name(name)


@pytest.mark.parametrize("name", ["streak_days", "minutes", "focus_minutes", "load", "three"])
def test_a_neutral_name_is_not_a_reading(name: str) -> None:
    """Names that only contain the letters of a reading abbreviation stay neutral."""
    assert not is_biometric_name(name)


@pytest.mark.parametrize("metric", ["hrv_rmssd", "HRV_RMSSD"])
def test_a_reading_named_metric_needs_the_choice_and_its_alert_leaves_with_it(
    app: Any, metric: str
) -> None:
    """A heart metric is refused without the choice; its alert is deleted on withdrawal."""
    alice = _as(app, "metric-alert")
    _rule(alice, metric)
    _rule(alice, "streak_days")
    refused = alice.post("/api/v1/notifications/rules/evaluate", json={"metrics": {metric: 20}})
    assert refused.status_code == 403
    plain = alice.post("/api/v1/notifications/rules/evaluate", json={"metrics": {"streak_days": 3}})
    assert len(plain.json()["fired"]) == 1

    _grant("metric-alert")
    heart = alice.post("/api/v1/notifications/rules/evaluate", json={"metrics": {metric: 20}})
    assert len(heart.json()["fired"]) == 1
    assert len(alice.get("/api/v1/notifications").json()["notifications"]) == 2

    assert alice.post(_WITHDRAW).json() == {"withdrawn": True}

    kept = alice.get("/api/v1/notifications").json()["notifications"]
    assert [item["metadata"] for item in kept] == [{"streak_days": 3.0}]


def test_stored_metadata_that_is_not_an_object_does_not_stop_the_withdrawal(
    app: Any, tmp_path: Path
) -> None:
    """Rows whose stored metadata is ``null``, a list or a number stay; the heart alert goes."""
    erin = _as(app, "metric-legacy-rows")
    _rule(erin, "heart_rate")
    _rule(erin, "streak_days")
    _grant("metric-legacy-rows")
    for metrics in ({"streak_days": 1}, {"streak_days": 2}, {"streak_days": 3}, {"heart_rate": 20}):
        fired = erin.post("/api/v1/notifications/rules/evaluate", json={"metrics": metrics})
        assert len(fired.json()["fired"]) == 1
    with closing(sqlite3.connect(tmp_path / "app.db")) as db:
        plain = [
            row[0]
            for row in db.execute(
                "SELECT id FROM notifications WHERE metadata_json LIKE '%streak_days%' ORDER BY id"
            )
        ]
        for row_id, stored in zip(plain, ("null", "[1]", "42"), strict=True):
            db.execute("UPDATE notifications SET metadata_json=? WHERE id=?", (stored, row_id))
        db.commit()

    assert erin.post(_WITHDRAW).json() == {"withdrawn": True}

    with closing(sqlite3.connect(tmp_path / "app.db")) as db:
        left = sorted(row[0] for row in db.execute("SELECT metadata_json FROM notifications"))
    assert left == ["42", "[1]", "null"]


def test_outcome_metrics_named_like_readings_need_the_choice_and_leave_with_it(app: Any) -> None:
    """A heart metric is refused, recorded, then removed; the rating and other accounts stay."""
    bob = _as(app, "metric-outcome")
    blueprint = bob.post("/api/v3/ai-gen/generate", json={"goal": "relaxation"}).json()
    outcome = {"blueprint_id": blueprint["blueprint_id"], "rating": 4}
    with_heart = {**outcome, "metrics": {"heart_rate": 61.0, "minutes": 20.0}}
    assert bob.post("/api/v3/ai-gen/outcomes", json=with_heart).status_code == 403
    spaced = {**outcome, "metrics": {" HRV ": 40.0}}
    assert bob.post("/api/v3/ai-gen/outcomes", json=spaced).status_code == 403
    plain = bob.post("/api/v3/ai-gen/outcomes", json={**outcome, "metrics": {"minutes": 5.0}})
    assert plain.status_code == 200

    _grant("metric-outcome")
    assert bob.post("/api/v3/ai-gen/outcomes", json=with_heart).status_code == 200
    dana = _as(app, "metric-outcome-other")
    _grant("metric-outcome-other")
    her_blueprint = dana.post("/api/v3/ai-gen/generate", json={"goal": "focus"}).json()
    hers = {
        "blueprint_id": her_blueprint["blueprint_id"],
        "rating": 5,
        "metrics": {"heart_rate": 70.0},
    }
    assert dana.post("/api/v3/ai-gen/outcomes", json=hers).status_code == 200
    assert bob.post(_WITHDRAW).json() == {"withdrawn": True}

    recorded = bob.get("/api/v3/ai-gen/outcomes").json()["outcomes"]
    assert sorted(item["metrics"].get("minutes", 0.0) for item in recorded) == [5.0, 20.0]
    assert all("heart_rate" not in item["metrics"] for item in recorded)
    assert {item["rating"] for item in recorded} == {4}
    other = dana.get("/api/v3/ai-gen/outcomes").json()["outcomes"]
    assert [item["metrics"] for item in other] == [{"heart_rate": 70.0}]


@pytest.mark.parametrize("channel", ["heart_rate", "HeartRate", "SpO2", "hr"])
@pytest.mark.parametrize("path", ["/api/v1/temporal/ingest", "/api/v1/temporal/ingest/batch"])
def test_temporal_channels_refuse_reading_named_channels(app: Any, path: str, channel: str) -> None:
    """A channel named like a reading is refused for everyone; a neutral channel is kept."""
    carol = _as(app, "temporal-channel")
    _grant("temporal-channel")

    def body(channel: str) -> Any:
        item = {"channel": channel, "value": 42.0}
        return [item] if path.endswith("batch") else item

    refused = carol.post(path, json=body(channel))
    assert refused.status_code == 422
    assert "temporal channels are not covered by the biometric choice" in refused.text
    assert carol.post(path, json=body("focus_minutes")).status_code == 200
