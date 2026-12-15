# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — GENUS Protocol Route Contract Tests
"""Route-level contract for the GENUS protocol surface at ``/api/v1/genus``.

Real end-to-end tests against ``create_app()``; every route runs the real
:class:`CognitiveBattery`, rebuilt from the caller's stored results, and the scores
are pinned from its deterministic formulae (normative z-scores, the d-prime N-back
metric, the Shulman clock scale). Each test runs as its own account with
``PUR-COGNITIVE`` granted in an isolated rights store; the choice itself, storage,
restart, erasure and audit are covered by ``test_genus_cognitive_results.py``.
Covered here: the static protocol/test catalogues and detached snapshots, pre/post
assessment dispatch with strict validation, per-test scoring with cross-field and
strict-type refusals, the caller-scoped results feed and the anonymous auth contract.

``/api/v1/genus`` is not in ``EXEMPT_PREFIXES`` — every route is bearer-guarded,
and the scoring/results routes bind the subject from the token (never a body id).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

import fluctara.api.v1.genus as genus_module
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.clinical import cognitive_battery
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/genus"


@pytest.fixture(scope="module")
def app() -> FastAPI:
    """Build the application once for the GENUS route suite."""

    return create_app()


@pytest.fixture
def user() -> str:
    """Give each test its own account, so stored results never meet across tests."""

    return f"genus-{uuid4().hex[:10]}"


@pytest.fixture
def client(
    app: FastAPI, user: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Authenticate as ``user`` with ``PUR-COGNITIVE`` granted in an isolated rights store."""

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "genus-rights.db"))
    reset_rights_store()
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(user, _AUTH_SECRET)}"
    granted = c.post("/api/v1/privacy/consent", json={"purpose": "PUR-COGNITIVE", "granted": True})
    assert granted.status_code == 200, granted.text
    try:
        yield c
    finally:
        reset_rights_store()


class TestCatalogue:
    """Verify static GENUS protocol descriptors, detached snapshots, and test listings."""

    def test_protocol_descriptor(self, client: TestClient) -> None:
        """Verify the GENUS protocol descriptor fields and detached copy semantics."""

        body = client.get(f"{_BASE}/protocol").json()
        assert body["id"] == "genus_40hz"
        assert body["frequency_hz"] == 40.0
        assert body["duration_min"] == 60
        assert body["modality"] == "audio_visual"
        assert body["contraindications"] == ["epilepsy", "photosensitive_seizures", "pacemaker"]
        assert len(body["research_refs"]) == 3

        snapshot = genus_module.get_protocol()
        assert snapshot is not genus_module.GENUS_PROTOCOL
        snapshot["contraindications"].append("tampered")
        assert "tampered" not in genus_module.GENUS_PROTOCOL["contraindications"]

    def test_list_tests_enumerates_every_battery_type(self, client: TestClient) -> None:
        """Verify the battery catalogue enumerates all eleven GENUS assessment types."""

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


_ASSESSMENTS: dict[str, tuple[dict[str, object], float, str]] = {
    "face_name": ({"correct": 6, "total": 8}, 0.75, "good"),
    "digit_span_forward": ({"max_span": 5}, 5.0, "average"),
    "digit_span_backward": ({"max_span": 5}, 5.0, "good"),
    "trail_making_a": ({"time_s": 29.0}, 29.0, "average"),
    "trail_making_b": ({"time_s": 75.0, "errors": 1}, 80.0, "average"),
    "verbal_fluency": ({"word_count": 15}, 15.0, "good"),
    "stroop": ({"congruent_time_s": 10.0, "incongruent_time_s": 22.0}, 12.0, "average"),
    "n_back": ({"hits": 18, "misses": 2, "false_alarms": 2}, 2.56, "good 2-back"),
    "clock_drawing": (
        {
            "contour_ok": True,
            "numbers_present": True,
            "numbers_order": True,
            "numbers_position": False,
            "hands_present": True,
            "hands_correct_time": False,
        },
        4.0,
        "mild impairment",
    ),
    "adas_cog": (
        {
            "word_recall_errors": 3,
            "naming_errors": 1,
            "command_errors": 0,
            "constructional_errors": 1,
            "ideational_errors": 0,
            "orientation_errors": 2,
            "word_recognition_errors": 2,
        },
        9.0,
        "normal cognition",
    ),
    "cdr_sb": (
        {
            "memory": 0.5,
            "orientation": 0.5,
            "judgment": 0.0,
            "community": 0.0,
            "home_hobbies": 0.5,
            "personal_care": 0.0,
        },
        1.5,
        "very mild",
    ),
}


