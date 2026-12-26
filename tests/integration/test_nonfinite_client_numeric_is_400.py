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
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

import fluctara.api.v1.effectiveness_compat as eff_module
import fluctara.api.v1.gamma_compat as gamma_module
from fluctara.api.v1.chakrafreq import _coerce_answer_score, _coerce_score
from fluctara.devices.wearables_compat import get_wearables_compat_service
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

NAN = float("nan")
INF = float("inf")
NEG_INF = float("-inf")


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return a client signed in as ``nonfinite_user``."""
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
    """Assert a 400 whose detail contains ``needle``."""
    assert resp.status_code == 400
    body = resp.json()
    assert isinstance(body, dict)
    assert needle in body["detail"]


# ---------------------------------------------------------------------------
# aicompat — _protocol_number behind optimize AND session/start
# ---------------------------------------------------------------------------


class TestAiProtocolNonFinite:
    """AI protocol optimisation and session start refuse non-finite protocol numbers."""

    OPTIMIZE = "/api/v3/ai/protocol/optimize"
    START = "/api/v3/ai/session/start"
    _BASE = {"goal": "focus", "current_biometrics": {}}

    @pytest.mark.parametrize("bad", [NAN, INF, NEG_INF])
    def test_optimize_non_finite_is_400(
        self, client: TestClient, bad: float, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A non-finite protocol volume in an optimisation request is 400."""
        grant_biometrics("nonfinite_user")
        resp = _post_nonfinite(
            client, self.OPTIMIZE, {**self._BASE, "current_protocol": {"volume": bad}}
        )
        _assert_400(resp, "current_protocol['volume'] must be finite")

    def test_session_start_non_finite_is_400(self, client: TestClient) -> None:
        """An infinite initial protocol volume is 400."""
        resp = _post_nonfinite(
            client, self.START, {"goal": "focus", "initial_protocol": {"volume": INF}}
        )
        _assert_400(resp, "initial_protocol['volume'] must be finite")

    def test_session_start_numeric_string_still_accepted(self, client: TestClient) -> None:
        """A finite numeric string is still coerced and accepted."""
        resp = client.post(
            self.START, json={"goal": "focus", "initial_protocol": {"volume": "0.9"}}
        )
        assert resp.status_code == 200
        assert resp.json()["initial_protocol"]["volume"] == 0.9


# ---------------------------------------------------------------------------
# gamma_compat — _coerce_numeric_config behind safety-check and session/start
# ---------------------------------------------------------------------------


class TestGammaNonFinite:
    """Gamma safety check and session start refuse non-finite configuration numbers."""

    SAFETY = "/api/v2/gamma/safety-check"
    START = "/api/v2/gamma/session/start"

    def test_safety_check_nan_frequency_is_400_not_safe(self, client: TestClient) -> None:
        """A NaN frequency is 400 instead of passing the safety gate."""
        resp = _post_nonfinite(client, self.SAFETY, {"custom_config": {"frequency_hz": NAN}})
        _assert_400(resp, "custom_config['frequency_hz'] must be finite")

    def test_session_start_nan_carrier_is_400(self, client: TestClient) -> None:
        """A NaN carrier frequency at session start is 400."""
        resp = _post_nonfinite(client, self.START, {"custom_config": {"carrier_frequency": NAN}})
        _assert_400(resp, "custom_config['carrier_frequency'] must be finite")

    def test_negative_infinity_modulation_is_400(self, client: TestClient) -> None:
        """A negative infinite modulation depth is 400."""
        resp = _post_nonfinite(
            client, self.SAFETY, {"custom_config": {"modulation_depth": NEG_INF}}
        )
        _assert_400(resp, "custom_config['modulation_depth'] must be finite")

    def test_duration_json_nan_is_400(self, client: TestClient) -> None:
        # A JSON NaN arrives as a real float, so it took the isinstance
        # fast path that previously skipped validation entirely.
        """A JSON NaN duration, which arrives as a float, is 400."""
        resp = _post_nonfinite(client, self.SAFETY, {"custom_config": {"duration_min": NAN}})
        _assert_400(resp, "custom_config['duration_min'] must be finite")

    def test_duration_inf_string_is_400(self, client: TestClient) -> None:
        """The string "inf" as a duration is 400."""
        resp = client.post(self.SAFETY, json={"custom_config": {"duration_min": "inf"}})
        _assert_400(resp, "custom_config['duration_min'] must be finite")

    def test_duration_numeric_string_still_accepted(self, client: TestClient) -> None:
        """A finite numeric string duration is still accepted."""
        resp = client.post(self.SAFETY, json={"custom_config": {"duration_min": "30"}})
        assert resp.status_code == 200
        assert resp.json()["recommended_max_duration_minutes"] == 30


