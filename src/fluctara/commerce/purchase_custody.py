# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Custody of purchase identities
"""Encrypt the personal part of a purchase, and find it again by a keyed digest."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_SEAL_PREFIX = "purchase1:"
_SEAL_AAD = b"fluctara-passwordless-purchase-v1"
_SEAL_LABEL = b"purchase-email-claim-aesgcm-v1"


class PurchaseCustodyError(RuntimeError):
    """A sealed value has an unknown format or was not written with this key."""


class PurchaseCustody:
    """Seal text with the commerce key and index it without storing it readable."""

    def __init__(self, key: bytes) -> None:
        """Derive the sealing key from the server's commerce ``key``."""
        self._key = key
        self._cipher = AESGCM(hashlib.sha256(key + _SEAL_LABEL).digest())

    def digest(self, purpose: str, value: str) -> str:
        """Return the keyed SHA-256 digest of ``value`` for one ``purpose``."""
        payload = purpose.encode() + b"\0" + value.encode()
        return hmac.new(self._key, payload, hashlib.sha256).hexdigest()

    def email_digest(self, email: str) -> str:
        """Return the digest under which a purchase or statement of ``email`` is found.

        Upper and lower case name the same mailbox, so they give the same digest.
        """
        return self.digest("email", email.lower())

    def seal(self, value: str) -> str:
        """Encrypt ``value`` with a fresh nonce."""
        nonce = os.urandom(12)
        sealed = self._cipher.encrypt(nonce, value.encode(), _SEAL_AAD)
        return _SEAL_PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode()

    def unseal(self, value: str) -> str:
        """Authenticate and decrypt a sealed value.

        Parameters
        ----------
        value : str
            Text that :meth:`seal` returned.

        Returns
        -------
        str
            The original text.

        Raises
        ------
        PurchaseCustodyError
            The format is unknown, or the value was changed or sealed with another key.
        """
        if not value.startswith(_SEAL_PREFIX):
            raise PurchaseCustodyError("purchase custody format is unsupported")
        try:
            raw = base64.urlsafe_b64decode(value.removeprefix(_SEAL_PREFIX).encode())
            if len(raw) <= 12:
                raise PurchaseCustodyError("purchase custody failed authentication")
            return self._cipher.decrypt(raw[:12], raw[12:], _SEAL_AAD).decode()
        except (InvalidTag, UnicodeDecodeError, ValueError) as exc:
            raise PurchaseCustodyError("purchase custody failed authentication") from exc