class TestAssessment:
    """``/assess/pre`` and ``/assess/post`` score the requested test from its inputs."""

    @pytest.mark.parametrize("test_type", sorted(_ASSESSMENTS))
    def test_each_type_is_scored_by_its_own_scorer(
        self, client: TestClient, user: str, test_type: str
    ) -> None:
        """The answer names and scores the requested type from the supplied inputs."""

        inputs, raw, interpretation = _ASSESSMENTS[test_type]
        r = client.post(f"{_BASE}/assess/pre", json={"test_type": test_type, **inputs})
        assert r.status_code == 200, r.text
        body = r.json()
        assert (body["phase"], body["user_id"], body["test_type"]) == (
            "pre",
            user,
            test_type,
        )
        assert body["result"]["test_type"] == test_type
        assert body["result"]["raw_score"] == pytest.approx(raw, abs=0.01)
        assert body["result"]["interpretation"] == interpretation

    def test_every_battery_type_is_assessable(self) -> None:
        """Each battery type has required inputs and a scorer, and the fixtures cover them."""

        types = {t.value for t in cognitive_battery.TestType}
        assert set(_ASSESSMENTS) == types
        assert {t.value for t in genus_module.ASSESSMENT_INPUTS} == types

    def test_post_records_the_change_from_the_pre_baseline(self, client: TestClient) -> None:
        """A post assessment of the same type compares against the pre baseline."""

        pre = {"test_type": "digit_span_forward", "max_span": 5}
        assert client.post(f"{_BASE}/assess/pre", json=pre).status_code == 200
        post = client.post(f"{_BASE}/assess/post", json={**pre, "max_span": 7}).json()
        assert post["phase"] == "post"
        assert post["result"]["raw_score"] == 7.0
        assert post["result"]["baseline_score"] is not None

    @pytest.mark.parametrize("test_type", ["all", "iq", "", "DIGIT_SPAN_FORWARD"])
    def test_an_unknown_type_is_refused(self, client: TestClient, test_type: str) -> None:
        """A type outside the battery is a 422, and nothing is recorded."""

        r = client.post(f"{_BASE}/assess/pre", json={"test_type": test_type, "max_span": 7})
        assert r.status_code == 422
        assert client.get(f"{_BASE}/results").json() == []

    def test_missing_inputs_are_refused_not_defaulted(self, client: TestClient) -> None:
        """No more invented digit span: an empty body and a type without its inputs are 422s."""

        assert client.post(f"{_BASE}/assess/pre", json={}).status_code == 422
        r = client.post(f"{_BASE}/assess/post", json={"test_type": "stroop", "errors": 1})
        assert r.status_code == 422
        assert (
            r.json()["detail"] == "stroop needs congruent_time_s, incongruent_time_s to be scored"
        )
        clock = client.post(
            f"{_BASE}/assess/pre", json={"test_type": "clock_drawing", "contour_ok": True}
        )
        assert clock.status_code == 422
        assert "hands_correct_time" in clock.json()["detail"]
        assert client.get(f"{_BASE}/results").json() == []

    @pytest.mark.parametrize(
        ("test_type", "field", "value"),
        [
            ("face_name", "correct", -1),
            ("digit_span_forward", "max_span", 99),
            ("digit_span_forward", "max_span", True),
            ("trail_making_a", "time_s", True),
            ("clock_drawing", "contour_ok", 1),
            ("cdr_sb", "memory", 4.0),
            ("adas_cog", "naming_errors", -2),
            ("n_back", "n_level", 0),
            ("verbal_fluency", "duration_s", 0.0),
        ],
    )
    def test_out_of_range_inputs_are_refused(
        self, client: TestClient, test_type: str, field: str, value: object
    ) -> None:
        """One out-of-range or coerced value among complete inputs is a 422 with no record."""

        inputs, _raw, _interpretation = _ASSESSMENTS[test_type]
        complete = {"test_type": test_type, **inputs}
        assert client.post(f"{_BASE}/assess/pre", json=complete).status_code == 200
        r = client.post(f"{_BASE}/assess/pre", json={**complete, field: value})
        assert r.status_code == 422, r.text
        assert len(client.get(f"{_BASE}/results").json()) == 1


