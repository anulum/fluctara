# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test PHI field sealing
"""Tests for the AES-GCM PHI at-rest sealing helper.

Cover the round-trip, the plaintext passthrough that lets a store read mixed
rows, the fail-closed production guard, and every documented raise: a sealed row
read without a key, a tampered/wrong-key ciphertext, and malformed payloads.
"""

from __future__ import annotations

import base64

import pytest

from fluctara.db import field_seal
from fluctara.db.field_seal import PHISealCorruption, PHISealKeyUnset


@pytest.fixture
def with_key(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-test-phi-key")
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    return "unit-test-phi-key"


@pytest.fixture
def no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)


class TestEnablement:
    def test_enabled_when_key_present(self, with_key: str) -> None:
        assert field_seal.phi_seal_enabled() is True

    def test_disabled_when_key_absent(self, no_key: None) -> None:
        assert field_seal.phi_seal_enabled() is False


class TestRoundTrip:
    def test_seal_then_unseal_recovers_plaintext(self, with_key: str) -> None:
        secret = '{"patient":"alice","hrv":42}'
        sealed = field_seal.seal(secret)
        assert sealed.startswith("phi1:")
        assert field_seal.unseal(sealed) == secret

    def test_ciphertext_hides_plaintext(self, with_key: str) -> None:
        sealed = field_seal.seal('{"diagnosis":"secret-condition"}')
        assert "secret-condition" not in sealed
        assert "diagnosis" not in sealed

    def test_nonce_randomises_ciphertext(self, with_key: str) -> None:
        # Same plaintext sealed twice must differ (fresh nonce), yet both decrypt.
        a = field_seal.seal("same")
        b = field_seal.seal("same")
        assert a != b
        assert field_seal.unseal(a) == field_seal.unseal(b) == "same"

    def test_unicode_payload_round_trips(self, with_key: str) -> None:
        secret = '{"note":"stresová epizóda — kríza"}'
        assert field_seal.unseal(field_seal.seal(secret)) == secret


class TestPlaintextPassthrough:
    def test_unprefixed_payload_returned_unchanged_with_key(self, with_key: str) -> None:
        # A pre-seal / dev row has no prefix; unseal must pass it through so a
        # store reads mixed data without a migration pass.
        assert field_seal.unseal('{"legacy":true}') == '{"legacy":true}'

    def test_unprefixed_payload_returned_unchanged_without_key(self, no_key: None) -> None:
        assert field_seal.unseal('{"legacy":true}') == '{"legacy":true}'


class TestKeyUnset:
    def test_seal_without_key_raises(self, no_key: None) -> None:
        with pytest.raises(PHISealKeyUnset):
            field_seal.seal("data")

    def test_unseal_sealed_row_without_key_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Seal with a key, then drop the key and attempt to read — a lost-key
        # misconfiguration must raise, never return ciphertext.
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "k")
        sealed = field_seal.seal("data")
        monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
        with pytest.raises(PHISealKeyUnset):
            field_seal.unseal(sealed)


class TestTamperAndWrongKey:
    def test_tampered_ciphertext_raises(self, with_key: str) -> None:
        sealed = field_seal.seal("data")
        # Flip a bit in a RAW payload byte → GCM tag mismatch. Tampering the
        # base64 text is not reliable: the final group's low bits are padding
        # a lenient decoder ignores, so a last-character swap was a no-op for
        # 4 of the 64 alphabet values (~6% flaky DID-NOT-RAISE).
        body = bytearray(base64.urlsafe_b64decode(sealed.removeprefix("phi1:")))
        body[len(body) // 2] ^= 0x01
        tampered = "phi1:" + base64.urlsafe_b64encode(bytes(body)).decode("ascii")
        with pytest.raises(PHISealCorruption):
            field_seal.unseal(tampered)

    def test_wrong_key_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "key-one")
        sealed = field_seal.seal("data")
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "key-two")
        with pytest.raises(PHISealCorruption):
            field_seal.unseal(sealed)

    def test_malformed_base64_raises(self, with_key: str) -> None:
        with pytest.raises(PHISealCorruption):
            field_seal.unseal("phi1:not valid base64 %%%")

    def test_too_short_payload_raises(self, with_key: str) -> None:
        # Valid base64 but fewer bytes than a nonce.
        with pytest.raises(PHISealCorruption):
            field_seal.unseal("phi1:QUJD")  # decodes to b"ABC" (3 bytes)


class TestEnsureWritable:
    def test_dev_without_key_is_allowed(self, no_key: None) -> None:
        field_seal.ensure_writable()  # no raise — plaintext fallback is fine in dev

    def test_production_without_key_fails_closed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
        monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
        with pytest.raises(PHISealKeyUnset):
            field_seal.ensure_writable()

    def test_production_with_key_is_allowed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "k")
        monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
        field_seal.ensure_writable()  # no raise
