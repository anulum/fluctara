# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Caller-safe unavailability responses for the commerce and billing routes
"""Caller-safe 503 responses for the commerce and billing routes.

When checkout, membership or purchase delivery cannot run, the cause is one only the
operator can fix: a missing credential, merchant id or custody key, an invalid product
mapping, a provider fault, or delivery storage that is unconfigured or unreadable. The
authored diagnostic of such a cause names configuration, custody and providers, which
callers must not see — customers and the public purchase pages show ``detail`` as
written. Each surface therefore answers with one fixed sentence, and the diagnostic goes
to the server log together with the surface, so operators keep it.

Refusals a caller can act on (unknown order, conflicting state, expired access, invalid
byte range, changed purchase terms) keep their own authored text and are not handled
here.
"""

from __future__ import annotations

import logging
import os

from fastapi import HTTPException

from fluctara.config import commerce_token_secret

logger = logging.getLogger(__name__)

CHECKOUT_UNAVAILABLE = "Checkout is temporarily unavailable. Please try again later."
"""Caller text when a checkout cannot be created, recovered or reached."""

MEMBERSHIP_UNAVAILABLE = "Membership details are temporarily unavailable. Please try again later."
"""Caller text when a membership, its tier or its cancellation cannot be served."""

MEMBERSHIP_EXISTS = "You already have a membership. Change its plan instead of buying another one."
"""Caller text when a checkout would open a second membership beside a paid one."""

DELIVERY_UNAVAILABLE = "Purchase delivery is temporarily unavailable. Please try again later."
"""Caller text when purchased files or their access cannot be served."""

PURCHASES_UNAVAILABLE = "Purchases are temporarily unavailable. Please try again later."
"""Caller text when commerce-wide settings (merchant, token custody) are missing."""

ACTIVATION_BY_PROVIDER = "Membership activates when the payment provider confirms the payment."
"""Caller text when an account tries to complete a checkout that only the provider confirms."""

_MIN_TOKEN_SECRET_BYTES = 32


def unavailable(detail: str, diagnostic: object, *, surface: str) -> HTTPException:
    """Log the operator diagnostic and build the caller-safe 503.

    Parameters
    ----------
    detail : str
        One of the fixed caller sentences of this module.
    diagnostic : object
        The authored cause (a message or the caught exception); logged, never returned.
    surface : str
        Route surface named in the log line, for example ``"order checkout"``.

    Returns
    -------
    HTTPException
        A 503 whose detail is ``detail`` alone.
    """
    logger.warning("%s unavailable: %s", surface, diagnostic)
    return HTTPException(status_code=503, detail=detail)


def commerce_merchant_id(*, surface: str) -> str:
    """Return the configured one-time commerce merchant id or refuse with a caller-safe 503.

    Parameters
    ----------
    surface : str
        Route surface named in the log line.

    Returns
    -------
    str
        The merchant id from ``FLUCTARA_COMMERCE_OWNER_ID``.

    Raises
    ------
    unavailable
        The error factory returns HTTPException when the merchant is unconfigured.

    Notes
    -----
    ``fastapi.HTTPException`` — 503 with :data:`PURCHASES_UNAVAILABLE` when the
    merchant id is not configured.
    """
    value = os.environ.get("FLUCTARA_COMMERCE_OWNER_ID", "").strip()
    if not value:
        raise unavailable(
            PURCHASES_UNAVAILABLE, "one-time commerce is not configured", surface=surface
        )
    return value


def commerce_token_key(*, surface: str) -> bytes:
    """Return the commerce token custody key or refuse with a caller-safe 503.

    Parameters
    ----------
    surface : str
        Route surface named in the log line.

    Returns
    -------
    bytes
        The UTF-8 custody key, at least 32 bytes long.

    Raises
    ------
    unavailable
        The error factory returns HTTPException when token custody is unavailable.

    Notes
    -----
    ``fastapi.HTTPException`` — 503 with :data:`PURCHASES_UNAVAILABLE` when the key
    is missing or shorter than 32 bytes.
    """
    secret = commerce_token_secret()
    if secret is None or len(secret.encode()) < _MIN_TOKEN_SECRET_BYTES:
        raise unavailable(
            PURCHASES_UNAVAILABLE,
            "one-time commerce token custody is not configured",
            surface=surface,
        )
    return secret.encode()
