# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta-gamma coupling routes
"""Theta-gamma phase-amplitude coupling: the caller's EEG, a synthetic demonstration, the modes.

The measurement reads a biometric recording and needs the ``PUR-BIOMETRIC`` choice; the
demonstration makes its own signal and needs none.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.api.v1.protocols.routing import MAX_EEG_SAMPLE_RATE_HZ, StrictNumber, family_router

router = family_router()

MAX_PAC_SAMPLES = 65536
"""Largest signal ``POST /theta-gamma/pac`` accepts (256 s at 256 Hz)."""


class PACRequest(BaseModel):
    """Raw EEG signal (1–65 536 samples) and finite positive frequency settings for PAC."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    signal: list[StrictNumber] = Field(..., min_length=1, max_length=MAX_PAC_SAMPLES)
    sample_rate: StrictNumber = Field(256.0, gt=0.0, le=MAX_EEG_SAMPLE_RATE_HZ)
    theta_hz: StrictNumber = Field(6.0, gt=0.0, le=MAX_EEG_SAMPLE_RATE_HZ / 2.0)
    gamma_hz: StrictNumber = Field(40.0, gt=0.0, le=MAX_EEG_SAMPLE_RATE_HZ / 2.0)
    bandwidth: StrictNumber = Field(2.0, gt=0.0, le=MAX_EEG_SAMPLE_RATE_HZ / 2.0)
    gamma_bandwidth: StrictNumber | None = Field(
        None,
        gt=0.0,
        le=MAX_EEG_SAMPLE_RATE_HZ / 2.0,
        description=(
            "Gamma (amplitude) band half-width in Hz. Defaults to theta_hz + 4.0 Hz "
            "so modulation sidebands at gamma_hz +/- theta_hz remain inside the "
            "amplitude band; explicit values <= theta_hz are refused with 422."
        ),
    )

    @model_validator(mode="after")
    def _validate_gamma_sideband_width(self) -> PACRequest:
        """Ensure explicit gamma_bandwidth exceeds theta_hz to preserve PAC sidebands."""
        if self.gamma_bandwidth is not None and float(self.gamma_bandwidth) <= float(self.theta_hz):
            raise ValueError(
                "gamma_bandwidth must exceed theta_hz so modulation sidebands at "
                "gamma_hz +/- theta_hz remain inside the amplitude band"
            )
        return self


@router.post("/theta-gamma/pac", summary="Measure theta-gamma PAC")
def measure_pac(req: PACRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Measure theta-gamma phase-amplitude coupling of the caller's EEG signal.

    The signal is a reading, so the route needs a signed-in caller with the biometric choice;
    the demonstration lives at ``/theta-gamma/demo/pac``. ``bandwidth`` sets the theta phase
    half-width; ``gamma_bandwidth`` sets the gamma amplitude half-width and defaults to
    ``theta_hz + 4.0`` Hz so the ``gamma_hz +/- theta_hz`` modulation sidebands are preserved.
    """
    require_biometric_choice(user_id)
    from dataclasses import asdict

    import numpy as np

    from fluctara.protocols.theta_gamma import measure_pac

    theta_hz = float(req.theta_hz)
    gamma_hz = float(req.gamma_hz)
    bandwidth = float(req.bandwidth)
    gamma_bandwidth = (
        float(req.gamma_bandwidth)
        if req.gamma_bandwidth is not None
        else theta_hz + DEMO_PAC_BAND_MARGIN_HZ
    )
    result = measure_pac(
        np.array(req.signal, dtype=float),
        float(req.sample_rate),
        (theta_hz - bandwidth, theta_hz + bandwidth),
        (gamma_hz - gamma_bandwidth, gamma_hz + gamma_bandwidth),
    )
    return asdict(result)


DEMO_PAC_SAMPLE_RATE = 256.0
"""Sample rate of the theta–gamma demonstration's synthetic signal, in Hz."""


"""Sample rate of the theta–gamma demonstration's synthetic signal, in Hz."""
DEMO_PAC_SAMPLES = 1024
"""Samples in the demonstration's signal (four seconds)."""


"""Samples in the demonstration's signal (four seconds)."""
DEMO_PAC_BAND_MARGIN_HZ = 4.0
"""Added to the theta frequency to give the half-bandwidth of both bands.

The gamma band must hold the modulation sidebands at gamma ± theta, so its half-width has to
exceed the theta frequency; the app's demonstration used the same width for both bands.
"""


class DemoPACRequest(BaseModel):
    """Generator settings for the theta–gamma demonstration; it carries no reading."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    theta_hz: float = Field(..., gt=0.0, le=12.0, description="Theta (phase) frequency")
    gamma_hz: float = Field(..., gt=0.0, le=100.0, description="Gamma (amplitude) frequency")
    coupling: float = Field(..., ge=0.0, le=1.0, description="Coupling strength 0–1")


@router.post("/theta-gamma/demo/pac", summary="Measure PAC of a synthetic signal")
def measure_demo_pac(
    req: DemoPACRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Make a synthetic theta–gamma signal from the settings and measure its coupling.

    The server makes four seconds of signal at 256 Hz
    (:func:`fluctara.biometrics.demo_signals.coupled_theta_gamma`) and measures it with the
    same estimator as ``POST /theta-gamma/pac``, both bands ``theta_hz + 4`` Hz wide on either
    side. Nothing from the caller's body is received, so no choice is needed.
    """
    from dataclasses import asdict

    import numpy as np

    from fluctara.biometrics.demo_signals import coupled_theta_gamma
    from fluctara.protocols.theta_gamma import measure_pac

    del user_id
    signal = coupled_theta_gamma(
        req.theta_hz, req.gamma_hz, req.coupling, DEMO_PAC_SAMPLE_RATE, DEMO_PAC_SAMPLES
    )
    margin = req.theta_hz + DEMO_PAC_BAND_MARGIN_HZ
    result = measure_pac(
        np.array(signal),
        DEMO_PAC_SAMPLE_RATE,
        (req.theta_hz - margin, req.theta_hz + margin),
        (req.gamma_hz - margin, req.gamma_hz + margin),
    )
    return {"source": "synthetic", **asdict(result)}


@router.get("/theta-gamma/modes", summary="List theta-gamma modes")
def theta_gamma_modes() -> Any:
    """List the theta-gamma coupling modes."""
    from fluctara.protocols.theta_gamma import CONFIGS, CouplingMode

    return {"modes": {m.value: CONFIGS[m] for m in CouplingMode}}
