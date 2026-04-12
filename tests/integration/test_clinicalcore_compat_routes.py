# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Core Compat Routes Tests
"""Integration tests for 10 /api/v3/clinical-core/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.clinicalcorecompat as cc_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cc_module._studies.clear()
    cc_module._consents.clear()


class TestStudies:
    def test_create_study(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/studies/create",
            json={
                "study_id": "STUDY001",
                "title": "My Study",
                "principal_investigator": "Dr Smith",
                "institution": "Oxford",
                "irb_number": "IRB-123",
            },
        )
        assert r.status_code == 200
        assert r.json()["study_id"] == "STUDY001"

    def test_create_duplicate_study(self, client: TestClient) -> None:
        body = {
            "study_id": "STUDY001",
            "title": "X",
            "principal_investigator": "Dr A",
            "institution": "I",
        }
        client.post("/api/v3/clinical-core/studies/create", json=body)
        r = client.post("/api/v3/clinical-core/studies/create", json=body)
        assert r.status_code == 400


class TestConsent:
    def test_record_consent(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/consent/record",
            json={
                "user_id": "u1",
                "study_id": "S1",
                "consent_version": "1.0",
                "consent_text": "I consent to the study.",
            },
        )
        assert r.status_code == 200
        assert "consent_id" in r.json()

    def test_check_consent_has(self, client: TestClient) -> None:
        client.post(
            "/api/v3/clinical-core/consent/record",
            json={
                "user_id": "u1",
                "study_id": "S1",
                "consent_version": "1.0",
                "consent_text": "text",
            },
        )
        r = client.get("/api/v3/clinical-core/consent/check/u1/S1")
        assert r.json()["has_consent"] is True

    def test_check_consent_none(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-core/consent/check/ghost/S1")
        assert r.json()["has_consent"] is False

    def test_withdraw_consent(self, client: TestClient) -> None:
        client.post(
            "/api/v3/clinical-core/consent/record",
            json={
                "user_id": "u1",
                "study_id": "S1",
                "consent_version": "1.0",
                "consent_text": "text",
            },
        )
        r = client.post("/api/v3/clinical-core/consent/withdraw/u1/S1")
        assert r.json()["success"] is True
        # After withdrawal, check returns false
        r2 = client.get("/api/v3/clinical-core/consent/check/u1/S1")
        assert r2.json()["has_consent"] is False

    def test_withdraw_no_consent(self, client: TestClient) -> None:
        r = client.post("/api/v3/clinical-core/consent/withdraw/ghost/S1")
        assert r.json()["success"] is False

    def test_withdraw_twice(self, client: TestClient) -> None:
        client.post(
            "/api/v3/clinical-core/consent/record",
            json={
                "user_id": "u1",
                "study_id": "S1",
                "consent_version": "1.0",
                "consent_text": "text",
            },
        )
        client.post("/api/v3/clinical-core/consent/withdraw/u1/S1")
        r = client.post("/api/v3/clinical-core/consent/withdraw/u1/S1")
        assert r.json()["success"] is False


class TestExport:
    def test_export_json(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/export",
            json={
                "user_id": "u1",
                "session_data": {"a": 1, "b": 2},
                "format": "json",
            },
        )
        assert r.json()["format"] == "json"

    def test_export_every_format(self, client: TestClient) -> None:
        for fmt in ("json", "csv", "edf", "bids", "fhir"):
            r = client.post(
                "/api/v3/clinical-core/export",
                json={"user_id": "u1", "session_data": {}, "format": fmt},
            )
            assert r.json()["format"] == fmt

    def test_export_invalid_format(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/export",
            json={"user_id": "u1", "session_data": {}, "format": "BOGUS"},
        )
        assert r.status_code == 400

    def test_export_formats_catalogue(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-core/export/formats")
        ids = {f["id"] for f in r.json()["formats"]}
        assert {"json", "csv", "edf", "bids", "fhir"} == ids


class TestEEGValidation:
    def test_valid_eeg(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={
                "eeg_data": [[10.0] * 2560, [11.0] * 2560],
                "sampling_rate": 256.0,
                "channel_names": ["Fp1", "Fp2"],
            },
        )
        body = r.json()
        assert body["valid"] is True

    def test_eeg_empty(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={"eeg_data": [], "sampling_rate": 256.0, "channel_names": []},
        )
        assert r.json()["valid"] is False

    def test_eeg_channel_mismatch(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={
                "eeg_data": [[10.0] * 2560, [11.0] * 2560],
                "sampling_rate": 256.0,
                "channel_names": ["Fp1"],
            },
        )
        assert r.json()["valid"] is False

    def test_eeg_unequal_samples(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={
                "eeg_data": [[10.0] * 2560, [11.0] * 2000],
                "sampling_rate": 256.0,
                "channel_names": ["Fp1", "Fp2"],
            },
        )
        assert r.json()["valid"] is False

    def test_eeg_too_short(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={
                "eeg_data": [[10.0] * 100, [11.0] * 100],
                "sampling_rate": 256.0,
                "channel_names": ["Fp1", "Fp2"],
            },
        )
        assert r.json()["valid"] is False

    def test_eeg_low_sampling_rate_warning(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={
                "eeg_data": [[10.0] * 1000],
                "sampling_rate": 64.0,
                "channel_names": ["Fp1"],
            },
        )
        body = r.json()
        assert any("Sampling rate" in w for w in body["warnings"])

    def test_eeg_amplitude_too_high(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={
                "eeg_data": [[1000.0] * 2560],
                "sampling_rate": 256.0,
                "channel_names": ["Fp1"],
            },
        )
        assert r.json()["valid"] is False

    def test_eeg_amplitude_too_low_warning(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={
                "eeg_data": [[0.5] * 2560],
                "sampling_rate": 256.0,
                "channel_names": ["Fp1"],
            },
        )
        body = r.json()
        assert any("suspiciously low" in w for w in body["warnings"])

    def test_eeg_empty_rows(self, client: TestClient) -> None:
        """Data is a list of empty rows → all_values empty, skip amplitude check."""
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={
                "eeg_data": [[], []],
                "sampling_rate": 256.0,
                "channel_names": ["Fp1", "Fp2"],
            },
        )
        # Other checks fail (sample count < 10s) but we still traverse the
        # all_values-empty branch without triggering amplitude errors.
        assert r.status_code == 200


class TestHRVValidation:
    def test_valid_hrv(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/hrv",
            json={
                "rr_intervals": [800] * 80,
                "min_duration_seconds": 60,
            },
        )
        assert r.json()["valid"] is True

    def test_hrv_too_few(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/hrv",
            json={"rr_intervals": [800] * 5},
        )
        assert r.json()["valid"] is False

    def test_hrv_too_short_duration(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/hrv",
            json={"rr_intervals": [800] * 50},  # 40s < 60s min
        )
        assert r.json()["valid"] is False

    def test_hrv_too_many_artifacts(self, client: TestClient) -> None:
        # 50% out of range
        rr = [800] * 40 + [100] * 40  # 80 total, 40 out-of-range
        r = client.post(
            "/api/v3/clinical-core/validate/hrv",
            json={"rr_intervals": rr},
        )
        assert r.json()["valid"] is False

    def test_hrv_below_recommended_warning(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/clinical-core/validate/hrv",
            json={"rr_intervals": [800] * 90},  # 72s < 300s recommended
        )
        body = r.json()
        assert any("Recommended" in w for w in body["warnings"])

    def test_hrv_long_duration_no_warning(self, client: TestClient) -> None:
        """≥300s duration skips the recommended-minimum warning branch."""
        r = client.post(
            "/api/v3/clinical-core/validate/hrv",
            json={"rr_intervals": [800] * 400},  # 320s >= 300s
        )
        body = r.json()
        assert not any("Recommended" in w for w in body["warnings"])


class TestCriteriaAndChecklist:
    def test_validation_criteria(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-core/validation/criteria")
        body = r.json()
        assert "eeg" in body
        assert "hrv" in body

    def test_compliance_checklist(self, client: TestClient) -> None:
        r = client.get("/api/v3/clinical-core/compliance/checklist")
        categories = [c["category"] for c in r.json()["checklist"]]
        assert "Informed Consent" in categories
