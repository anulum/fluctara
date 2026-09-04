# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public Purchase Policy
"""Version and time boundaries for passwordless public purchases."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fluctara.contracts.purchase_access import PublicPurchaseCreate

PURCHASE_TERMS_VERSION = "2026-09-04"
PURCHASE_MEDIA_LICENCE_VERSION = "2026-08-29"
PURCHASE_STATUTORY_RIGHTS_NOTICE_VERSION = "2026-09-04"
PURCHASE_ACCESS_WINDOW = timedelta(days=90)


def has_current_contract(request: PublicPurchaseCreate) -> bool:
    """Return whether a checkout acknowledges every currently published notice."""

    return (
        request.terms_version == PURCHASE_TERMS_VERSION
        and request.media_licence_version == PURCHASE_MEDIA_LICENCE_VERSION
        and request.statutory_rights_notice_version == PURCHASE_STATUTORY_RIGHTS_NOTICE_VERSION
    )


def purchase_access_ends(activated_at: datetime) -> datetime:
    """Return the absolute end of the published ninety-day access window."""

    absolute = activated_at.replace(tzinfo=UTC) if activated_at.tzinfo is None else activated_at
    return absolute.astimezone(UTC) + PURCHASE_ACCESS_WINDOW