class TestScoring:
    """Verify per-test GENUS scoring routes, defaults, and strict refusal contracts."""

    def test_face_name_perfect_recall(self, client: TestClient) -> None:
        """Verify face-name scoring for perfect recall on 8 pairs."""

        res = client.post(f"{_BASE}/score/face-name", json={"correct": 8, "total": 8}).json()
        assert res["test_type"] == "face_name"
        assert res["raw_score"] == 1.0
        assert res["normalized_score"] == 100.0
        assert res["interpretation"] == "excellent"

    def test_trail_making_version_a_at_the_mean(self, client: TestClient) -> None:
        """Verify trail-making version A scoring at the normative mean."""

        res = client.post(
            f"{_BASE}/score/trail-making",
            json={"time_s": 29.0, "errors": 0, "version": "A"},
        ).json()
        assert res["test_type"] == "trail_making_a"
        assert res["raw_score"] == 29.0
        assert res["normalized_score"] == 50.0
        assert res["interpretation"] == "average"

    def test_trail_making_version_b_selects_the_b_norms(self, client: TestClient) -> None:
        """Verify trail-making version B selects the B normative reference."""

        res = client.post(
            f"{_BASE}/score/trail-making",
            json={"time_s": 75.0, "version": "B"},
        ).json()
        assert res["test_type"] == "trail_making_b"
        assert res["raw_score"] == 75.0
        assert res["normalized_score"] == 50.0

    def test_verbal_fluency(self, client: TestClient) -> None:
        """Verify verbal-fluency scoring with both default and explicit duration."""

        res = client.post(f"{_BASE}/score/verbal-fluency", json={"word_count": 20}).json()
        assert res["test_type"] == "verbal_fluency"
        assert res["raw_score"] == 20.0
        assert res["normalized_score"] == 80.0
        assert res["interpretation"] == "excellent"

        short = client.post(
            f"{_BASE}/score/verbal-fluency",
            json={"word_count": 10, "duration_s": 30.0},
        ).json()
        assert short["normalized_score"] == 80.0

    def test_stroop_interference_from_congruent_and_incongruent_times(
        self, client: TestClient
    ) -> None:
        """Verify Stroop interference scoring from congruent and incongruent times."""

        res = client.post(
            f"{_BASE}/score/stroop",
            json={"congruent_time_s": 10.0, "incongruent_time_s": 22.0, "errors": 0},
        ).json()
        assert res["test_type"] == "stroop"
        assert res["raw_score"] == 12.0
        assert res["normalized_score"] == 50.0
        assert res["interpretation"] == "average"

    def test_n_back_d_prime(self, client: TestClient) -> None:
        """Verify N-back probit d-prime scoring with explicit and omitted total trials."""

        res = client.post(
            f"{_BASE}/score/n-back",
            json={"hits": 9, "misses": 1, "false_alarms": 1, "total": 20, "n_level": 2},
        ).json()
        assert res["test_type"] == "n_back"
        assert res["raw_score"] == 2.56
        assert res["normalized_score"] == 64.1
        assert res["interpretation"] == "good 2-back"

        balanced = client.post(
            f"{_BASE}/score/n-back",
            json={"hits": 9, "misses": 1, "false_alarms": 1},
        )
        assert balanced.status_code == 200
        assert balanced.json()["raw_score"] == 2.56

    def test_clock_drawing_all_criteria(self, client: TestClient) -> None:
        """Verify clock-drawing scoring across all six Shulman criteria."""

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

    @pytest.mark.parametrize(
        ("route", "payload"),
        [
            ("/score/face-name", {"correct": 6, "total": 8, "extra": 1}),
            ("/score/face-name", {"correct": 10, "total": 8}),
            ("/score/face-name", {"correct": 0, "total": 0}),
            ("/score/face-name", {"correct": -1, "total": 8}),
            ("/score/face-name", {"correct": True, "total": 8}),
            ("/score/trail-making", {"time_s": 29.0, "version": "C"}),
            ("/score/trail-making", {"time_s": -1.0, "version": "A"}),
            ("/score/trail-making", {"time_s": 29.0, "errors": -1}),
            ("/score/verbal-fluency", {"word_count": -1}),
            ("/score/verbal-fluency", {"word_count": 10, "duration_s": 0.0}),
            ("/score/stroop", {"congruent_time_s": -1.0, "incongruent_time_s": 22.0}),
            ("/score/stroop", {"congruent_time_s": 10.0, "incongruent_time_s": True}),
            ("/score/n-back", {"hits": 18, "misses": 2, "false_alarms": 2, "total": 5}),
            ("/score/n-back", {"hits": 9, "misses": 1, "false_alarms": -1}),
            ("/score/n-back", {"hits": 9, "misses": 1, "false_alarms": 1, "n_level": 0}),
            ("/score/clock-drawing", {"contour_ok": 1}),
        ],
    )
    def test_score_routes_reject_invalid_strict_and_cross_field_inputs(
        self, client: TestClient, route: str, payload: dict[str, object]
    ) -> None:
        """Verify per-test scoring routes refuse invalid, coerced, extra, or impossible payloads."""

        res = client.post(f"{_BASE}{route}", json=payload)
        assert res.status_code == 422, res.text
        assert client.get(f"{_BASE}/results").json() == []


