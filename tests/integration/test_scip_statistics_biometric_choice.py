# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCIP synchrony readings and stateless statistics need PUR-BIOMETRIC
"""SCIP synchrony readings and the stateless statistics follow the ``PUR-BIOMETRIC`` choice.

Owner decisions 2026-12-16 (the classification and its follow-up for fNIRS mapping and the v3
clinical statistics):

* the stateless statistics take numbers that may be readings, so each checks the choice before
  it computes anything (fail-safe), although nothing is stored;
* a SCIP session record that carries measured synchrony (``pre_session_r_global``,
  ``post_session_r_global``, ``peak_r_global``) needs the choice; a record of settings alone
  does not;
* reads show the synchrony only while the choice allows collection, except the right-of-access
  export, which returns what the store still holds;
* withdrawing the choice clears the synchrony and keeps the sessions and their settings.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.clinical.orm_scip_compat_store import (
    SESSION_READINGS,
    forget_scip_session_readings,
)
from fluctara.db.engine import get_session
from fluctara.platform.auth import create_token, get_auth_secret
from tests.report_order_support import withdraw_during_insert

_SCIP = "/api/v3/scip"
_RESTRICTIONS = "/api/v1/privacy/restrictions"
_WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"
_READINGS = {"pre_session_r_global": 0.4, "post_session_r_global": 0.7, "peak_r_global": 0.8}

STATISTICS: list[tuple[str, dict[str, Any]]] = [
    ("/api/v3/research-core/analysis/ttest", {"pre_data": [4, 5, 4.5], "post_data": [6, 7, 6]}),
    ("/api/v3/research-core/analysis/anova", {"groups": [[1, 2, 3], [4, 5, 7]]}),
    (
        "/api/v1/clinicalvalidation/statistics/effect-size",
        {"group1": [1, 2, 3], "group2": [4, 5, 7]},
    ),
    ("/api/v1/clinicalvalidation/statistics/t-test", {"group1": [1, 2, 3], "group2": [2, 4, 7]}),
    (
        "/api/v1/clinicalvalidation/statistics/responder-rate",
        {"pre_scores": [1, 2, 3], "post_scores": [3, 2, 5], "mcid": 1},
    ),
    ("/api/v1/federated/stats/private", {"values": [0.2, 0.4, 0.9], "epsilon": 4}),
    ("/api/v1/fnirs/mapping/activation", {"channel_values": {"ch1": 0.5, "ch2": 0.7}}),
    (
        "/api/v1/fnirs/mapping/heatmap",
        {"activation_map": {"regions": {"left_pfc": {"normalized": 0.6}}}, "resolution": 10},
    ),
    (
        "/api/v3/clinical/statistics/effect-size",
        {"treatment_scores": [4, 5, 7], "control_scores": [1, 2, 3]},
    ),
    ("/api/v3/clinical/statistics/t-test", {"group1": [1, 2, 3], "group2": [2, 4, 7]}),
    (
        "/api/v3/clinical/statistics/responder-rate",
        {"baseline_scores": [1, 2, 3], "endpoint_scores": [3, 2, 5], "mcid": 1},
    ),
]


def _as(user: str) -> dict[str, str]:
    """Authenticate a synthetic account through the normal verifier."""
    return {"Authorization": f"Bearer {create_token(user, get_auth_secret())}"}


def _account() -> str:
    """Return a fresh account name, so records never meet across tests."""
    return f"scip-choice-{uuid4().hex[:12]}"


def _patient(client: TestClient, user: str) -> str:
    """Create a patient owned by ``user``; patient records need no biometric choice."""
    created = client.post(f"{_SCIP}/patients", headers=_as(user), json={"biological_sex": "female"})
    assert created.status_code == 200, created.text
    return str(created.json()["id"])


def _session(patient: str, readings: bool) -> dict[str, Any]:
    """Return a session record body, with the measured synchrony when ``readings``."""
    body: dict[str, Any] = {
        "patient_id": patient,
        "protocol_type": "alpha_relax",
        "duration_minutes": 20,
        "beat_frequency_hz": 10.0,
        "carrier_frequency_hz": 200.0,
    }
    return {**body, **_READINGS} if readings else body


def _record(
    client: TestClient, user: str, patient: str, session: str, readings: bool = True
) -> int:
    """Record one session and return the status code."""
    reply = client.post(
        f"{_SCIP}/sessions/{session}/record", headers=_as(user), json=_session(patient, readings)
    )
    return reply.status_code


def _history(client: TestClient, user: str, patient: str) -> list[dict[str, Any]]:
    """Return the patient's sessions as the history route shows them."""
    reply = client.get(f"{_SCIP}/sessions/{patient}/history", headers=_as(user))
    assert reply.status_code == 200, reply.text
    return list(reply.json()["sessions"])


def _synchrony(sessions: list[dict[str, Any]]) -> list[list[float | None]]:
    """Return each session's three synchrony values."""
    return [[session[name] for name in SESSION_READINGS] for session in sessions]


def _restrict(client: TestClient, user: str, active: bool) -> None:
    """Restrict or release ``PUR-BIOMETRIC`` processing through the rights route."""
    reply = client.post(
        _RESTRICTIONS,
        headers=_as(user),
        json={"purpose": "PUR-BIOMETRIC", "kind": "restriction", "active": active},
    )
    assert reply.status_code == 200, reply.text


