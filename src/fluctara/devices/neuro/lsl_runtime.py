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

from fluctara.config import local_hardware_transports_enabled
from fluctara.devices.errors import LocalHardwareRuntimeRequiredError
from fluctara.devices.extras import INSTALL_DEVICE_PACKAGES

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


def require_local_lsl() -> None:
    """Check access to the native driver before discovery or synthetic publication.

    Raises
    ------
    LocalHardwareRuntimeRequiredError
        This process cannot open local hardware transports.
    RuntimeError
        The LSL package or its native library is unavailable.
    """
    if not local_hardware_transports_enabled():
        raise LocalHardwareRuntimeRequiredError()
    if not HAS_PYLSL:
        raise RuntimeError(f"pylsl not installed. {INSTALL_DEVICE_PACKAGES}")
