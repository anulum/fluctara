# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public Purchase Policy Tests
"""Published purchase versions and access-window tests."""

from datetime import UTC, datetime, timedelta

from tools.public_topic_content import (
    MEDIA_LICENCE_VERSION,
    STATUTORY_RIGHTS_NOTICE_VERSION,
    TERMS_VERSION,
)

from fluctara.commerce.purchase_policy import (
    PURCHASE_ACCESS_WINDOW,
    PURCHASE_MEDIA_LICENCE_VERSION,
    PURCHASE_STATUTORY_RIGHTS_NOTICE_VERSION,
    PURCHASE_TERMS_VERSION,
    has_current_contract,
    purchase_access_ends,
)
from fluctara.contracts.purchase_access import PublicPurchaseCreate


def _request(**versions: str) -> PublicPurchaseCreate:
    return PublicPurchaseCreate(
        idempotency_key="current-contract",
        sku_id="instant-calm-audio",
        email="buyer@example.com",
        terms_version=versions.get("terms", PURCHASE_TERMS_VERSION),
        media_licence_version=versions.get("licence", PURCHASE_MEDIA_LICENCE_VERSION),
        statutory_rights_notice_version=versions.get(
            "rights", PURCHASE_STATUTORY_RIGHTS_NOTICE_VERSION
        ),
        immediate_digital_delivery_requested=True,
        statutory_rights_notice_acknowledged=True,
    )


def test_runtime_versions_equal_the_published_documents() -> None:
    assert PURCHASE_TERMS_VERSION == TERMS_VERSION
    assert PURCHASE_MEDIA_LICENCE_VERSION == MEDIA_LICENCE_VERSION
    assert PURCHASE_STATUTORY_RIGHTS_NOTICE_VERSION == STATUTORY_RIGHTS_NOTICE_VERSION


def test_current_contract_rejects_each_stale_document() -> None:
    assert has_current_contract(_request())
    assert not has_current_contract(_request(terms="older"))
    assert not has_current_contract(_request(licence="older"))
    assert not has_current_contract(_request(rights="older"))


def test_access_window_is_ninety_days_from_an_absolute_activation() -> None:
    aware = datetime(2026, 9, 4, 12, tzinfo=UTC)
    assert timedelta(days=90) == PURCHASE_ACCESS_WINDOW
    assert purchase_access_ends(aware) == aware + timedelta(days=90)
    assert purchase_access_ends(aware.replace(tzinfo=None)) == aware + timedelta(days=90)
