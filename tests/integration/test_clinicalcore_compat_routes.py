# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Core Compat Routes Tests
"""Integration tests for 10 /api/v3/clinical-core/* compat routes."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import AuditEntry, GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ENGINE = "clinicalcore_compat"


@pytest.fixture(scope="module", autouse=True)
def _cc_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    # Studies/consents now persist in the sealed GenericStore; isolate this
    # module in its own SQLite file.
    db_path = tmp_path_factory.mktemp("clinicalcore-compat") / "cc.sqlite"
    db_url = sqlite_url_for_path(db_path)
    init_db(db_url)
    yield db_url


@pytest.fixture(scope="module")
def client(_cc_db: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state(_cc_db: str) -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == _ENGINE).delete()
        db.query(AuditEntry).delete()
        db.commit()
    finally:
        db.close()


def _raw_data_json(entity_type: str, entity_id: str) -> str:
    """Return the raw ``data_json`` column for one row (at-rest bytes)."""
    db = get_session()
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


def _audit_actions() -> list[str]:
    db = get_session()
    try:
        return [r.action for r in db.query(AuditEntry).order_by(AuditEntry.id).all()]
    finally:
        db.close()


def _audit_details() -> list[str | None]:
    db = get_session()
    try:
        return [r.details_json for r in db.query(AuditEntry).all()]
    finally:
        db.close()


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


def _record_consent(client: TestClient, study_id: str = "S1") -> None:
    client.post(
        "/api/v3/clinical-core/consent/record",
        json={
            "study_id": study_id,
            "consent_version": "1.0",
            "consent_text": "I consent to the study.",
        },
    )


class TestPersistenceSealingAudit:
    def test_study_survives_a_fresh_store_read(self, client: TestClient) -> None:
        # The capstone point: a created study is durable, not process-local.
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

        db = get_session()
        try:
            reloaded = ORMClinicalCoreCompatStore(db=db).get_study("test_user", "DURABLE1")
        finally:
            db.close()
        assert reloaded is not None
        assert reloaded["title"] == "T"

    def test_consent_plaintext_at_rest_without_key(self, client: TestClient) -> None:
        _record_consent(client)
        raw = _raw_data_json("consent", "test_user:S1")
        assert not raw.startswith("phi1:")

    def test_consent_sealed_at_rest_when_key_configured(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-test-phi-key-0123456789")
        client.post(
            "/api/v3/clinical-core/consent/record",
            json={
                "study_id": "SEALED",
                "consent_version": "1.0",
                "consent_text": "SECRET-CONSENT-BODY",
            },
        )
        raw = _raw_data_json("consent", "test_user:SEALED")
        assert raw.startswith("phi1:")
        # Neither the study id nor the consent-text hash appear in the sealed bytes.
        assert "SEALED" not in raw
        # Wire read still resolves the consent.
        body = client.get("/api/v3/clinical-core/consent/check/x/SEALED").json()
        assert body["has_consent"] is True

    def test_study_sealed_at_rest_when_key_configured(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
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
        raw = _raw_data_json("study", "test_user:SECRETSTUDY")
        assert raw.startswith("phi1:")
        assert "ConfidentialTitle" not in raw

    def test_audit_on_consent_lifecycle_and_study(self, client: TestClient) -> None:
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
        assert _audit_actions() == [
            "clinicalcore.study.create",
            "clinicalcore.consent.record",
            "clinicalcore.consent.withdraw",
        ]

    def test_audit_records_no_consent_text(self, client: TestClient) -> None:
        client.post(
            "/api/v3/clinical-core/consent/record",
            json={
                "study_id": "S9",
                "consent_version": "1.0",
                "consent_text": "SENTINEL-CONSENT-PHRASE",
            },
        )
        assert all(d is None or "SENTINEL-CONSENT-PHRASE" not in d for d in _audit_details())
