# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio generator request schemas
"""Expose request constraints without claiming renderer or device qualification."""

from typing import Any

from pydantic import BaseModel


def generator_request_models() -> dict[str, type[BaseModel]]:
    """Resolve the actual Studio render models shared by schema and saved settings."""
    from fluctara.api.v1.audio import (
        BinauralChaosRequest,
        BinauralRequest,
        ChaosRequest,
        IsochronicChaosRequest,
        IsochronicRequest,
        NoiseRequest,
    )

    return {
        "binaural": BinauralRequest,
        "isochronic": IsochronicRequest,
        "noise": NoiseRequest,
        "chaos": ChaosRequest,
        "binaural/chaos": BinauralChaosRequest,
        "isochronic/chaos": IsochronicChaosRequest,
    }


def generator_catalogue() -> dict[str, Any]:
    """Read schemas from the six request models currently exposed by Studio.

    Returns
    -------
    dict of str to Any
        Versioned JSON Schema properties with canonical bounds, units encoded
        in parameter names, defaults and numeric types. This does not authorise
        generation or promise that a native runtime is available.
    """
    models = generator_request_models()
    return {
        "schema_version": "audio-generators.v1",
        "generators": {name: model.model_json_schema() for name, model in models.items()},
    }
