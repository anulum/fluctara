# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio generator request schemas
"""Validate saved settings without admitting or executing an audio render."""

from fluctara.api.v1.audio_catalogue import generator_request_models
from fluctara.contracts.studio_project import StudioSettings


def normalize_studio_settings(settings: StudioSettings) -> StudioSettings:
    """Retain effective defaults and reject unknown fields or invalid render parameters.

    Parameters
    ----------
    settings : StudioSettings
        Studio configuration for the render.

    Returns
    -------
    StudioSettings
        A new validated value using the selected renderer's current request model.
        Schema validation does not qualify native runtime or grant source access.

    Raises
    ------
    ValueError
        The generator settings contain unsupported parameters.
    """
    model = generator_request_models()[settings.generator]
    unknown = settings.parameters.keys() - model.model_fields.keys()
    if unknown:
        raise ValueError("unknown generator parameters: " + ", ".join(sorted(unknown)))
    effective = model.model_validate(settings.parameters, strict=True)
    return StudioSettings.model_validate(
        {
            "generator_schema": settings.generator_schema,
            "generator": settings.generator,
            "parameters": effective.model_dump(mode="json", exclude_none=True),
        }
    )
