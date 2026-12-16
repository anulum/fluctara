# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Double-blind study contracts, tickets and protocol building
"""A double-blind protocol commits to a secret allocation and opens one period per day."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from fluctara.contracts.blinded_study import AllocationReveal, PlaybackTicket, allocation_commitment
from fluctara.contracts.self_tracking_study import (
    DOUBLE_BLIND_ACTIVE_SHAM,
    OPEN_LABEL,
    AudioPreset,
    ConditionCode,
    FrozenOutcomeRegistry,
    PeriodPhase,
    StudyCreate,
    StudyProtocol,
)
from fluctara.experiments import assignment, blinded_tickets
from fluctara.experiments.assignment import build_blinded_protocol
from fluctara.experiments.store import SelfTrackingStudyStore

CREATED = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
OUTCOME = FrozenOutcomeRegistry(
    registry_id="registry.personal",
    revision=1,
    registry_sha256="a" * 64,
    primary_outcome_id="measure.calm",
    primary_outcome_label="Calm",
    unit="{score}",
    direction="higher_is_better",
)
AUDIO = {"carrier_hz": 200.0, "beat_hz": 10.0, "session_minutes": 20}
PROGRAMMES = {
    "programme_a": {"programme_id": "programme.a", "version": "1.0.0", "qualification_id": "q.a"},
    "programme_b": {"programme_id": "programme.b", "version": "1.0.0", "qualification_id": "q.b"},
}


def _request(**changes: Any) -> StudyCreate:
    """Return a valid double-blind request with ``changes`` applied."""
    body: dict[str, Any] = {
        "title": "Beat versus sham",
        "masking": DOUBLE_BLIND_ACTIVE_SHAM,
        "audio": AUDIO,
        "outcome_registry_id": "registry.personal",
        "primary_outcome_id": "measure.calm",
        "baseline_days": 1,
        "period_days": 2,
        "washout_days": 1,
        "cycles": 3,
        "limitations_acknowledged": True,
    }
    body.update(changes)
    return StudyCreate.model_validate(body)


def _protocol() -> tuple[StudyProtocol, AllocationReveal]:
    """Build a double-blind protocol and its allocation."""
    return build_blinded_protocol(
        study_id="study-blind", request=_request(), outcome_registry=OUTCOME, created_at=CREATED
    )


@pytest.mark.parametrize(
    ("audio", "message"),
    [
        ({**AUDIO, "carrier_hz": 200.25}, "carrier_hz must be a multiple of 0.5 Hz"),
        ({**AUDIO, "beat_hz": 10.2}, "beat_hz must be a multiple of 0.5 Hz"),
        ({**AUDIO, "carrier_hz": 1000.5}, "less than or equal to 1000"),
        ({**AUDIO, "beat_hz": 0.5}, "greater than or equal to 1"),
        ({**AUDIO, "session_minutes": 61}, "less than or equal to 60"),
    ],
)
def test_the_audio_preset_stays_on_the_seamless_grid_and_in_range(
    audio: dict[str, float], message: str
) -> None:
    """Carrier and beat move in 0.5 Hz steps inside the binaural ranges."""
    with pytest.raises(ValidationError, match=message):
        AudioPreset.model_validate(audio)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"masking": OPEN_LABEL}, "open-label study compares two programmes"),
        (
            {"masking": OPEN_LABEL, "audio": None, **PROGRAMMES, "programme_b": None},
            "two programmes",
        ),
        ({"audio": None}, "plays one audio preset"),
        (PROGRAMMES, "names no programme"),
    ],
)
def test_a_request_matches_its_masking(changes: dict[str, Any], message: str) -> None:
    """Open-label requests name two programmes; double-blind ones one audio preset."""
    with pytest.raises(ValidationError, match=message):
        _request(**changes)


def test_the_blinded_protocol_conceals_every_arm_and_commits_to_them() -> None:
    """No condition is readable; the sealed allocation matches the public commitment."""
    protocol, allocation = _protocol()
    interventions = [p for p in protocol.schedule if p.phase is PeriodPhase.INTERVENTION]
    assert len(interventions) == 6
    assert {p.condition for p in interventions} == {ConditionCode.CONCEALED}
    assert protocol.programme_a is None and protocol.programme_b is None
    assert protocol.audio is not None and protocol.audio.carrier_hz == 200.0
    assert protocol.allocation_commitment_sha256 == allocation_commitment(
        allocation.conditions, allocation.nonce
    )
    pairs = [allocation.conditions[i : i + 2] for i in range(0, 6, 2)]
    assert all(sorted(pair) == [ConditionCode.A, ConditionCode.B] for pair in pairs)
    assert StudyProtocol.model_validate_json(protocol.model_dump_json(by_alias=True)) == protocol


def test_the_allocation_is_secret_and_fresh() -> None:
    """Two protocols from the same request draw independent nonces and commitments."""
    first, first_allocation = _protocol()
    second, second_allocation = _protocol()
    assert first_allocation.nonce != second_allocation.nonce
    assert first.allocation_commitment_sha256 != second.allocation_commitment_sha256


def test_a_tampered_blinded_protocol_fails_its_own_checks() -> None:
    """A revealed condition or a missing commitment does not verify as double-blind."""
    protocol, _ = _protocol()
    payload = json.loads(protocol.model_dump_json(by_alias=True))
    revealed = json.loads(json.dumps(payload))
    revealed["schedule"][1]["condition"] = "A"
    with pytest.raises(ValidationError, match="conceals every condition"):
        StudyProtocol.model_validate(revealed)
    payload.pop("allocation_commitment_sha256")
    with pytest.raises(ValidationError, match="conceals every condition"):
        StudyProtocol.model_validate(payload)


def test_an_open_label_protocol_may_not_conceal() -> None:
    """A concealed condition without the double-blind masking is refused."""
    protocol, _ = _protocol()
    payload = json.loads(protocol.model_dump_json(by_alias=True))
    payload["masking"] = OPEN_LABEL
    with pytest.raises(ValidationError, match="names both programmes"):
        StudyProtocol.model_validate(payload)


def test_open_label_wire_form_and_seed_are_unchanged() -> None:
    """An open-label request yields the seed it had before double-blind studies existed."""
    request = _request(masking=OPEN_LABEL, audio=None, **PROGRAMMES)
    legacy = request.model_dump(mode="json")
    legacy.pop("masking")
    legacy.pop("audio")
    expected = hashlib.sha256(
        json.dumps(
            {"study_id": "study-x", "request": legacy}, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    assert assignment._assignment_seed("study-x", request) == expected


def test_build_blinded_protocol_refuses_an_open_label_request() -> None:
    """The double-blind builder needs a double-blind request."""
    with pytest.raises(ValueError, match="double-blind request"):
        build_blinded_protocol(
            study_id="study-x",
            request=_request(masking=OPEN_LABEL, audio=None, **PROGRAMMES),
            outcome_registry=OUTCOME,
            created_at=CREATED,
        )


def test_a_revealed_allocation_names_only_arms() -> None:
    """A reveal cannot hide a period."""
    with pytest.raises(ValidationError, match="arm A or arm B"):
        AllocationReveal(conditions=(ConditionCode.A, ConditionCode.CONCEALED), nonce="b" * 64)


def test_tickets_open_only_todays_intervention_period(monkeypatch: pytest.MonkeyPatch) -> None:
    """Day 0 is baseline; day 1 opens the first intervention; a ticket changes every day."""
    monkeypatch.setenv("FLUCTARA_STUDY_BLINDING_SECRET", "a-test-blinding-secret")
    protocol, _ = _protocol()
    day = timedelta(days=1)
    assert blinded_tickets.current_intervention(protocol, CREATED) is None
    first = blinded_tickets.current_intervention(protocol, CREATED + day)
    assert first is not None and first.period_index == 1
    assert blinded_tickets.current_intervention(protocol, CREATED + 3 * day) is None
    assert blinded_tickets.study_day(protocol, CREATED - timedelta(seconds=1)) == -1
    ticket = blinded_tickets.ticket_id("study-blind", 1, 1)
    assert len(ticket) == 64
    assert ticket != blinded_tickets.ticket_id("study-blind", 1, 2)
    assert ticket != blinded_tickets.ticket_id("study-blind", 3, 1)
    assert blinded_tickets.ticket_matches("study-blind", 1, 1, ticket)
    assert not blinded_tickets.ticket_matches("study-blind", 1, 2, ticket)
    assert blinded_tickets.ticket_expiry(protocol, 1) == CREATED + 2 * day


def test_the_ticket_key_is_the_explicit_secret_or_an_auth_subkey(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit secret is used as given; otherwise a labelled subkey of the auth secret."""
    monkeypatch.setenv("FLUCTARA_STUDY_BLINDING_SECRET", "explicit")
    assert blinded_tickets.blinding_key() == b"explicit"
    monkeypatch.delenv("FLUCTARA_STUDY_BLINDING_SECRET")
    monkeypatch.setattr(blinded_tickets, "get_auth_secret", lambda: "auth-secret")
    derived = blinded_tickets.blinding_key()
    assert len(derived) == 32 and derived != b"auth-secret"


def test_a_ticket_time_must_carry_its_offset() -> None:
    """A naive expiry is refused rather than guessed."""
    with pytest.raises(ValidationError, match="UTC offset"):
        PlaybackTicket(
            ticket_id="c" * 64,
            period_index=1,
            study_day=1,
            session_minutes=20,
            expires_at=datetime(2026, 12, 2, 8, 0),
        )


def test_only_a_double_blind_protocol_is_stored_with_an_allocation() -> None:
    """The store refuses a blinded protocol without its allocation, before touching the database."""
    protocol, _ = _protocol()
    store = SelfTrackingStudyStore(cast(Session, object()))
    with pytest.raises(ValueError, match="exactly the double-blind protocols"):
        store.create("owner", protocol, None)
