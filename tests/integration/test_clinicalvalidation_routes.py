# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Validation Reference-Surface Contract Tests
"""End-to-end contract tests for the stateless reference surface of
``/api/v1/clinicalvalidation``.

The owner-scoped study/participant/compliance BOLA guards, the dashboard, and the
instrument *catalogue* are pinned in ``test_clinicalvalidation_authz.py``; that
file's docstring defers "the pure statistics/randomisation/instrument helpers" to
the contract suite — this is it. Drives the real ORM-backed HTTP surface through
``TestClient`` on an isolated in-memory database (no mocks): the four statistics
calculators (effect-size, independent + paired t-test, responder-rate,
sample-size), instrument scoring, the randomisation-method catalogue, and the auth
contract (non-exempt prefix -> 401 anonymous).

Expected numbers are computed from the real ``StatisticalAnalyzer`` /
``RandomizationType`` in ``fluctara.clinicalvalidation.suite`` and pinned exactly.
NOTE (real contract, not a mock): the route ``POST /instruments/score`` runs the
ORM engine, whose ``score_instrument`` is a degenerate ``sum(responses)`` stub —
it echoes the id, omits interpretation/mcid/score_range, and does not validate the
instrument id (unlike the richer in-memory ``InstrumentLibrary.score``). The tests
pin that real, degraded behaviour; the divergence is logged as a finding.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/clinicalvalidation"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


@pytest.fixture
def app() -> FastAPI:
    return _app


def _as(user_id: str = "cv-user") -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestEffectSize:
    @pytest.fixture(autouse=True)
    def _biometric_choice(self, grant_biometrics: Callable[[str], None]) -> None:
        """These statistics may take readings, so the caller holds the ``PUR-BIOMETRIC`` choice."""
        grant_biometrics("cv-user")

    def test_identical_groups_have_zero_effect(self, app: FastAPI) -> None:
        body = (
            _as()
            .post(
                f"{_BASE}/statistics/effect-size",
                json={"group1": [2.0, 4.0, 6.0], "group2": [2.0, 4.0, 6.0]},
            )
            .json()
        )
        assert body["cohens_d"] == 0.0
        # The 95% CI is symmetric about a null effect.
        lo, hi = body["ci_95"]
        assert lo == -hi

    def test_separated_groups_pin_cohens_d(self, app: FastAPI) -> None:
        # g1 mean 10, g2 mean 5, pooled sd sqrt(2.5) -> d = 5 / 1.58114 = 3.1623.
        body = (
            _as()
            .post(
                f"{_BASE}/statistics/effect-size",
                json={
                    "group1": [8.0, 9.0, 10.0, 11.0, 12.0],
                    "group2": [3.0, 4.0, 5.0, 6.0, 7.0],
                },
            )
            .json()
        )
        assert body["cohens_d"] == 3.1623
        assert set(body) == {"cohens_d", "ci_95"}


class TestTTest:
    @pytest.fixture(autouse=True)
    def _biometric_choice(self, grant_biometrics: Callable[[str], None]) -> None:
        """These statistics may take readings, so the caller holds the ``PUR-BIOMETRIC`` choice."""
        grant_biometrics("cv-user")

    def test_independent_default(self, app: FastAPI) -> None:
        # paired defaults to False -> independent two-sample t-test.
        body = (
            _as()
            .post(
                f"{_BASE}/statistics/t-test",
                json={
                    "group1": [8.0, 9.0, 10.0, 11.0, 12.0],
                    "group2": [3.0, 4.0, 5.0, 6.0, 7.0],
                },
            )
            .json()
        )
        assert body == {"t_statistic": 5.0, "df": 8, "mean_diff": 5.0}

    def test_paired_branch(self, app: FastAPI) -> None:
        # diffs [5, 6, 7]: mean 6, sd 1, se 1/sqrt(3) -> t = 6*sqrt(3) = 10.3923.
        body = (
            _as()
            .post(
                f"{_BASE}/statistics/t-test",
                json={
                    "group1": [10.0, 12.0, 14.0],
                    "group2": [5.0, 6.0, 7.0],
                    "paired": True,
                },
            )
            .json()
        )
        assert body == {"t_statistic": 10.3923, "mean_diff": 6.0, "df": 2}


class TestResponderRate:
    @pytest.fixture(autouse=True)
    def _biometric_choice(self, grant_biometrics: Callable[[str], None]) -> None:
        """These statistics may take readings, so the caller holds the ``PUR-BIOMETRIC`` choice."""
        grant_biometrics("cv-user")

    def test_responders_by_mcid(self, app: FastAPI) -> None:
        # pre-post drops: 10, 8, 1, 0; two clear the MCID of 5.
        body = (
            _as()
            .post(
                f"{_BASE}/statistics/responder-rate",
                json={
                    "pre_scores": [20.0, 18.0, 16.0, 14.0],
                    "post_scores": [10.0, 10.0, 15.0, 14.0],
                    "mcid": 5,
                },
            )
            .json()
        )
        assert body == {"responder_rate": 0.5, "responders": 2, "total": 4, "mcid": 5}


class TestSampleSize:
    def test_defaults_alpha_power(self, app: FastAPI) -> None:
        # z_alpha 1.96, z_beta 0.842, d 0.5 -> ceil(2*(2.802/0.5)^2) = 63 per arm.
        body = _as().post(f"{_BASE}/statistics/sample-size", json={"effect_size": 0.5}).json()
        assert body == {
            "n_per_arm": 63,
            "total_n": 126,
            "effect_size": 0.5,
            "alpha": 0.05,
            "power": 0.80,
        }

    def test_stricter_alpha_and_power(self, app: FastAPI) -> None:
        # Non-default z-scores: z_alpha 2.576, z_beta 1.282 -> ceil(2*(3.858/0.5)^2) = 120.
        body = (
            _as()
            .post(
                f"{_BASE}/statistics/sample-size",
                json={"effect_size": 0.5, "alpha": 0.01, "power": 0.90},
            )
            .json()
        )
        assert body["n_per_arm"] == 120
        assert body["total_n"] == 240

    def test_sample_size_generalises_to_any_alpha(self, app: FastAPI) -> None:
        """The critical values come from the exact inverse normal for the given
        alpha/power, so a non-tabulated alpha is handled correctly.

        alpha=0.10 → z_alpha = Φ⁻¹(0.95) = 1.645 (not the 2.576 the former
        {0.05→1.96, else→2.576} lookup wrongly used); with power 0.80 and d=0.5
        that gives 50 per arm, where the old branch gave 94.
        """
        body = (
            _as()
            .post(
                f"{_BASE}/statistics/sample-size",
                json={"effect_size": 0.5, "alpha": 0.10, "power": 0.80},
            )
            .json()
        )
        assert body["n_per_arm"] == 50


class TestStatisticsRefusals:
    """Input a calculator cannot answer honestly is refused with 422 and a fixed sentence."""

    @pytest.fixture(autouse=True)
    def _biometric_choice(self, grant_biometrics: Callable[[str], None]) -> None:
        """These statistics may take readings, so the caller holds the ``PUR-BIOMETRIC`` choice."""
        grant_biometrics("cv-user")

    CASES = [
        (
            "effect-size",
            {"group1": [1.0], "group2": [2.0, 3.0]},
            "Each group needs at least two values.",
        ),
        (
            "effect-size",
            {"group1": [5.0, 5.0], "group2": [7.0, 7.0]},
            "Cohen's d is undefined when neither group varies.",
        ),
        (
            "t-test",
            {"group1": [5.0, 5.0], "group2": [7.0, 7.0]},
            "The t-test is undefined when neither group varies.",
        ),
        (
            "t-test",
            {"group1": [1.0, 2.0, 3.0], "group2": [1.0, 2.0], "paired": True},
            "Paired scores need the same number of values.",
        ),
        (
            "t-test",
            {"group1": [3.0, 4.0], "group2": [1.0, 2.0], "paired": True},
            "The paired t-test is undefined when the differences do not vary.",
        ),
        (
            "responder-rate",
            {"pre_scores": [], "post_scores": [], "mcid": 5},
            "A responder rate needs at least one pair of scores.",
        ),
        (
            "responder-rate",
            {"pre_scores": [10.0], "post_scores": [5.0], "mcid": 0},
            "The responder threshold must be above zero.",
        ),
        ("sample-size", {"effect_size": 0.0}, "The effect size must be above zero."),
        (
            "sample-size",
            {"effect_size": 0.5, "alpha": 0.0},
            "Alpha must lie strictly between 0 and 1.",
        ),
        (
            "sample-size",
            {"effect_size": 0.5, "power": 1.0},
            "Power must lie strictly between 0 and 1.",
        ),
    ]

    @pytest.mark.parametrize(("route", "payload", "message"), CASES)
    def test_refused_with_a_fixed_sentence(
        self, app: FastAPI, route: str, payload: dict[str, Any], message: str
    ) -> None:
        r = _as().post(f"{_BASE}/statistics/{route}", json=payload)
        assert r.status_code == 422
        assert r.json() == {"detail": message}


class TestInstrumentScore:
    def test_score_follows_the_questionnaire_catalogue(self, app: FastAPI) -> None:
        # Scored by the catalogue: band, item scores, and PHQ-9 item 9 above zero flagged
        # with the verified crisis contacts whatever the total.
        body = (
            _as()
            .post(
                f"{_BASE}/instruments/score",
                json={"instrument_id": "PHQ-9", "responses": [1, 1, 1, 1, 1, 1, 1, 1, 1]},
            )
            .json()
        )
        assert body["instrument_id"] == "PHQ-9"
        assert body["score"] == 9
        assert body["band"] == "mild"
        assert body["safety_flags"] != []
        assert body["crisis_support"]["helplines"]
        quiet = (
            _as()
            .post(
                f"{_BASE}/instruments/score",
                json={"instrument_id": "PHQ-9", "responses": [1, 1, 1, 1, 1, 1, 1, 1, 0]},
            )
            .json()
        )
        assert quiet["safety_flags"] == []
        assert "crisis_support" not in quiet

    def test_unknown_instrument_is_refused_without_echoing_it(self, app: FastAPI) -> None:
        r = _as().post(
            f"{_BASE}/instruments/score",
            json={"instrument_id": "not-a-real-instrument", "responses": [3, 3]},
        )
        assert r.status_code == 404
        assert r.json() == {"detail": "Instrument not found"}
        lookup = _as().get(f"{_BASE}/instruments/not-a-real-instrument")
        assert lookup.json() == {"detail": "Instrument not found"}

    def test_unlicensed_and_unfit_answers_are_refused(self, app: FastAPI) -> None:
        unlicensed = _as().post(
            f"{_BASE}/instruments/score", json={"instrument_id": "PSS-10", "responses": [0] * 10}
        )
        assert unlicensed.status_code == 403
        assert unlicensed.json() == {
            "detail": (
                "Selected questionnaire requires an external publisher licence that is not active."
            )
        }
        unfit = _as().post(
            f"{_BASE}/instruments/score", json={"instrument_id": "PHQ-9", "responses": [9] * 9}
        )
        assert unfit.status_code == 422
        assert unfit.json()["detail"] == "PHQ-9 answer 1 must be one of: 0, 1, 2, 3"

    def test_listing_names_licence_and_availability(self, app: FastAPI) -> None:
        listed = {
            i["instrument_id"]: i for i in _as().get(f"{_BASE}/instruments").json()["instruments"]
        }
        assert listed["PHQ-9"]["available"] is True
        assert listed["ISI"]["available"] is False

    def test_unregistered_compliance_is_refused_without_echoing_the_id(self, app: FastAPI) -> None:
        r = _as().get(f"{_BASE}/compliance/never-registered/report")
        assert r.status_code == 404
        assert r.json() == {"detail": "Compliance record not found"}


class TestRandomizationMethods:
    def test_method_catalogue(self, app: FastAPI) -> None:
        body = _as().get(f"{_BASE}/randomization/methods").json()
        assert set(body["methods"]) == {
            "simple",
            "block",
            "stratified",
            "adaptive",
            "minimization",
        }


class TestReferenceAuthContract:
    def test_reference_surface_requires_authentication(self) -> None:
        anon = TestClient(_app)
        assert (
            anon.post(
                f"{_BASE}/statistics/effect-size",
                json={"group1": [1.0], "group2": [2.0]},
            ).status_code
            == 401
        )
        assert (
            anon.post(
                f"{_BASE}/instruments/score",
                json={"instrument_id": "PHQ-9", "responses": [1]},
            ).status_code
            == 401
        )
        assert anon.get(f"{_BASE}/randomization/methods").status_code == 401
