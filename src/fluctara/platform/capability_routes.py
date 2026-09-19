# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Explicit current-operation policy bindings
"""Bind only audited operation routes; unmapped legacy paths retain their owners."""

from types import MappingProxyType

OPERATION_ROUTES = MappingProxyType(
    {
        ("POST", "/api/v1/membership/listening/admissions"): "listening.local.start",
        ("POST", "/api/v1/stream/activate"): "listening.stream.start",
        ("POST", "/api/v1/audio/binaural"): "studio.generator.render",
        ("POST", "/api/v1/audio/isochronic"): "studio.generator.render",
        ("POST", "/api/v1/audio/noise"): "studio.generator.render",
        ("POST", "/api/v1/audio/chaos"): "studio.generator.render",
        ("POST", "/api/v1/audio/binaural/chaos"): "studio.generator.render",
        ("POST", "/api/v1/audio/isochronic/chaos"): "studio.generator.render",
    }
)
