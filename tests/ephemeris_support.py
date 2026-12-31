# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A JPL file named in the settings of a test
"""Name a JPL file in the environment of the server and restore the settings afterwards."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fluctara.cosmic import ephemeris as eph

KERNELS = Path(__file__).resolve().parent / "fixtures" / "ephemeris"
DE421 = KERNELS / "de421_2025-12-15_2026-04-15.bsp"
DE440S = KERNELS / "de440s_2025-12-15_2026-04-15.bsp"

_NAMES = (
    eph.EPHEMERIS_PATH_ENV,
    eph.EPHEMERIS_SHA256_ENV,
    eph.EPHEMERIS_CACHE_ENV,
    eph.EPHEMERIS_DOWNLOAD_ENV,
)


@contextmanager
def ephemeris_settings(**settings: str) -> Iterator[None]:
    """Run with exactly these settings of the JPL file, read again on the first request."""
    before = {name: os.environ.pop(name, None) for name in _NAMES}
    os.environ.update(settings)
    eph.spk_ephemeris.cache_clear()
    try:
        yield
    finally:
        for name, value in before.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value
        eph.spk_ephemeris.cache_clear()
