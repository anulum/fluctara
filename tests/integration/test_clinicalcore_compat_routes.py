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
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import AuditEntry, GenericStore
from tests.clinicalcore_support import clinical_db as clinical_db

_ENGINE = "clinicalcore_compat"


@pytest.fixture(autouse=True)
def reset_state(clinical_db: sessionmaker[Session]) -> None:
    """Clear only the module's isolated clinical records and audit events between cases."""
    with clinical_db.begin() as db:
        db.query(GenericStore).filter(GenericStore.engine == _ENGINE).delete()
        db.query(AuditEntry).delete()


def _raw_data_json(sessions: sessionmaker[Session], entity_type: str, entity_id: str) -> str:
    """Return the raw ``data_json`` column for one row (at-rest bytes)."""
    db = sessions()
    try:
        row = (
            db.query(GenericStore)
            .filter(
                GenericStore.engine == _ENGINE,
                GenericStore.entity_type == entity_type,
                GenericStore.entity_id == entity_id,
            )
            .first()
        )
        assert row is not None
        return row.data_json
    finally:
        db.close()


def _audit_actions(sessions: sessionmaker[Session]) -> list[str]:
    """Read the action names recorded by the store."""
    db = sessions()
    try:
        return [r.action for r in db.query(AuditEntry).order_by(AuditEntry.id).all()]
    finally:
        db.close()


def _audit_details(sessions: sessionmaker[Session]) -> list[str | None]:
    """Read audit details independently of the route response."""
    db = sessions()
    try:
        return [r.details_json for r in db.query(AuditEntry).all()]
    finally:
        db.close()


class TestStudies:
    """Check study creation and duplicate handling."""

    def test_create_study(self, client: TestClient) -> None:
        """Return the study ID chosen by the caller."""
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
        """Reject a repeated ID for the same account."""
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
    """Exercise consent recording, lookup and withdrawal."""

    def test_record_consent(self, client: TestClient) -> None:
        """Issue an identifier when consent is recorded."""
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
        """Find a consent recorded by this account."""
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
        """Return inactive status for a missing record."""
        r = client.get("/api/v3/clinical-core/consent/check/ghost/S1")
        assert r.json()["has_consent"] is False

    def test_withdraw_consent(self, client: TestClient) -> None:
        """Hide a withdrawn record from the active consent view."""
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
        """Report an unsuccessful withdrawal for a missing record."""
        r = client.post("/api/v3/clinical-core/consent/withdraw/ghost/S1")
        assert r.json()["success"] is False

    def test_withdraw_twice(self, client: TestClient) -> None:
        """Avoid a second successful withdrawal."""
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
    """Check format negotiation and receipt metadata."""

    def test_export_json(self, client: TestClient) -> None:
        """Accept a JSON session with multiple fields."""
        r = client.post(
            "/api/v3/clinical-core/export",
            json={
                "user_id": "u1",
                "session_data": {"a": 1, "b": 2},
                "format": "json",
            },
        )
        assert r.json()["format"] == "json"

    def test_export_validation_flag(self, client: TestClient) -> None:
        """Confirm that the receipt echoes validation intent and omits session values."""
        for requested in (True, False):
            result = client.post(
                "/api/v3/clinical-core/export",
                json={"session_data": {"samples": []}, "format": "CSV", "validate": requested},
            )
            assert result.status_code == 200
            body = result.json()
            assert body["validated"] is requested
            assert body["format"] == "csv"
            assert body["session_keys"] == ["samples"]
            assert "session_data" not in body

    def test_export_every_format(self, client: TestClient) -> None:
        """Round-trip each supported format identifier."""
        for fmt in ("json", "csv", "edf", "bids", "fhir"):
            r = client.post(
                "/api/v3/clinical-core/export",
                json={"user_id": "u1", "session_data": {}, "format": fmt},
            )
            assert r.json()["format"] == fmt

    def test_export_invalid_format(self, client: TestClient) -> None:
        """Reject unknown formats with HTTP 400."""
        r = client.post(
            "/api/v3/clinical-core/export",
            json={"user_id": "u1", "session_data": {}, "format": "BOGUS"},
        )
        assert r.status_code == 400

    def test_export_formats_catalogue(self, client: TestClient) -> None:
        """List all five accepted identifiers."""
        r = client.get("/api/v3/clinical-core/export/formats")
        ids = {f["id"] for f in r.json()["formats"]}
        assert {"json", "csv", "edf", "bids", "fhir"} == ids


