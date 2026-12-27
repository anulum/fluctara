# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optional HTTP transport for device clients
"""Load the HTTP dependency only for device operations that need a network session."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aiohttp import ClientSession


def require_http_session(message: str = "aiohttp required") -> type[ClientSession]:
    """Get the session class before a client starts its request or token renewal.

    Parameters
    ----------
    message : str
        Diagnostic for callers without the optional dependency.

    Returns
    -------
    type[ClientSession]
        Session class for the caller to open and close around its request.

    Raises
    ------
    RuntimeError
        If the HTTP client cannot be imported. The import failure remains the cause.
    """
    try:
        from aiohttp import ClientSession
    except ImportError as exc:
        raise RuntimeError(message) from exc
    return ClientSession
