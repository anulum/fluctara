# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar Checkout Session Endpoints
"""Bind Polar Checkout Session API and redirect endpoints by environment.

Polar Checkout Sessions and Polar Checkout Links are separate provider
objects. At upstream revision ``ec828993a55702e11377c9e53bfabb1386a75eb1``,
the session response URL is built from ``FRONTEND_BASE_URL`` and
``/checkout/{client_secret}``, while session client secrets use the
``polar_c_`` prefix. The production ``buy.polar.sh/polar_cl_...`` shape belongs
to Checkout Links and must not be accepted as a Checkout Session response.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class CheckoutEnvironment(StrEnum):
    """Polar organisation against which a deployment transacts."""

    SANDBOX = "sandbox"
    PRODUCTION = "production"


@dataclass(frozen=True)
class ProviderEndpoints:
    """API base and redirect boundary for one checkout environment."""

    api_base: str
    checkout_host: str
    checkout_path_prefix: str


POLAR_SANDBOX_API_BASE = "https://sandbox-api.polar.sh"
POLAR_PRODUCTION_API_BASE = "https://api.polar.sh"

ENDPOINTS: dict[CheckoutEnvironment, ProviderEndpoints] = {
    CheckoutEnvironment.SANDBOX: ProviderEndpoints(
        api_base=POLAR_SANDBOX_API_BASE,
        checkout_host="sandbox.polar.sh",
        checkout_path_prefix="/checkout/polar_c_",
    ),
    CheckoutEnvironment.PRODUCTION: ProviderEndpoints(
        api_base=POLAR_PRODUCTION_API_BASE,
        checkout_host="polar.sh",
        checkout_path_prefix="/checkout/polar_c_",
    ),
}
