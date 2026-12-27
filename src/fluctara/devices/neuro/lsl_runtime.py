# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optional Lab Streaming Layer runtime
"""Load the native driver and identify its transport and clock errors in one place."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pylsl as pylsl
else:
    try:
        import pylsl as pylsl
    except ImportError, RuntimeError, OSError:
        # The package can be installed without a working native liblsl.
        pylsl = None

HAS_PYLSL = pylsl is not None

#: These errors mean that the connection itself failed.
TRANSPORT_ERRORS: tuple[type[Exception], ...] = (
    (pylsl.util.LostError, pylsl.util.InternalError, OSError) if HAS_PYLSL else (OSError,)
)
#: A timeout during a probe leaves any earlier clock measurement usable.
CLOCK_TIMEOUT_ERRORS: tuple[type[Exception], ...] = (
    (pylsl.util.TimeoutError, TimeoutError) if HAS_PYLSL else (TimeoutError,)
)
