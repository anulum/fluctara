# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable experience issuer identity
"""Sign portable manifests and verify their separately pinned issuer keys.

Keys belong exclusively to this file-export purpose. Authentication keys are
never consulted. Removing a signing key disables new signing while retained
public keys continue to verify old files during rollback and rotation.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import Field, TypeAdapter

from fluctara.contracts.experience_bundle import ExperienceManifest, SignedExperienceManifest
from fluctara.contracts.programme_passport import canonical_programme_build_json
from fluctara.contracts.qualification import DetachedSignature
from fluctara.contracts.workspace_reference import Identifier


class ExperienceIdentityUnavailable(RuntimeError):
    """Export signing or the operator-selected verifier configuration is unavailable."""


class ExperienceIssuerUntrusted(ValueError):
    """A file does not prove integrity under one of this installation's pinned keys."""


PublicKeys = Annotated[dict[Identifier, str], Field(max_length=16)]


@dataclass(frozen=True)
class ExperienceIdentity:
    """Purpose-specific signing material and immutable verification-key snapshot.

    Use ``from_environment`` for operator configuration. ``trusted_keys`` contains
    only public Base64 keys. An embedded file key is compared with this separate
    map and is never automatically enrolled or used as its own trust anchor.
    """

    trusted_keys: Mapping[str, str]
    key_id: str = ""
    signer: Ed25519PrivateKey | None = None

    @classmethod
    def from_environment(cls) -> ExperienceIdentity:
        """Load bounded explicit verifier keys and optional file-only signing material.

        Returns
        -------
        ExperienceIdentity
            Empty/read-only configuration when no signing key is selected.
            ``FLUCTARA_EXPERIENCE_TRUSTED_KEYS_JSON`` maps key IDs to canonical
            Base64 Ed25519 public keys. Optional ``FLUCTARA_EXPERIENCE_KEY_ID``
            and ``FLUCTARA_EXPERIENCE_SIGNING_KEY_B64`` must form a matched pair
            whose public key is independently present in that map.

        Raises
        ------
        ExperienceIdentityUnavailable
            Configuration is malformed, oversized, incomplete or mismatched.
            Errors contain neither submitted configuration nor key material.
        ValueError
            The verifier configuration exceeds the size limit or is malformed.
        """
        try:
            raw = os.environ.get("FLUCTARA_EXPERIENCE_TRUSTED_KEYS_JSON", "{}")
            if len(raw.encode("utf-8")) > 16_384:
                raise ValueError("Verifier configuration is too large")
            public_keys = TypeAdapter(PublicKeys).validate_json(raw, strict=True)
            for encoded in public_keys.values():
                decoded = base64.b64decode(encoded, validate=True)
                if len(decoded) != 32 or base64.b64encode(decoded).decode() != encoded:
                    raise ValueError("Invalid verifier key")
            key_id = os.environ.get("FLUCTARA_EXPERIENCE_KEY_ID", "")
            encoded_key = os.environ.get("FLUCTARA_EXPERIENCE_SIGNING_KEY_B64", "")
            if not key_id and not encoded_key:
                return cls(MappingProxyType(public_keys))
            if not key_id or not encoded_key:
                raise ValueError("Incomplete signing selection")
            if len(encoded_key) != 44:
                raise ValueError("Invalid signing key length")
            key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(encoded_key, validate=True))
            public_key = base64.b64encode(key.public_key().public_bytes_raw()).decode()
            if key_id not in public_keys or not hmac.compare_digest(
                public_keys[key_id], public_key
            ):
                raise ValueError("Signing key is not independently pinned")
            return cls(MappingProxyType(public_keys), key_id, key)
        except ValueError:
            raise ExperienceIdentityUnavailable(
                "Experience signing or verifier configuration is unavailable"
            ) from None

    def sign(self, manifest: ExperienceManifest) -> SignedExperienceManifest:
        """Authenticate canonical manifest bytes without retaining caller credentials.

        Parameters
        ----------
        manifest : ExperienceManifest
            Verified projected project/file identities, never an account token.

        Returns
        -------
        SignedExperienceManifest
            Exact text, SHA-256 and original Ed25519 detached signature.

        Raises
        ------
        ExperienceIdentityUnavailable
            No purpose-specific signing key is configured.

        Notes
        -----
        ``ExperienceIssuerUntrusted`` — The signer does not match the separately
        configured verifier map.

        ``ValueError`` — Manifest or signature exceeds the closed portable contract.
        """
        if self.signer is None or not self.key_id:
            raise ExperienceIdentityUnavailable("Experience bundle signing is unavailable")
        text = canonical_programme_build_json(manifest)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        signature = DetachedSignature(
            key_id=self.key_id,
            public_key_b64=base64.b64encode(self.signer.public_key().public_bytes_raw()).decode(),
            signature_b64=base64.b64encode(self.signer.sign(bytes.fromhex(digest))).decode(),
            signed_sha256=digest,
        )
        envelope = SignedExperienceManifest(
            projection=manifest.projection, content_json=text, sha256=digest, signature=signature
        )
        self.verify(envelope)
        return envelope

    def verify(self, envelope: SignedExperienceManifest) -> ExperienceManifest:
        """Revalidate integrity and require an independent exact key-ID/public-key match.

        Parameters
        ----------
        envelope : SignedExperienceManifest
            File metadata. Even a mutated/copied model is re-read through the
            actual strict wire validator rather than trusted as a Python object.

        Returns
        -------
        ExperienceManifest
            Authenticated metadata only; current rights remain a separate check.

        Raises
        ------
        ExperienceIssuerUntrusted
            File integrity, signature, key ID or pinned public key differs.
        """
        try:
            verified = SignedExperienceManifest.model_validate_json(envelope.model_dump_json())
        except ValueError:
            raise ExperienceIssuerUntrusted(
                "Experience manifest integrity could not be verified"
            ) from None
        expected = self.trusted_keys.get(verified.signature.key_id)
        if expected is None or not hmac.compare_digest(expected, verified.signature.public_key_b64):
            raise ExperienceIssuerUntrusted("Experience manifest issuer is not trusted")
        return verified.manifest()
