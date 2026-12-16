# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Double-blind active versus sham personal studies through the routes
"""A double-blind study plays one concealed arm per day and reveals the allocation at its end."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

import fluctara.experiments.store as store_module
from fluctara.contracts.blinded_study import allocation_commitment
from fluctara.contracts.self_tracking_results import StudyExport
from fluctara.contracts.self_tracking_study import ConditionCode, FrozenAudioPreset
from fluctara.experiments.active_sham import render_arm
from tests.integration.test_experiment_studio_routes import (  # noqa: F401 - shared fixtures
    API,
    _as,
    _fresh_db,
    _setup,
)
from tests.integration.test_experiment_studio_routes import (
    examples as examples,  # shared module fixture, used by name
)

AUDIO = {"carrier_hz": 200.0, "beat_hz": 10.0, "session_minutes": 20}


def _on_day(monkeypatch: pytest.MonkeyPatch, days: int) -> None:
    """Move the study store's clock ``days`` days ahead of the real time."""
    real = datetime

    class Shifted(datetime):
        """A clock ``days`` days ahead."""

        @classmethod
        def now(cls, tz: Any = None) -> Shifted:
            """Return the shifted time."""
            moved = real.now(tz) + timedelta(days=days)
            return cast(Shifted, moved)

    monkeypatch.setattr(store_module, "datetime", Shifted)


def _blinded(
    monkeypatch: pytest.MonkeyPatch, examples: dict[str, Any], user: str = "owner-blinded"
) -> tuple[TestClient, dict[str, Any]]:
    """Create a double-blind study and return its client and protocol."""
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", user)
    client = _as(user)
    registry = client.post(
        "/api/v1/outcome-registries", json=examples["outcome"]["self_regulation"]
    )
    assert registry.status_code == 201, registry.text
    created = client.post(
        API,
        json={
            "title": "Beat versus sham",
            "masking": "double_blind_active_sham",
            "audio": AUDIO,
            "outcome_registry_id": registry.json()["registry_id"],
            "primary_outcome_id": "measure.session_calm_rating",
            "baseline_days": 1,
            "period_days": 2,
            "washout_days": 1,
            "cycles": 2,
            "limitations_acknowledged": True,
        },
    )
    assert created.status_code == 201, created.text
    return client, cast(dict[str, Any], created.json())


def _period(client: TestClient, protocol: dict[str, Any], index: int, step: str) -> str:
    """Return the route of a period's playback ``step``."""
    return f"{API}/{protocol['study_id']}/periods/{index}/{step}"


def test_a_double_blind_study_is_created_concealed(
    monkeypatch: pytest.MonkeyPatch, examples: dict[str, Any]
) -> None:
    """The protocol names the preset and a commitment, never a condition or a programme."""
    _, snapshot = _blinded(monkeypatch, examples)
    protocol = snapshot["protocol"]
    assert protocol["masking"] == "double_blind_active_sham"
    assert protocol["audio"]["carrier_hz"] == 200.0
    assert protocol["audio"]["renderer"] == "active_sham_loop_v1"
    assert len(protocol["allocation_commitment_sha256"]) == 64
    assert "programme_a" not in protocol and "programme_b" not in protocol
    conditions = {p["condition"] for p in protocol["schedule"] if p["phase"] == "intervention"}
    assert conditions == {"concealed"}
    assert "allocation" not in snapshot and "playbacks" not in snapshot


def test_an_open_label_study_keeps_its_wire_form_and_has_no_playback(
    monkeypatch: pytest.MonkeyPatch, examples: dict[str, Any]
) -> None:
    """Open-label studies carry none of the new fields and refuse every playback step."""
    client, body, _ = _setup(monkeypatch, examples)
    created = client.post(API, json=body)
    assert created.status_code == 201, created.text
    snapshot = created.json()
    for name in ("audio", "allocation_commitment_sha256"):
        assert name not in snapshot["protocol"]
    assert "allocation" not in snapshot and "playbacks" not in snapshot
    refused = client.post(_period(client, snapshot["protocol"], 1, "playback-ticket"))
    assert refused.status_code == 409
    assert refused.json()["detail"] == "only a double-blind study plays concealed periods"


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        (
            {"programme_a": {"programme_id": "p.a", "version": "1.0.0", "qualification_id": "q"}},
            422,
        ),
        ({"audio": {**AUDIO, "beat_hz": 10.25}}, 422),
        ({"audio": None}, 422),
    ],
)
def test_a_double_blind_request_must_be_well_formed(
    monkeypatch: pytest.MonkeyPatch, examples: dict[str, Any], changes: dict[str, Any], status: int
) -> None:
    """Programmes, an off-grid preset or a missing preset are refused."""
    client, snapshot = _blinded(monkeypatch, examples)
    body = {
        "title": "Beat versus sham",
        "masking": "double_blind_active_sham",
        "audio": AUDIO,
        "outcome_registry_id": snapshot["protocol"]["outcome_registry"]["registry_id"],
        "primary_outcome_id": "measure.session_calm_rating",
        "washout_days": 1,
        "limitations_acknowledged": True,
        **changes,
    }
    assert client.post(API, json=body).status_code == status