# ---------------------------------------------------------------------------
# effectiveness_compat — _client_float / _client_int
# ---------------------------------------------------------------------------


class TestEffectivenessNonFinite:
    """Effectiveness calculation refuses non-finite measurements and counts."""

    URL = "/api/v2/effectiveness/calculate"
    _BASE = {"session_id": "s1", "user_id": "nonfinite_user", "goal": "focus"}

    @pytest.mark.parametrize("bad", [NAN, INF])
    def test_non_finite_measurement_is_400(
        self, client: TestClient, bad: float, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A non-finite entrainment ratio is 400."""
        grant_biometrics("nonfinite_user")
        resp = _post_nonfinite(
            client, self.URL, {**self._BASE, "measurements": [{"entrainment_ratio": bad}]}
        )
        _assert_400(resp, "measurements[].entrainment_ratio must be finite")

    def test_infinite_pause_count_is_400_not_overflow_500(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """An infinite pause count is 400, not an OverflowError 500."""
        grant_biometrics("nonfinite_user")
        resp = _post_nonfinite(
            client, self.URL, {**self._BASE, "session_data": {"pause_count": INF}}
        )
        _assert_400(resp, "session_data['pause_count'] must be an integer")


# ---------------------------------------------------------------------------
# gamificationcompat — _client_int behind create and progress
# ---------------------------------------------------------------------------


class TestGamificationNonFinite:
    """Gamification challenge creation and progress refuse non-finite session counts."""

    CREATE = "/api/v3/gamification/challenges/create"

    @pytest.fixture(autouse=True)
    def _operator(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Make the test caller an operator, who alone creates challenges."""
        monkeypatch.setenv(OPERATOR_ENV, "nonfinite_user")

    def test_infinite_custom_goal_is_400_not_overflow_500(self, client: TestClient) -> None:
        """An infinite custom session goal is 400, not an OverflowError 500."""
        resp = _post_nonfinite(
            client,
            self.CREATE,
            {"template_index": 1, "duration_hours": 48, "custom_goal": {"sessions": INF}},
        )
        _assert_400(resp, "custom_goal['sessions'] must be an integer")

    def test_infinite_progress_increment_is_400(self, client: TestClient) -> None:
        """An infinite progress increment is 400."""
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
    """CGM report generation refuses non-finite glucose readings."""

    URL = "/api/v2/cgm-report/generate-from-data"

    @pytest.mark.parametrize("bad", [NAN, INF, NEG_INF])
    def test_non_finite_glucose_is_400(
        self, client: TestClient, bad: float, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A non-finite glucose value is 400."""
        grant_biometrics("nonfinite_user")
        readings = [
            {"timestamp": "2026-07-17T06:00:00+00:00", "glucose_mg_dl": bad, "provider": "t"}
        ]
        resp = _post_nonfinite(client, self.URL, readings, params={"format": "json"})
        _assert_400(resp, "reading 'glucose_mg_dl' must be finite")


# ---------------------------------------------------------------------------
# wearables — _numeric_sample_value at the HealthKit push write site
# ---------------------------------------------------------------------------


class TestWearablesNonFinite:
    """HealthKit pushes refuse non-finite samples before storing them."""

    PUSH = "/api/v2/apple-watch/healthkit/push"
    SUMMARY = "/api/v2/apple-watch/daily-summary"

    @pytest.fixture(autouse=True)
    def _watch_readings(self) -> Iterator[None]:
        """Keep the control sample local to the watch test."""
        watch = get_wearables_compat_service().apple_watch
        watch.forget_readings("nonfinite_user")
        yield
        watch.forget_readings("nonfinite_user")

    def test_nan_heart_rate_is_400_and_nothing_stored(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Only a finite sample sent after consent may appear on the sample day."""
        day = "2026-07-17"
        timestamp = f"{day}T06:00:00+00:00"
        valid = {
            "user_id": "nonfinite_user",
            "data_type": "heart_rate",
            "samples": [{"heart_rate": 72.0, "timestamp": timestamp}],
        }
        denied = client.post(self.PUSH, json=valid)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"

        grant_biometrics("nonfinite_user")
        resp = _post_nonfinite(
            client,
            self.PUSH,
            {**valid, "samples": [{"heart_rate": NAN, "timestamp": timestamp}]},
        )
        _assert_400(resp, "must be finite")
        summary = client.get(self.SUMMARY, params={"date": day})
        assert summary.status_code == 200
        assert summary.json() == {"valid": False, "message": "No data available"}
        sync = client.post("/api/v2/apple-watch/healthkit/sync", json={})
        assert sync.status_code == 200
        assert sync.json()["heart_rate_samples"] == 0

        accepted = client.post(self.PUSH, json=valid)
        assert accepted.status_code == 200
        recorded = client.get(self.SUMMARY, params={"date": day})
        assert recorded.status_code == 200
        assert recorded.json()["date"] == day
        assert recorded.json()["heart_rate_samples"] == 1
        assert recorded.json()["heart_rate_avg"] == 72.0


# ---------------------------------------------------------------------------
# chakrafreq — _coerce_score / _coerce_answer_score (NaN through the clamp)
# ---------------------------------------------------------------------------


class TestChakraNonFinite:
    """Chakra questionnaire scoring refuses non-finite scores."""

    URL = "/api/v1/chakra/assessment"

    def test_nan_response_score_is_400(self, client: TestClient) -> None:
        """A NaN response score is 400."""
        resp = _post_nonfinite(client, self.URL, {"responses": {"root": NAN}})
        _assert_400(resp, "Invalid score for root")

    def test_nan_answer_score_is_400(self, client: TestClient) -> None:
        """A NaN answer score is 400."""
        resp = _post_nonfinite(client, self.URL, {"answers": [{"chakra": "heart", "score": NAN}]})
        _assert_400(resp, "Invalid score for heart")

    def test_coerce_score_rejects_nan_directly(self) -> None:
        """The score coercer rejects NaN when called directly."""
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as excinfo:
            _coerce_score(NAN, chakra_key="root")
        assert excinfo.value.status_code == 400

    def test_coerce_answer_score_rejects_nan_directly(self) -> None:
        """The answer-score coercer rejects NaN when called directly."""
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
    """Clinical validation statistics refuse non-finite inputs with 422."""

    @pytest.mark.parametrize("bad", [NAN, INF])
    def test_t_test_non_finite_group_is_422(self, client: TestClient, bad: float) -> None:
        """A non-finite value in a t-test group is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v1/clinicalvalidation/statistics/t-test",
            {"group1": [1.0, 2.0, bad], "group2": [1.0, 2.0, 3.0]},
        )
        _assert_finite_422(resp)

    def test_effect_size_non_finite_group_is_422(self, client: TestClient) -> None:
        """A non-finite value in an effect-size group is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v1/clinicalvalidation/statistics/effect-size",
            {"group1": [NAN, 2.0], "group2": [1.0, 2.0]},
        )
        _assert_finite_422(resp)

    def test_responder_rate_non_finite_scores_is_422(self, client: TestClient) -> None:
        """A non-finite score in a responder-rate request is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v1/clinicalvalidation/statistics/responder-rate",
            {"pre_scores": [10.0, 12.0], "post_scores": [8.0, NEG_INF], "mcid": 2},
        )
        _assert_finite_422(resp)

    def test_sample_size_non_finite_effect_is_422(self, client: TestClient) -> None:
        """A non-finite effect size in a sample-size request is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v1/clinicalvalidation/statistics/sample-size",
            {"effect_size": INF},
        )
        _assert_finite_422(resp)

    def test_t_test_finite_still_accepted(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A finite t-test request is still answered."""
        grant_biometrics("nonfinite_user")
        resp = client.post(
            "/api/v1/clinicalvalidation/statistics/t-test",
            json={"group1": [1.0, 2.0, 3.0], "group2": [2.0, 3.0, 4.0]},
        )
        assert resp.status_code == 200


class TestClinicalCompatNonFinite:
    """Clinical compatibility statistics refuse non-finite inputs with 422."""

    def test_statistical_analysis_non_finite_scores_is_422(self, client: TestClient) -> None:
        """Non-finite scores in clinical compatibility statistics and enrolment are 422."""
        resp = _post_nonfinite(
            client,
            "/api/v3/clinical/statistics/effect-size",
            {"treatment_scores": [1.0, NAN], "control_scores": [1.0, 2.0]},
        )
        _assert_finite_422(resp)

        for payload in (
            {"group1": [NAN, 2.0], "group2": [1.0, 2.0]},
            {"group1": [INF, 2.0], "group2": [1.0, 2.0]},
            {"group1": [NAN, 2.0], "group2": [1.0, 2.0], "paired": True},
        ):
            _assert_finite_422(
                _post_nonfinite(client, "/api/v3/clinical/statistics/t-test", payload)
            )

        for payload in (
            {"baseline_scores": [NAN], "endpoint_scores": [1.0], "mcid": 5.0},
            {"baseline_scores": [10.0], "endpoint_scores": [5.0], "mcid": INF},
            {
                "baseline_scores": [10.0],
                "endpoint_scores": [5.0],
                "mcid": 5.0,
                "response_threshold": INF,
            },
        ):
            _assert_finite_422(
                _post_nonfinite(client, "/api/v3/clinical/statistics/responder-rate", payload)
            )

        _assert_finite_422(
            _post_nonfinite(
                client,
                "/api/v3/clinical/participants/enroll",
                {
                    "study_id": "cs_any",
                    "demographics": {},
                    "baseline_assessments": {"PHQ9": NAN},
                },
            )
        )

    def test_sample_size_positive_infinity_passes_gt_but_is_422(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        # gt=0.0 alone admits +inf; the model config closes that gap, and
        # extreme finite inputs that overflow float64 arithmetic are refused 422.
        """Positive infinity and arithmetic-overflowing finite inputs are 422."""
        grant_biometrics("nonfinite_user")
        resp = _post_nonfinite(
            client, "/api/v3/clinical/statistics/sample-size", {"effect_size": INF}
        )
        _assert_finite_422(resp)

        for url, payload in (
            ("/api/v3/clinical/statistics/sample-size", {"effect_size": 1e-200}),
            ("/api/v3/clinical/statistics/sample-size", {"effect_size": 1e200}),
            ("/api/v3/clinical/statistics/sample-size", {"effect_size": 0.5, "alpha": 1e-300}),
            (
                "/api/v3/clinical/statistics/sample-size",
                {"effect_size": 0.5, "allocation_ratio": 1e308},
            ),
            (
                "/api/v3/clinical/statistics/effect-size",
                {"treatment_scores": [1e308, -1e308], "control_scores": [0.0, 1.0]},
            ),
            (
                "/api/v3/clinical/statistics/effect-size",
                {"treatment_scores": [1e308, 1e308], "control_scores": [0.0, 1.0]},
            ),
            (
                "/api/v3/clinical/statistics/t-test",
                {"group1": [1e308, -1e308], "group2": [0.0, 1.0]},
            ),
            (
                "/api/v3/clinical/statistics/t-test",
                {"group1": [1e308, -1e308], "group2": [-1e308, 1e308], "paired": True},
            ),
            (
                "/api/v3/clinical/statistics/responder-rate",
                {
                    "baseline_scores": [10.0],
                    "endpoint_scores": [5.0],
                    "mcid": 1e308,
                    "response_threshold": 10.0,
                },
            ),
            (
                "/api/v3/clinical/statistics/responder-rate",
                {"baseline_scores": [1e308], "endpoint_scores": [-1e308], "mcid": 5.0},
            ),
        ):
            overflow_resp = client.post(url, json=payload)
            assert overflow_resp.status_code == 422, (
                f"{url} {payload} -> {overflow_resp.status_code}"
            )


class TestBiometricsNonFinite:
    """Biometric processing refuses non-finite samples with 422."""

    def test_bounded_field_nan_is_422_not_500(self, client: TestClient) -> None:
        # Pre-existing app-wide defect: the default 422 handler echoed the
        # non-finite input and json.dumps(allow_nan=False) crashed it to a 500.
        """A NaN in a bounded field is 422, not 500."""
        resp = _post_nonfinite(client, "/api/v1/biometrics/hrv/add", {"rr_ms": NAN})
        assert resp.status_code == 422
        detail = resp.json()["detail"]
        assert detail[0]["input"] == "nan"

    def test_eeg_band_powers_non_finite_sample_is_422(self, client: TestClient) -> None:
        """A non-finite EEG sample for band powers is 422."""
        signal = [0.1] * 64
        signal[10] = NAN
        resp = _post_nonfinite(client, "/api/v1/biometrics/eeg/band_powers", {"signal": signal})
        _assert_finite_422(resp)

    def test_coherence_non_finite_sample_is_422(self, client: TestClient) -> None:
        """A non-finite sample for coherence is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v1/biometrics/coherence",
            {"hrv_signal": [800.0, 810.0, INF, 805.0], "eeg_signal": [0.1, 0.2, 0.3, 0.4]},
        )
        _assert_finite_422(resp)

    def test_loop_adapt_non_finite_metric_is_422(self, client: TestClient) -> None:
        """A non-finite metric in a loop adaptation is 422."""
        resp = _post_nonfinite(
            client, "/api/v1/biometrics/loop/adapt", {"metrics": [0.5, NAN], "time_s": 1.0}
        )
        _assert_finite_422(resp)

    def test_loop_adapt_infinite_time_passes_ge_but_is_422(self, client: TestClient) -> None:
        # ge=0.0 alone admits +inf; the model config closes that gap.
        """An infinite time satisfies the lower bound yet is 422."""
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
    """Adaptive protocol generation and session records refuse non-finite durations."""

    def test_generate_nan_duration_is_422(self, client: TestClient) -> None:
        """A NaN duration for generation is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v2/phase14/adaptive/generate",
            {"target_state": "focus", "duration_minutes": NAN},
        )
        _assert_finite_422(resp)

    def test_record_session_infinite_duration_is_422(self, client: TestClient) -> None:
        # gt=0 alone admits +inf; the config closes it.
        """An infinite recorded session duration is 422."""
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
    """AI content adaptation refuses non-finite elapsed time."""

    def test_adapt_nan_elapsed_is_422(self, client: TestClient) -> None:
        """A NaN elapsed time is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v5/ai-content/adapt",
            {"session_id": "s1", "biometric_context": {}, "time_elapsed_seconds": NAN},
        )
        _assert_finite_422(resp)


