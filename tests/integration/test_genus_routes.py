# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — GENUS Protocol Route Contract Tests
"""Route-level contract for the GENUS protocol surface at ``/api/v1/genus``.

Real end-to-end tests against ``create_app()`` — no mocks; every route runs the
real in-memory :class:`CognitiveBattery` and the scores are pinned from its
deterministic formulae (normative z-scores, the d-prime N-back metric, the
Shulman clock scale). Covered: the static protocol/test catalogues, the
pre/post digit-span assessment, per-test scoring (face-name, trail-making A/B,
verbal fluency, Stroop, N-back, clock-drawing), the caller-scoped results feed,
the lazy battery singleton's memoisation, and the anonymous auth contract.

``/api/v1/genus`` is not in ``EXEMPT_PREFIXES`` — every route is bearer-guarded,
and the scoring/results routes bind the subject from the token (never a body id).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.genus as genus_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/genus"


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('genus-user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _reset_battery() -> None:
    # Rebuild the lazy in-memory cognitive battery so recorded results and
    # baselines do not leak between tests.
    genus_module._battery = None


class TestCatalogue:
    def test_protocol_descriptor(self, client: TestClient) -> None:
        body = client.get(f"{_BASE}/protocol").json()
        assert body["id"] == "genus_40hz"
        assert body["frequency_hz"] == 40.0
        assert body["duration_min"] == 60
        assert body["modality"] == "audio_visual"
        assert body["contraindications"] == ["epilepsy", "photosensitive_seizures", "pacemaker"]
        assert len(body["research_refs"]) == 3

    def test_list_tests_enumerates_every_battery_type(self, client: TestClient) -> None:
        tests = client.get(f"{_BASE}/tests").json()["tests"]
        assert tests == [
            "face_name",
            "digit_span_forward",
            "digit_span_backward",
            "trail_making_a",
            "trail_making_b",
            "verbal_fluency",
            "stroop",
            "n_back",
            "clock_drawing",
            "adas_cog",
            "cdr_sb",
        ]


class TestAssessment:
    def test_pre_assessment_records_digit_span_baseline(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/assess/pre", json={})
        assert r.status_code == 200
        body = r.json()
        assert body["phase"] == "pre"
        assert body["user_id"] == "genus-user"
        res = body["result"]
        assert res["test_type"] == "digit_span_forward"
        assert res["raw_score"] == 7.0
        assert res["normalized_score"] == 77.8
        assert res["interpretation"] == "excellent"
        assert res["baseline_score"] is None

    def test_post_assessment_phase(self, client: TestClient) -> None:
        body = client.post(f"{_BASE}/assess/post", json={}).json()
        assert body["phase"] == "post"
        assert body["result"]["test_type"] == "digit_span_forward"


class TestScoring:
    def test_face_name_perfect_recall(self, client: TestClient) -> None:
        res = client.post(f"{_BASE}/score/face-name", json={"correct": 8, "total": 8}).json()
        assert res["test_type"] == "face_name"
        assert res["raw_score"] == 1.0
        assert res["normalized_score"] == 100.0
        assert res["interpretation"] == "excellent"

    def test_trail_making_version_a_at_the_mean(self, client: TestClient) -> None:
        res = client.post(
            f"{_BASE}/score/trail-making",
            json={"time_s": 29.0, "errors": 0, "version": "A"},
        ).json()
        assert res["test_type"] == "trail_making_a"
        assert res["raw_score"] == 29.0
        assert res["normalized_score"] == 50.0
        assert res["interpretation"] == "average"

    def test_trail_making_version_b_selects_the_b_norms(self, client: TestClient) -> None:
        res = client.post(
            f"{_BASE}/score/trail-making",
            json={"time_s": 75.0, "version": "B"},
        ).json()
        assert res["test_type"] == "trail_making_b"
        assert res["raw_score"] == 75.0
        assert res["normalized_score"] == 50.0

    def test_verbal_fluency(self, client: TestClient) -> None:
        res = client.post(f"{_BASE}/score/verbal-fluency", json={"word_count": 20}).json()
        assert res["test_type"] == "verbal_fluency"
        assert res["raw_score"] == 20.0
        assert res["normalized_score"] == 80.0
        assert res["interpretation"] == "excellent"

    def test_stroop_interference_from_congruent_and_incongruent_times(
        self, client: TestClient
    ) -> None:
        # The fixed wiring feeds congruent + incongruent times (not response_ms):
        # interference = 22 - 10 = 12s, the normative mean → z=0 → 50.0.
        res = client.post(
            f"{_BASE}/score/stroop",
            json={"congruent_time_s": 10.0, "incongruent_time_s": 22.0, "errors": 0},
        ).json()
        assert res["test_type"] == "stroop"
        assert res["raw_score"] == 12.0
        assert res["normalized_score"] == 50.0
        assert res["interpretation"] == "average"

    def test_n_back_d_prime(self, client: TestClient) -> None:
        res = client.post(
            f"{_BASE}/score/n-back",
            json={"hits": 9, "misses": 1, "false_alarms": 1, "total": 20, "n_level": 2},
        ).json()
        assert res["test_type"] == "n_back"
        # d' = Φ⁻¹(0.9) − Φ⁻¹(0.1) = 2.56 (probit sensitivity, not the old logit).
        assert res["raw_score"] == 2.56
        assert res["normalized_score"] == 64.1
        assert res["interpretation"] == "good 2-back"

    def test_clock_drawing_all_criteria(self, client: TestClient) -> None:
        res = client.post(
            f"{_BASE}/score/clock-drawing",
            json={
                "contour_ok": True,
                "numbers_present": True,
                "numbers_order": True,
                "numbers_position": True,
                "hands_present": True,
                "hands_correct_time": True,
            },
        ).json()
        assert res["test_type"] == "clock_drawing"
        assert res["raw_score"] == 6.0
        assert res["normalized_score"] == 100.0
        assert res["interpretation"] == "normal"


class TestResultsFeed:
    def test_results_accumulate_for_the_caller(self, client: TestClient) -> None:
        # Two calls in one test also exercise the lazy battery's memoised arc:
        # the score call builds it, get_results reuses the same instance.
        assert client.get(f"{_BASE}/results").json() == []
        client.post(f"{_BASE}/score/face-name", json={"correct": 8, "total": 8})
        results = client.get(f"{_BASE}/results").json()
        assert len(results) == 1
        assert results[0]["test_type"] == "face_name"
        assert results[0]["user_id"] == "genus-user"


class TestUnauthenticated:
    def test_routes_require_a_token(self) -> None:
        anon = TestClient(create_app())
        assert anon.get(f"{_BASE}/protocol").status_code == 401
        assert anon.get(f"{_BASE}/tests").status_code == 401
        assert anon.post(f"{_BASE}/assess/pre", json={}).status_code == 401
        assert anon.get(f"{_BASE}/results").status_code == 401
        assert (
            anon.post(
                f"{_BASE}/score/stroop",
                json={"congruent_time_s": 10.0, "incongruent_time_s": 22.0},
            ).status_code
            == 401
        )
