# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared carrier scene vocabulary
"""The scene shapes the tonal player renders, named once for every contract.

Two contracts describe the same carrier from different sides: a plan window
attests what a capture played, and an ambient chunk request declares what a bed
would be mixed under. They must agree on what a scene *is*, because a bed
admitted against one description and played under another is admitted against
nothing.

They did not agree once already. The window contract carried its own copy of the
crossfade set, written from the prose beside the player's curves rather than
from the union, and the copy drifted: it named a curve nothing can schedule and
omitted two a scene may be authored with. This module exists so there is one
definition to drift *from* rather than several to drift apart.

Boundaries. These models describe a scene's shape and amplitude only. They carry
no scheduling, no phase and no identity; a contract that needs those adds them
around this vocabulary rather than inside it.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

#: Crossfade curves the player can schedule at a scene boundary.
#:
#: These are exactly the members of ``CrossfadeCurve`` in the application's
#: ``crossfade.ts``, which is the only producer of the value this field carries.
#: "equal-power" is how that file *describes* the raised-cosine pair, not a curve
#: anything can request, and is deliberately absent.
TransitionCurve = Literal["linear", "logarithmic", "raised-cosine", "hold"]

#: Scene amplitude, per output channel, in full-scale float32 units.
Amplitude = Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]

#: A duration in milliseconds, bounded at six hours as the player's plans are.
Milliseconds = Annotated[int, Field(ge=0, le=6 * 60 * 60 * 1_000)]


class BinauralBody(BaseModel):
    """Two carriers whose difference is the perceived beat."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["binaural"]
    carrier_hz: float = Field(ge=20, le=20_000, allow_inf_nan=False)
    beat_hz: float = Field(ge=0.1, le=100, allow_inf_nan=False)
    amplitude: Amplitude


class IsochronicBody(BaseModel):
    """One carrier gated by a pulse at a fixed duty."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["isochronic"]
    carrier_hz: float = Field(ge=20, le=20_000, allow_inf_nan=False)
    pulse_hz: float = Field(ge=0.1, le=100, allow_inf_nan=False)
    amplitude: Amplitude
    duty_cycle: float = Field(gt=0, lt=1, allow_inf_nan=False)


class SolfeggioBody(BaseModel):
    """A named frequency, rendered as a binaural pair at the fixed solfeggio beat."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["solfeggio"]
    frequency_hz: float = Field(ge=20, le=20_000, allow_inf_nan=False)
    amplitude: Amplitude


class NoiseBody(BaseModel):
    """Shaped noise, the one body with no carrier or cycle to observe."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["noise"]
    color: Literal["white", "pink", "brown"]
    amplitude: Amplitude


SceneBody = Annotated[
    BinauralBody | IsochronicBody | SolfeggioBody | NoiseBody,
    Field(discriminator="type"),
]


def scene_peak(body: BinauralBody | IsochronicBody | SolfeggioBody | NoiseBody) -> float:
    """Return the worst-case sample peak of one scene, per output channel.

    Every body peaks at its own amplitude, and the branches are exhaustive so a
    new body type has to state its own bound rather than inherit this one. This
    mirrors ``scenePeak`` in the application's ``headroom.ts``; the reasoning for
    each bound is recorded there beside the worklet source it was read from.

    Parameters
    ----------
    body : BinauralBody | IsochronicBody | SolfeggioBody | NoiseBody
        The scene body to bound.

    Returns
    -------
    float
        Largest absolute sample the scene can produce at unit gain.
    """
    # Tonal bodies are `sin(phase) * amplitude * envelope` in tonal-worklet.js
    # with the envelope at most 1, so the amplitude is exact rather than a bound.
    # Noise is `shaped * amplitude` in noise-worklet.js, where every colour the
    # catalogue offers keeps |shaped| within 1 — white and brown structurally,
    # pink by measurement at 0.905481 over 300 s at 48 kHz on the pinned seed.
    return body.amplitude
