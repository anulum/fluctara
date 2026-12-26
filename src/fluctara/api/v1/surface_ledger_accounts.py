# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account API registration records
"""Classified account and commerce registrations and their retained consumer contracts.

Disposition records are construction/consumer decisions, not evidence that a
capability is wired, medically validated or deployed. Route order remains in
:mod:`fluctara.api.v1.registry`; unconsumed operations inside IN_APP records
retain their own completion and qualification requirements.
"""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceConsumer as _C
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D

ACCOUNT_REGISTRATION_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.api.v1.auth",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.auth_passkeys",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.auth_email_change",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.catalogue",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
        frozenset(),
        (
            "The app loads public anatomy packs. The remaining catalogue work is separate. "
            "Integrate the actual read-only programme/product/collection "
            "projection with the library/catalogue workflow. Preserve exact "
            "version/hash/locale/currency and configured owner; public offer "
            "content and publication remain separately authorised."
        ),
    ),
    _R(
        "fluctara.api.v1.orders",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.order_checkout",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.FINISH_THEN_PORT,
        frozenset({_C.OPERATOR, _C.PAYMENT_PROVIDER}),
        (
            "Keep Polar fulfilment webhooks and operator recovery server-side "
            "while completing caller checkout/session readback in the purchase "
            "journey. Preserve provider/operator consumers and existing "
            "commerce gates; a local request is not paid delivery."
        ),
    ),
    _R(
        "fluctara.api.v1.order_delivery",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.purchase_access",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.SERVER_ONLY,
        frozenset({_C.WEBSITE}),
        (
            "Guest checkout posted by the website's programme pages, with "
            "access sessions and bounded download tickets for purchases made "
            "there."
        ),
    ),
    _R(
        "fluctara.api.v1.purchase_pages",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.SERVER_ONLY,
        frozenset({_C.WEBSITE}),
        (
            "No-account HTML journey for purchased downloads; the website "
            "links to purchase recovery. Emailed access links point at the "
            "website, not at these pages."
        ),
    ),
    _R(
        "fluctara.api.v1.withdrawal_pages",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
        frozenset({_C.WEBSITE}),
        (
            "Form by which a consumer withdraws from a contract without an "
            "account; the footer of every website page and the app's membership "
            "page link to it."
        ),
    ),
    _R(
        "fluctara.api.v1.grant_authority",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.SERVER_ONLY,
        frozenset({_C.OPERATOR}),
        (
            "Operator-only preview, idempotent mutation and readback of "
            "verified account-bound product grants; no operator-role authority "
            "is conferred."
        ),
    ),
    _R(
        "fluctara.api.v1.privacy",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.privacy_sovereignty",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.membership",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.mail",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.onboarding",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.profileio",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Import stores into the caller's portable profile (PUR-PERSONALISE; "
            "PUR-BIOMETRIC for a biometric_baseline section) and GET export / "
            "DELETE read and remove it (since 2026-11-24). Converge the portable "
            "profile with the account's personalisation, body and context "
            "profiles, and give it an app screen; no app screen calls it yet."
        ),
    ),
    _R(
        "fluctara.api.v1.billing",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.profilesexport",
        "router",
        _A.ACCOUNT_AND_COMMERCE,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "The plural alias of fluctara.api.v1.profileio with the same stored "
            "portable profile contract (since 2026-11-24). Converge it with the "
            "canonical caller preference workflow and retire the alias once an "
            "app screen uses the singular path."
        ),
    ),
)
"""Complete account and commerce registration classification."""
