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

from .apple_watch import (
    DeviceRegistrationRequest,
    HealthKitSyncRequest,
    PushDataRequest,
    WatchSessionRequest,
    apple_watch_router,
    connect_simulated_watch,
    get_apple_watch_status,
    get_daily_summary,
    get_devices,
    get_watch_session_state,
    push_healthkit_data,
    register_device,
    start_watch_session,
    stop_watch_session,
    sync_healthkit,
)
from .dexcom import (
    connect_dexcom,
    dexcom_router,
    disconnect_dexcom,
    get_dexcom_current,
    get_dexcom_readings,
    get_dexcom_status,
    start_dexcom_polling,
    stop_dexcom_polling,
)
from .emotibit import (
    connect_emotibit_simulated,
    disconnect_emotibit,
    discover_emotibit_devices,
    emotibit_router,
    get_emotibit_eda,
    get_emotibit_heart_rate,
    get_emotibit_ppg,
    get_emotibit_snapshot,
    get_emotibit_snapshots,
    get_emotibit_status,
    get_emotibit_stress,
    start_emotibit_streaming,
    stop_emotibit_streaming,
)
from .garmin_whoop import (
    OAuthCallbackRequest,
    WearableConnectRequest,
    connect_simulated_wearable,
    get_activity_data,
    get_auth_url,
    get_connection_status,
    get_readiness_score,
    get_recovery_data,
    get_sleep_data,
    get_strain_data,
    get_stress_data,
    get_wearable_status,
    oauth_callback,
    wearable_router,
)
from .huawei import (
    HuaweiConnectRequest,
    HuaweiOAuthCallbackRequest,
    connect_simulated_huawei,
    disconnect_huawei,
    get_huawei_activity,
    get_huawei_auth_url,
    get_huawei_connection_status,
    get_huawei_daily_summary,
    get_huawei_heart_rate,
    get_huawei_hrv,
    get_huawei_sleep,
    get_huawei_spo2,
    get_huawei_status,
    get_huawei_stress,
    get_huawei_workouts,
    huawei_oauth_callback,
    huawei_router,
)
from .terra import (
    TerraConnectRequest,
    TerraSimulatedConnectRequest,
    TerraWebhookRequest,
    connect_terra_simulated,
    disconnect_terra_user,
    generate_terra_widget,
    get_terra_activity_data,
    get_terra_body_data,
    get_terra_comprehensive_data,
    get_terra_connected_users,
    get_terra_daily_data,
    get_terra_nutrition_data,
    get_terra_providers,
    get_terra_sleep_data,
    get_terra_status,
    handle_terra_webhook,
    terra_router,
)

__all__ = [
    "DeviceRegistrationRequest",
    "HealthKitSyncRequest",
    "HuaweiConnectRequest",
    "HuaweiOAuthCallbackRequest",
    "OAuthCallbackRequest",
    "PushDataRequest",
    "TerraConnectRequest",
    "TerraSimulatedConnectRequest",
    "TerraWebhookRequest",
    "WatchSessionRequest",
    "WearableConnectRequest",
    "apple_watch_router",
    "connect_dexcom",
    "connect_emotibit_simulated",
    "connect_simulated_huawei",
    "connect_simulated_watch",
    "connect_simulated_wearable",
    "connect_terra_simulated",
    "dexcom_router",
    "disconnect_dexcom",
    "disconnect_emotibit",
    "disconnect_huawei",
    "disconnect_terra_user",
    "discover_emotibit_devices",
    "emotibit_router",
    "generate_terra_widget",
    "get_activity_data",
    "get_apple_watch_status",
    "get_auth_url",
    "get_connection_status",
    "get_daily_summary",
    "get_devices",
    "get_dexcom_current",
    "get_dexcom_readings",
    "get_dexcom_status",
    "get_emotibit_eda",
    "get_emotibit_heart_rate",
    "get_emotibit_ppg",
    "get_emotibit_snapshot",
    "get_emotibit_snapshots",
    "get_emotibit_status",
    "get_emotibit_stress",
    "get_huawei_activity",
    "get_huawei_auth_url",
    "get_huawei_connection_status",
    "get_huawei_daily_summary",
    "get_huawei_heart_rate",
    "get_huawei_hrv",
    "get_huawei_sleep",
    "get_huawei_spo2",
    "get_huawei_status",
    "get_huawei_stress",
    "get_huawei_workouts",
    "get_readiness_score",
    "get_recovery_data",
    "get_sleep_data",
    "get_strain_data",
    "get_stress_data",
    "get_terra_activity_data",
    "get_terra_body_data",
    "get_terra_comprehensive_data",
    "get_terra_connected_users",
    "get_terra_daily_data",
    "get_terra_nutrition_data",
    "get_terra_providers",
    "get_terra_sleep_data",
    "get_terra_status",
    "get_watch_session_state",
    "get_wearable_status",
    "handle_terra_webhook",
    "huawei_oauth_callback",
    "huawei_router",
    "oauth_callback",
    "push_healthkit_data",
    "register_device",
    "router",
    "start_dexcom_polling",
    "start_emotibit_streaming",
    "start_watch_session",
    "stop_dexcom_polling",
    "stop_emotibit_streaming",
    "stop_watch_session",
    "sync_healthkit",
    "terra_router",
    "wearable_router",
]

router = APIRouter()
"""Every wearable compatibility route, one provider module after another in a fixed order."""

router.include_router(wearable_router)
router.include_router(terra_router)
router.include_router(apple_watch_router)
router.include_router(huawei_router)
router.include_router(emotibit_router)
router.include_router(dexcom_router)
