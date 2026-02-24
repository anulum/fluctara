# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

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
