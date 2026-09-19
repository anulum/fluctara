# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar webhook signature verification
"""Verify Polar webhook signatures for every route that accepts Polar events.

Polar signs with the Standard Webhooks scheme (``webhook-id``, ``webhook-timestamp``,
``webhook-signature``). Endpoints created before Polar's migration use the literal configured
secret as the HMAC key, which a generic Standard Webhooks client reproduces by base64-encoding
the secret first; endpoints created or reset since then use the specification-native
``whsec_`` secret. Both derivations are accepted so neither vintage of endpoint is refused.
Accepting both does not weaken verification: each still requires the endpoint's secret.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Mapping

from standardwebhooks import Webhook, WebhookVerificationError


class PolarSignatureError(ValueError):
    """Raised when no accepted derivation of the secret verifies the request."""


def verify_polar_signature(payload: bytes, headers: Mapping[str, str], secret: str) -> object:
    """Verify one signed Polar request and return its parsed JSON body.

    Parameters
    ----------
    payload : bytes
        Raw request body exactly as received.
    headers : Mapping[str, str]
        Request headers carrying the Standard Webhooks id, timestamp and signature.
    secret : str
        Configured endpoint secret, in either the legacy or the specification-native form.

    Returns
    -------
    object
        The JSON body the signature covers; callers check its shape.

    Raises
    ------
    PolarSignatureError
        Neither derivation verifies, the timestamp is outside the tolerance, or the body is
        not valid JSON. The last verification failure is chained as the cause.
    """
    failure: Exception | None = None
    for candidate in (secret, base64.b64encode(secret.encode()).decode()):
        try:
            return Webhook(candidate).verify(payload, dict(headers))
        except (WebhookVerificationError, ValueError, binascii.Error) as exc:
            failure = exc
    raise PolarSignatureError("invalid Polar webhook signature") from failure
