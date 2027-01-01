# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Using retained effectiveness scores with permission
"""Check the published effectiveness operations through the owner's account."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.effectiveness_compat import EffectivenessCompatibilityService
from fluctara.api.v1.privacy import get_rights_store, require_biometric_choice
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.registry import notice_version_for
from tests.overtaking_support import held_after_check, renew_elsewhere

ROOT = "/api/v2/effectiveness"
BASELINE = ROOT + "/baseline"
CALCULATE = ROOT + "/calculate"
SCORE = ROOT + "/session/training"
STATISTICS = ROOT + "/statistics/me"
PURPOSE = "PUR-BIOMETRIC"
WITHDRAW = "/api/v1/privacy/consent/withdraw/" + PURPOSE


def measurements(owner: str, value: float = 55.0) -> dict[str, object]:
    """Use the same named session for every account."""
    return {
        "user_id": owner,
        "session_id": "training",
        "goal": "relaxation",
        "measurements": [{"hrv_rmssd": value, "stress_index": 25.0}],
    }


@contextmanager
def scored(app: FastAPI, grant: Callable[[str], None]) -> Iterator[tuple[TestClient, str]]:
    """Use real requests from a new account and clear its data afterwards."""
    owner = uuid4().hex[:16]
    grant(owner)
    with closing(TestClient(app)) as caller:
        caller.headers["Authorization"] = "Bearer " + create_token(owner, get_auth_secret())
        try:
            initial = {"user_id": owner, "heart_rate_avg": 70.0, "hrv_rmssd": 48.0}
            assert caller.post(BASELINE, json=initial).is_success
            calculated = caller.post(CALCULATE, json=measurements(owner))
            assert calculated.is_success
            assert caller.get(BASELINE + "/me").json()["baseline"]["hrv_rmssd"] == 48
            assert caller.get(SCORE).json() == calculated.json()
            assert caller.get(STATISTICS).json()["session_count"] == 1
            yield caller, owner
        finally:
            assert caller.post(WITHDRAW).is_success


def pause(caller: TestClient, active: bool) -> None:
    """Toggle only the caller's processing restriction."""
    response = caller.post(
        "/api/v1/privacy/restrictions",
        json={"purpose": PURPOSE, "kind": "restriction", "active": active},
    )
    assert response.is_success and response.json()["active"] is active


@pytest.mark.parametrize("reason", ["restricted", "expired"])
def test_effectiveness_retained_data_and_public_definitions(
    app: FastAPI, grant_biometrics: Callable[[str], None], reason: str
) -> None:
    """Keep definitions usable and retain the original score through a temporary refusal."""
    with scored(app, grant_biometrics) as (caller, owner):
        previous = caller.get(SCORE).json()
        if reason == "restricted":
            pause(caller, True)
        else:
            get_rights_store().record_grant(
                owner,
                PURPOSE,
                notice_version_for(PURPOSE),
                granted=True,
                decision_code="test.expired",
                expires_at="2001-01-01T00:00:00Z",
            )
        for endpoint in ("/levels", "/goals", "/metrics"):
            assert caller.get(ROOT + endpoint).is_success
        answers = (
            caller.get(BASELINE + "/me"),
            caller.get(SCORE),
            caller.get(STATISTICS),
            caller.post(BASELINE, json={"user_id": owner, "hrv_rmssd": 75.0}),
            caller.post(CALCULATE, json=measurements(owner, 90.0)),
        )
        if reason == "restricted":
            pause(caller, False)
        else:
            grant_biometrics(owner)
        assert caller.get(SCORE).json() == previous
        assert caller.get(BASELINE + "/me").json()["baseline"]["hrv_rmssd"] == 48
        assert [a.status_code for a in answers] == [403] * len(answers)
        for answer in answers:
            assert answer.json()["detail"]["reason"] == reason
            assert "overall_score" not in answer.text and "hrv_rmssd" not in answer.text


