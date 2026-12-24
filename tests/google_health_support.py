# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health protocol fixtures
"""Sign synthetic notification bytes with ephemeral test keys."""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec


def public_entry(private: ec.EllipticCurvePrivateKey, key_id: int) -> dict[str, object]:
    """Encode an ephemeral test public point as a Google Tink key."""
    point = private.public_key().public_numbers()
    encoded = (
        bytes.fromhex("12060803100218021a2100")
        + point.x.to_bytes(32)
        + bytes.fromhex("2220")
        + point.y.to_bytes(32)
    )
    return {
        "status": "ENABLED",
        "keyId": key_id,
        "outputPrefixType": "TINK",
        "keyData": {
            "typeUrl": "type.googleapis.com/google.crypto.tink.EcdsaPublicKey",
            "keyMaterialType": "ASYMMETRIC_PUBLIC",
            "value": base64.b64encode(encoded).decode(),
        },
    }


def sign_notice(private: ec.EllipticCurvePrivateKey, body: bytes, key_id: int = 500) -> str:
    """Sign original bytes with a Tink key ID prefix."""
    signature = private.sign(body, ec.ECDSA(hashes.SHA256()))
    return base64.b64encode(b"\x01" + key_id.to_bytes(4) + signature).decode()
