# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Init

"""Neural signal sources; the package exports the synthetic EEG and heart-rate device."""

from fluctara.devices.neuro.synthetic import (
    SyntheticDevice,
    SyntheticEEGConfig,
    SyntheticHRConfig,
)

__all__ = [
    "SyntheticDevice",
    "SyntheticEEGConfig",
    "SyntheticHRConfig",
]