class TestAdvancedAiNonFinite:
    """Advanced AI recommendations refuse non-finite biometrics."""

    def test_recommend_nan_biometric_is_422(self, client: TestClient) -> None:
        """A NaN biometric value is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v3/advanced-ai/recommend",
            {"user_id": "nonfinite_user", "current_biometrics": {"heart_rate": NAN}},
        )
        _assert_finite_422(resp)


class TestAnalyticsNonFinite:
    """Analytics goals refuse non-finite targets."""

    def test_goal_infinite_target_is_422(self, client: TestClient) -> None:
        """An infinite goal target is 422."""
        resp = _post_nonfinite(client, "/api/v1/analytics/goals", {"target_value": INF})
        _assert_finite_422(resp)


class TestArsisNonFinite:
    """ARSIS closed loop, session records and recommendations refuse non-finite numbers."""

    def test_closedloop_apply_nan_frequency_is_422(self, client: TestClient) -> None:
        """A NaN frequency in a closed-loop apply is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v2/arsis-closedloop/apply",
            {"goal": "focus", "protocol_name": "p", "frequency_hz": NAN},
        )
        _assert_finite_422(resp)

    def test_session_record_infinite_frequency_is_422(self, client: TestClient) -> None:
        # gt=0 alone admits +inf; the config closes it.
        """An infinite recorded frequency is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v1/arsis/session/record",
            {"goal": "g", "protocol": "p", "duration_minutes": 10, "frequency_hz": INF},
        )
        _assert_finite_422(resp)

    def test_recommendations_nan_biometric_is_422(self, client: TestClient) -> None:
        """A NaN biometric for recommendations is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v1/arsis/recommendations",
            {"biometrics": {"hrv_rmssd": NAN}},
        )
        _assert_finite_422(resp)


