# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility
"""Standalone-compatible wearable bridge routes.

Authorisation (lead first): the owner of every wearable connection, watch
session, CGM link, EmotiBit device and Terra connection is taken only from the
bearer token. A device / session / connection is confined to the caller who
created it — a foreign or unknown id is refused as if it were missing so ids
cannot be probed across accounts.

The Terra ``user_id`` on the ``/api/v2/terra/data/*`` and
``/api/v2/terra/users/{terra_user_id}`` routes is the Terra-platform user
identifier returned by a connect call — a cross-reference into the provider's
namespace, not the caller's Fluctara identity — so it stays a path/query
parameter, but the route now confirms the caller owns that Terra connection (its
``reference_id`` matches the bearer-token subject) before returning any data or
disconnecting it. ``/api/v2/terra/users`` lists only the caller's own
connections. The Terra webhook is a signature-verified machine-to-machine
callback from Terra, so it carries no bearer subject; the ``reference_id`` it
records is the connection's owner for these checks.

Heart rates and RR intervals are biometric: pushing HealthKit samples and starting a
watch session need the explicit ``PUR-BIOMETRIC`` choice and otherwise answer 403
``privacy_choice_required``. A Terra webhook is retained only when the owning account
has made that choice. Withdrawing it drops the account's pushed samples, watch sessions
and retained Terra events
(:func:`fluctara.devices.wearables_compat.forget_wearable_readings`).

Each provider's routes live in their own module of this package. Each module calls its
provider's bridge on :class:`fluctara.devices.wearables_compat.WearablesCompatibilityService`.
"""

from __future__ import annotations

from fastapi import APIRouter

from .apple_watch import apple_watch_router
from .dexcom import dexcom_router
from .emotibit import emotibit_router
from .garmin_whoop import wearable_router
from .huawei import huawei_router
from .terra import terra_router

router = APIRouter()
"""Every wearable compatibility route, one provider module after another in a fixed order."""

router.include_router(wearable_router)
router.include_router(terra_router)
router.include_router(apple_watch_router)
router.include_router(huawei_router)
router.include_router(emotibit_router)
router.include_router(dexcom_router)
