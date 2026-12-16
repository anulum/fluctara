# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCIP Compat Routes Tests
"""Integration tests for 36 /api/v3/scip/* compat routes."""

from __future__ import annotations

import warnings
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.scipcompat as scip_module
from fluctara.clinical.orm_scip_compat_store import ORMScipCompatStore
from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ENGINE = "scip_compat"


@pytest.fixture(scope="module", autouse=True)
def _scip_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    # The clinical state now persists in the sealed GenericStore; isolate this
    # module in its own SQLite file.
    db_path = tmp_path_factory.mktemp("scip-compat") / "scip.sqlite"
    db_url = sqlite_url_for_path(db_path)
    init_db(db_url)
    yield db_url


@pytest.fixture(scope="module")
def client(_scip_db: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _biometric_choice(grant_biometrics: Callable[[str], None]) -> None:
    """Recorded synchrony needs the ``PUR-BIOMETRIC`` choice, so the module's accounts hold it."""
    for account in ("test_user",):
        grant_biometrics(account)


@pytest.fixture(autouse=True)
def reset_state(_scip_db: str) -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == _ENGINE).delete()
        db.commit()
    finally:
        db.close()


def _create_patient(client: TestClient, **overrides: object) -> str:
    body: dict[str, object] = {
        "biological_sex": "female",
        "baseline_coherence": 0.5,
    }
    body.update(overrides)
    r = client.post("/api/v3/scip/patients", json=body)
    return str(r.json()["id"])


