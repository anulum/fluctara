# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Active-Sensing Runtime
"""Fail-closed admission and evidence verification for active sensing."""

from fluctara.active_sensing.admission import (
    ActiveSensingObservationError,
    admit_active_sensing,
    verify_active_sensing_observation,
)

__all__ = [
    "ActiveSensingObservationError",
    "admit_active_sensing",
    "verify_active_sensing_observation",
]
