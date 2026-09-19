# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Samsung Health access path
"""Where Samsung Health data can be read from, and why a server cannot read it.

Samsung Health data reaches an application only through the Samsung Health Data SDK, an
Android library that runs on the phone (Android 10 / API level 29 or later). An app is
registered with Samsung by a partner request carrying its package name and its keystore
SHA-256 signature, and until that is approved the SDK works only with Samsung Health's
developer mode turned on. Samsung publishes no cloud interface a server could call on a
person's behalf. Checked 2026-09-16 at ``developer.samsung.com/health/data/overview.html``
and ``developer.samsung.com/health/data/process.html``.

Earlier versions of this client declared OAuth endpoints under ``account.samsung.com`` and
an API base of ``data.samsunghealth.com/api``, and fetched steps, sleep and heart rate from
it. That host appears in no Samsung documentation; the calls could only ever have failed,
and publishing them made the integration look closer than it is. The class stays as the
named home of the Samsung path in the device catalogue — a companion app is the way in, so
the work is a mobile app, not a server credential — and every read refuses with what the
real path requires.
"""

from __future__ import annotations

from typing import Any, NoReturn

from fluctara.devices.catalog import DeviceType
from fluctara.devices.provider_integration import (
    ProviderIntegrationUnavailable,
    catalogue_requirement,
)

ACCESS_PATH = "android_health_data_sdk"
"""The only way Samsung Health data reaches an application."""


class SamsungHealthClient:
    """Samsung Health path holder whose every read refuses.

    The class carries no endpoints and no credentials, because neither exists for a
    server: see the module description for the access path and how it is approved.
    """

    DEVICE_TYPE = DeviceType.SAMSUNG_HEALTH
    ENV_PREFIX = "SAMSUNG_HEALTH"

    @staticmethod
    def _refuse(operation: str) -> NoReturn:
        """Refuse ``operation`` with the catalogue requirement for Samsung Health."""
        raise ProviderIntegrationUnavailable(
            "samsung_health",
            operation,
            catalogue_requirement(DeviceType.SAMSUNG_HEALTH),
        )

    async def get_steps(self, date_str: str) -> dict[str, Any]:
        """Refuse a step read; ``date_str`` is accepted only to keep the call shape."""
        self._refuse(f"read steps for {date_str}")

    async def get_sleep(self, date_str: str) -> dict[str, Any]:
        """Refuse a sleep read; ``date_str`` is accepted only to keep the call shape."""
        self._refuse(f"read sleep for {date_str}")

    async def get_heart_rate(self, date_str: str) -> dict[str, Any]:
        """Refuse a heart-rate read; ``date_str`` is accepted only to keep the call shape."""
        self._refuse(f"read heart rate for {date_str}")


__all__ = ["ACCESS_PATH", "SamsungHealthClient"]
