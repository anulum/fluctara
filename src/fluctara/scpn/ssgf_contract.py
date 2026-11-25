# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SSGF transport parameter contract
"""Bound actual compiled geometry work and author stable public refusals."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

SSGF_LAYERS = 16
MAX_MICRO_STEPS = 100
MAX_OUTER_STEPS = 100
MAX_SESSION_STEPS = 200
MAX_SEED = (1 << 64) - 1

RefusalCode = Literal["invalid_init", "invalid_step", "session_limit"]
_REFUSALS: dict[RefusalCode, str] = {
    "invalid_init": "Invalid SSGF initialisation parameters; use the documented 16-layer bounds.",
    "invalid_step": "SSGF outer steps must be an integer from 1 to 100.",
    "session_limit": "SSGF session limit reached; initialise or reset before further steps.",
}


class SSGFRefusal(ValueError):
    """An authored parameter or session refusal with a fixed public message."""

    def __init__(self, code: RefusalCode) -> None:
        """Select a documented refusal without incorporating client input."""
        self.code = code
        self.message = _REFUSALS[code]
        super().__init__(self.message)


class SSGFUnavailable(RuntimeError):
    """The real compiled engine is absent; no reference engine is substituted."""

    def __init__(self) -> None:
        """Describe availability without exposing build paths or exception text."""
        super().__init__("SSGF compiled engine is unavailable.")


class SSGFInitParameters(BaseModel):
    """Finite canonical initialisation, with bounded Euler-Maruyama micro work."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    n: int = Field(SSGF_LAYERS, ge=SSGF_LAYERS, le=SSGF_LAYERS)
    lr_z: float = Field(0.01, ge=0.0, le=1.0)
    n_micro: int = Field(10, ge=1, le=MAX_MICRO_STEPS)
    noise_amp: float = Field(0.02, ge=0.0, le=1.0)
    pgbo_enabled: bool = True
    seed: int = Field(42, ge=0, le=MAX_SEED)
    apply_l16_weights: bool = False


class SSGFStepParameters(BaseModel):
    """Positive, bounded outer-cycle work for one request."""

    model_config = ConfigDict(strict=True, extra="forbid")
    n_outer: int = Field(1, ge=1, le=MAX_OUTER_STEPS)


class SSGFInitCommand(SSGFInitParameters):
    """Initialise the engine owned by the current WebSocket connection."""

    action: Literal["init"]


class SSGFStepCommand(SSGFStepParameters):
    """Advance only the current WebSocket's already initialised engine."""

    action: Literal["step"]


class SSGFSimpleCommand(BaseModel):
    """Read audio intent, active L16 weights, or discard the current connection's engine."""

    model_config = ConfigDict(strict=True, extra="forbid")
    action: Literal["audio", "reset", "weights"]


SSGFCommand = Annotated[
    SSGFInitCommand | SSGFStepCommand | SSGFSimpleCommand, Field(discriminator="action")
]
SSGF_COMMAND = TypeAdapter[SSGFCommand](SSGFCommand)
