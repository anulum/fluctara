# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal study health records under the biometric choice
"""Personal study health records are kept only while ``PUR-BIOMETRIC`` allows collection.

Owner decisions #24 (typed health self-reports) and 2026-12-16 (safety stops and withdrawal
scope): observations, deviations and reported event text need the choice; a manual stop or an
adverse event at the stop threshold always stops the study and keeps only a fixed sentence
without it; withdrawal or refusal deletes the health records and keeps the study.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.contracts.self_tracking_results import StudyEventCreate
from fluctara.contracts.self_tracking_study import EventKind
from fluctara.db import field_seal
from fluctara.db.engine import get_session
from fluctara.db.models import SelfTrackingEventRecord, SelfTrackingPeriodRecord
from fluctara.experiments.health_records import (
    MANUAL_STOP_SENTENCE,
    SAFETY_STOP_SENTENCE,
    forget_study_health_records,
)
from fluctara.experiments.persistence import StudyConflictError
from fluctara.experiments.store import SelfTrackingStudyStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.registry import notice_version_for
from fluctara.server import create_app
from tests.integration.test_experiment_studio_routes import _programme, _qualification
from tests.report_order_support import withdraw_during_insert

API = "/api/v1/self-tracking-studies"
_CONSENT = "/api/v1/privacy/consent"
_BIOMETRIC = "PUR-BIOMETRIC"
_FIXTURES = Path("tests/fixtures")


@pytest.fixture(autouse=True)
def _rights(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Give each test its own rights store, so choices never meet across tests."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "study-rights.db"))
    reset_rights_store()
    try:
        yield
    finally:
        reset_rights_store()


@pytest.fixture(scope="module")
def app() -> FastAPI:
    """Build one application for the module; accounts keep the tests apart."""
    return create_app()


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    """Load the programme, qualification and outcome registry fixtures."""
    names = {
        "programme": "programme_catalogue_v1.json",
        "qualification": "qualification_claim_v1_examples.json",
        "outcome": "outcome_registry_v1_examples.json",
    }
    return {
        key: cast(dict[str, Any], json.loads((_FIXTURES / name).read_text(encoding="utf-8")))
        for key, name in names.items()
    }


def _as(app: FastAPI, user: str) -> TestClient:
    """Return a client authenticated as ``user``."""
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(user, get_auth_secret())}"
    return client


def _choose(client: TestClient, granted: bool) -> None:
    """Record the caller's biometric choice through the consent route."""
    reply = client.post(_CONSENT, json={"purpose": _BIOMETRIC, "granted": granted})
    assert reply.status_code == 200, reply.text


def _study(
    app: FastAPI, examples: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> tuple[str, TestClient, dict[str, Any]]:
    """Create a fresh account with one active study and return its id, client and protocol."""
    user = f"study-{uuid4().hex[:12]}"
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user)
    client = _as(app, user)
    labels = (f"a{uuid4().hex[:10]}", f"b{uuid4().hex[:10]}")
    choices = []
    for label in labels:
        programme, _ = _programme(client, examples["programme"], label)
        qualification = _qualification(client, examples["qualification"], label, programme)
        choices.append(
            {"programme_id": programme, "version": "1.0.0", "qualification_id": qualification}
        )
    registry = client.post(
        "/api/v1/outcome-registries", json=examples["outcome"]["self_regulation"]
    )
    assert registry.status_code == 201, registry.text
    created = client.post(
        API,
        json={
            "title": "Alpha versus beta focus",
            "programme_a": choices[0],
            "programme_b": choices[1],
            "outcome_registry_id": registry.json()["registry_id"],
            "primary_outcome_id": "measure.session_calm_rating",
            "baseline_days": 2,
            "period_days": 3,
            "washout_days": 1,
            "early_measurement_exclusion_days": 1,
            "cycles": 2,
            "minimum_adherence": 0.8,
            "limitations_acknowledged": True,
        },
    )
    assert created.status_code == 201, created.text
    return user, client, cast(dict[str, Any], created.json()["protocol"])


def _observe(client: TestClient, protocol: dict[str, Any], period: int) -> Any:
    """Post one observation with a value and a note for ``period``."""
    return client.post(
        f"{API}/{protocol['study_id']}/periods/{period}/observation",
        json={
            "protocol_sha256": protocol["protocol_sha256"],
            "adherence": 1.0,
            "outcome_value": 4.0,
            "note": "Slept badly after the session",
        },
    )


def _event(
    client: TestClient, protocol: dict[str, Any], kind: str, severity: str | None = None
) -> Any:
    """Post one event the account holder writes."""
    body: dict[str, Any] = {
        "protocol_sha256": protocol["protocol_sha256"],
        "kind": kind,
        "description": f"Headache during the {kind}",
    }
    if severity is not None:
        body["severity"] = severity
    return client.post(f"{API}/{protocol['study_id']}/events", json=body)


