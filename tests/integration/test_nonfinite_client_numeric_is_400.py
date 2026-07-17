# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Non-Finite Client Numerics Are 400
"""A non-finite client numeric (JSON ``NaN``/``Infinity``) is a 400, never a 500
or silent state poisoning.

``json.loads`` accepts the non-standard ``NaN``/``Infinity``/``-Infinity``
literals, so a hostile client can land ``float("nan")``/``float("inf")`` inside
any free-form ``dict[str, Any]`` body field. The guarded ``float()`` coercions
behind those fields catch ``(TypeError, ValueError)`` — but ``float()`` raises
nothing for a non-finite value, so the guards failed open:

* ``float()`` sites let NaN poison stored protocols, session configs, glucose
  statistics, daily heart-rate aggregates and assessment averages (every mean
  touched becomes NaN), and a NaN ``frequency_hz`` passed the gamma ``> 45.0``
  safety gate because every comparison with NaN is False;
* ``int()`` sites raised ``OverflowError`` (not ``ValueError``) on ``Infinity``
  and surfaced a raw 500;
* the cgm-report statistics crashed JSON serialisation (500) on a NaN reading.

Each coercer now rejects non-finite values with a 400 naming the field, while
every finite value (including a numeric string) still passes.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response

import fluctara.api.v1.effectiveness_compat as eff_module
import fluctara.api.v1.gamma_compat as gamma_module
from fluctara.api.v1.chakrafreq import _coerce_answer_score, _coerce_score
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

NAN = float("nan")
INF = float("inf")
NEG_INF = float("-inf")


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('nonfinite_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _reset_service_state() -> None:
    # Gamma holds one session per token subject; effectiveness is a module
    # singleton. Reset both so a session/start in one test cannot leak into
    # another and no score persists across tests.
    gamma_module._gamma_services.clear()
    eff_module._effectiveness_service = None


def _post_nonfinite(
    client: TestClient, url: str, payload: Any, params: dict[str, str] | None = None
) -> Response:
    """POST with ``NaN``/``Infinity`` literals exactly as a hostile client can.

    ``TestClient(json=...)`` would serialise them the same way, but building the
    body explicitly documents that the literals really are on the wire.
    """
    return client.post(
        url,
        content=json.dumps(payload, allow_nan=True).encode(),
        headers={"content-type": "application/json"},
        params=params,
    )


def _assert_400(resp: Response, needle: str) -> None:
    assert resp.status_code == 400
    body = resp.json()
    assert isinstance(body, dict)
    assert needle in body["detail"]


# ---------------------------------------------------------------------------
# aicompat — _protocol_number behind optimize AND session/start
# ---------------------------------------------------------------------------


class TestAiProtocolNonFinite:
    OPTIMIZE = "/api/v3/ai/protocol/optimize"
    START = "/api/v3/ai/session/start"
    _BASE = {"goal": "focus", "current_biometrics": {}}

    @pytest.mark.parametrize("bad", [NAN, INF, NEG_INF])
    def test_optimize_non_finite_is_400(self, client: TestClient, bad: float) -> None:
        resp = _post_nonfinite(
            client, self.OPTIMIZE, {**self._BASE, "current_protocol": {"volume": bad}}
        )
        _assert_400(resp, "current_protocol['volume'] must be finite")

    def test_session_start_non_finite_is_400(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client, self.START, {"goal": "focus", "initial_protocol": {"volume": INF}}
        )
        _assert_400(resp, "initial_protocol['volume'] must be finite")

    def test_session_start_numeric_string_still_accepted(self, client: TestClient) -> None:
        resp = client.post(
            self.START, json={"goal": "focus", "initial_protocol": {"volume": "0.9"}}
        )
        assert resp.status_code == 200
        assert resp.json()["initial_protocol"]["volume"] == 0.9


# ---------------------------------------------------------------------------
# gamma_compat — _coerce_numeric_config behind safety-check and session/start
# ---------------------------------------------------------------------------


class TestGammaNonFinite:
    SAFETY = "/api/v2/gamma/safety-check"
    START = "/api/v2/gamma/session/start"

    def test_safety_check_nan_frequency_is_400_not_safe(self, client: TestClient) -> None:
        resp = _post_nonfinite(client, self.SAFETY, {"custom_config": {"frequency_hz": NAN}})
        _assert_400(resp, "custom_config['frequency_hz'] must be finite")

    def test_session_start_nan_carrier_is_400(self, client: TestClient) -> None:
        resp = _post_nonfinite(client, self.START, {"custom_config": {"carrier_frequency": NAN}})
        _assert_400(resp, "custom_config['carrier_frequency'] must be finite")

    def test_negative_infinity_modulation_is_400(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client, self.SAFETY, {"custom_config": {"modulation_depth": NEG_INF}}
        )
        _assert_400(resp, "custom_config['modulation_depth'] must be finite")

    def test_duration_json_nan_is_400(self, client: TestClient) -> None:
        # A JSON NaN arrives as a real float, so it took the isinstance
        # fast path that previously skipped validation entirely.
        resp = _post_nonfinite(client, self.SAFETY, {"custom_config": {"duration_min": NAN}})
        _assert_400(resp, "custom_config['duration_min'] must be finite")

    def test_duration_inf_string_is_400(self, client: TestClient) -> None:
        resp = client.post(self.SAFETY, json={"custom_config": {"duration_min": "inf"}})
        _assert_400(resp, "custom_config['duration_min'] must be finite")

    def test_duration_numeric_string_still_accepted(self, client: TestClient) -> None:
        resp = client.post(self.SAFETY, json={"custom_config": {"duration_min": "30"}})
        assert resp.status_code == 200
        assert resp.json()["recommended_max_duration_minutes"] == 30


# ---------------------------------------------------------------------------
# effectiveness_compat — _client_float / _client_int
# ---------------------------------------------------------------------------


class TestEffectivenessNonFinite:
    URL = "/api/v2/effectiveness/calculate"
    _BASE = {"session_id": "s1", "user_id": "nonfinite_user", "goal": "focus"}

    @pytest.mark.parametrize("bad", [NAN, INF])
    def test_non_finite_measurement_is_400(self, client: TestClient, bad: float) -> None:
        resp = _post_nonfinite(
            client, self.URL, {**self._BASE, "measurements": [{"entrainment_ratio": bad}]}
        )
        _assert_400(resp, "measurements[].entrainment_ratio must be finite")

    def test_infinite_pause_count_is_400_not_overflow_500(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client, self.URL, {**self._BASE, "session_data": {"pause_count": INF}}
        )
        _assert_400(resp, "session_data['pause_count'] must be an integer")


# ---------------------------------------------------------------------------
# gamificationcompat — _client_int behind create and progress
# ---------------------------------------------------------------------------


class TestGamificationNonFinite:
    CREATE = "/api/v3/gamification/challenges/create"

    def test_infinite_custom_goal_is_400_not_overflow_500(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            self.CREATE,
            {"template_index": 1, "duration_hours": 48, "custom_goal": {"sessions": INF}},
        )
        _assert_400(resp, "custom_goal['sessions'] must be an integer")

    def test_infinite_progress_increment_is_400(self, client: TestClient) -> None:
        created = client.post(self.CREATE, json={"template_index": 0}).json()
        challenge_id = created["challenge_id"]
        joined = client.post(
            f"/api/v3/gamification/challenges/{challenge_id}/join",
            json={"user_id": "nonfinite_user"},
        )
        assert joined.status_code == 200
        resp = _post_nonfinite(
            client,
            f"/api/v3/gamification/challenges/{challenge_id}/progress",
            {"user_id": "nonfinite_user", "progress_data": {"sessions": INF}},
        )
        _assert_400(resp, "progress_data['sessions'] must be an integer")


# ---------------------------------------------------------------------------
# cgmreportcompat — _reading_glucose
# ---------------------------------------------------------------------------


class TestCgmReportNonFinite:
    URL = "/api/v2/cgm-report/generate-from-data"

    @pytest.mark.parametrize("bad", [NAN, INF, NEG_INF])
    def test_non_finite_glucose_is_400(self, client: TestClient, bad: float) -> None:
        readings = [
            {"timestamp": "2026-07-17T06:00:00+00:00", "glucose_mg_dl": bad, "provider": "t"}
        ]
        resp = _post_nonfinite(client, self.URL, readings, params={"format": "json"})
        _assert_400(resp, "reading 'glucose_mg_dl' must be finite")


# ---------------------------------------------------------------------------
# wearables — _numeric_sample_value at the HealthKit push write site
# ---------------------------------------------------------------------------


class TestWearablesNonFinite:
    PUSH = "/api/v2/apple-watch/healthkit/push"
    SUMMARY = "/api/v2/apple-watch/daily-summary"

    def test_nan_heart_rate_is_400_and_nothing_stored(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            self.PUSH,
            {
                "user_id": "nonfinite_user",
                "data_type": "heart_rate",
                "samples": [{"heart_rate": NAN, "timestamp": "2026-07-17T06:00:00+00:00"}],
            },
        )
        _assert_400(resp, "must be finite")
        summary = client.get(self.SUMMARY)
        assert summary.status_code == 200
        assert summary.json()["heart_rate_samples"] == 0


# ---------------------------------------------------------------------------
# chakrafreq — _coerce_score / _coerce_answer_score (NaN through the clamp)
# ---------------------------------------------------------------------------


class TestChakraNonFinite:
    URL = "/api/v1/chakra/assessment"

    def test_nan_response_score_is_400(self, client: TestClient) -> None:
        resp = _post_nonfinite(client, self.URL, {"responses": {"root": NAN}})
        _assert_400(resp, "Invalid score for root")

    def test_nan_answer_score_is_400(self, client: TestClient) -> None:
        resp = _post_nonfinite(client, self.URL, {"answers": [{"chakra": "heart", "score": NAN}]})
        _assert_400(resp, "Invalid score for heart")

    def test_coerce_score_rejects_nan_directly(self) -> None:
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as excinfo:
            _coerce_score(NAN, chakra_key="root")
        assert excinfo.value.status_code == 400

    def test_coerce_answer_score_rejects_nan_directly(self) -> None:
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as excinfo:
            _coerce_answer_score(NAN, chakra_key="root")
        assert excinfo.value.status_code == 400
