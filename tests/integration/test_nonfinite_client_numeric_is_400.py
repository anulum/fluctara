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
    value: Response = client.post(
        url,
        content=json.dumps(payload, allow_nan=True).encode(),
        headers={"content-type": "application/json"},
        params=params,
    )
    return value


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


# ---------------------------------------------------------------------------
# R95 — Pydantic-typed float fields (allow_inf_nan=False model config)
#
# Pydantic v2 accepts NaN/±inf on a plain ``float`` field by default, and a
# single-sided bound (``gt=0``) still admits ``+inf``. The clinical-statistics
# and biometrics-DSP request models now carry ``allow_inf_nan=False`` so a
# non-finite value is a 422 ``finite_number`` validation error instead of NaN
# t-statistics / band powers served as if they were real results.
# ---------------------------------------------------------------------------


def _assert_finite_422(resp: Response) -> None:
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert any(err["type"] == "finite_number" for err in detail)


class TestClinicalValidationNonFinite:
    @pytest.mark.parametrize("bad", [NAN, INF])
    def test_t_test_non_finite_group_is_422(self, client: TestClient, bad: float) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v1/clinicalvalidation/statistics/t-test",
            {"group1": [1.0, 2.0, bad], "group2": [1.0, 2.0, 3.0]},
        )
        _assert_finite_422(resp)

    def test_effect_size_non_finite_group_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v1/clinicalvalidation/statistics/effect-size",
            {"group1": [NAN, 2.0], "group2": [1.0, 2.0]},
        )
        _assert_finite_422(resp)

    def test_responder_rate_non_finite_scores_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v1/clinicalvalidation/statistics/responder-rate",
            {"pre_scores": [10.0, 12.0], "post_scores": [8.0, NEG_INF], "mcid": 2},
        )
        _assert_finite_422(resp)

    def test_sample_size_non_finite_effect_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v1/clinicalvalidation/statistics/sample-size",
            {"effect_size": INF},
        )
        _assert_finite_422(resp)

    def test_t_test_finite_still_accepted(self, client: TestClient) -> None:
        resp = client.post(
            "/api/v1/clinicalvalidation/statistics/t-test",
            json={"group1": [1.0, 2.0, 3.0], "group2": [2.0, 3.0, 4.0]},
        )
        assert resp.status_code == 200


class TestClinicalCompatNonFinite:
    def test_statistical_analysis_non_finite_scores_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v3/clinical/statistics/effect-size",
            {"treatment_scores": [1.0, NAN], "control_scores": [1.0, 2.0]},
        )
        _assert_finite_422(resp)

    def test_sample_size_positive_infinity_passes_gt_but_is_422(self, client: TestClient) -> None:
        # gt=0.0 alone admits +inf; the model config closes that gap.
        resp = _post_nonfinite(
            client, "/api/v3/clinical/statistics/sample-size", {"effect_size": INF}
        )
        _assert_finite_422(resp)


class TestBiometricsNonFinite:
    def test_bounded_field_nan_is_422_not_500(self, client: TestClient) -> None:
        # Pre-existing app-wide defect: the default 422 handler echoed the
        # non-finite input and json.dumps(allow_nan=False) crashed it to a 500.
        resp = _post_nonfinite(client, "/api/v1/biometrics/hrv/add", {"rr_ms": NAN})
        assert resp.status_code == 422
        detail = resp.json()["detail"]
        assert detail[0]["input"] == "nan"

    def test_eeg_band_powers_non_finite_sample_is_422(self, client: TestClient) -> None:
        signal = [0.1] * 64
        signal[10] = NAN
        resp = _post_nonfinite(client, "/api/v1/biometrics/eeg/band_powers", {"signal": signal})
        _assert_finite_422(resp)

    def test_coherence_non_finite_sample_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v1/biometrics/coherence",
            {"hrv_signal": [800.0, 810.0, INF, 805.0], "eeg_signal": [0.1, 0.2, 0.3, 0.4]},
        )
        _assert_finite_422(resp)

    def test_loop_adapt_non_finite_metric_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client, "/api/v1/biometrics/loop/adapt", {"metrics": [0.5, NAN], "time_s": 1.0}
        )
        _assert_finite_422(resp)

    def test_loop_adapt_infinite_time_passes_ge_but_is_422(self, client: TestClient) -> None:
        # ge=0.0 alone admits +inf; the model config closes that gap.
        resp = _post_nonfinite(
            client, "/api/v1/biometrics/loop/adapt", {"metrics": [0.5], "time_s": INF}
        )
        _assert_finite_422(resp)


# ---------------------------------------------------------------------------
# R96 — control-path + persistence cluster (allow_inf_nan=False model config)
#
# Models that drive device frequencies, closed loops, DSP synthesis or
# persisted session records. `gt=0`/`ge=0` alone admitted `+Infinity` and a
# plain float admitted NaN; each representative below reproduced pass-through
# before the config landed.
# ---------------------------------------------------------------------------


