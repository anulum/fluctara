# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta-gamma IAF personalisation
"""Scale a protocol's theta and gamma bands to a listener's individual alpha frequency."""

from __future__ import annotations

from fluctara.protocols.theta_gamma_sessions.model import (
    CognitiveProtocol,
    CouplingParameters,
    IAFPersonalization,
)


class IAFPersonalizer:
    """Compute IAF-scaled theta and gamma bands and adapt protocol parameters."""

    @staticmethod
    def personalise(iaf_hz: float) -> IAFPersonalization:
        """Derive theta and gamma band anchors from an individual alpha frequency."""
        iaf_hz = max(7.5, min(13.0, iaf_hz))
        theta_low = max(4.0, iaf_hz * 0.5)
        theta_high = iaf_hz * 0.8
        gamma_adjustment = (iaf_hz - 10.0) * 0.5
        low_gamma = 35.0 + gamma_adjustment
        mid_gamma = 40.0 + gamma_adjustment
        optimal_theta = (theta_low + theta_high) / 2
        coupling_ratio = mid_gamma / optimal_theta
        return IAFPersonalization(
            iaf_hz=iaf_hz,
            personalized_theta=(theta_low, theta_high),
            personalized_low_gamma=low_gamma,
            personalized_mid_gamma=mid_gamma,
            coupling_ratio=coupling_ratio,
        )

    @staticmethod
    def adjust_protocol_for_iaf(protocol: CognitiveProtocol, iaf_hz: float) -> CouplingParameters:
        """Return protocol parameters shifted to align with the caller's IAF."""
        personalisation = IAFPersonalizer.personalise(iaf_hz)
        base_params = protocol.parameters
        theta_range = personalisation.personalized_theta
        adjusted_theta = max(theta_range[0], min(theta_range[1], base_params.theta_frequency))
        adjusted_gamma = adjusted_theta * personalisation.coupling_ratio
        adjusted_gamma = max(30.0, min(50.0, adjusted_gamma))
        return CouplingParameters(
            theta_frequency=adjusted_theta,
            gamma_frequency=adjusted_gamma,
            theta_amplitude=base_params.theta_amplitude,
            gamma_amplitude=base_params.gamma_amplitude,
            coupling_strength=base_params.coupling_strength,
            coupling_phase=base_params.coupling_phase,
            phase_offset_degrees=base_params.phase_offset_degrees,
            theta_carrier=base_params.theta_carrier,
            gamma_carrier=base_params.gamma_carrier,
        )
