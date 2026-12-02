# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authored SCPN parameter refusals
"""The one SCPN refusal whose text may reach a caller.

The SCPN routes pass a refused parameter's own sentence to the caller only when the
refusal is this type: a sentence written here, in the bridge or the solver adapter,
naming the field and its bound. Any other ``ValueError`` from the native engine, the
external UPDE solver or a numeric library carries text nobody authored for callers,
so the routes log it and answer a fixed sentence instead.
"""

from __future__ import annotations


class SCPNParameterRefusal(ValueError):
    """An authored, caller-safe refusal of an SCPN parameter value."""