class TestAdaptiveProtocolNonFinite:
    def test_generate_nan_duration_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v2/phase14/adaptive/generate",
            {"target_state": "focus", "duration_minutes": NAN},
        )
        _assert_finite_422(resp)

    def test_record_session_infinite_duration_is_422(self, client: TestClient) -> None:
        # gt=0 alone admits +inf; the config closes it.
        resp = _post_nonfinite(
            client,
            "/api/v2/phase14/adaptive/record-session",
            {
                "session_id": "s1",
                "protocol_name": "p",
                "duration_seconds": INF,
                "phases_completed": 1,
                "total_phases": 2,
                "peak_entrainment": 0.9,
                "average_entrainment": 0.7,
                "final_entrainment": 0.8,
                "peak_coherence": 0.6,
                "average_coherence": 0.5,
                "modality_scores": {},
            },
        )
        _assert_finite_422(resp)


class TestAiContentNonFinite:
    def test_adapt_nan_elapsed_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v5/ai-content/adapt",
            {"session_id": "s1", "biometric_context": {}, "time_elapsed_seconds": NAN},
        )
        _assert_finite_422(resp)


class TestAdvancedAiNonFinite:
    def test_recommend_nan_biometric_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v3/advanced-ai/recommend",
            {"user_id": "nonfinite_user", "current_biometrics": {"heart_rate": NAN}},
        )
        _assert_finite_422(resp)


class TestAnalyticsNonFinite:
    def test_goal_infinite_target_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(client, "/api/v1/analytics/goals", {"target_value": INF})
        _assert_finite_422(resp)


class TestArsisNonFinite:
    def test_closedloop_apply_nan_frequency_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v2/arsis-closedloop/apply",
            {"goal": "focus", "protocol_name": "p", "frequency_hz": NAN},
        )
        _assert_finite_422(resp)

    def test_session_record_infinite_frequency_is_422(self, client: TestClient) -> None:
        # gt=0 alone admits +inf; the config closes it.
        resp = _post_nonfinite(
            client,
            "/api/v1/arsis/session/record",
            {"goal": "g", "protocol": "p", "duration_minutes": 10, "frequency_hz": INF},
        )
        _assert_finite_422(resp)

    def test_recommendations_nan_biometric_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v1/arsis/recommendations",
            {"biometrics": {"hrv_rmssd": NAN}},
        )
        _assert_finite_422(resp)


class TestAudioNonFinite:
    @pytest.mark.parametrize(
        "url",
        [
            "/api/v1/audio/binaural",
            "/api/v1/audio/monaural",
            "/api/v1/audio/binaural/chaos",
        ],
    )
    def test_nan_phase_offset_is_422(self, client: TestClient, url: str) -> None:
        resp = _post_nonfinite(client, url, {"phase_offset": NAN})
        _assert_finite_422(resp)


class TestBrainCoachNonFinite:
    def test_debrief_nan_evs_is_422(self, client: TestClient) -> None:
        # Validation runs before the handler, so no session is needed.
        resp = _post_nonfinite(
            client,
            "/api/v1/coach/nosuch/debrief",
            {
                "evs_avg": NAN,
                "evs_peak": 1.0,
                "evs_grade": "A",
                "duration_min": 10.0,
                "protocol_id": "p",
            },
        )
        _assert_finite_422(resp)


class TestBreathPacerNonFinite:
    def test_hrv_update_nan_interval_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v2/breath-pacer/session/nosuch/hrv",
            {"rr_intervals": [800.0, NAN]},
        )
        _assert_finite_422(resp)

    def test_resonance_infinite_baseline_is_422(self, client: TestClient) -> None:
        # gt=0.0 alone admits +inf; the config closes it.
        resp = _post_nonfinite(
            client,
            "/api/v2/breath-pacer/resonance/test/start",
            {"baseline_duration_seconds": INF},
        )
        _assert_finite_422(resp)


class TestClinicalRecordNonFinite:
    def test_record_infinite_duration_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(
            client,
            "/api/v1/clinical/record",
            {"protocol_id": "p", "duration_s": INF},
        )
        _assert_finite_422(resp)


class TestClosedLoopNonFinite:
    def test_start_nan_frequency_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(client, "/api/v2/closedloop/start", {"initial_frequency": NAN})
        _assert_finite_422(resp)

    def test_ingest_infinite_heart_rate_is_422(self, client: TestClient) -> None:
        resp = _post_nonfinite(client, "/api/v2/closedloop/ingest", {"heart_rate": INF})
        _assert_finite_422(resp)


class TestHrvExtrasNonFinite:
    def test_scan_infinite_timestamp_is_422(self, client: TestClient) -> None:
        # timestamp had only ge=0.0, which +inf satisfies; the config closes it.
        sample = {"kp_index": 1.0, "rmssd_ms": 50.0, "timestamp": INF}
        resp = _post_nonfinite(client, "/api/v1/hrv/scan", {"samples": [sample, sample, sample]})
        _assert_finite_422(resp)
