# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness report consent across both public route families
"""Exercise the authenticated APIs and both stores through the registered application."""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine

from fluctara.platform.auth import create_token, get_auth_secret

_V1 = "/api/v1/wellnessai"
_V3 = "/api/v3/wellness-ai"
_CHOICE = "/api/v1/privacy/consent"
_WITHDRAW = _CHOICE + "/withdraw/PUR-BIOMETRIC"
_REPORT = {"metric": "mood", "value": 8.0}
_LEVELS = {"stress_level": 8.0}
_RISK = {"risk_type": "burnout", "indicators": _LEVELS}


def _auth(user: str) -> dict[str, str]:
    """Return a real bearer token for a single test subject."""
    return {"Authorization": f"Bearer {create_token(user, get_auth_secret())}"}


def _protected(user: str) -> Iterator[tuple[str, dict[str, Any] | None]]:
    """Supply valid data to every protected operation, including both path conventions."""
    for base in (_V1, _V3):
        yield base + "/data/record", _REPORT
        yield base + "/data/batch", {"data_points": [_REPORT]}
        yield base + "/risk/assess", _RISK
        yield base + "/risk/monitor", {"indicators": _LEVELS}
        yield base + "/insights/daily", {"features": _LEVELS}
        yield base + "/trends", {"metrics": ["mood"]}
        yield base + f"/dashboard/{user}", None
        yield base + f"/data/{user}/history", None
        yield base + f"/patterns/{user}/mood", None
        yield base + f"/insights/{user}/summary", None
    yield _V1 + "/dashboard", None
    yield _V1 + "/data/history", None
    yield _V1 + "/patterns/mood", None
    yield _V1 + "/insights/summary", None
    yield _V1 + "/predict", {"features": _LEVELS}
    yield _V1 + "/predict/trajectory", {"types": ["mood"]}
    yield _V1 + "/recommendations", {"features": _LEVELS}
    yield _V3 + "/predict", {"prediction_types": ["mood"], "features": _LEVELS}
    yield _V3 + "/predict/trajectory", {"prediction_type": "mood"}
    yield _V3 + "/predict/trajectory", {"prediction_type": "mood", "features": _LEVELS}
    yield _V3 + "/recommendations", {"current_state": _LEVELS, "goals": ["improve_mood"]}
    yield _V3 + "/recommendations", {"current_state": {}, "goals": [], "preferences": _LEVELS}
    yield _V3 + f"/dashboard/{user}/quick-actions", None


def _check_access(client: TestClient, user: str, refusal: str | None) -> None:
    """Verify denial reasons as well as successful processing for the identical requests."""
    headers = _auth(user)
    for path, body in _protected(user):
        response = client.request(
            "GET" if body is None else "POST", path, json=body, headers=headers
        )
        if refusal is None:
            assert response.status_code == 200, path
        else:
            assert response.status_code == 403, path
            detail = response.json()["detail"]
            assert detail["code"] == "privacy_choice_required"
            assert detail["purpose"] == "PUR-BIOMETRIC"
            assert detail["reason"] == refusal