class TestAudioNonFinite:
    """Audio generators refuse a non-finite phase offset."""

    @pytest.mark.parametrize(
        "url",
        [
            "/api/v1/audio/binaural",
            "/api/v1/audio/monaural",
            "/api/v1/audio/binaural/chaos",
        ],
    )
    def test_nan_phase_offset_is_422(self, client: TestClient, url: str) -> None:
        """A NaN phase offset is 422 on every listed generator."""
        resp = _post_nonfinite(client, url, {"phase_offset": NAN})
        _assert_finite_422(resp)


class TestBrainCoachNonFinite:
    """Brain coach debriefs refuse non-finite EVS values."""

    def test_debrief_nan_evs_is_422(self, client: TestClient) -> None:
        # Validation runs before the handler, so no session is needed.
        """A NaN EVS value in a debrief is 422."""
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
    """Breath pacer HRV updates and resonance requests refuse non-finite numbers."""

    def test_hrv_update_nan_interval_is_422(self, client: TestClient) -> None:
        """A NaN RR interval is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v2/breath-pacer/session/nosuch/hrv",
            {"rr_intervals": [800.0, NAN]},
        )
        _assert_finite_422(resp)

    def test_resonance_infinite_baseline_is_422(self, client: TestClient) -> None:
        # gt=0.0 alone admits +inf; the config closes it.
        """An infinite resonance baseline is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v2/breath-pacer/resonance/test/start",
            {"baseline_duration_seconds": INF},
        )
        _assert_finite_422(resp)