def _rows(user: str) -> tuple[list[str | None], list[dict[str, Any]]]:
    """Read the account's stored observations and events straight from the database."""
    with get_session() as db:
        periods = db.query(SelfTrackingPeriodRecord).filter_by(owner_id=user).all()
        events = db.query(SelfTrackingEventRecord).filter_by(owner_id=user).all()
        return (
            [row.observation_json for row in periods],
            [json.loads(field_seal.unseal(row.event_json)) for row in events],
        )


def _first_measured_period(protocol: dict[str, Any]) -> int:
    """Return the index of the first period that accepts an observation."""
    return int(next(p for p in protocol["schedule"] if p["phase"] != "washout")["period_index"])


def test_health_writes_need_the_choice_and_store_nothing(
    app: FastAPI, examples: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Observations, deviations and an adverse event below the threshold are refused."""
    user, client, protocol = _study(app, examples, monkeypatch)
    period = _first_measured_period(protocol)

    for reply in (
        _observe(client, protocol, period),
        _event(client, protocol, "deviation"),
        _event(client, protocol, "adverse_event", "mild"),
    ):
        assert reply.status_code == 403, reply.text
        detail = reply.json()["detail"]
        assert detail["code"] == "privacy_choice_required"
        assert detail["purpose"] == _BIOMETRIC

    observations, events = _rows(user)
    assert observations == [None] * len(protocol["schedule"])
    assert events == []
    assert client.get(f"{API}/{protocol['study_id']}").json()["status"] == "active"


@pytest.mark.parametrize(
    ("kind", "severity", "kept_kind", "sentence"),
    [
        ("manual_stop", None, "manual_stop", MANUAL_STOP_SENTENCE),
        ("adverse_event", "moderate", "safety_veto", SAFETY_STOP_SENTENCE),
        ("adverse_event", "urgent_help_suggested", "safety_veto", SAFETY_STOP_SENTENCE),
    ],
)
def test_a_stop_without_the_choice_stops_the_study_and_keeps_only_its_sentence(
    app: FastAPI,
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    severity: str | None,
    kept_kind: str,
    sentence: str,
) -> None:
    """A safety stop is never blocked; its description and severity are not kept."""
    user, client, protocol = _study(app, examples, monkeypatch)

    reply = _event(client, protocol, kind, severity)

    assert reply.status_code == 201, reply.text
    snapshot = reply.json()
    assert snapshot["status"] == "stopped"
    assert snapshot["stopped_reason"] == sentence
    assert [(e["kind"], e["description"], e["severity"]) for e in snapshot["events"]] == [
        (kept_kind, sentence, None)
    ]
    _, stored = _rows(user)
    assert [(e["kind"], e["description"], e["severity"]) for e in stored] == [
        (kept_kind, sentence, None)
    ]


def test_with_the_choice_records_are_kept_and_read_back(
    app: FastAPI, examples: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The choice admits observations and event text as before."""
    _, client, protocol = _study(app, examples, monkeypatch)
    _choose(client, True)
    period = _first_measured_period(protocol)

    assert _observe(client, protocol, period).status_code == 200
    assert _event(client, protocol, "deviation").status_code == 201
    stopped = _event(client, protocol, "adverse_event", "severe")

    assert stopped.status_code == 201
    study = client.get(f"{API}/{protocol['study_id']}").json()
    assert [o["note"] for o in study["observations"]] == ["Slept badly after the session"]
    assert [(e["kind"], e["severity"]) for e in study["events"]] == [
        ("deviation", None),
        ("adverse_event", "severe"),
    ]
    assert study["stopped_reason"] == "Headache during the adverse_event"


def test_reads_without_the_choice_leave_the_health_records_out(
    app: FastAPI, examples: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Records kept under an earlier choice are hidden while the choice is absent."""
    user, client, protocol = _study(app, examples, monkeypatch)
    _choose(client, True)
    period = _first_measured_period(protocol)
    assert _observe(client, protocol, period).status_code == 200
    assert _event(client, protocol, "deviation").status_code == 201
    assert _event(client, protocol, "adverse_event", "mild").status_code == 201
    assert _event(client, protocol, "manual_stop").status_code == 201
    get_rights_store().record_grant(
        user, _BIOMETRIC, notice_version_for(_BIOMETRIC), granted=False, decision_code="test"
    )
    study_id = protocol["study_id"]

    for study in (client.get(f"{API}/{study_id}").json(), client.get(API).json()[0]):
        assert study["observations"] == []
        assert [(e["kind"], e["description"]) for e in study["events"]] == [
            ("manual_stop", MANUAL_STOP_SENTENCE)
        ]
        assert study["stopped_reason"] == MANUAL_STOP_SENTENCE
        assert study["status"] == "stopped"
        assert study["protocol"] == protocol
    exported = client.get(f"{API}/{study_id}/export").json()
    assert exported["snapshot"]["observations"] == []
    analysis = client.get(f"{API}/{study_id}/analysis").json()
    assert analysis == exported["analysis"]
    observations, events = _rows(user)
    assert sum(o is not None for o in observations) == 1
    assert len(events) == 3


@pytest.mark.parametrize("ending", ["withdraw", "refuse"])
def test_withdrawal_or_refusal_deletes_health_records_and_keeps_the_study(
    app: FastAPI, examples: dict[str, Any], monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    """Only health records go; the study continues after a new grant; neighbours are untouched."""
    user, client, protocol = _study(app, examples, monkeypatch)
    neighbour, neighbour_client, neighbour_protocol = _study(app, examples, monkeypatch)
    stopped_user, stopped_client, stopped_protocol = _study(app, examples, monkeypatch)
    for each, plan in (
        (client, protocol),
        (neighbour_client, neighbour_protocol),
        (stopped_client, stopped_protocol),
    ):
        _choose(each, True)
        assert _observe(each, plan, _first_measured_period(plan)).status_code == 200
        assert _event(each, plan, "deviation").status_code == 201
        assert _event(each, plan, "adverse_event", "mild").status_code == 201
    assert _event(stopped_client, stopped_protocol, "adverse_event", "severe").status_code == 201

    for each in (client, stopped_client):
        if ending == "withdraw":
            assert each.post(f"{_CONSENT}/withdraw/{_BIOMETRIC}").json() == {"withdrawn": True}
        else:
            _choose(each, False)

    observations, events = _rows(user)
    assert observations == [None] * len(protocol["schedule"])
    assert events == []
    _, stopped_events = _rows(stopped_user)
    assert [(e["kind"], e["description"], e["severity"]) for e in stopped_events] == [
        ("safety_veto", SAFETY_STOP_SENTENCE, None)
    ]
    stopped_study = stopped_client.get(f"{API}/{stopped_protocol['study_id']}").json()
    assert stopped_study["status"] == "stopped"
    assert stopped_study["stopped_reason"] == SAFETY_STOP_SENTENCE
    neighbour_observations, neighbour_events = _rows(neighbour)
    assert sum(o is not None for o in neighbour_observations) == 1
    assert len(neighbour_events) == 2

    _choose(client, True)
    study = client.get(f"{API}/{protocol['study_id']}").json()
    assert study["status"] == "active"
    assert study["protocol"] == protocol
    assert _observe(client, protocol, _first_measured_period(protocol)).status_code == 200


def test_the_forgetter_reports_what_it_removed_and_then_nothing(
    app: FastAPI, examples: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second erasure finds nothing left to remove."""
    user, client, protocol = _study(app, examples, monkeypatch)
    _choose(client, True)
    assert _observe(client, protocol, _first_measured_period(protocol)).status_code == 200
    assert _event(client, protocol, "manual_stop").status_code == 201

    with get_session() as db:
        assert forget_study_health_records(user, db) == 2
    with get_session() as db:
        assert forget_study_health_records(user, db) == 0


def test_a_withdrawal_racing_an_event_leaves_no_reported_text(
    app: FastAPI, examples: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An event held at its insert while the withdrawal starts is erased by that withdrawal."""
    user, client, protocol = _study(app, examples, monkeypatch)
    _choose(client, True)

    withdraw_during_insert(
        client,
        user,
        dict(client.headers),
        f"{API}/{protocol['study_id']}/events",
        {
            "protocol_sha256": protocol["protocol_sha256"],
            "kind": "deviation",
            "description": "Skipped the evening session",
        },
        201,
        table="self_tracking_events",
    )

    _, events = _rows(user)
    assert events == []


def test_the_store_keeps_no_text_only_for_a_stop(
    app: FastAPI, examples: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Called without the choice for anything but a stop, the store refuses and keeps nothing."""
    user, _, protocol = _study(app, examples, monkeypatch)
    deviation = StudyEventCreate(
        protocol_sha256=protocol["protocol_sha256"],
        kind=EventKind.DEVIATION,
        description="Skipped the evening session",
    )

    with get_session() as db, pytest.raises(StudyConflictError, match="only a stop"):
        SelfTrackingStudyStore(db).add_event(user, protocol["study_id"], deviation, keep_text=False)

    assert _rows(user)[1] == []
