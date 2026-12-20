# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Canonical email identity
"""One canonical form for an email address across the whole platform.

Account identity, login, the login-attempt lockout, and the verification and
recovery token stores must all agree on *which string is the same account*.
Without a shared rule they diverge: the token store folded case while the user
store did not, so ``Bob@Example.com`` and ``bob@example.com`` registered as two
accounts, and a correct password typed in a different case failed to log in.
This module owns that single rule so every layer keys off the same value.
"""

from __future__ import annotations


def normalise_email(email: str) -> str:
    """Return the canonical identity form of an email address.

    Surrounding whitespace is stripped and the address is case-folded, so any
    case variant of the same address maps to one stored identity. Case folding
    (rather than :meth:`str.lower`) also collapses non-ASCII case such as the
    German ``ß``, matching the folding already applied by the verification and
    recovery token stores.

    Parameters
    ----------
    email : str
        The address as supplied by the client.

    Returns
    -------
    str
        The whitespace-trimmed, case-folded address used as the account key.
    """
    return email.strip().casefold()