def test_access_follows_the_authenticated_subject_and_purpose(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Other grants cannot substitute for the caller's current choice on any route."""
    user = "wellness-scope"
    headers = _auth(user)
    grant_biometrics("wellness-authorised")
    device = {"purpose": "PUR-DEVICE", "granted": True}
    assert client.post(_CHOICE, headers=headers, json=device).status_code == 200
    _check_access(client, user, "missing_grant")
    grant_biometrics(user)
    assert client.get(_V1 + "/data/history", headers=headers).json()["history"] == []
    assert client.get(_V3 + f"/data/{user}/history", headers=headers).json()["count"] == 0
    _check_access(client, user, None)
    assert client.post(_WITHDRAW, headers=headers).json() == {"withdrawn": True}
    _check_access(client, user, "withdrawn")


@pytest.mark.parametrize("dedicated", [True, False])
def test_only_wellness_records_of_the_withdrawing_account_disappear(
    client: TestClient, grant_biometrics: Callable[[str], None], dedicated: bool
) -> None:
    """Neither withdrawal form revives history or removes unrelated lesson progress."""
    first = f"wellness-first-{dedicated}"
    other = f"wellness-other-{dedicated}"
    me = _auth(first)
    progress = f"/api/v1/education/progress/{first}"
    completion = client.post("/api/v1/education/lessons/safety_guide/complete", headers=me)
    assert completion.status_code == 200
    before = client.get(progress, headers=me).json()["completion_pct"]
    assert before > 0
    points = {
        "data_points": [
            {
                "metric": "mood",
                "value": value,
                "timestamp": f"2026-10-0{day}T10:00:00Z",
                "metadata": {"nested": {"rating": value}},
            }
            for day, value in enumerate((2, 4, 7), 1)
        ]
    }
    for account in (first, other):
        grant_biometrics(account)
        headers = _auth(account)
        for base in (_V1, _V3):
            assert (
                client.post(base + "/data/batch", json=points, headers=headers).status_code == 200
            )
            assert (
                client.post(
                    base + "/data/record", json={"metric": "stress", "value": 9}, headers=headers
                ).status_code
                == 200
            )
        assert client.post(
            _V1 + "/predict/trajectory", json={"types": ["mood"]}, headers=headers
        ).json()["trajectory"]
    if dedicated:
        assert client.post(_WITHDRAW, headers=me).json() == {"withdrawn": True}
    else:
        deny = {"purpose": "PUR-BIOMETRIC", "granted": False}
        assert client.post(_CHOICE, headers=me, json=deny).status_code == 200
    assert client.get(_V1 + "/dashboard", headers=me).status_code == 403
    assert client.get(_V3 + f"/dashboard/{first}", headers=me).status_code == 403
    assert client.get(progress, headers=me).json()["completion_pct"] == before
    grant_biometrics(first)
    assert client.get(_V1 + "/data/history", headers=me).json()["history"] == []
    assert client.get(_V1 + "/insights/summary", headers=me).json()["data_points"] == 0
    assert (
        client.post(_V1 + "/predict/trajectory", json={"types": ["mood"]}, headers=me).json()[
            "trajectory"
        ]
        == []
    )
    assert client.get(_V3 + f"/data/{first}/history", headers=me).json()["data"] == []
    assert client.get(_V3 + f"/dashboard/{first}", headers=me).json()["current_state"] == {}
    assert client.get(_V1 + "/dashboard", headers=_auth(other)).json()["total_data_points"] == 4
    assert (
        client.get(_V3 + f"/dashboard/{other}", headers=_auth(other)).json()["data_points_total"]
        == 4
    )
    assert client.post(_WITHDRAW, headers=_auth(other)).json() == {"withdrawn": True}


def test_calculators_without_reports_and_crisis_contacts_stay_available(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Unaffected catalogues and neutral examples need no choice. Crisis data is never scored."""
    headers = _auth("wellness-no-choice")
    for base in (_V1, _V3):
        for path in ("/predict/types", "/risk/types", "/recommendations/goals", "/model/info"):
            assert client.get(base + path, headers=headers).status_code == 200
        for path, body in (
            ("/predict", {"prediction_types": ["mood"], "features": {}}),
            ("/recommendations", {"goals": ["focus"], "current_state": {}}),
            ("/risk/assess", {"risk_type": "burnout", "indicators": {}}),
            ("/risk/monitor", {"indicators": {}}),
            ("/insights/daily", {"features": {}}),
        ):
            assert client.post(base + path, json=body, headers=headers).status_code == 200
        refusal = client.post(
            base + "/risk/assess",
            json={"risk_type": "crisis", "indicators": _LEVELS},
            headers=headers,
        )
        assert refusal.status_code == 400
        assert refusal.json()["detail"]["crisis_support"]["helplines"]
    multi = client.post(
        _V3 + "/risk/monitor",
        json={"risk_types": ["burnout", "crisis"], "indicators": _LEVELS},
        headers=headers,
    )
    assert multi.status_code == 400
    assert multi.json()["detail"]["error"] == "crisis_risk_not_scored"


def test_withdrawal_removes_a_write_already_past_consent(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Interleave a genuine database write and HTTP withdrawal before the initial row lookup."""
    user = "wellness-overlap"
    headers = _auth(user)
    grant_biometrics(user)
    reached = Event()
    proceed = Event()

    def pause_lookup(
        connection: object,
        cursor: object,
        statement: str,
        parameters: Any,
        context: object,
        executemany: bool,
    ) -> None:
        """Pause only this account's first wellness read on the test database."""
        values = parameters.values() if isinstance(parameters, dict) else parameters
        if (
            "generic_store" in statement
            and "wellnessai" in values
            and user in values
            and not reached.is_set()
        ):
            reached.set()
            assert proceed.wait(timeout=120)

    event.listen(Engine, "before_cursor_execute", pause_lookup)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(client.post, _V1 + "/data/record", headers=headers, json=_REPORT)
            try:
                assert reached.wait(timeout=120)
                withdrawal = pool.submit(client.post, _WITHDRAW, headers=headers)
                deadline = monotonic() + 120
                while True:
                    decision = client.post(
                        "/api/v1/privacy/processing/check",
                        json={"purpose": "PUR-BIOMETRIC", "action": "collect"},
                        headers=headers,
                    )
                    if decision.json()["reason"] == "withdrawn":
                        break
                    assert monotonic() < deadline, "The choice was never withdrawn"
            finally:
                proceed.set()
            assert writer.result(timeout=120).status_code == 200
            assert withdrawal.result(timeout=120).json() == {"withdrawn": True}
    finally:
        event.remove(Engine, "before_cursor_execute", pause_lookup)
    grant_biometrics(user)
    assert client.get(_V1 + "/data/history", headers=headers).json()["history"] == []
