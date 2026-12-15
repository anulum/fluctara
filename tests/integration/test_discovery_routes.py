# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Discovery Routes
"""Integration tests for /api/v1/discovery/* endpoints."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_engine, init_db, sqlite_url_for_path
from fluctara.platform.auth import create_token, get_auth_secret


@pytest.fixture(scope="module", autouse=True)
def _isolated_discovery_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Build the real schema once and isolate durable scenarios by account."""
    db_path = tmp_path_factory.mktemp("discovery-db") / "discovery.sqlite"
    init_db(sqlite_url_for_path(db_path))
    try:
        yield
    finally:
        get_engine().dispose()
        init_db()


@pytest.fixture
def owner(client: TestClient, grant_biometrics: Callable[[str], None]) -> TestClient:
    """Use a fresh authenticated subject for every stateful scenario."""
    uid = str(uuid4())
    grant_biometrics(uid)
    token = create_token(uid, get_auth_secret())
    client.headers["Authorization"] = f"Bearer {token}"
    return client


# --- Readiness endpoint ---


def test_readiness_returns_score(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Score the consented contextual example with its actual HRV sample."""
    grant_biometrics("test_user")
    r = client.post(
        "/api/v1/discovery/readiness",
        json={
            "prior_sleep_quality": 80,
            "pre_hrv_rmssd": 40,
            "chronotype_alignment": 0.9,
            "estimated_stress": 0.2,
            "days_since_last_session": 2.0,
            "total_session_count": 20,
            "hour_of_day": 10,
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert "readiness_score" in data
    assert 0 <= data["readiness_score"] <= 100
    assert "recommendation" in data


def test_readiness_defaults(client: TestClient) -> None:
    """Compute the default score without a biometric grant."""
    r = client.post("/api/v1/discovery/readiness", json={})
    assert r.status_code == 200
    assert r.json() == {
        "readiness_score": 50.0,
        "recommendation": "Suboptimal — consider lower intensity or shorter duration",
    }


# --- Reproducibility endpoint ---


def test_reproducibility(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    """Classify a tightly grouped series without recommending rotation."""
    grant_biometrics("test_user")
    r = client.post(
        "/api/v1/discovery/reproducibility",
        json={"evs_scores": [70, 72, 68, 71, 69]},
    )
    assert r.status_code == 200
    data = r.json()
    assert "coefficient" in data
    assert data["coefficient"] == 0.9774
    assert data["level"] == "excellent"
    assert data["should_rotate"] is False


def test_reproducibility_low(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    """Recommend rotation for a widely dispersed series."""
    grant_biometrics("test_user")
    r = client.post(
        "/api/v1/discovery/reproducibility",
        json={"evs_scores": [20, 80, 15, 85, 30]},
    )
    assert r.status_code == 200
    assert r.json()["should_rotate"] is True


# --- Polyvagal endpoint ---


def test_polyvagal_sympathetic(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    """Report the sympathetic heuristic after an explicit choice."""
    grant_biometrics("test_user")
    r = client.post(
        "/api/v1/discovery/polyvagal",
        json={"rmssd_ms": 15, "hf_power": 0.05, "respiratory_rate": 20},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "sympathetic"
    assert data["recommended_protocol"] == "coherence_breathing"


def test_polyvagal_ventral(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    """Report the ventral label for the documented consented sample."""
    grant_biometrics("test_user")
    r = client.post(
        "/api/v1/discovery/polyvagal",
        json={"rmssd_ms": 50, "hf_power": 0.3, "respiratory_rate": 14},
    )
    assert r.status_code == 200
    assert r.json()["state"] == "ventral_vagal"


# --- Dose-response endpoints ---


def test_dose_add_and_get(owner: TestClient) -> None:
    """Read back one session without adding another observation."""
    r = owner.post(
        "/api/v1/discovery/dose",
        json={"evs_score": 70, "duration_min": 30},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["session_count"] == 1
    assert data["cumulative_exposure_units"] > 0
    assert data["personal_parameter_fit_available"] is False
    assert data["response_ceiling_prior"]["basis"] == "uncalibrated_population_prior"

    r2 = owner.get("/api/v1/discovery/dose")
    assert r2.status_code == 200
    assert r2.json()["session_count"] == 1


def test_dose_population_prior_timing(owner: TestClient) -> None:
    """Keep population assumptions explicit in scheduling output."""
    owner.post("/api/v1/discovery/dose", json={"evs_score": 60, "duration_min": 20})
    r = owner.get("/api/v1/discovery/dose/prior-timing")
    assert r.status_code == 200
    payload = r.json()
    assert payload["population_prior_next_session_interval_hours"] > 0
    assert payload["basis"] == "uncalibrated_population_prior"
    assert payload["uncertainty"] == "unquantified"
    assert payload["decay_half_life_prior"]["value"] > 0
    assert payload["decay_half_life_prior"]["uncertainty"] == "unquantified"
    assert payload["personal_parameter_fit_available"] is False
    assert "not a personalised optimum" in payload["claim_boundary"]


def test_dose_population_prior_timing_without_observations_is_not_a_recommendation(
    owner: TestClient,
) -> None:
    """Return no interval before the first observation."""
    payload = owner.get("/api/v1/discovery/dose/prior-timing").json()
    assert payload["population_prior_next_session_interval_hours"] is None
    assert payload["decay_half_life_prior"]["basis"] == "uncalibrated_population_prior"
    assert payload["personal_parameter_fit_available"] is False


# --- Washout endpoints ---


def test_washout_flow(owner: TestClient) -> None:
    """Fit decay from two baselines and query a later projection."""
    r = owner.post("/api/v1/discovery/washout/peak", json={"peak_evs": 80})
    assert r.status_code == 200

    r = owner.post(
        "/api/v1/discovery/washout/baseline",
        json={"measured_effect": 60, "hours_since_session": 2},
    )
    assert r.status_code == 200

    r = owner.post(
        "/api/v1/discovery/washout/baseline",
        json={"measured_effect": 40, "hours_since_session": 6},
    )
    assert r.status_code == 200

    r = owner.get("/api/v1/discovery/washout/remaining?hours_since=12")
    assert r.status_code == 200
    assert r.json() == {"effect_remaining": 23.7}


# --- Discovery insights ---


def test_insights_empty_user(client: TestClient) -> None:
    """Explain why the caller has too few records for discovery."""
    r = client.get("/api/v1/discovery/insights")
    assert r.status_code == 200
    insights = r.json()["insights"]
    assert len(insights) >= 1
    assert insights[0]["dimension"] == "insufficient_data"


def test_insights_reuses_lazily_built_engine(client: TestClient) -> None:
    """Keep repeated insight requests stable for the same caller."""
    first = client.get("/api/v1/discovery/insights")
    second = client.get("/api/v1/discovery/insights")
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()


def test_discovery_choice_lifecycle(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Require consent even for explicit zero RMSSD and enforce its withdrawal."""
    url = "/api/v1/discovery/readiness"
    body = {"pre_hrv_rmssd": 0}
    denied = client.post(url, json=body)
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "privacy_choice_required"
    grant_biometrics("test_user")
    assert client.post(url, json=body).status_code == 200
    withdrawn = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": False}
    )
    assert withdrawn.status_code == 200
    assert client.post(url, json=body).status_code == 403
    assert client.post(url, json={}).status_code == 200


