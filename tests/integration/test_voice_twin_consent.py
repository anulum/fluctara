# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice twin consent and withdrawal
"""Exercise both versions of the voice twin against the real rights and twin stores."""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret

_V1 = "/api/v1/voiceai/twin"
_V3 = "/api/v3/ai-voice/digital-twin"
_CONSENT = "/api/v1/privacy/consent"
_PROFILE = {"user_id": "shared", "goal": "relaxation", "stress": 0.95}
_CONTEXT = {"available_protocols": ["binaural_relaxation", "gamma_40hz"]}


def _headers(user: str) -> dict[str, str]:
    """Authenticate only the requested owner, independent of the client-chosen twin id."""
    return {"Authorization": f"Bearer {create_token(user, get_auth_secret())}"}


def _assert_denied(client: TestClient, headers: dict[str, str], reason: str) -> None:
    """Check every alias and automatic creation path for the same value-free denial."""
    for method, path, body in (
        ("GET", _V1, None),
        ("GET", _V1 + "/other", None),
        ("POST", _V1, {"stress": 0.9}),
        ("POST", _V1 + "/other", {"focus": 0.6}),
        ("POST", _V3 + "/create", _PROFILE),
        ("POST", _V3 + "/shared/recommend", _CONTEXT),
    ):
        reply = client.request(method, path, headers=headers, json=body)
        assert reply.status_code == 403, path
        detail = reply.json()["detail"]
        assert detail["code"] == "privacy_choice_required"
        assert detail["purpose"] == "PUR-BIOMETRIC"
        assert detail["reason"] == reason


@pytest.mark.parametrize("dedicated", [True, False])
def test_withdrawal_forgets_both_twins_only_for_the_caller(
    client: TestClient, grant_biometrics: Callable[[str], None], dedicated: bool
) -> None:
    """A fresh choice cannot revive levels, profiles or learned recommendations."""
    user = f"twins-{dedicated}"
    other = f"other-{dedicated}"
    first, second = _headers(user), _headers(other)
    grant_biometrics(other)
    assert (
        client.post(
            _CONSENT, headers=first, json={"purpose": "PUR-DEVICE", "granted": True}
        ).status_code
        == 200
    )
    _assert_denied(client, first, "missing_grant")
    grant_biometrics(user)
    assert client.get(_V1, headers=first).json() is None
    for headers, level in ((first, 0.75), (second, 0.84)):
        saved = client.post(_V1 + "/other", headers=headers, json={"stress": level})
        assert saved.json()["stress_level"] == level
        assert client.get(_V1, headers=headers).json() == saved.json()
        assert client.post(_V3 + "/create", headers=headers, json=_PROFILE).status_code == 200
        assert (
            client.post(_V3 + "/shared/recommend", headers=headers, json=_CONTEXT).json()[
                "confidence"
            ]
            > 0.5
        )
    if dedicated:
        assert client.post(_CONSENT + "/withdraw/PUR-BIOMETRIC", headers=first).json() == {
            "withdrawn": True
        }
    else:
        assert (
            client.post(
                _CONSENT, headers=first, json={"purpose": "PUR-BIOMETRIC", "granted": False}
            ).status_code
            == 200
        )
    _assert_denied(client, first, "withdrawn")
    grant_biometrics(user)
    assert client.get(_V1 + "/other", headers=first).json() is None
    assert client.get(_V1, headers=second).json()["stress_level"] == 0.84
    cold = client.post(_V3 + "/fresh/recommend", headers=first, json=_CONTEXT).json()
    assert client.post(_V3 + "/shared/recommend", headers=first, json=_CONTEXT).json() == cold
    assert (
        client.post(_V3 + "/shared/recommend", headers=second, json=_CONTEXT).json()["confidence"]
        > cold["confidence"]
    )
    for headers in (first, second):
        assert client.post(_CONSENT + "/withdraw/PUR-BIOMETRIC", headers=headers).json() == {
            "withdrawn": True
        }
