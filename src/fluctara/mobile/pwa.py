# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account-scoped PWA registrations
"""Bind stable client identifiers to server-owned mobile records."""

from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
from json import dumps

from fluctara.mobile.suite import _PLATFORM_CAPS, DeviceRegistration, MobilePlatform, MobileSuite


class PwaDevices(MobileSuite):
    """Write through the native mobile store so both APIs see the same devices."""

    def register_client(
        self, owner: str, platform: MobilePlatform, client_id: str, token: str | None
    ) -> str:
        """Replace a registration's token atomically while retaining its original creation time."""
        identity = dumps([owner, platform.value, client_id], separators=(",", ":"))
        key = "pwa_" + sha256(identity.encode()).hexdigest()
        now = datetime.now(UTC).isoformat()

        device = DeviceRegistration(
            device_id=key,
            user_id=owner,
            platform=platform.value,
            push_token=token or "",
            app_version="unknown",
            os_version="unknown",
            device_model="unknown",
            registered_at=now,
            last_active=now,
            capabilities=list(_PLATFORM_CAPS[platform.value]),
        )
        self._store_if_absent("device", key, asdict(device), user_id=owner)
        self.update_push_token(key, token or "", owner=owner)
        return key