@pytest.mark.parametrize("suffix", ["", "/someone-else"])
def test_washout_rejects_invalid_inputs(owner: TestClient, suffix: str) -> None:
    """Refuse bad input before it corrupts the authenticated owner's fitted curve."""
    url = "/api/v1/discovery/washout" + suffix
    assert owner.post(url + "/peak", json={"peak_evs": 80}).status_code == 200
    for effect, hours in [(40, 2.0), (20, 4.0)]:
        response = owner.post(
            url + "/baseline", json={"measured_effect": effect, "hours_since_session": hours}
        )
        assert response.status_code == 200
    assert response.json() == {"half_life_hours": 2.0}
    assert owner.post(url + "/peak", params={"peak_evs": 40}).status_code == 422
    for value in ("-1", "nan", "inf", "-inf"):
        assert owner.post(url + "/peak", json={"peak_evs": value}).status_code == 422
        assert owner.post(url + "/peak", params={"peak_evs": value}).status_code == 422
        assert owner.get(url + "/remaining", params={"hours_since": value}).status_code == 422
    for effect, hours in [(-1, 2), (10, -1), (10, 1e300)]:
        assert (
            owner.post(
                url + "/baseline", json={"measured_effect": effect, "hours_since_session": hours}
            ).status_code
            == 422
        )
    assert owner.get(url + "/remaining?hours_since=4").json() == {"effect_remaining": 20.0}
    assert owner.get("/api/v1/discovery/washout/remaining?hours_since=6").json() == {
        "effect_remaining": 10.0
    }


def test_invalid_observations(owner: TestClient) -> None:
    """Reject negative counts, invalid ranges and values that overflow calculations."""
    base = "/api/v1/discovery/"
    for body in (
        {"total_session_count": -1},
        {"days_since_last_session": 1e300},
        {"hour_of_day": 24},
        {"estimated_stress": -1},
        {"chronotype_alignment": 2},
        {"prior_sleep_quality": 101},
    ):
        assert owner.post(base + "readiness", json=body).status_code == 422
    for score in (-1, 101, 1e300):
        assert (
            owner.post(base + "reproducibility", json={"evs_scores": [0, 1, score]}).status_code
            == 422
        )
    assert (
        owner.post(base + "dose", json={"evs_score": 100, "duration_min": 1e307}).status_code == 422
    )
    assert owner.get(base + "dose").json()["session_count"] == 0
