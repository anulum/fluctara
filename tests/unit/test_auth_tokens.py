# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Auth Tokens

from __future__ import annotations

from fluctara.platform.auth import create_token, verify_token


def test_roundtrip():
    token = create_token("user123", "secret", ttl_s=3600)
    result = verify_token(token, "secret")
    assert result is not None
    assert result["user_id"] == "user123"


def test_expired_returns_none():
    token = create_token("user123", "secret", ttl_s=-1)
    assert verify_token(token, "secret") is None


def test_tampered_returns_none():
    token = create_token("user123", "secret", ttl_s=3600)
    tampered = token[:-4] + "XXXX"
    assert verify_token(tampered, "secret") is None


def test_wrong_secret_returns_none():
    token = create_token("user123", "secret", ttl_s=3600)
    assert verify_token(token, "other_secret") is None
