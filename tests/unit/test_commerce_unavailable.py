# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Caller-safe commerce unavailability tests
"""The commerce 503 helpers return fixed caller text and keep the diagnostic in the log."""

from __future__ import annotations

import logging

import pytest
from fastapi import HTTPException

from fluctara.api.v1.commerce_unavailable import (
    ACTIVATION_BY_PROVIDER,
    CHECKOUT_UNAVAILABLE,
    DELIVERY_UNAVAILABLE,
    MEMBERSHIP_UNAVAILABLE,
    PURCHASES_UNAVAILABLE,
    commerce_merchant_id,
    commerce_token_key,
    unavailable,
)


def test_unavailable_returns_only_the_fixed_sentence_and_logs_the_cause(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The diagnostic reaches the log with its surface and never the response."""
    with caplog.at_level(logging.WARNING, logger="fluctara.api.v1.commerce_unavailable"):
        error = unavailable(CHECKOUT_UNAVAILABLE, RuntimeError("token missing"), surface="shop")
    assert (error.status_code, error.detail) == (503, CHECKOUT_UNAVAILABLE)
    assert caplog.records[-1].getMessage() == "shop unavailable: token missing"
    assert caplog.records[-1].levelno == logging.WARNING


def test_caller_sentences_name_no_configuration_provider_or_custody() -> None:
    """Every caller sentence is free of the operator vocabulary it replaces."""
    sentences = (
        CHECKOUT_UNAVAILABLE,
        MEMBERSHIP_UNAVAILABLE,
        DELIVERY_UNAVAILABLE,
        PURCHASES_UNAVAILABLE,
        ACTIVATION_BY_PROVIDER,
    )
    assert len(set(sentences)) == len(sentences)
    for sentence in sentences:
        lowered = sentence.lower()
        for word in ("configured", "custody", "token", "polar", "stripe", "mapping", "secret"):
            assert word not in lowered, (sentence, word)


def test_merchant_id_is_read_and_trimmed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A configured merchant id is returned without surrounding whitespace."""
    monkeypatch.setenv("FLUCTARA_COMMERCE_OWNER_ID", "  merchant-1  ")
    assert commerce_merchant_id(surface="orders") == "merchant-1"


@pytest.mark.parametrize("value", [None, "", "   "])
def test_missing_merchant_id_is_a_caller_safe_503(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, value: str | None
) -> None:
    """An absent or blank merchant id refuses with the purchases sentence."""
    if value is None:
        monkeypatch.delenv("FLUCTARA_COMMERCE_OWNER_ID", raising=False)
    else:
        monkeypatch.setenv("FLUCTARA_COMMERCE_OWNER_ID", value)
    with pytest.raises(HTTPException) as refused:
        commerce_merchant_id(surface="orders")
    assert (refused.value.status_code, refused.value.detail) == (503, PURCHASES_UNAVAILABLE)
    assert "orders unavailable: one-time commerce is not configured" in caplog.text


def test_token_key_of_32_bytes_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """The custody key is returned as bytes once it reaches 32 bytes."""
    monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", "k" * 32)
    assert commerce_token_key(surface="orders") == b"k" * 32


@pytest.mark.parametrize("value", [None, "k" * 31])
def test_missing_or_short_token_key_is_a_caller_safe_503(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, value: str | None
) -> None:
    """A missing key or one byte short of 32 refuses with the purchases sentence."""
    if value is None:
        monkeypatch.delenv("FLUCTARA_COMMERCE_TOKEN_SECRET", raising=False)
    else:
        monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", value)
    with pytest.raises(HTTPException) as refused:
        commerce_token_key(surface="order delivery")
    assert (refused.value.status_code, refused.value.detail) == (503, PURCHASES_UNAVAILABLE)
    assert "order delivery unavailable: one-time commerce token custody" in caplog.text
