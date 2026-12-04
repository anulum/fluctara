# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public sensory atlas builder and validator package
"""Cohesive single-responsibility builders and validators for the ``/sensory/`` atlas.

Each subsystem exposes a deterministic payload builder and fail-closed validator:

- ``lab``: interactive closed-loop simulator, cranial views, bench dossiers, rigs, and safety.
- ``layers``: five-system anatomical vector layers and live physiological dynamics bounds.
- ``insets``: three high-magnification regional anatomical zoom plates and 32-site coverage.
- ``ecosystem``: curated universal hardware manufacturer and biophysical modality directory.
"""

from __future__ import annotations

from tools.public_sensory.ecosystem import build_ecosystem_payload, validate_ecosystem_payload
from tools.public_sensory.insets import build_insets_payload, validate_insets_payload
from tools.public_sensory.lab import build_lab_payload, validate_lab_payload
from tools.public_sensory.layers import build_layers_payload, validate_layers_payload

__all__ = [
    "build_ecosystem_payload",
    "build_insets_payload",
    "build_lab_payload",
    "build_layers_payload",
    "validate_ecosystem_payload",
    "validate_insets_payload",
    "validate_lab_payload",
    "validate_layers_payload",
]
