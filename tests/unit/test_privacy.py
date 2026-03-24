# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.privacy.engine import AnonymizationLevel, PrivacyEngine


def _eng():
    return PrivacyEngine()


def test_record_consent():
    eng = _eng()
    s = eng.record_consent("u1", "data_processing", True, "I agree to...")
    assert s.granted is True
    assert s.consent_hash is not None


def test_check_consent_granted():
    eng = _eng()
    eng.record_consent("u1", "data_processing", True)
    assert eng.check_consent("u1", "data_processing") is True


def test_check_consent_not_granted():
    assert _eng().check_consent("u1", "data_processing") is False


def test_withdraw_consent():
    eng = _eng()
    eng.record_consent("u1", "marketing", True)
    assert eng.withdraw_consent("u1", "marketing") is True
    assert eng.check_consent("u1", "marketing") is False


def test_withdraw_nonexistent():
    assert _eng().withdraw_consent("u1", "nope") is False


def test_get_consents():
    eng = _eng()
    eng.record_consent("u1", "a", True)
    eng.record_consent("u1", "b", False)
    assert len(eng.get_consents("u1")) == 2


def test_export_user_data():
    eng = _eng()
    eng.record_consent("u1", "data_processing", True)
    export = eng.export_user_data("u1", profile={"name": "Test"})
    assert export.user_id == "u1"
    assert "consents" in export.sections
    assert "profile" in export.sections


def test_delete_user_data():
    eng = _eng()
    eng.record_consent("u1", "a", True)
    eng.record_consent("u1", "b", True)
    result = eng.delete_user_data("u1")
    assert result["consents"] == 2
    assert eng.get_consents("u1") == []


def test_anonymize_pseudonymized():
    eng = _eng()
    record = {"email": "test@x.com", "display_name": "Alice", "score": 85}
    anon = eng.anonymize_record(record, AnonymizationLevel.PSEUDONYMIZED)
    assert anon["email"] != "test@x.com"
    assert len(anon["email"]) == 12
    assert anon["score"] == 85


def test_anonymize_full():
    eng = _eng()
    record = {"email": "test@x.com", "birth_date": "1990-01-01", "score": 85}
    anon = eng.anonymize_record(record, AnonymizationLevel.ANONYMIZED)
    assert anon["email"] == "[REDACTED]"
    assert anon["birth_date"] == "[REDACTED]"
    assert anon["score"] == 85


def test_anonymize_identified():
    eng = _eng()
    record = {"email": "test@x.com"}
    assert eng.anonymize_record(record, AnonymizationLevel.IDENTIFIED) == record


def test_audit_log():
    eng = _eng()
    eng.record_consent("u1", "a", True)
    eng.export_user_data("u1")
    log = eng.get_audit_log("u1")
    assert len(log) == 2
    assert log[0].action == "consent_recorded"
    assert log[1].action == "data_exported"
