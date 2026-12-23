# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test account clocks
"""Exercise account preferences with the running clock and real user store."""

from uuid import uuid4

from fluctara.platform.user_store_provider import get_user_store


def create_clock_account() -> str:
    """Create a distinct account in the configured test store."""
    return get_user_store().create_user(f"{uuid4().hex}@example.test", "Clock", "secret123").id


def set_local_hour(owner: str, utc_hour: int, target: int) -> None:
    """Choose a fixed offset for the sample hour. IANA Etc/GMT signs are reversed."""
    offset = (target - utc_hour + 12) % 24 - 12
    get_user_store().update_preferences(owner, {"time_zone": f"Etc/GMT{-offset:+d}"})
