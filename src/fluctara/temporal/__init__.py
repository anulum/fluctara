# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Init

"""Time series segmentation and temporal pattern analysis."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara.temporal.analyzer import TemporalAnalyzer

__all__ = ["TemporalAnalyzer"]


def __getattr__(name: str) -> Any:
    if name == "TemporalAnalyzer":
        from fluctara.temporal.analyzer import TemporalAnalyzer

        return TemporalAnalyzer
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