class TestPatients:
    def test_create(self, client: TestClient) -> None:
        pid = _create_patient(client)
        assert pid

    def test_create_with_mrn_insurance(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/patients",
            json={"mrn": "MRN12345", "insurance_id": "INS999"},
        )
        assert r.status_code == 200

    def test_create_invalid_sex(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/patients",
            json={"biological_sex": "BOGUS"},
        )
        assert r.status_code == 400

    def test_get_patient(self, client: TestClient) -> None:
        pid = _create_patient(client)
        r = client.get(f"/api/v3/scip/patients/{pid}")
        assert r.json()["id"] == pid

    def test_get_patient_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/patients/nonexistent")
        assert r.status_code == 404

    def test_get_patient_with_sensitive(self, client: TestClient) -> None:
        created = client.post("/api/v3/scip/patients", json={"mrn": "X"})
        pid = created.json()["id"]
        r = client.get(f"/api/v3/scip/patients/{pid}?include_sensitive=true")
        body = r.json()
        assert "sensitive_fields" in body

    def test_update_patient(self, client: TestClient) -> None:
        pid = _create_patient(client)
        r = client.put(
            f"/api/v3/scip/patients/{pid}",
            json={"height_cm": 170.0, "weight_kg": 65.0},
        )
        assert r.json()["height_cm"] == 170.0

    def test_update_patient_unknown(self, client: TestClient) -> None:
        r = client.put(
            "/api/v3/scip/patients/nonexistent",
            json={"height_cm": 170.0},
        )
        assert r.status_code == 404

    def test_update_patient_invalid_sex(self, client: TestClient) -> None:
        pid = _create_patient(client)
        r = client.put(
            f"/api/v3/scip/patients/{pid}",
            json={"biological_sex": "BOGUS"},
        )
        assert r.status_code == 400

    def test_update_patient_vanishing_mid_update_is_404(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The gate passes but the record vanishes before the merge (a
        # concurrent GDPR delete) — the route folds it into the same 404.
        pid = _create_patient(client)
        monkeypatch.setattr(
            ORMScipCompatStore, "update_patient", lambda self, user_id, patient_id, changes: None
        )
        r = client.put(f"/api/v3/scip/patients/{pid}", json={"height_cm": 170.0})
        assert r.status_code == 404

    def test_timeline(self, client: TestClient) -> None:
        pid = _create_patient(client)
        r = client.get(f"/api/v3/scip/patients/{pid}/timeline")
        assert r.json()["patient_id"] == pid

    def test_timeline_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/patients/nonexistent/timeline")
        assert r.status_code == 404


class TestImports:
    def test_fhir(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/import/fhir",
            json={
                "patient_id": "P1",
                "base_url": "https://fhir.example.org",
                "client_id": "app",
            },
        )
        assert r.json()["type"] == "fhir"

    def test_document(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/import/document",
            json={
                "patient_id": "P1",
                "document_type": "discharge_summary",
                "content": "Content here",
            },
        )
        assert r.json()["content_length"] == 12

    def test_genomic(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/import/genomic",
            json={
                "patient_id": "P1",
                "source": "23andme",
                "variants": [{"rs": "rs1234", "genotype": "AA"}],
            },
        )
        assert r.json()["variants_imported"] == 1

    def test_wearable(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/import/wearable/sync",
            json={
                "patient_id": "P1",
                "source": "oura",
                "entries": [
                    {"measurement_type": "hrv", "value": 55.0},
                    {"measurement_type": "hrv", "value": 60.0, "quality_flag": True},
                    {"measurement_type": "hr", "value": 65.0},
                ],
            },
        )
        body = r.json()
        assert body["aggregates"]["hrv"]["count"] == 2
        assert body["aggregates"]["hrv"]["flagged"] == 1
        # Malformed, boolean, non-numeric or non-finite entries must return 400 (never 500).
        for bad_entry in (
            {"value": 1.0},
            {"measurement_type": "hr", "value": True},
            {"measurement_type": "hr", "value": "not-a-number"},
            {"measurement_type": "hr", "value": "nan"},
        ):
            bad = client.post(
                "/api/v3/scip/import/wearable/sync",
                json={"patient_id": "P1", "source": "oura", "entries": [bad_entry]},
            )
            assert bad.status_code == 400

    def test_provenance(self, client: TestClient) -> None:
        client.post(
            "/api/v3/scip/import/fhir",
            json={
                "patient_id": "P1",
                "base_url": "https://x",
                "client_id": "a",
            },
        )
        r = client.get("/api/v3/scip/provenance/P1")
        assert r.json()["import_count"] == 1


class TestSessionsOutcomesAEs:
    def test_record_session(self, client: TestClient) -> None:
        pid = _create_patient(client)
        r = client.post(
            "/api/v3/scip/sessions/s1/record",
            json={
                "patient_id": pid,
                "protocol_type": "alpha_relax",
                "duration_minutes": 25.0,
            },
        )
        assert r.json()["session_id"] == "s1"

    def test_record_session_unknown_patient(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/sessions/s1/record",
            json={
                "patient_id": "nonexistent",
                "protocol_type": "alpha_relax",
                "duration_minutes": 25.0,
            },
        )
        assert r.status_code == 404

    def test_session_history(self, client: TestClient) -> None:
        pid = _create_patient(client)
        client.post(
            "/api/v3/scip/sessions/s1/record",
            json={
                "patient_id": pid,
                "protocol_type": "alpha_relax",
                "duration_minutes": 20.0,
            },
        )
        r = client.get(f"/api/v3/scip/sessions/{pid}/history")
        assert r.json()["count"] == 1

    def test_record_outcome(self, client: TestClient) -> None:
        pid = _create_patient(client)
        r = client.post(
            "/api/v3/scip/outcomes/record",
            json={
                "patient_id": pid,
                "instrument": "PHQ9",
                "total_score": 8.0,
            },
        )
        assert "outcome_id" in r.json()

    def test_record_outcome_unknown_patient(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/outcomes/record",
            json={"patient_id": "nonexistent", "instrument": "PHQ9", "total_score": 8.0},
        )
        assert r.status_code == 404

    def test_record_ae(self, client: TestClient) -> None:
        pid = _create_patient(client)
        r = client.post(
            "/api/v3/scip/adverse-events/record",
            json={
                "patient_id": pid,
                "event_type": "headache",
                "description": "mild",
                "severity": "mild",
                "resolved_datetime": "2026-04-10T12:00:00+00:00",
            },
        )
        assert "ae_id" in r.json()

    def test_record_ae_severity_is_required_and_from_the_vocabulary(
        self, client: TestClient
    ) -> None:
        """An omitted severity was stored as mild; now it and an unknown one answer 422."""
        pid = _create_patient(client)
        event = {"patient_id": pid, "event_type": "headache", "description": "x"}
        omitted = client.post("/api/v3/scip/adverse-events/record", json=event)
        assert omitted.status_code == 422
        assert "severity" in omitted.text
        unknown = client.post(
            "/api/v3/scip/adverse-events/record", json={**event, "severity": "minor"}
        )
        assert unknown.status_code == 422
        assert all(
            label in unknown.text
            for label in ("mild", "moderate", "severe", "urgent_help_suggested")
        )
        urgent = client.post(
            "/api/v3/scip/adverse-events/record",
            json={**event, "severity": "urgent_help_suggested"},
        )
        assert urgent.json()["severity"] == "urgent_help_suggested"

    def test_record_ae_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/adverse-events/record",
            json={
                "patient_id": "nonexistent",
                "event_type": "x",
                "description": "y",
                "severity": "mild",
            },
        )
        assert r.status_code == 404


class TestRecommendPredict:
    def test_recommend_without_data_is_honest(self, client: TestClient) -> None:
        # No recorded sessions anywhere → the catalogue is served in its
        # documented order with zero confidence, not invented numbers.
        pid = _create_patient(client)
        body = client.get(f"/api/v3/scip/recommend/{pid}").json()
        assert [r["protocol"] for r in body["recommendations"]] == [
            "alpha_relax",
            "gamma_40hz",
            "theta_meditation",
        ]
        assert all(r["confidence"] == 0.0 for r in body["recommendations"])
        assert all(r["predicted_gain"] is None for r in body["recommendations"])
        assert all(r["basis"] == "no_recorded_data" for r in body["recommendations"])
        assert body["based_on_sessions"] == 0

    def test_recommend_ranks_recorded_gains_first(self, client: TestClient) -> None:
        pid = _create_patient(client)
        for sid, protocol, pre, post in (
            ("g1", "gamma_40hz", 0.4, 0.7),
            ("g2", "gamma_40hz", 0.4, 0.7),
            ("a1", "alpha_relax", 0.5, 0.55),
        ):
            client.post(
                f"/api/v3/scip/sessions/{sid}/record",
                json={
                    "patient_id": pid,
                    "protocol_type": protocol,
                    "pre_session_r_global": pre,
                    "post_session_r_global": post,
                    "duration_minutes": 20.0,
                },
            )
        body = client.get(f"/api/v3/scip/recommend/{pid}").json()
        first, second, third = body["recommendations"]
        assert first["protocol"] == "gamma_40hz"
        assert first["predicted_gain"] == pytest.approx(0.3)
        assert first["confidence"] == 0.1  # min(1, 2/20) — sample-size ramp
        assert first["basis"] == "patient_pre_post_mean"
        assert second["protocol"] == "alpha_relax"
        assert second["predicted_gain"] == pytest.approx(0.05)
        assert third["protocol"] == "theta_meditation"
        assert third["basis"] == "no_recorded_data"
        assert body["based_on_sessions"] == 3

    def test_recommend_ignores_sessions_without_both_readings(self, client: TestClient) -> None:
        # A session missing the post reading is no evidence of a gain — the
        # protocol stays unrecommendable, though the session itself counts.
        pid = _create_patient(client)
        client.post(
            "/api/v3/scip/sessions/i1/record",
            json={
                "patient_id": pid,
                "protocol_type": "alpha_relax",
                "pre_session_r_global": 0.4,
                "duration_minutes": 20.0,
            },
        )
        body = client.get(f"/api/v3/scip/recommend/{pid}").json()
        assert all(r["basis"] == "no_recorded_data" for r in body["recommendations"])
        assert body["based_on_sessions"] == 1

    def test_recommend_falls_back_to_account_history(self, client: TestClient) -> None:
        # A fresh patient has no sessions, but the account has recorded the
        # protocol on another patient — that history is the honest prior.
        veteran = _create_patient(client)
        client.post(
            "/api/v3/scip/sessions/v1/record",
            json={
                "patient_id": veteran,
                "protocol_type": "alpha_relax",
                "pre_session_r_global": 0.4,
                "post_session_r_global": 0.6,
                "duration_minutes": 20.0,
            },
        )
        newcomer = _create_patient(client)
        body = client.get(f"/api/v3/scip/recommend/{newcomer}").json()
        alpha = next(r for r in body["recommendations"] if r["protocol"] == "alpha_relax")
        assert alpha["basis"] == "account_pre_post_mean"
        assert alpha["predicted_gain"] == pytest.approx(0.2)
        assert body["based_on_sessions"] == 0

    def test_recommend_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/recommend/nonexistent")
        assert r.status_code == 404

    def test_predict_insufficient_data(self, client: TestClient) -> None:
        # No recorded sessions → honest null, not an invented response.
        pid = _create_patient(client)
        body = client.get(f"/api/v3/scip/predict/{pid}/alpha_relax").json()
        assert body["predicted_response"] is None
        assert body["basis"] == "insufficient_data"

    def test_predict_real_from_sessions(self, client: TestClient) -> None:
        pid = _create_patient(client)
        for pre, post in ((0.4, 0.6), (0.45, 0.62), (0.5, 0.7)):
            client.post(
                f"/api/v3/scip/sessions/s_{int(post * 100)}/record",
                json={
                    "patient_id": pid,
                    "protocol_type": "alpha_relax",
                    "pre_session_r_global": pre,
                    "post_session_r_global": post,
                    "duration_minutes": 20.0,
                },
            )
        body = client.get(f"/api/v3/scip/predict/{pid}/alpha_relax").json()
        # Mean within-session gain of (0.2, 0.17, 0.2) ≈ 0.19.
        assert body["predicted_response"] == pytest.approx(0.19, abs=0.02)
        assert body["sample_size"] == 3
        assert body["basis"] == "protocol_pre_post_mean"

    def test_predict_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/predict/nonexistent/x")
        assert r.status_code == 404

    def test_similar_scores_identical_demographics_as_one(self, client: TestClient) -> None:
        # Both patients carry the same recorded sex and baseline coherence —
        # full agreement over the shared features, derived, not invented.
        pid = _create_patient(client)
        twin = _create_patient(client)
        body = client.get(f"/api/v3/scip/similar/{pid}").json()
        assert body["similar_patients"] == [
            {
                "patient_id": twin,
                "similarity": 1.0,
                "shared_features": ["baseline_coherence", "biological_sex"],
            }
        ]

    def test_similar_incomparable_records_score_none(self, client: TestClient) -> None:
        # A candidate sharing no recorded features gets None, and comparable
        # candidates rank ahead of it.
        pid = _create_patient(client)
        comparable = _create_patient(client, baseline_coherence=0.75)
        featureless = client.post("/api/v3/scip/patients", json={}).json()["id"]
        body = client.get(f"/api/v3/scip/similar/{pid}").json()
        assert [s["patient_id"] for s in body["similar_patients"]] == [comparable, featureless]
        # |0.75 − 0.5| / 0.5 = 0.5 agreement on baseline; sex matches → 1.0.
        assert body["similar_patients"][0]["similarity"] == pytest.approx(0.75)
        assert body["similar_patients"][1]["similarity"] is None
        assert body["similar_patients"][1]["shared_features"] == []

    def test_similar_layer_pattern_uses_clamped_cosine(self, client: TestClient) -> None:
        def _pattern_patient(pattern: dict[str, float]) -> str:
            r = client.post("/api/v3/scip/patients", json={"dominant_layer_pattern": pattern})
            return str(r.json()["id"])

        pid = _pattern_patient({"l1": 1.0, "l2": 0.0})
        aligned = _pattern_patient({"l1": 1.0, "l2": 0.0})
        opposed = _pattern_patient({"l1": -1.0})
        zero_norm = _pattern_patient({"l1": 0.0})
        body = client.get(f"/api/v3/scip/similar/{pid}").json()
        by_id = {s["patient_id"]: s for s in body["similar_patients"]}
        assert by_id[aligned]["similarity"] == 1.0
        # Anti-aligned cosine clamps at zero rather than going negative.
        assert by_id[opposed]["similarity"] == 0.0
        assert by_id[opposed]["shared_features"] == ["dominant_layer_pattern"]
        # An all-zero vector has no direction — the feature is skipped, and
        # with nothing else shared the record is incomparable.
        assert by_id[zero_norm]["similarity"] is None

    def test_similar_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/similar/nonexistent")
        assert r.status_code == 404

    def test_optimize_without_sessions_is_honest(self, client: TestClient) -> None:
        pid = _create_patient(client)
        body = client.post(f"/api/v3/scip/optimize/{pid}").json()
        assert body["protocol"] is None
        assert body["expected_improvement_percent"] is None
        assert set(body["optimised_parameters"].values()) == {None}
        assert body["sample_size"] == 0
        assert "insufficient" in body["note"]

    def test_optimize_derives_from_best_recorded_protocol(self, client: TestClient) -> None:
        pid = _create_patient(client)
        for sid, protocol, pre, post, beat, carrier, duration in (
            ("o1", "alpha_relax", 0.4, 0.5, 10.0, 400.0, 20.0),
            ("o2", "alpha_relax", 0.4, 0.6, 11.0, 410.0, 25.0),
            ("o3", "theta_meditation", 0.5, 0.55, 6.0, 300.0, 30.0),
        ):
            client.post(
                f"/api/v3/scip/sessions/{sid}/record",
                json={
                    "patient_id": pid,
                    "protocol_type": protocol,
                    "pre_session_r_global": pre,
                    "post_session_r_global": post,
                    "beat_frequency_hz": beat,
                    "carrier_frequency_hz": carrier,
                    "duration_minutes": duration,
                },
            )
        body = client.post(f"/api/v3/scip/optimize/{pid}").json()
        # alpha_relax has the best mean gain (0.15 vs 0.05); its best session
        # is o2, whose recorded parameters are served verbatim.
        assert body["protocol"] == "alpha_relax"
        assert body["optimised_parameters"] == {
            "beat_frequency_hz": 11.0,
            "carrier_frequency_hz": 410.0,
            "duration_minutes": 25.0,
            "intensity": None,  # sessions do not record intensity
        }
        # Relative gains 25% and 50% over the 0.4 baselines.
        assert body["expected_improvement_percent"] == pytest.approx(37.5)
        assert body["sample_size"] == 2
        assert body["basis"] == "best_recorded_protocol_pre_post"

    def test_optimize_zero_baseline_has_no_relative_gain(self, client: TestClient) -> None:
        pid = _create_patient(client)
        client.post(
            "/api/v3/scip/sessions/z1/record",
            json={
                "patient_id": pid,
                "protocol_type": "gamma_40hz",
                "pre_session_r_global": 0.0,
                "post_session_r_global": 0.5,
                "beat_frequency_hz": 40.0,
                "duration_minutes": 15.0,
            },
        )
        body = client.post(f"/api/v3/scip/optimize/{pid}").json()
        # The absolute gain identifies the protocol and parameters, but a zero
        # baseline has no defined relative improvement — None, not infinity.
        assert body["protocol"] == "gamma_40hz"
        assert body["optimised_parameters"]["beat_frequency_hz"] == 40.0
        assert body["expected_improvement_percent"] is None
        assert body["sample_size"] == 1

    def test_optimize_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/scip/optimize/nonexistent")
        assert r.status_code == 404


class TestCohorts:
    def _create_cohort(self, client: TestClient) -> str:
        r = client.post(
            "/api/v3/scip/cohorts",
            json={
                "name": "My Cohort",
                "inclusion_criteria": {"age_min": 18},
            },
        )
        return str(r.json()["cohort_id"])

    def test_create(self, client: TestClient) -> None:
        cid = self._create_cohort(client)
        assert cid.startswith("coh_")

    def test_demographics(self, client: TestClient) -> None:
        _create_patient(client, biological_sex="female")
        _create_patient(client, biological_sex="male")
        cid = self._create_cohort(client)
        r = client.get(f"/api/v3/scip/cohorts/{cid}/demographics")
        body = r.json()
        assert body["biological_sex_distribution"].get("female") == 1

    def test_demographics_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/cohorts/nonexistent/demographics")
        assert r.status_code == 404

    def test_outcomes(self, client: TestClient) -> None:
        cid = self._create_cohort(client)
        r = client.get(f"/api/v3/scip/cohorts/{cid}/outcomes")
        assert r.json()["outcome_count"] == 0

    def test_outcomes_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/cohorts/nonexistent/outcomes")
        assert r.status_code == 404


class TestAnalytics:
    def test_compare(self, client: TestClient) -> None:
        a = client.post(
            "/api/v3/scip/cohorts",
            json={"name": "A", "inclusion_criteria": {}},
        ).json()["cohort_id"]
        b = client.post(
            "/api/v3/scip/cohorts",
            json={"name": "B", "inclusion_criteria": {}},
        ).json()["cohort_id"]
        r = client.post(
            "/api/v3/scip/analytics/compare",
            json={"cohort_a": a, "cohort_b": b, "outcome_measure": "PHQ9"},
        ).json()
        # No outcomes recorded → honest insufficient result, not a fake p-value.
        assert r["significant"] is False
        assert r["p_value"] is None
        assert "insufficient" in r["note"]

    def test_compare_real_with_recorded_outcomes(self, client: TestClient) -> None:
        pid = _create_patient(client)
        for score in (8.0, 9.0, 7.0):
            client.post(
                "/api/v3/scip/outcomes/record",
                json={"patient_id": pid, "instrument": "PHQ9", "total_score": score},
            )
        a = client.post(
            "/api/v3/scip/cohorts", json={"name": "A", "inclusion_criteria": {}}
        ).json()["cohort_id"]
        b = client.post(
            "/api/v3/scip/cohorts", json={"name": "B", "inclusion_criteria": {}}
        ).json()["cohort_id"]
        r = client.post(
            "/api/v3/scip/analytics/compare",
            json={"cohort_a": a, "cohort_b": b, "outcome_measure": "PHQ9"},
        ).json()
        # A real Welch t-test runs over the recorded scores (both stub cohorts
        # hold every patient, so the groups match → zero difference).
        assert r["n_a"] == 3
        assert r["n_b"] == 3
        assert r["mean_difference"] == 0.0
        assert isinstance(r["p_value"], float)
        assert r["test"] == "welch_t"

        # Flat constant scores in both cohorts must return an explicit None p_value
        # without emitting scipy catastrophic-cancellation warnings or NaN floats.
        for _ in range(2):
            client.post(
                "/api/v3/scip/outcomes/record",
                json={"patient_id": pid, "instrument": "FLAT_SCALE", "total_score": 10.0},
            )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", RuntimeWarning)
            flat_res = client.post(
                "/api/v3/scip/analytics/compare",
                json={"cohort_a": a, "cohort_b": b, "outcome_measure": "FLAT_SCALE"},
            )
            db = get_session()
            try:
                direct_flat = scip_module.compare_cohorts(
                    scip_module.CompareCohortsRequest(
                        cohort_a=a, cohort_b=b, outcome_measure="FLAT_SCALE"
                    ),
                    "test_user",
                    ORMScipCompatStore(db=db),
                )
            finally:
                db.close()
        assert not [w for w in caught if issubclass(w.category, RuntimeWarning)]
        assert flat_res.status_code == 200
        assert flat_res.json()["p_value"] is None
        assert flat_res.json()["significant"] is False
        assert direct_flat["p_value"] is None
        assert direct_flat["significant"] is False

    def test_compare_unknown_cohort(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/analytics/compare",
            json={"cohort_a": "x", "cohort_b": "y", "outcome_measure": "z"},
        )
        assert r.status_code == 404

    def test_causal_insufficient_data(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/analytics/causal/alpha_relax").json()
        assert r["average_treatment_effect"] is None
        assert r["method"] == "within_subject_pre_post"

    def test_causal_real_from_sessions(self, client: TestClient) -> None:
        pid = _create_patient(client)
        for i, (pre, post) in enumerate(((0.4, 0.6), (0.45, 0.62), (0.5, 0.69))):
            client.post(
                f"/api/v3/scip/sessions/c_{i}/record",
                json={
                    "patient_id": pid,
                    "protocol_type": "gamma_40hz",
                    "pre_session_r_global": pre,
                    "post_session_r_global": post,
                    "duration_minutes": 20.0,
                },
            )
        r = client.get("/api/v3/scip/analytics/causal/gamma_40hz").json()
        assert r["sample_size"] == 3
        assert r["average_treatment_effect"] == pytest.approx(0.187, abs=0.02)
        assert r["confidence_interval"][0] < r["average_treatment_effect"]

    def test_effectiveness_insufficient_data(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/analytics/effectiveness/never_run").json()
        assert r["effectiveness_score"] is None
        assert r["significant"] is False
        # Zero-variance session deltas (both zero and constant non-zero) must report
        # an explicit None p_value rather than NaN or spurious p=0.0 significance.
        pid = _create_patient(client)
        for i in range(2):
            client.post(
                f"/api/v3/scip/sessions/flat_{i}/record",
                json={
                    "patient_id": pid,
                    "protocol_type": "flat_protocol",
                    "pre_session_r_global": 0.5,
                    "post_session_r_global": 0.5,
                    "duration_minutes": 15.0,
                },
            )
            client.post(
                f"/api/v3/scip/sessions/const_{i}/record",
                json={
                    "patient_id": pid,
                    "protocol_type": "const_gain_protocol",
                    "pre_session_r_global": 0.5,
                    "post_session_r_global": 0.6,
                    "duration_minutes": 15.0,
                },
            )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", RuntimeWarning)
            flat = client.get("/api/v3/scip/analytics/effectiveness/flat_protocol")
            const_gain = client.get("/api/v3/scip/analytics/effectiveness/const_gain_protocol")
            db = get_session()
            try:
                direct_flat = scip_module.effectiveness_analysis(
                    "flat_protocol", "test_user", ORMScipCompatStore(db=db)
                )
            finally:
                db.close()
        assert not [w for w in caught if issubclass(w.category, RuntimeWarning)]
        assert flat.status_code == 200
        assert flat.json()["p_value"] is None
        assert flat.json()["significant"] is False
        assert direct_flat["p_value"] is None
        assert const_gain.status_code == 200
        assert const_gain.json()["p_value"] is None
        assert const_gain.json()["significant"] is False

    def test_effectiveness_real_from_sessions(self, client: TestClient) -> None:
        pid = _create_patient(client)
        for i, (pre, post) in enumerate(((0.4, 0.65), (0.42, 0.66), (0.4, 0.64))):
            client.post(
                f"/api/v3/scip/sessions/e_{i}/record",
                json={
                    "patient_id": pid,
                    "protocol_type": "theta_meditation",
                    "pre_session_r_global": pre,
                    "post_session_r_global": post,
                    "duration_minutes": 20.0,
                },
            )
        r = client.get("/api/v3/scip/analytics/effectiveness/theta_meditation").json()
        assert r["sample_size"] == 3
        assert r["effectiveness_score"] > 0.2  # consistent ~0.24 gain
        assert r["significant"] is True  # tight, positive, p < 0.05

    def test_rwe_report(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/analytics/rwe/report/R1")
        assert r.json()["report_id"] == "R1"

    def test_rwe_history(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/analytics/rwe/history")
        assert r.json()["total"] == 0

    def test_rwe_protocol(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/analytics/rwe/alpha_relax")
        assert "rwe_score" in r.json()


class TestPrivacy:
    def test_export(self, client: TestClient) -> None:
        pid = _create_patient(client)
        r = client.get(f"/api/v3/scip/privacy/export/{pid}")
        assert r.json()["patient_id"] == pid

    def test_export_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/privacy/export/nonexistent")
        assert r.status_code == 404

    def test_delete(self, client: TestClient) -> None:
        pid = _create_patient(client)
        client.post(
            "/api/v3/scip/sessions/s1/record",
            json={"patient_id": pid, "protocol_type": "x", "duration_minutes": 10.0},
        )
        client.post(
            "/api/v3/scip/outcomes/record",
            json={"patient_id": pid, "instrument": "PHQ9", "total_score": 5.0},
        )
        r = client.delete(f"/api/v3/scip/privacy/delete/{pid}")
        body = r.json()
        assert body["deleted"] is True
        assert body["sessions_removed"] == 1
        assert body["outcomes_removed"] == 1

    def test_delete_unknown(self, client: TestClient) -> None:
        r = client.delete("/api/v3/scip/privacy/delete/nonexistent")
        assert r.status_code == 404

    def test_audit(self, client: TestClient) -> None:
        pid = _create_patient(client)
        client.get(f"/api/v3/scip/patients/{pid}")
        r = client.get(f"/api/v3/scip/privacy/audit/{pid}")
        assert r.json()["entry_count"] >= 2

    def test_audit_integrity(self, client: TestClient) -> None:
        pid = _create_patient(client)
        r = client.get(f"/api/v3/scip/privacy/audit/{pid}/integrity")
        assert r.json()["intact"] is True


class TestJobs:
    def test_submit_cohort_analysis(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/jobs/submit",
            json={"job_type": "cohort_analysis"},
        )
        assert r.json()["status"] == "completed"
        assert r.json()["result"]["cohort_size"] == 0

    def test_submit_fhir_bulk(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/jobs/submit",
            json={"job_type": "fhir_bulk_import"},
        )
        assert r.json()["result"]["records_imported"] == 0

    def test_submit_generic(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/scip/jobs/submit",
            json={"job_type": "custom_x"},
        )
        assert "note" in r.json()["result"]

    def test_job_status(self, client: TestClient) -> None:
        submit = client.post(
            "/api/v3/scip/jobs/submit",
            json={"job_type": "cohort_analysis"},
        )
        jid = submit.json()["job_id"]
        r = client.get(f"/api/v3/scip/jobs/{jid}/status")
        assert r.json()["status"] == "completed"

    def test_job_status_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/jobs/nonexistent/status")
        assert r.status_code == 404

    def test_job_result(self, client: TestClient) -> None:
        submit = client.post(
            "/api/v3/scip/jobs/submit",
            json={"job_type": "cohort_analysis"},
        )
        jid = submit.json()["job_id"]
        r = client.get(f"/api/v3/scip/jobs/{jid}/result")
        assert "result" in r.json()

    def test_job_result_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/jobs/nonexistent/result")
        assert r.status_code == 404

    def test_job_result_not_completed(self, client: TestClient) -> None:
        """Force a job to running state and try to fetch result."""
        submit = client.post(
            "/api/v3/scip/jobs/submit",
            json={"job_type": "cohort_analysis"},
        )
        jid = submit.json()["job_id"]
        db = get_session()
        try:
            ORMScipCompatStore(db=db).update_job("test_user", jid, {"status": "running"})
        finally:
            db.close()
        r = client.get(f"/api/v3/scip/jobs/{jid}/result")
        assert r.status_code == 400


class TestQualityErrors:
    def test_quality_latest(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/quality/reports/latest")
        assert "report_id" in r.json()

    def test_quality_by_id(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/quality/reports/R1")
        assert r.json()["report_id"] == "R1"

    def test_errors_catalog(self, client: TestClient) -> None:
        r = client.get("/api/v3/scip/errors/catalog")
        codes = {e["code"] for e in r.json()["errors"]}
        assert "SCIP_NOT_FOUND" in codes


class TestAnalyticsEdges:
    """Edge behaviour of the statistics helpers, exercised end to end."""

    def test_protocol_delta_skips_sessions_without_pre_post(self, client: TestClient) -> None:
        # An owned session recorded for the protocol but missing pre/post
        # coherence contributes no delta — causal analysis stays insufficient.
        pid = _create_patient(client)
        client.post(
            "/api/v3/scip/sessions/np/record",
            json={"patient_id": pid, "protocol_type": "no_pre_post", "duration_minutes": 15.0},
        )
        r = client.get("/api/v3/scip/analytics/causal/no_pre_post").json()
        assert r["sample_size"] == 0
        assert r["average_treatment_effect"] is None

    def test_mean_ci_collapses_for_single_value(self) -> None:
        # The 95% t-interval is undefined for n < 2, so it collapses onto the
        # point estimate rather than inventing a spread.
        mean, ci = scip_module._mean_ci([0.42])
        assert mean == 0.42
        assert ci == [0.42, 0.42]
