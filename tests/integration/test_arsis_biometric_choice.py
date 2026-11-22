# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS context values need the biometric choice
"""An ARSIS context that supplies a value needs ``PUR-BIOMETRIC``; an empty one does not.

Heart rate, HRV, stress, recovery, sleep and body battery are body readings the caller hands
over, so ``POST /api/v1/arsis/recommendations`` and its ``/api/v2`` alias refuse them with the
shared 403 ``privacy_choice_required`` answer until the choice is given. A request without a
context, with an empty one or with only empty fields stays open; the app sends an empty context
when the user types no value.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.intelligence import arsis
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

_PREFIXES = ("/api/v1/arsis", "/api/v2/arsis")
_FIELDS = (
    "hrv_rmssd",
    "hrv_sdnn",
    "heart_rate",
    "stress_level",
    "recovery_score",
    "sleep_quality",
    "body_battery",
)


@pytest.fixture(scope="module")
def arsis_server() -> Iterator[TestClient]:
    """Run the real application lifecycle once for this module."""
    with TestClient(create_app()) as client:
        yield client


@pytest.fixture()
def caller(
    arsis_server: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A signed-in caller with private ARSIS, database and rights stores and no choices."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "runtime.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    arsis._service = None
    arsis_server.headers["Authorization"] = (
        f"Bearer {create_token('arsis-context-owner', get_auth_secret())}"
    )
    yield arsis_server
    if arsis._service is not None:
        arsis._service.close()
    arsis._service = None
    reset_rights_store()


def _recommend(client: TestClient, prefix: str, body: dict[str, Any]) -> Any:
    """Ask ``prefix`` for recommendations with ``body`` as the caller."""
    return client.post(f"{prefix}/recommendations", json=body)


@pytest.mark.parametrize("prefix", _PREFIXES)
@pytest.mark.parametrize("field", _FIELDS)
def test_any_supplied_value_is_refused_without_the_choice(
    caller: TestClient, prefix: str, field: str
) -> None:
    """One supplied context value is enough for the 403, on both paths."""
    refused = _recommend(caller, prefix, {"biometrics": {field: 50.0}})
    assert refused.status_code == 403, refused.text
    detail = refused.json()["detail"]
    assert (detail["code"], detail["purpose"], detail["reason"]) == (
        "privacy_choice_required",
        "PUR-BIOMETRIC",
        "missing_grant",
    )


@pytest.mark.parametrize("prefix", _PREFIXES)
@pytest.mark.parametrize(
    "body",
    [
        {},
        {"biometrics": None},
        {"biometrics": {}},
        {"biometrics": dict.fromkeys(_FIELDS)},
        {"requested_goal": "focus"},
    ],
    ids=["no-context", "null-context", "empty-context", "only-empty-fields", "goal-only"],
)
def test_a_context_without_values_needs_no_choice(
    caller: TestClient, prefix: str, body: dict[str, Any]
) -> None:
    """Without a supplied value the ranking runs and the state stays unknown."""
    response = _recommend(caller, prefix, body)
    assert response.status_code == 200, response.text
    assert response.json()["user_state"] == "unknown"
    assert response.json()["readiness_score"] is None


def test_the_choice_opens_the_context_and_withdrawal_closes_it(caller: TestClient) -> None:
    """Given, the supplied context shapes the state; withdrawn, it is refused again."""
    granted = caller.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
    )
    assert granted.status_code == 200, granted.text
    for prefix in _PREFIXES:
        response = _recommend(caller, prefix, {"biometrics": {"recovery_score": 0.0}})
        assert response.status_code == 200, response.text
        assert response.json()["user_state"] == "fatigued"
    withdrawn = caller.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
    assert withdrawn.json() == {"withdrawn": True}
    for prefix in _PREFIXES:
        refused = _recommend(caller, prefix, {"biometrics": {"heart_rate": 61.0}})
        assert refused.status_code == 403, refused.text