class TestResultsFeed:
    """Verify the caller-scoped results feed."""

    def test_results_accumulate_in_order_with_their_phase(
        self, client: TestClient, user: str
    ) -> None:
        """Each kept result appears once, oldest first, named by test type and phase."""

        assert client.get(f"{_BASE}/results").json() == []
        client.post(f"{_BASE}/score/face-name", json={"correct": 8, "total": 8})
        client.post(f"{_BASE}/assess/post", json={"test_type": "verbal_fluency", "word_count": 18})
        results = client.get(f"{_BASE}/results").json()
        assert [(r["test_type"], r["phase"]) for r in results] == [
            ("face_name", "score"),
            ("verbal_fluency", "post"),
        ]
        assert {r["user_id"] for r in results} == {user}
        assert "sequence" not in results[0]


class TestUnauthenticated:
    """Verify anonymous callers receive HTTP 401 across the GENUS route surface."""

    def test_routes_require_a_token(self) -> None:
        """Verify GET and POST GENUS endpoints reject anonymous requests with HTTP 401."""

        anon = TestClient(create_app())
        assert anon.get(f"{_BASE}/protocol").status_code == 401
        assert anon.get(f"{_BASE}/tests").status_code == 401
        assert (
            anon.post(f"{_BASE}/assess/pre", json={"test_type": "face_name", "correct": 1})
        ).status_code == 401
        assert anon.get(f"{_BASE}/results").status_code == 401
        assert (
            anon.post(
                f"{_BASE}/score/stroop",
                json={"congruent_time_s": 10.0, "incongruent_time_s": 22.0},
            ).status_code
            == 401
        )


class TestAssessmentCrossFieldAndExtraRefusals:
    """Verify cross-field assessment invariants, extra-field refusal, and session model bounds."""

    def test_extra_unknown_field_is_refused(self, client: TestClient) -> None:
        """Verify unknown extra fields are refused with HTTP 422 on assessment routes."""

        res = client.post(
            f"{_BASE}/assess/pre",
            json={"test_type": "trail_making_b", "time_s": 75.0, "error": 5},
        )
        assert res.status_code == 422
        assert client.get(f"{_BASE}/results").json() == []

    def test_face_name_correct_exceeding_total_is_refused(self, client: TestClient) -> None:
        """Verify face-name assessments refuse correct counts exceeding total pairs."""

        res = client.post(
            f"{_BASE}/assess/pre",
            json={"test_type": "face_name", "correct": 10, "total": 8},
        )
        assert res.status_code == 422
        assert client.get(f"{_BASE}/results").json() == []

    def test_n_back_total_not_exceeding_targets_is_refused(self, client: TestClient) -> None:
        """Verify N-back assessments refuse totals that do not exceed hits plus misses."""

        res = client.post(
            f"{_BASE}/assess/post",
            json={"test_type": "n_back", "hits": 18, "misses": 2, "false_alarms": 2, "total": 5},
        )
        assert res.status_code == 422
        assert client.get(f"{_BASE}/results").json() == []

    def test_genus_session_request_strict_bounds(self) -> None:
        """Verify GenusSessionRequest enforces strict bounds and rejects booleans or extras."""

        req = genus_module.GenusSessionRequest(duration_min=45, include_visual=False)
        assert req.duration_min == 45
        assert req.include_visual is False
        for invalid in (
            {"duration_min": True},
            {"duration_min": 5},
            {"duration_min": 45, "extra": 1},
        ):
            with pytest.raises(ValidationError):
                genus_module.GenusSessionRequest.model_validate(invalid)
