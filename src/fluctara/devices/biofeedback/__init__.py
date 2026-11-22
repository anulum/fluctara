# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Init

"""Biofeedback devices: heart-rate adapters and payload normalisers."""

from fluctara.devices.biofeedback.apollo_neuro import ApolloNeuroAdapter
from fluctara.devices.biofeedback.emotibit import EmotiBitAdapter
from fluctara.devices.biofeedback.heartmath import HeartMathAdapter
from fluctara.devices.biofeedback.lief import LiefAdapter
from fluctara.devices.biofeedback.spire import SpireAdapter

__all__ = [
    "ApolloNeuroAdapter",
    "EmotiBitAdapter",
    "HeartMathAdapter",
    "LiefAdapter",
    "SpireAdapter",
]