def test_a_period_plays_with_todays_ticket_and_reveals_its_arm_at_the_end(
    monkeypatch: pytest.MonkeyPatch, examples: dict[str, Any]
) -> None:
    """Ticket, sound, confirmation and observation in order; the stop reveals the allocation."""
    client, snapshot = _blinded(monkeypatch, examples)
    protocol = snapshot["protocol"]
    assert client.post(_period(client, protocol, 1, "playback-ticket")).status_code == 409

    _on_day(monkeypatch, 1)
    ticket = client.post(_period(client, protocol, 1, "playback-ticket"))
    assert ticket.status_code == 200, ticket.text
    issued = ticket.json()
    assert issued["study_day"] == 1 and issued["session_minutes"] == 20
    assert client.post(_period(client, protocol, 3, "playback-ticket")).status_code == 409

    wrong = client.get(_period(client, protocol, 1, "blinded-audio"), params={"ticket": "0" * 64})
    assert wrong.status_code == 409
    sound = client.get(
        _period(client, protocol, 1, "blinded-audio"), params={"ticket": issued["ticket_id"]}
    )
    assert sound.status_code == 200
    assert sound.headers["content-type"] == "audio/wav"
    assert sound.headers["cache-control"] == "no-store"
    assert len(sound.content) == 3_840_044

    observe = {
        "protocol_sha256": protocol["protocol_sha256"],
        "adherence": 1.0,
        "outcome_value": 4.0,
    }
    early = client.post(_period(client, protocol, 1, "observation"), json=observe)
    assert early.status_code == 409
    assert early.json()["detail"] == "confirm this period's playback before its observation"
    receipt = {"ticket_id": issued["ticket_id"], "listened_seconds": 1_200}
    confirmed = client.post(_period(client, protocol, 1, "playback"), json=receipt)
    assert confirmed.status_code == 200, confirmed.text
    again = client.post(_period(client, protocol, 1, "playback"), json=receipt)
    assert again.json() == confirmed.json()
    assert client.post(_period(client, protocol, 1, "observation"), json=observe).status_code == 200

    active = client.get(f"{API}/{protocol['study_id']}").json()
    assert "allocation" not in active and len(active["playbacks"]) == 1
    concealed = client.get(f"{API}/{protocol['study_id']}/analysis").json()
    assert concealed["condition_a"]["observed_periods"] == 0
    assert concealed["condition_b"]["observed_periods"] == 0

    _on_day(monkeypatch, 2)
    stale = client.get(
        _period(client, protocol, 1, "blinded-audio"), params={"ticket": issued["ticket_id"]}
    )
    assert stale.status_code == 409
    stale_receipt = client.post(_period(client, protocol, 1, "playback"), json=receipt)
    assert stale_receipt.status_code == 409
    assert stale_receipt.json()["detail"] == "the ticket does not open this period today"
    today = client.post(_period(client, protocol, 1, "playback-ticket")).json()
    second = client.post(
        _period(client, protocol, 1, "playback"),
        json={"ticket_id": today["ticket_id"], "listened_seconds": 60},
    )
    assert second.status_code == 409
    assert second.json()["detail"] == "this period's playback is already confirmed"

    stop = client.post(
        f"{API}/{protocol['study_id']}/events",
        json={
            "protocol_sha256": protocol["protocol_sha256"],
            "kind": "manual_stop",
            "description": "Ending early",
        },
    )
    assert stop.status_code == 201, stop.text
    ended = stop.json()
    assert ended["status"] == "stopped"
    allocation = ended["allocation"]
    arms = tuple(ConditionCode(item) for item in allocation["conditions"])
    assert protocol["allocation_commitment_sha256"] == allocation_commitment(
        arms, allocation["nonce"]
    )
    preset = FrozenAudioPreset.model_validate(protocol["audio"])
    assert sound.content == render_arm(preset, arms[0]).wav()
    revealed = client.get(f"{API}/{protocol['study_id']}/analysis").json()
    first = "condition_a" if arms[0] is ConditionCode.A else "condition_b"
    assert revealed[first]["observed_periods"] == 1
    exported = client.get(f"{API}/{protocol['study_id']}/export")
    assert StudyExport.model_validate(exported.json()).snapshot.allocation is not None
    assert client.post(_period(client, protocol, 1, "playback-ticket")).status_code == 409


def test_another_account_cannot_reach_the_study(
    monkeypatch: pytest.MonkeyPatch, examples: dict[str, Any]
) -> None:
    """A foreign identifier is indistinguishable from a missing one."""
    _, snapshot = _blinded(monkeypatch, examples)
    _on_day(monkeypatch, 1)
    other = _as("owner-other")
    refused = other.post(_period(other, snapshot["protocol"], 1, "playback-ticket"))
    assert refused.status_code == 404
