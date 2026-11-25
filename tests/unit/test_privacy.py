# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Privacy

from __future__ import annotations

from typing import Any

import pytest

from fluctara.privacy.suite import (
    PII_FIELDS,
    AnonymizationLevel,
    PrivacySuite,
    _default_hmac_key,
    _hmac_pseudonymize,
)

_PRODUCTION_KEY = "p" * 32


def _eng() -> Any:
    return PrivacySuite()


def test_default_hmac_key_uses_configured_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "prod-privacy-key")
    assert _default_hmac_key() == b"prod-privacy-key"


def test_default_hmac_key_falls_back_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    assert _default_hmac_key() == b"fluctara-privacy-default-key-change-in-production"


def test_production_refuses_to_pseudonymise_without_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A process that builds the suite without loading the config still fails closed."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="FLUCTARA_PRIVACY_HMAC_KEY must be explicit"):
        PrivacySuite()


def test_production_refuses_a_short_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "short")
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        PrivacySuite()


def test_production_pseudonyms_are_stable_and_not_the_development_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = {"email": "a@b.com", "device_id": "phone-7"}
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    development = PrivacySuite().anonymize_record(record, AnonymizationLevel.PSEUDONYMIZED)
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", _PRODUCTION_KEY)
    first = PrivacySuite().anonymize_record(record, AnonymizationLevel.PSEUDONYMIZED)
    again = PrivacySuite().anonymize_record(record, AnonymizationLevel.PSEUDONYMIZED)
    assert first == again
    assert first["email"] != development["email"]
    assert first["device_id"] != development["device_id"]


def test_device_and_biometric_identifiers_are_pseudonymised_and_redacted() -> None:
    """Device ids, serials, hardware addresses and voice recordings are identifiers."""
    record: dict[str, Any] = {
        "device_id": "phone-7",
        "device_serial": "MUSE-1234",
        "serial_number": "SN-99",
        "mac_address": "00:11:22:33:44:55",
        "biometric_id": "bio-1",
        "audio_samples": [0.1, -0.2, 0.3],
        "heart_rate": 64.0,
    }
    assert set(record) - {"heart_rate"} <= PII_FIELDS
    pseudonymised = _eng().anonymize_record(record, AnonymizationLevel.PSEUDONYMIZED)
    redacted = _eng().anonymize_record(record, AnonymizationLevel.ANONYMIZED)
    for name in set(record) - {"heart_rate"}:
        assert pseudonymised[name] == _hmac_pseudonymize(str(record[name]), _default_hmac_key())
        assert redacted[name] == "[REDACTED]"
    assert pseudonymised["heart_rate"] == redacted["heart_rate"] == 64.0


def test_record_consent() -> None:
    eng = _eng()
    s = eng.record_consent("u1", "data_processing", True, "I agree to...")
    assert s.granted is True
    assert s.consent_hash is not None


def test_check_consent_granted() -> None:
    eng = _eng()
    eng.record_consent("u1", "data_processing", True)
    assert eng.check_consent("u1", "data_processing") is True


def test_check_consent_not_granted() -> None:
    assert _eng().check_consent("u1", "data_processing") is False


def test_withdraw_consent() -> None:
    eng = _eng()
    eng.record_consent("u1", "marketing", True)
    assert eng.withdraw_consent("u1", "marketing") is True
    assert eng.check_consent("u1", "marketing") is False


def test_withdraw_nonexistent() -> None:
    assert _eng().withdraw_consent("u1", "nope") is False


def test_get_consents() -> None:
    eng = _eng()
    eng.record_consent("u1", "a", True)
    eng.record_consent("u1", "b", False)
    assert len(eng.get_consents("u1")) == 2


def test_export_user_data() -> None:
    eng = _eng()
    eng.record_consent("u1", "data_processing", True)
    export = eng.export_user_data("u1", profile={"name": "Test"})
    assert export.user_id == "u1"
    assert "consents" in export.sections
    assert "profile" in export.sections