class TestEEGValidation:
    """Exercise shape, timing and amplitude checks."""

    def test_valid_eeg(self, client: TestClient) -> None:
        """Accept a recording that meets the input criteria."""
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
        """Reject a recording with no channel rows."""
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={"eeg_data": [], "sampling_rate": 256.0, "channel_names": []},
        )
        assert r.json()["valid"] is False

    def test_eeg_channel_mismatch(self, client: TestClient) -> None:
        """Report a discrepancy between rows and channel names."""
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
        """Reject unequal sample counts across channels."""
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
        """Require ten seconds of samples."""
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
        """Warn on a rate below the compatibility threshold."""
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
        """Reject amplitudes above the upper limit."""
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
        """Warn on peaks below one microvolt."""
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
        """Report zero samples and a duration error for empty channel rows."""
        r = client.post(
            "/api/v3/clinical-core/validate/eeg",
            json={
                "eeg_data": [[], []],
                "sampling_rate": 256.0,
                "channel_names": ["Fp1", "Fp2"],
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["metrics"]["sample_count"] == 0
        assert body["errors"] == ["Duration 0.0s below minimum 10s"]
        assert body["warnings"] == []

    def test_peak_on_last_channel(self, client: TestClient) -> None:
        """Include the final negative sample and accept the exact amplitude limit."""
        rows = [[1.0] * 1280, [2.0] * 1280]
        for peak, valid in ((-500.0, True), (-500.1, False)):
            rows[-1][-1] = peak
            result = client.post(
                "/api/v3/clinical-core/validate/eeg",
                json={"eeg_data": rows, "sampling_rate": 128, "channel_names": ["F3", "F4"]},
            )
            assert result.status_code == 200
            assert result.json()["valid"] is valid
            assert result.json()["metrics"]["duration_seconds"] == 10.0
            assert result.json()["warnings"] == []


class TestHRVValidation:
    """Check RR interval counts, duration and range thresholds."""

    def test_interval_thresholds(self, client: TestClient) -> None:
        """Include both range endpoints and accept exactly twenty percent outside."""
        for value, valid, percent in ((2000, True, 20.0), (2001, False, 30.0)):
            result = client.post(
                "/api/v3/clinical-core/validate/hrv",
                json={
                    "rr_intervals": [199, 2001, 200, value] + [1000] * 6,
                    "min_duration_seconds": 1,
                },
            )
            assert result.status_code == 200
            assert result.json()["valid"] is valid
            assert result.json()["metrics"]["artifact_percent"] == percent

    def test_empty_intervals(self, client: TestClient) -> None:
        """Return two input errors and zero metrics when no intervals are supplied."""
        result = client.post("/api/v3/clinical-core/validate/hrv", json={"rr_intervals": []})
        assert result.status_code == 200
        body = result.json()
        assert body["valid"] is False
        assert len(body["errors"]) == 2
        assert body["metrics"] == {"rr_count": 0, "duration_seconds": 0, "artifact_percent": 0}

    def test_valid_hrv(self, client: TestClient) -> None:
        """Accept a series that meets the default duration."""
        r = client.post(
            "/api/v3/clinical-core/validate/hrv",
            json={
                "rr_intervals": [800] * 80,
                "min_duration_seconds": 60,
            },
        )
        assert r.json()["valid"] is True

    def test_hrv_too_few(self, client: TestClient) -> None:
        """Reject fewer than ten intervals."""
        r = client.post(
            "/api/v3/clinical-core/validate/hrv",
            json={"rr_intervals": [800] * 5},
        )
        assert r.json()["valid"] is False

    def test_hrv_too_short_duration(self, client: TestClient) -> None:
        """Reject a series shorter than the requested duration."""
        r = client.post(
            "/api/v3/clinical-core/validate/hrv",
            json={"rr_intervals": [800] * 50},  # 40s < 60s min
        )
        assert r.json()["valid"] is False

    def test_hrv_too_many_artifacts(self, client: TestClient) -> None:
        """Flag a series with half its intervals outside the range."""
        rr = [800] * 40 + [100] * 40  # 80 total, 40 out-of-range
        r = client.post(
            "/api/v3/clinical-core/validate/hrv",
            json={"rr_intervals": rr},
        )
        assert r.json()["valid"] is False

    def test_hrv_below_recommended_warning(self, client: TestClient) -> None:
        """Warn for a duration below the recommended interval."""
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
    """Check the two reference endpoints."""

    def test_validation_criteria(self, client: TestClient) -> None:
        """Publish both EEG and HRV threshold groups."""
        r = client.get("/api/v3/clinical-core/validation/criteria")
        body = r.json()
        assert "eeg" in body
        assert "hrv" in body

    def test_compliance_checklist(self, client: TestClient) -> None:
        """Include consent in the review categories."""
        r = client.get("/api/v3/clinical-core/compliance/checklist")
        categories = [c["category"] for c in r.json()["checklist"]]
        assert "Informed Consent" in categories


def _record_consent(client: TestClient, study_id: str = "S1") -> None:
    """Record consent for a persistence or audit check."""
    client.post(
        "/api/v3/clinical-core/consent/record",
        json={
            "study_id": study_id,
            "consent_version": "1.0",
            "consent_text": "I consent to the study.",
        },
    )


class TestPersistenceSealingAudit:
    """Check persisted records and audit metadata after HTTP requests."""

    def test_study_survives_a_fresh_store_read(
        self, clinical_db: sessionmaker[Session], client: TestClient
    ) -> None:
        """Recover the stored study from a new database session."""
        client.post(
            "/api/v3/clinical-core/studies/create",
            json={
                "study_id": "DURABLE1",
                "title": "T",
                "principal_investigator": "PI",
                "institution": "Inst",
            },
        )
        from fluctara.clinical.orm_core_compat_store import ORMClinicalCoreCompatStore

        db = clinical_db()
        try:
            reloaded = ORMClinicalCoreCompatStore(db=db).get_study("test_user", "DURABLE1")
        finally:
            db.close()
        assert reloaded is not None
        assert reloaded["title"] == "T"

    def test_consent_plaintext_at_rest_without_key(
        self, clinical_db: sessionmaker[Session], client: TestClient
    ) -> None:
        """Verify the storage representation without an encryption key."""
        _record_consent(client)
        raw = _raw_data_json(clinical_db, "consent", "test_user:S1")
        assert not raw.startswith("phi1:")

    def test_consent_sealed_at_rest_when_key_configured(
        self,
        clinical_db: sessionmaker[Session],
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify that stored consent remains readable through the API with sealing enabled."""
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-test-phi-key-0123456789")
        client.post(
            "/api/v3/clinical-core/consent/record",
            json={
                "study_id": "SEALED",
                "consent_version": "1.0",
                "consent_text": "SECRET-CONSENT-BODY",
            },
        )
        raw = _raw_data_json(clinical_db, "consent", "test_user:SEALED")
        assert raw.startswith("phi1:")
        # Neither the study id nor the consent-text hash appear in the sealed bytes.
        assert "SEALED" not in raw
        # Wire read still resolves the consent.
        body = client.get("/api/v3/clinical-core/consent/check/x/SEALED").json()
        assert body["has_consent"] is True

    def test_study_sealed_at_rest_when_key_configured(
        self,
        clinical_db: sessionmaker[Session],
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Keep the study title out of the sealed representation."""
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-test-phi-key-0123456789")
        client.post(
            "/api/v3/clinical-core/studies/create",
            json={
                "study_id": "SECRETSTUDY",
                "title": "ConfidentialTitle",
                "principal_investigator": "PI",
                "institution": "Inst",
            },
        )
        raw = _raw_data_json(clinical_db, "study", "test_user:SECRETSTUDY")
        assert raw.startswith("phi1:")
        assert "ConfidentialTitle" not in raw

    def test_audit_on_consent_lifecycle_and_study(
        self, clinical_db: sessionmaker[Session], client: TestClient
    ) -> None:
        """Record the study and consent lifecycle actions."""
        client.post(
            "/api/v3/clinical-core/studies/create",
            json={
                "study_id": "AUD1",
                "title": "T",
                "principal_investigator": "PI",
                "institution": "Inst",
            },
        )
        _record_consent(client, "AUD1")
        client.post("/api/v3/clinical-core/consent/withdraw/x/AUD1")
        assert _audit_actions(clinical_db) == [
            "clinicalcore.study.create",
            "clinicalcore.consent.record",
            "clinicalcore.consent.withdraw",
        ]

    def test_audit_records_no_consent_text(
        self, clinical_db: sessionmaker[Session], client: TestClient
    ) -> None:
        """Keep the supplied consent text out of audit metadata."""
        client.post(
            "/api/v3/clinical-core/consent/record",
            json={
                "study_id": "S9",
                "consent_version": "1.0",
                "consent_text": "SENTINEL-CONSENT-PHRASE",
            },
        )
        assert all(
            d is None or "SENTINEL-CONSENT-PHRASE" not in d for d in _audit_details(clinical_db)
        )
