# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara.temporal.engine import TemporalEngine

__all__ = ["TemporalEngine"]


def __getattr__(name: str) -> Any:
    if name == "TemporalEngine":
        from fluctara.temporal.engine import TemporalEngine

        return TemporalEngine
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