def test_delete_user_data() -> None:
    eng = _eng()
    eng.record_consent("u1", "a", True)
    eng.record_consent("u1", "b", True)
    result = eng.delete_user_data("u1")
    assert result["consents"] == 2
    assert eng.get_consents("u1") == []


def test_delete_user_with_no_consents_still_purges_audit() -> None:
    # A subject who only ever triggered an audit event (e.g. an export) but
    # never recorded a consent must still have the audit trail purged, and the
    # consent branch must be skipped without error.
    eng = _eng()
    eng.export_user_data("ghost")  # logs data_exported for "ghost"; no consents
    result = eng.delete_user_data("ghost")
    assert result["consents"] == 0
    assert result["audit_entries"] >= 1
    assert eng.get_audit_log("ghost") == []


def test_get_audit_log_unfiltered_returns_all_users() -> None:
    eng = _eng()
    eng.record_consent("u1", "a", True)
    eng.record_consent("u2", "b", True)
    log = eng.get_audit_log()  # no user_id filter
    assert {entry.user_id for entry in log} == {"u1", "u2"}


def test_anonymize_pseudonymized() -> None:
    eng = _eng()
    record = {"email": "test@x.com", "display_name": "Alice", "score": 85}
    anon = eng.anonymize_record(record, AnonymizationLevel.PSEUDONYMIZED)
    assert anon["email"] != "test@x.com"
    assert len(anon["email"]) == 12
    assert anon["score"] == 85


def test_anonymize_full() -> None:
    eng = _eng()
    record = {"email": "test@x.com", "birth_date": "1990-01-01", "score": 85}
    anon = eng.anonymize_record(record, AnonymizationLevel.ANONYMIZED)
    assert anon["email"] == "[REDACTED]"
    assert anon["birth_date"] == "[REDACTED]"
    assert anon["score"] == 85


def test_anonymize_identified() -> None:
    eng = _eng()
    record = {"email": "test@x.com"}
    assert eng.anonymize_record(record, AnonymizationLevel.IDENTIFIED) == record


def test_audit_log() -> None:
    eng = _eng()
    eng.record_consent("u1", "a", True)
    eng.export_user_data("u1")
    log = eng.get_audit_log("u1")
    assert len(log) == 2
    assert log[0].action == "consent_recorded"
    assert log[1].action == "data_exported"


def test_hmac_pseudonymize_deterministic() -> None:
    key = b"test-key"
    assert _hmac_pseudonymize("alice@x.com", key) == _hmac_pseudonymize("alice@x.com", key)


def test_hmac_pseudonymize_key_dependent() -> None:
    val = "alice@x.com"
    h1 = _hmac_pseudonymize(val, b"key-a")
    h2 = _hmac_pseudonymize(val, b"key-b")
    assert h1 != h2


def test_hmac_pseudonymize_length() -> None:
    assert len(_hmac_pseudonymize("any-value", b"key")) == 12


def test_pseudonymize_with_custom_key() -> None:
    key = b"custom-secret-key"
    eng = PrivacySuite(hmac_key=key)
    record = {"email": "test@x.com", "score": 85}
    anon = eng.anonymize_record(record, AnonymizationLevel.PSEUDONYMIZED)
    assert anon["email"] == _hmac_pseudonymize("test@x.com", key)
    assert anon["score"] == 85


def test_different_keys_produce_different_pseudonyms() -> None:
    record = {"email": "test@x.com"}
    eng1 = PrivacySuite(hmac_key=b"key-1")
    eng2 = PrivacySuite(hmac_key=b"key-2")
    p1 = eng1.anonymize_record(record, AnonymizationLevel.PSEUDONYMIZED)["email"]
    p2 = eng2.anonymize_record(record, AnonymizationLevel.PSEUDONYMIZED)["email"]
    assert p1 != p2
