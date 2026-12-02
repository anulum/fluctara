# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authenticator AAGUID identity
"""Authenticator AAGUID identity shared by the passkey stores and the MDS3 policy.

The passkey stores load with the server module, while the offline FIDO2 MDS3
policy in :mod:`fluctara.platform.passkey_mds3` needs the X.509 and WebAuthn
attestation libraries. Keeping the AAGUID identity here, with only the standard
library, lets the stores record and normalise AAGUIDs without those libraries.
They stay out of ``import fluctara.server`` and load when the passkey routes
module :mod:`fluctara.api.v1.auth_passkeys` is imported, which
:func:`fluctara.server.create_app` does when it registers the API routes.
"""

from __future__ import annotations

import uuid

#: AAGUID recorded when an authenticator does not disclose its model (all zeros).
ZERO_AAGUID = "00000000-0000-0000-0000-000000000000"


class PasskeyAttestationPolicyError(ValueError):
    """Raised when an authenticator fails configured FIDO2 MDS3 attestation policy."""


def normalise_aaguid(raw: str | None) -> str:
    """Return a canonical lowercase UUID string for an authenticator AAGUID.

    Parameters
    ----------
    raw : str or None
        The AAGUID as reported by an authenticator or stored on a credential.

    Returns
    -------
    str
        The canonical lowercase hyphenated UUID, or :data:`ZERO_AAGUID` when
        ``raw`` is missing or blank.

    Raises
    ------
    PasskeyAttestationPolicyError
        If ``raw`` is not a UUID.
    """
    if raw is None or not raw.strip():
        return ZERO_AAGUID
    try:
        return str(uuid.UUID(raw.strip()))
    except ValueError as exc:
        raise PasskeyAttestationPolicyError("Invalid authenticator AAGUID") from exc
