# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics request validation tests
"""Public request validation enforces finite sampling and allocation contracts."""

from __future__ import annotations

import pytest
from pydantic import BaseModel, ValidationError

from fluctara.cymatics.contracts import (
    ChladniRequest,
    FaradayRequest,
    LissajousRequest,
    OscilloscopeRequest,
    ResolutionRequest,
    SpectrumRequest,
)


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (ResolutionRequest, {"resolution": 7}),
        (ResolutionRequest, {"resolution": 257}),
        (ResolutionRequest, {"resolution": True}),
        (ResolutionRequest, {"resolution": 128.0}),
        (ResolutionRequest, {"resolution": "128"}),
        (ChladniRequest, {"m": 0}),
        (ChladniRequest, {"n": 21}),
        (ChladniRequest, {"frequency": float("nan")}),
        (ChladniRequest, {"frequency": float("inf")}),
        (ChladniRequest, {"frequency": -1.0}),
        (ChladniRequest, {"frequency": 20000.1}),
        (FaradayRequest, {"amplitude": -0.1}),
        (FaradayRequest, {"amplitude": 1.1}),
        (FaradayRequest, {"viscosity": -0.1}),
        (FaradayRequest, {"viscosity": 100.1}),
        (FaradayRequest, {"viscosity": float("nan")}),
        (LissajousRequest, {"freq_x": 0.0}),
        (LissajousRequest, {"freq_y": 20001.0}),
        (LissajousRequest, {"phase": float("inf")}),
        (LissajousRequest, {"phase": 1000000.1}),
        (LissajousRequest, {"n_points": 1}),
        (LissajousRequest, {"n_points": 4097}),
        (OscilloscopeRequest, {"frequencies": []}),
        (OscilloscopeRequest, {"frequencies": [1.0] * 33}),
        (OscilloscopeRequest, {"frequencies": [1.0], "amplitudes": []}),
        (OscilloscopeRequest, {"frequencies": [1.0], "amplitudes": [0.1, 0.2]}),
        (OscilloscopeRequest, {"frequencies": [1.0], "amplitudes": [1.1]}),
        (OscilloscopeRequest, {"frequencies": [1000.0], "sample_rate": 2000}),
        (OscilloscopeRequest, {"frequencies": [0.0], "duration_ms": 0.01}),
        (OscilloscopeRequest, {"frequencies": [1.0], "duration_ms": 1000.1}),
        (OscilloscopeRequest, {"frequencies": [1.0], "sample_rate": 192001}),
        (SpectrumRequest, {}),
        (SpectrumRequest, {"signal": []}),
        (SpectrumRequest, {"signal": [0.0]}),
        (SpectrumRequest, {"signal": [0.0] * 192001}),
        (SpectrumRequest, {"signal": [0.0, 32.1]}),
        (SpectrumRequest, {"signal": [0.0, float("nan")]}),
        (SpectrumRequest, {"frequencies": [1.0], "signal": [0.0, 0.0]}),
        (SpectrumRequest, {"frequencies": [1.0], "sample_rate": 2}),
        (SpectrumRequest, {"frequencies": [1.0], "unknown": "private-probe"}),
    ],
)
def test_invalid_requests_refuse_before_generation(
    model: type[BaseModel], payload: dict[str, object]
) -> None:
    """Reject structural, finite, range, source and sample-time violations."""
    with pytest.raises(ValidationError):
        model.model_validate(payload)


def test_inclusive_limits_and_phase_alias_are_valid() -> None:
    """Keep legitimate existing callers and the documented phase alias valid."""
    assert ResolutionRequest(resolution=8).resolution == 8
    assert ChladniRequest(resolution=256, m=20, n=1, frequency=20000.0).m == 20
    assert FaradayRequest(amplitude=0.0, viscosity=100.0).viscosity == 100.0
    curve = LissajousRequest.model_validate({"phase_offset": -1e6, "n_points": 4096})
    assert curve.phase == -1e6
    assert (
        OscilloscopeRequest(frequencies=[0.0], sample_rate=2, duration_ms=1000.0).sample_rate == 2
    )
    assert SpectrumRequest(signal=[-32.0, 32.0], sample_rate=192000).signal == [-32.0, 32.0]
