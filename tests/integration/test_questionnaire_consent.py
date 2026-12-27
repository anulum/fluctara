# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent for personal questionnaire submissions and history
"""Exercise questionnaire choices through authenticated routes and persisted responses."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

_BASE = "/api/v1/personalization/questionnaires"
_RESPONSES = _BASE + "/responses"
_BATTERY = _BASE + "/recommended-battery"
_CHOICE = "/api/v1/privacy/consent"
_WITHDRAW = _CHOICE + "/withdraw/PUR-BIOMETRIC"
_SESSION = "shared-session"
_BODY = {
    "template_id": "pre_session_v1",
    "session_id": _SESSION,
    "responses": {"mood_baseline": 7, "note": "a personal note"},
}


def _auth(user: str) -> dict[str, str]:
    """Authenticate a single caller without overriding the application's dependencies."""
    return {"Authorization": f"Bearer {create_token(user, get_auth_secret())}"}


def _refused(client: TestClient, user: str, reason: str) -> None:
    """Check both submission paths, both histories and the history-derived recommendation."""
    headers = _auth(user)
    for path in (_RESPONSES, _BASE + "/submit"):
        response = client.post(path, headers=headers, json=_BODY)
        assert response.status_code == 403, path
        assert response.json()["detail"]["reason"] == reason
        assert response.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    for path in (_RESPONSES, _RESPONSES + "/" + _SESSION, _BATTERY):
        response = client.get(path, headers=headers)
        assert response.status_code == 403, path
        assert response.json()["detail"]["reason"] == reason
        assert response.json()["detail"]["code"] == "privacy_choice_required"


def test_templates_remain_available_without_a_biometric_choice(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A choice for a different purpose or account cannot authorise questionnaire data."""
    user = "qr-catalogue"
    headers = _auth(user)
    grant_biometrics("qr-neighbour")
    assert (
        client.post(
            _CHOICE, headers=headers, json={"purpose": "PUR-PERSONALISE", "granted": True}
        ).status_code
        == 200
    )
    _refused(client, user, "missing_grant")
    assert "pre_session_v1" in {row["id"] for row in client.get(_BASE, headers=headers).json()}
    assert client.get(_BASE + "/pre_session_v1", headers=headers).json()["questions"]
    grant_biometrics(user)
    assert client.get(_RESPONSES, headers=headers).json() == {"count": 0, "responses": []}


@pytest.mark.parametrize("explicit_withdrawal", [True, False])
def test_restarting_and_granting_again_cannot_restore_answers(
    client: TestClient, grant_biometrics: Callable[[str], None], explicit_withdrawal: bool
) -> None:
    """Exercise two users sharing a session ID, unlinked answers and an adapted battery."""
    user = f"qr-a-{int(explicit_withdrawal)}"
    other = f"qr-b-{int(explicit_withdrawal)}"
    me, them = _auth(user), _auth(other)
    for account, headers in ((user, me), (other, them)):
        grant_biometrics(account)
        result = client.post(_RESPONSES, headers=headers, json={**_BODY, "user_id": other})
        assert result.status_code == 200
        assert result.json()["user_id"] == account
    unlinked = client.post(_BASE + "/submit", headers=me, json={**_BODY, "session_id": None})
    assert unlinked.status_code == 200
    assert unlinked.json()["session_id"] is None
    assert client.get(_RESPONSES, headers=me).json()["count"] == 2
    assert client.get(_BATTERY, headers=me).json()["reason"] == "post-session follow-up missing"
    if explicit_withdrawal:
        assert client.post(_WITHDRAW, headers=me).json() == {"withdrawn": True}
    else:
        assert (
            client.post(
                _CHOICE, headers=me, json={"purpose": "PUR-BIOMETRIC", "granted": False}
            ).json()["granted"]
            is False
        )

    reset_rights_store()
    restarted = TestClient(create_app())
    _refused(restarted, user, "withdrawn")
    grant_biometrics(user)
    assert restarted.get(_RESPONSES, headers=me).json() == {"count": 0, "responses": []}
    history = _RESPONSES + "/" + _SESSION
    assert restarted.get(history, headers=me).json() == []
    battery = restarted.get(_BATTERY, headers=me).json()
    assert battery["response_count"] == 0
    assert battery["reason"] == "default pre/post battery"
    preserved = restarted.get(history, headers=them).json()
    assert len(preserved) == 1
    assert preserved[0]["responses"] == _BODY["responses"]
    assert client.post(_WITHDRAW, headers=them).json() == {"withdrawn": True}


def test_withdrawal_removes_a_write_already_past_consent(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Interleave a genuine database write and HTTP withdrawal before the insert."""
    user = "qr-overlap"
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
        """Pause only this account's first questionnaire insert on the test database."""
        values = parameters.values() if isinstance(parameters, dict) else parameters
        if (
            "INSERT INTO questionnaire_responses" in statement
            and user in values
            and not reached.is_set()
        ):
            reached.set()
            assert proceed.wait(timeout=120)

    event.listen(Engine, "before_cursor_execute", pause_insert)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(client.post, _RESPONSES, headers=headers, json=_BODY)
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
        event.remove(Engine, "before_cursor_execute", pause_insert)
    grant_biometrics(user)
    assert client.get(_RESPONSES, headers=headers).json()["responses"] == []