class TestClinicalRecordNonFinite:
    """Clinical session records refuse non-finite durations."""

    def test_record_infinite_duration_is_422(self, client: TestClient) -> None:
        """An infinite duration is 422."""
        resp = _post_nonfinite(
            client,
            "/api/v1/clinical/record",
            {"protocol_id": "p", "duration_s": INF},
        )
        _assert_finite_422(resp)


class TestClosedLoopNonFinite:
    """Closed-loop start and ingest refuse non-finite numbers."""

    def test_start_nan_frequency_is_422(self, client: TestClient) -> None:
        """A NaN start frequency is 422."""
        resp = _post_nonfinite(client, "/api/v2/closedloop/start", {"initial_frequency": NAN})
        _assert_finite_422(resp)

    def test_ingest_infinite_heart_rate_is_422(self, client: TestClient) -> None:
        """An infinite heart rate is 422."""
        resp = _post_nonfinite(client, "/api/v2/closedloop/ingest", {"heart_rate": INF})
        _assert_finite_422(resp)


class TestHrvExtrasNonFinite:
    """HRV extras scans refuse non-finite timestamps."""

    def test_scan_infinite_timestamp_is_422(self, client: TestClient) -> None:
        # timestamp had only ge=0.0, which +inf satisfies; the config closes it.
        """An infinite timestamp is 422."""
        sample = {"kp_index": 1.0, "rmssd_ms": 50.0, "timestamp": INF}
        resp = _post_nonfinite(client, "/api/v1/hrv/scan", {"samples": [sample, sample, sample]})
        _assert_finite_422(resp)
