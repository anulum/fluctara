# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol tuning and scripts need the biometric choice for biometrics
"""Requests that carry biometrics need ``PUR-BIOMETRIC``; requests without them do not.

Protocol tuning keeps the last biometrics in a session and achievement scores computed from
them; scripts keep a state label computed from a biometric context. Withdrawing the choice
drops those sessions, scores and labelled scripts with the sessions running them, while
ratings, counts and scripts made without a biometric context stay.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

import fluctara.api.v1.aicompat as tuning
import fluctara.api.v1.aicontentcompat as scripts
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_AI = "/api/v3/ai"
_CONTENT = "/api/v5/ai-content"
_BIO = {"heart_rate": 64.0, "hrv_rmssd": 45.0, "eeg_alpha": 40.0}
_CONTEXT = {"heart_rate": 64.0, "hrv": 45.0, "stress_index": 75.0}


def _clear() -> None:
    for store in (tuning._sessions, tuning._profiles, scripts._content_store):
        store.clear()
    scripts._active_sessions.clear()


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Empty process stores, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    _clear()
    yield
    _clear()
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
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


def _assert_refused(response: Response) -> None:
    assert response.status_code == 403
    detail = response.json()["detail"]
    assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")


def test_biometric_requests_are_refused_and_plain_requests_stay_open() -> None:
    """Every request that carries biometrics answers 403; the others still work."""
    alice = _as("ai-consent")
    plain = alice.post(f"{_AI}/session/start", json={"goal": "focus"})
    assert plain.status_code == 200
    session_id = plain.json()["session_id"]
    assert alice.post(f"{_AI}/predict/outcome", json={"goal": "focus"}).status_code == 200
    script = alice.post(f"{_CONTENT}/generate", json={"intent": "focus"})
    assert script.status_code == 200
    assert script.json()["reported_state"] == "unknown"
    for response in (
        alice.post(f"{_AI}/session/start", json={"goal": "focus", "initial_biometrics": _BIO}),
        alice.post(
            f"{_AI}/session/update",
            json={"session_id": session_id, "current_biometrics": _BIO},
        ),
        alice.post(f"{_AI}/session/end", json={"session_id": session_id, "final_biometrics": _BIO}),
        alice.post(f"{_AI}/predict/outcome", json={"goal": "focus", "current_biometrics": _BIO}),
        alice.post(
            f"{_AI}/protocol/optimize",
            json={"goal": "focus", "current_protocol": {}, "current_biometrics": _BIO},
        ),
        alice.post(f"{_CONTENT}/generate", json={"intent": "focus", "biometric_context": _CONTEXT}),
        alice.post(
            f"{_CONTENT}/adapt",
            json={"session_id": "absent", "biometric_context": _CONTEXT},
        ),
        alice.post(
            f"{_CONTENT}/dynamic-mix", json={"intent": "focus", "biometric_context": _CONTEXT}
        ),
    ):
        _assert_refused(response)


def test_withdrawal_drops_scores_sessions_and_labelled_scripts() -> None:
    """Biometric traces go; ratings, counts and an unlabelled script stay."""
    _grant("ai-withdraw")
    alice = _as("ai-withdraw")
    first = alice.post(f"{_AI}/session/start", json={"goal": "focus", "initial_biometrics": _BIO})
    ended = alice.post(
        f"{_AI}/session/end",
        json={"session_id": first.json()["session_id"], "final_biometrics": _BIO, "user_rating": 4},
    )
    assert ended.status_code == 200
    open_id = alice.post(
        f"{_AI}/session/start", json={"goal": "focus", "initial_biometrics": _BIO}
    ).json()["session_id"]
    before = alice.post(f"{_AI}/recommendations", json={"goal": "focus"}).json()
    assert before["session_count_for_goal"] == 1
    labelled = alice.post(
        f"{_CONTENT}/generate", json={"intent": "focus", "biometric_context": _CONTEXT}
    ).json()["content_id"]
    plain = alice.post(f"{_CONTENT}/generate", json={"intent": "focus"}).json()["content_id"]
    running = alice.post(f"{_CONTENT}/session/start", json={"content_id": labelled}).json()[
        "session_id"
    ]

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert alice.get(f"{_AI}/session/{open_id}/status").json()["active"] is False
    after = alice.post(f"{_AI}/recommendations", json={"goal": "focus"}).json()
    assert (after["session_count_for_goal"], after["mean_achievement_so_far"]) == (0, None)
    assert tuning._profiles["ai-withdraw"]["ratings"] == [4.0]
    assert tuning._profiles["ai-withdraw"]["session_count"] == 1
    assert alice.get(f"{_CONTENT}/content/{labelled}").status_code == 404
    assert alice.get(f"{_CONTENT}/content/{plain}").status_code == 200
    assert alice.post(f"{_CONTENT}/session/{running}/complete").status_code == 404


def test_forgetting_counts_and_creates_nothing() -> None:
    """Forgetting an unknown account changes nothing and creates no profile."""
    nobody = cast("Session", None)
    assert tuning.forget_tuning_biometrics("ai-nobody", nobody) == 0
    assert scripts.forget_script_biometrics("ai-nobody", nobody) == 0
    assert "ai-nobody" not in tuning._profiles
