# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded personal experiment infrastructure
"""Frozen N-of-1 self-tracking protocols and descriptive analysis."""

from fluctara.experiments.analysis import analyse_study, calibrate_type_i_error
from fluctara.experiments.assignment import build_protocol

__all__ = ["analyse_study", "build_protocol", "calibrate_type_i_error"]
