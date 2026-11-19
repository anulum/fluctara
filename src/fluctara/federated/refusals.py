# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated round refusals
"""Refusals of the federated registry's membership and round rules.

Kept free of database imports so the route module can catch them without
loading the registry before a request needs it.
"""

from __future__ import annotations


class FederatedRefusal(ValueError):
    """The federation's membership or round rules refuse this operation."""


class FederatedUpdateShapeError(ValueError):
    """An update's weights do not match the round's weight length."""