def test_withdrawn_scores_stay_empty_without_affecting_another_account(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """Existing callers can still distinguish an empty profile and a missing score."""
    with (
        scored(app, grant_biometrics) as (first, owner),
        scored(app, grant_biometrics) as (other, _),
    ):
        other_score = other.get(SCORE).json()
        assert first.post(WITHDRAW).is_success
        assert first.get(BASELINE + "/me").json()["has_baseline"] is False
        assert first.get(SCORE).status_code == 404
        assert first.get(STATISTICS).json()["session_count"] == 0
        grant_biometrics(owner)
        assert first.get(SCORE).status_code == 404
        assert other.get(SCORE).json() == other_score


@pytest.mark.parametrize("endpoint", ["baseline", "score", "summary", "save", "calculate"])
def test_a_late_pause_discards_the_result(
    app: FastAPI, grant_biometrics: Callable[[str], None], endpoint: str
) -> None:
    """Preserve the prior data if permission changes before the request finishes."""
    with scored(app, grant_biometrics) as (caller, owner), closing(TestClient(app)) as other:
        other.headers["Authorization"] = caller.headers["Authorization"]
        before = [caller.get(path).json() for path in (BASELINE + "/me", SCORE, STATISTICS)]
        service = EffectivenessCompatibilityService
        method, path, data, check = {
            "baseline": ("GET", BASELINE + "/me", None, service.get_baseline.__code__),
            "score": ("GET", SCORE, None, service.get_session_score.__code__),
            "summary": ("GET", STATISTICS, None, service.get_user_statistics.__code__),
            "save": (
                "POST",
                BASELINE,
                {"user_id": owner, "hrv_rmssd": 95.0},
                service.set_baseline.__code__,
            ),
            "calculate": (
                "POST",
                CALCULATE,
                measurements(owner, 90.0),
                service.calculate_session_effectiveness.__code__,
            ),
        }[endpoint]
        with ThreadPoolExecutor(1) as pool, held_after_check(check) as (ready, resume):
            result = pool.submit(caller.request, method, path, json=data)
            assert ready.wait(60)
            pause(other, True)
            resume.set()
            response = result.result(timeout=60)
        pause(other, False)
        after = [caller.get(path).json() for path in (BASELINE + "/me", SCORE, STATISTICS)]
        assert (response.status_code, before == after) == (403, True)
        assert response.json()["detail"]["reason"] == "restricted"


def test_a_delayed_measurement_leaves_a_new_grant_untouched(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """Do not let a superseded request replace a newer baseline."""
    with scored(app, grant_biometrics) as (caller, owner), closing(TestClient(app)) as other:
        other.headers["Authorization"] = caller.headers["Authorization"]
        with (
            ThreadPoolExecutor(1) as pool,
            held_after_check(require_biometric_choice.__code__) as (ready, resume),
        ):
            reply = pool.submit(caller.post, BASELINE, json={"user_id": owner, "hrv_rmssd": 95.0})
            assert ready.wait(30)
            renew_elsewhere(owner, PURPOSE)
            assert other.post(BASELINE, json={"user_id": owner, "hrv_rmssd": 62.0}).is_success
            resume.set()
            response = reply.result(timeout=60)
        assert response.status_code == 403
        assert response.json()["detail"]["reason"] == "choice_changed"
        assert caller.get(BASELINE + "/me").json()["baseline"]["hrv_rmssd"] == 62.0
        assert caller.get(SCORE).status_code == 404


def test_effectiveness_answers_do_not_stay_in_shared_or_private_caches(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """A response carrying personal data asks browsers and intermediaries to skip storage."""
    with scored(app, grant_biometrics) as (caller, owner):
        for answer in (
            caller.get(BASELINE + "/me"),
            caller.get(SCORE),
            caller.get(STATISTICS),
            caller.post(BASELINE, json={"user_id": owner}),
            caller.post(CALCULATE, json=measurements(owner)),
        ):
            assert answer.is_success
            assert answer.headers["cache-control"] == "private, no-store"
            assert "etag" not in answer.headers


def test_an_interrupted_seventeenth_score_cannot_evict_a_retained_result(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """A refused insertion leaves the retained set and its order unchanged."""
    with scored(app, grant_biometrics) as (caller, owner), closing(TestClient(app)) as other:
        other.headers["Authorization"] = caller.headers["Authorization"]
        first = caller.get(SCORE).json()
        for n in range(1, 16):
            data = {**measurements(owner), "session_id": f"s{n}"}
            assert caller.post(CALCULATE, json=data).is_success
        latest = {**measurements(owner), "session_id": "s16"}
        check = EffectivenessCompatibilityService.calculate_session_effectiveness.__code__
        with ThreadPoolExecutor(1) as pool, held_after_check(check) as (ready, resume):
            final = pool.submit(caller.post, CALCULATE, json=latest)
            assert ready.wait(60)
            pause(other, True)
            resume.set()
            assert final.result(timeout=60).status_code == 403
        pause(other, False)
        assert caller.get(SCORE).json() == first
        assert caller.get(ROOT + "/session/s16").status_code == 404
        assert caller.get(STATISTICS + "?limit=16").json()["session_count"] == 16
        accepted = caller.post(CALCULATE, json=latest)
        assert accepted.is_success
        assert caller.get(SCORE).status_code == 404
        assert caller.get(ROOT + "/session/s16").json() == accepted.json()


def test_a_score_without_a_saved_baseline_still_needs_permission(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """A score calculated with default weights remains personal without a profile baseline."""
    owner = uuid4().hex[:16]
    grant_biometrics(owner)
    with closing(TestClient(app)) as caller:
        caller.headers["Authorization"] = "Bearer " + create_token(owner, get_auth_secret())
        try:
            result = caller.post(CALCULATE, json=measurements(owner))
            assert result.is_success
            assert not caller.get(BASELINE + "/me").json()["has_baseline"]
            pause(caller, True)
            assert caller.get(STATISTICS).status_code == 403
            assert caller.get(SCORE).status_code == 403
            pause(caller, False)
            assert caller.get(SCORE).json() == result.json()
        finally:
            assert caller.post(WITHDRAW).is_success


def test_confirming_the_same_choice_keeps_the_result(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """Retain an accepted calculation through confirmation of the existing grant."""
    with scored(app, grant_biometrics) as (caller, owner):
        check = EffectivenessCompatibilityService.calculate_session_effectiveness.__code__
        with ThreadPoolExecutor(1) as pool, held_after_check(check) as (ready, resume):
            reply = pool.submit(caller.post, CALCULATE, json=measurements(owner, 50.0))
            assert ready.wait(60)
            grant_biometrics(owner)
            resume.set()
            response = reply.result(timeout=60)
        assert response.is_success
        assert caller.get(SCORE).json() == response.json()


@pytest.mark.parametrize("path", [BASELINE + "/me", SCORE, STATISTICS])
def test_a_prior_grant_cannot_return_a_result_after_withdrawal(
    app: FastAPI, grant_biometrics: Callable[[str], None], path: str
) -> None:
    """The rights journal may move to a new grant on another connection."""
    with scored(app, grant_biometrics) as (caller, owner):
        service = EffectivenessCompatibilityService
        check = {
            BASELINE + "/me": service.get_baseline.__code__,
            SCORE: service.get_session_score.__code__,
            STATISTICS: service.get_user_statistics.__code__,
        }[path]
        with ThreadPoolExecutor(1) as pool, held_after_check(check) as (ready, resume):
            result = pool.submit(caller.get, path)
            assert ready.wait(60)
            renew_elsewhere(owner, PURPOSE)
            resume.set()
            answer = result.result(timeout=60)
        assert answer.status_code == 403
        assert answer.json()["detail"]["reason"] == "choice_changed"
        assert caller.get(SCORE).status_code == 404
        assert caller.get(STATISTICS).json()["session_count"] == 0
        assert not caller.get(BASELINE + "/me").json()["has_baseline"]
