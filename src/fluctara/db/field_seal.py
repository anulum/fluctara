# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — PHI field sealing
"""Authenticated encryption of protected-health-information payloads at rest.

PHI-bearing stores keep their state in the ``generic_store`` table as a JSON
string. This module seals that string with AES-GCM before it is written and
unseals it on read, so a stolen database file yields ciphertext rather than
therapy transcripts, health readings, or consent records.

Key management
--------------
The key is derived (SHA-256, domain-separated) from a *dedicated*
``FLUCTARA_PHI_ENCRYPTION_KEY`` — deliberately independent of
``FLUCTARA_AUTH_SECRET`` so the PHI key rotates on its own schedule and an
auth-secret compromise does not disclose stored PHI. The key never touches the
database; only ciphertext does.

Graceful degradation and migration
----------------------------------
When the key is unset (the dev/test default) sealing is disabled and payloads
are stored as plaintext JSON — :func:`unseal` recognises the absence of the
``phi1:`` prefix and returns such rows unchanged, so a store transparently reads
both plaintext (pre-seal or dev) and sealed rows. Production is expected to set
the key; :func:`ensure_writable` makes a PHI write **fail closed** there when it
is absent rather than silently persist plaintext. A sealed row read back without
the key raises :class:`PHISealKeyUnset` (a lost-key misconfiguration) instead of
returning ciphertext, and a tampered/corrupt ciphertext raises
:class:`PHISealCorruption` (AES-GCM authentication failure).
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from fluctara import config

# Versioned wire prefix: a stored payload beginning with this is AES-GCM
# ciphertext produced by this module; anything else is treated as plaintext.
SEALED_PAYLOAD_PREFIX = "phi1:"
_PHI_PREFIX = SEALED_PAYLOAD_PREFIX
# Additional authenticated data — binds the ciphertext to this scheme/version so
# a blob cannot be replayed under a different sealing context.
_PHI_AAD = b"fluctara-phi-v1"
_NONCE_BYTES = 12


class EncryptionKeyUnavailable(Exception):
    """A store needs the PHI encryption key and it is not configured.

    This is server setup, not caller input: routes log the text and answer a fixed
    503 sentence. Each store raises its own subclass that also derives from the
    store's policy error, so existing catches keep working without this module
    importing any store.
    """


class PHISealError(Exception):
    """Base class for PHI at-rest sealing failures."""


class PHISealKeyUnset(PHISealError):
    """A sealed payload was encountered (or required) but no key is configured."""


class PHISealCorruption(PHISealError):
    """A sealed payload failed AES-GCM authentication (tampered or wrong key)."""


def phi_seal_enabled() -> bool:
    """Return whether PHI at-rest sealing is active (a key is configured).

    Returns
    -------
    bool
        ``True`` when ``FLUCTARA_PHI_ENCRYPTION_KEY`` is set, so writes are
        sealed; ``False`` in the dev/test default where PHI is stored plaintext.
    """
    return bool(config.phi_encryption_key())


def ensure_writable() -> None:
    """Fail closed when a PHI payload would be written unsealed in production.

    Called before a PHI store persists a payload. In development the absence of a
    key is intentional (plaintext), but in production silently writing
    unencrypted PHI is a compliance breach, so this raises instead.

    Raises
    ------
    PHISealKeyUnset
        When ``FLUCTARA_PRODUCTION`` is set and no PHI key is configured.
    """
    if not phi_seal_enabled() and config.is_production():
        raise PHISealKeyUnset(
            "FLUCTARA_PHI_ENCRYPTION_KEY must be set to write PHI when "
            "FLUCTARA_PRODUCTION is enabled"
        )


def _phi_key() -> bytes:
    key_material = config.phi_encryption_key()
    if not key_material:
        raise PHISealKeyUnset("FLUCTARA_PHI_ENCRYPTION_KEY is not configured")
    return hashlib.sha256(key_material.encode() + b"fluctara-phi-aesgcm-v1").digest()


def seal(plaintext: str) -> str:
    """Encrypt ``plaintext`` with AES-GCM and return a ``phi1:`` payload.

    Parameters
    ----------
    plaintext : str
        The serialised PHI payload (a JSON string) to protect.

    Returns
    -------
    str
        ``"phi1:"`` followed by url-safe base64 of ``nonce || ciphertext``.

    Notes
    -----
    ``PHISealKeyUnset`` — When no PHI key is configured (callers gate on
    :func:`phi_seal_enabled`).
    """
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(_phi_key()).encrypt(nonce, plaintext.encode(), _PHI_AAD)
    return _PHI_PREFIX + base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def unseal(stored: str) -> str:
    """Return the plaintext for a stored payload, decrypting a ``phi1:`` blob.

    A payload without the ``phi1:`` prefix is returned unchanged — it was written
    as plaintext (dev, or a pre-seal legacy row), which lets a store read mixed
    rows during a rollout without a migration pass.

    Parameters
    ----------
    stored : str
        The value read from ``generic_store.data_json``.

    Returns
    -------
    str
        The plaintext JSON string.

    Raises
    ------
    PHISealKeyUnset
        When ``stored`` is sealed but no key is configured (a lost-key
        misconfiguration — never silently returned as ciphertext).
    PHISealCorruption
        When ``stored`` is sealed but fails AES-GCM authentication (tampered
        ciphertext or a wrong key).
    """
    if not stored.startswith(_PHI_PREFIX):
        return stored
    if not phi_seal_enabled():
        raise PHISealKeyUnset(
            "a sealed PHI payload was read but FLUCTARA_PHI_ENCRYPTION_KEY is unset"
        )
    payload = stored.removeprefix(_PHI_PREFIX)
    try:
        # binascii.Error (raised on malformed base64) subclasses ValueError.
        raw = base64.urlsafe_b64decode(payload.encode("ascii"))
    except ValueError as exc:
        raise PHISealCorruption("PHI payload is not valid base64") from exc
    if len(raw) <= _NONCE_BYTES:
        raise PHISealCorruption("PHI payload is too short to contain a nonce")
    nonce, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
    try:
        data = AESGCM(_phi_key()).decrypt(nonce, ciphertext, _PHI_AAD)
    except InvalidTag as exc:
        raise PHISealCorruption("PHI ciphertext failed authentication") from exc
    return data.decode("utf-8")
