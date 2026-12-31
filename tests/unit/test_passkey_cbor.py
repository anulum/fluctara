# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CBOR of passkey answers
"""Answers that an authenticator can write pass, and no other CBOR reaches the library."""

from __future__ import annotations

from typing import Any

import cbor2
import pytest
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.exceptions import InvalidCBORData

from fluctara.platform.passkey_cbor import refuse_shared_values

KEY = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: b"x" * 32, -3: b"y" * 32})
EXTENSIONS = cbor2.dumps({"credProtect": 2, "hmac-secret": True})
# Some authenticators announce three entries of an Ed25519 key and send four.
SPLIT_KEY = bytes.fromhex("a301634f4b500327206745643235353139") + cbor2.dumps(-2) + KEY[-34:]
TWICE = cbor2.dumps({"a": [cbor2.CBORTag(28, [1, 2]), [cbor2.CBORTag(29, 0)] * 2]})


def _authenticator_data(tail: bytes, *, attested: bool) -> bytes:
    """The fixed part with a credential of four bytes, and what stands behind it."""
    head = bytes(32) + bytes([0xC5 if attested else 0x85]) + bytes(4)
    return head + (bytes(16) + b"\0\4" + b"name" if attested else b"") + tail


def _registration(data: object) -> dict[str, Any]:
    statement = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})
    return {"response": {"attestationObject": bytes_to_base64url(statement)}}


def _assertion(data: bytes) -> dict[str, Any]:
    return {"response": {"authenticatorData": bytes_to_base64url(data)}}


@pytest.mark.parametrize(
    "credential",
    [
        pytest.param({}, id="no response"),
        pytest.param({"response": ["text"]}, id="response of another type"),
        pytest.param({"response": {"attestationObject": 5}}, id="field of another type"),
        pytest.param(
            {"response": {"attestationObject": bytes_to_base64url(cbor2.dumps([1]))}},
            id="attestation that is no map",
        ),
        pytest.param(_registration("text"), id="data of another type"),
        pytest.param(_assertion(b"short"), id="data without flags"),
        pytest.param(_assertion(_authenticator_data(b"", attested=False)), id="plain sign-in"),
        pytest.param(
            _assertion(_authenticator_data(EXTENSIONS, attested=False)),
            id="sign-in with extensions",
        ),
        pytest.param(_registration(_authenticator_data(KEY, attested=True)), id="registration"),
        pytest.param(
            _registration(_authenticator_data(KEY + EXTENSIONS, attested=True)),
            id="registration with extensions",
        ),
        pytest.param(
            _registration(_authenticator_data(SPLIT_KEY + EXTENSIONS, attested=True)),
            id="split Ed25519 key with extensions",
        ),
    ],
)
def test_what_an_authenticator_writes_is_left_to_the_library(credential: dict[str, Any]) -> None:
    """Honest answers pass; malformed fields get their refusal from the library itself."""
    refuse_shared_values(credential)


@pytest.mark.parametrize(
    "tail",
    [
        pytest.param(TWICE, id="value named twice"),
        pytest.param(SPLIT_KEY[:-34] + TWICE, id="value named twice behind a split key"),
        pytest.param(cbor2.dumps({1: cbor2.CBORTag(29, 0)}), id="reference to nothing"),
        pytest.param(bytes([0xA1, 0x18, 0x01, 0x02]), id="longer spelling of a number"),
        pytest.param(EXTENSIONS[:-1], id="cut off"),
        pytest.param(EXTENSIONS * 5, id="more values than are sent"),
    ],
)
def test_other_cbor_is_refused_in_both_answers(tail: bytes) -> None:
    """The refusal is the library's own class, so the routes answer it as an invalid passkey."""
    data = _authenticator_data(tail, attested=False)
    for credential in (_registration(data), _assertion(data)):
        with pytest.raises(InvalidCBORData):
            refuse_shared_values(credential)


def test_a_reference_in_the_attestation_statement_is_refused() -> None:
    """The statement is decoded with the rest of the attestation object."""
    statement = cbor2.dumps(
        {"fmt": "none", "attStmt": cbor2.loads(TWICE, tag_hook=None), "authData": b""},
        value_sharing=True,
    )
    with pytest.raises(InvalidCBORData):
        refuse_shared_values({"response": {"attestationObject": bytes_to_base64url(statement)}})
