# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Check of the CBOR in a passkey answer
"""Refuse a passkey answer whose CBOR refers back to parts of itself.

CBOR can mark a value (tag 28) and name it again (tag 29). The decoder advises to refuse such
references in data from outside (GHSA-99m7-8jhv-5j97), and no authenticator sends them. The
WebAuthn library decodes an answer with the defaults of the decoder, so the answer is read here
first with the references refused.
"""

from __future__ import annotations

from typing import Any

import cbor2
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.exceptions import InvalidCBORData

_FLAGS = 32
_ATTESTED = 0x40
_HEADER = 37
_KEY_ID = 55
# A key and its extensions. A known fault of Ed25519 keys splits the key into three values.
_MOST_VALUES = 4


def _decode(data: bytes) -> Any:
    """Read the first value of ``data`` as the library does, without references."""
    return cbor2.loads(data, allow_duplicate_keys=False, value_sharing=False)


def _check_authenticator_data(data: bytes) -> None:
    """Read the key and the extensions behind the fixed part of the authenticator data."""
    start = _HEADER
    if data[_FLAGS : _FLAGS + 1] and data[_FLAGS] & _ATTESTED:
        start = _KEY_ID + int.from_bytes(data[_KEY_ID - 2 : _KEY_ID], "big")
    rest = data[start:]
    for _ in range(_MOST_VALUES):
        if not rest:
            return
        # The next value starts where this one ends when it is written in its shortest form,
        # as authenticators write it.
        written = cbor2.dumps(_decode(rest))
        if not rest.startswith(written):
            raise ValueError("The value is not in its shortest form")
        rest = rest[len(written) :]
    if rest:
        raise ValueError("More values than an authenticator sends")


def refuse_shared_values(credential: dict[str, Any]) -> None:
    """Raise when the CBOR of a registration or a sign-in cannot be handed to the library.

    Parameters
    ----------
    credential : dict[str, Any]
        Answer of the browser as JSON. A missing or malformed field is left to the library,
        which reads the same fields and names the fault.

    Raises
    ------
    InvalidCBORData
        A value refers to another one, or the bytes are not what an authenticator writes.
    """
    response = credential.get("response")
    if not isinstance(response, dict):
        return
    attestation = response.get("attestationObject")
    assertion = response.get("authenticatorData")
    try:
        if isinstance(attestation, str):
            statement = _decode(base64url_to_bytes(attestation))
            data = statement.get("authData") if isinstance(statement, dict) else None
            if isinstance(data, bytes):
                _check_authenticator_data(data)
        if isinstance(assertion, str):
            _check_authenticator_data(base64url_to_bytes(assertion))
    except (cbor2.CBORError, ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise InvalidCBORData("The CBOR of the passkey answer cannot be accepted") from exc