@pytest.mark.parametrize(("path", "body"), STATISTICS)
def test_each_statistic_needs_the_choice_before_it_computes(
    client: TestClient, grant_biometrics: Callable[[str], None], path: str, body: dict[str, Any]
) -> None:
    """Without the choice the statistic answers 403; with it, the result."""
    user = _account()
    refused = client.post(path, headers=_as(user), json=body)
    assert refused.status_code == 403
    assert refused.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    grant_biometrics(user)
    answered = client.post(path, headers=_as(user), json=body)
    assert answered.status_code == 200, answered.text


@pytest.mark.parametrize(
    "path", ["/api/v1/fnirs/mapping/activation", "/api/v1/fnirs/mapping/heatmap"]
)
def test_the_fnirs_demo_maps_need_no_choice(client: TestClient, path: str) -> None:
    """The GET demo maps compute from fixed values, not readings, so they stay open."""
    assert client.get(path, headers=_as(_account())).status_code == 200


def test_a_record_with_synchrony_needs_the_choice_and_settings_alone_do_not(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Measured synchrony is refused and not kept; a settings-only record is kept."""
    user = _account()
    patient = _patient(client, user)
    assert _record(client, user, patient, "with-readings") == 403
    assert _record(client, user, patient, "settings-only", readings=False) == 200
    sessions = _history(client, user, patient)
    assert [session["session_id"] for session in sessions] == ["settings-only"]
    assert sessions[0]["beat_frequency_hz"] == 10.0
    grant_biometrics(user)
    assert _record(client, user, patient, "with-readings") == 200
    assert _synchrony(_history(client, user, patient)) == [[None, None, None], [0.4, 0.7, 0.8]]


def test_reads_hide_the_synchrony_while_restricted_and_the_export_keeps_it(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A restriction hides the readings from every derived read; the export still returns them."""
    user = _account()
    grant_biometrics(user)
    patient = _patient(client, user)
    for index in range(3):
        assert _record(client, user, patient, f"held-{index}") == 200
    headers = _as(user)
    effectiveness = f"{_SCIP}/analytics/effectiveness/alpha_relax"
    assert client.get(effectiveness, headers=headers).json()["sample_size"] == 3
    _restrict(client, user, active=True)
    assert _synchrony(_history(client, user, patient)) == [[None, None, None]] * 3
    timeline = client.get(f"{_SCIP}/patients/{patient}/timeline", headers=headers).json()
    assert _synchrony(timeline["sessions"]) == [[None, None, None]] * 3
    assert client.get(effectiveness, headers=headers).json()["sample_size"] == 0
    causal = client.get(f"{_SCIP}/analytics/causal/alpha_relax", headers=headers).json()
    assert causal["sample_size"] == 0
    predicted = client.get(f"{_SCIP}/predict/{patient}/alpha_relax", headers=headers)
    assert predicted.status_code == 200, predicted.text
    assert client.get(f"{_SCIP}/recommend/{patient}", headers=headers).status_code == 200
    assert client.post(f"{_SCIP}/optimize/{patient}", headers=headers).status_code == 200
    assert _record(client, user, patient, "restricted") == 403
    exported = client.get(f"{_SCIP}/privacy/export/{patient}", headers=headers).json()
    assert _synchrony(exported["sessions"]) == [[0.4, 0.7, 0.8]] * 3
    _restrict(client, user, active=False)
    assert _synchrony(_history(client, user, patient)) == [[0.4, 0.7, 0.8]] * 3


def test_withdrawal_clears_the_synchrony_and_keeps_the_sessions(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """The withdrawal route erases the readings; sessions and settings stay."""
    user = _account()
    grant_biometrics(user)
    patient = _patient(client, user)
    assert _record(client, user, patient, "measured") == 200
    assert _record(client, user, patient, "settings", readings=False) == 200
    assert client.post(_WITHDRAW, headers=_as(user)).json() == {"withdrawn": True}
    grant_biometrics(user)
    sessions = _history(client, user, patient)
    assert sorted(session["session_id"] for session in sessions) == ["measured", "settings"]
    assert _synchrony(sessions) == [[None, None, None]] * 2
    assert {session["carrier_frequency_hz"] for session in sessions} == {200.0}
    exported = client.get(f"{_SCIP}/privacy/export/{patient}", headers=_as(user)).json()
    assert _synchrony(exported["sessions"]) == [[None, None, None]] * 2


def test_the_forgetter_counts_only_sessions_that_held_readings(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """The registered forgetter clears two measured sessions once, then finds nothing."""
    user = _account()
    grant_biometrics(user)
    patient = _patient(client, user)
    for session, readings in (("a", True), ("b", True), ("c", False)):
        assert _record(client, user, patient, session, readings=readings) == 200
    for expected in (2, 0):
        with get_session() as db:
            assert forget_scip_session_readings(user, db) == expected
            db.commit()
    assert _synchrony(_history(client, user, patient)) == [[None, None, None]] * 3


def test_a_record_in_flight_during_withdrawal_leaves_no_synchrony(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A record admitted before the withdrawal finishes first, and the erasure then clears it."""
    user = _account()
    grant_biometrics(user)
    patient = _patient(client, user)
    path = f"{_SCIP}/sessions/in-flight/record"
    withdraw_during_insert(client, user, _as(user), path, _session(patient, True), 200)
    grant_biometrics(user)
    sessions = _history(client, user, patient)
    assert [session["session_id"] for session in sessions] == ["in-flight"]
    assert _synchrony(sessions) == [[None, None, None]]
