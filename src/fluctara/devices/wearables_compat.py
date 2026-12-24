# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility
"""The wearables compatibility service: one bridge per provider and answers across them.

Each provider's records, state and operations live in its own module under
:mod:`fluctara.devices.wearables_compat_bridges`. :class:`WearablesCompatibilityService`
holds one bridge of each and answers what spans them: privacy rights requests and the
withdrawal of the biometric choice. The process-wide instance is created on first use.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from threading import Lock
from typing import TYPE_CHECKING, Any

from fluctara.devices.wearables_compat_bridges.apple_watch import (
    AppleWatchBridge,
    AppleWatchDeviceRecord,
    AppleWatchSessionRecord,
)
from fluctara.devices.wearables_compat_bridges.common import SubjectStateHolder
from fluctara.devices.wearables_compat_bridges.dexcom import DexcomBridge
from fluctara.devices.wearables_compat_bridges.emotibit import (
    EmotiBitBridge,
    EmotiBitRecord,
)
from fluctara.devices.wearables_compat_bridges.garmin_whoop import (
    GarminWhoopBridge,
    WearableConnectionRecord,
)
from fluctara.devices.wearables_compat_bridges.huawei import (
    HuaweiBridge,
    HuaweiConnectionRecord,
)
from fluctara.devices.wearables_compat_bridges.terra import (
    TERRA_DATA_TYPES,
    TERRA_PROVIDER_CATEGORIES,
    TERRA_SIGNATURE_TOLERANCE_S,
    TERRA_SUPPORTED_PROVIDERS,
    TerraBridge,
    TerraUserRecord,
    WebhookConfigurationError,
    WebhookDeliveryInProgress,
    _retain_nothing,
    reset_terra_replay_cache,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

__all__ = [
    "AppleWatchDeviceRecord",
    "AppleWatchSessionRecord",
    "EmotiBitRecord",
    "HuaweiConnectionRecord",
    "TERRA_DATA_TYPES",
    "TERRA_PROVIDER_CATEGORIES",
    "TERRA_SIGNATURE_TOLERANCE_S",
    "TERRA_SUPPORTED_PROVIDERS",
    "TerraUserRecord",
    "WearableConnectionRecord",
    "WearablesCompatibilityService",
    "WebhookConfigurationError",
    "WebhookDeliveryInProgress",
    "forget_wearable_readings",
    "get_wearables_compat_service",
    "reset_terra_replay_cache",
]


class WearablesCompatibilityService:
    """The retained wearable compatibility routes' service: one bridge per provider."""

    def __init__(self) -> None:
        """Start with no devices, connections, sessions or retained webhooks."""
        self.dexcom = DexcomBridge()
        """The Dexcom Share bridge; it refuses every data access."""
        self.emotibit = EmotiBitBridge()
        """The EmotiBit bridge: one simulated device per account."""
        self.huawei = HuaweiBridge()
        """The Huawei Health bridge: one simulated connection per account."""
        self.garmin_whoop = GarminWhoopBridge()
        """The Garmin and WHOOP bridge: simulated connections per account and provider."""
        self.apple_watch = AppleWatchBridge()
        """The Apple Watch bridge: watches, sessions and pushed HealthKit samples."""
        self.terra = TerraBridge()
        """The Terra bridge: simulated connections and signed, retained webhooks."""

    def rights_process(
        self,
        operation: str,
        subject_id: str,
        job_id: str,
    ) -> dict[str, Any]:
        """Export owned sensor data or revoke process-local device state.

        Known measurements and connection metadata are included for access and
        portability, while clients, adapters, tokens, secrets and callback URLs
        never cross this boundary. Each provider answers for its own state; this
        method only combines their answers, in a fixed provider order.
        """
        del job_id
        holders = self._rights_holders()
        summaries = [holder.subject_summary(subject_id) for holder in holders]
        counts = {name: count for summary in summaries for name, count in summary.counts.items()}
        record_count = sum(counts.values())

        if operation in {"access", "portability"}:
            providers: set[str] = set()
            for summary in summaries:
                providers.update(summary.providers)
            artifact: dict[str, Any] = {"providers": sorted(providers), "counts": counts}
            for holder in holders:
                artifact.update(holder.export_subject(subject_id))
            return {
                "status": "completed",
                "action_code": "device.data_exported",
                "record_count": record_count,
                "artifact": artifact,
            }

        if operation in {"erasure", "withdrawal", "restriction", "objection"}:
            provider_reconciliation_required = any(
                summary.reconciliation_required for summary in summaries
            )
            for holder in holders:
                holder.purge_subject(subject_id)
            return {
                "status": "delayed"
                if provider_reconciliation_required
                else ("completed" if record_count else "not_applicable"),
                "action_code": "device.local_purge_provider_reconciliation_required"
                if provider_reconciliation_required
                else (
                    "device.local_credentials_purged" if record_count else "device.no_subject_state"
                ),
                "record_count": record_count,
                "next_review_at": "provider_contract_or_token_expiry"
                if provider_reconciliation_required
                else None,
            }

        return {
            "status": "not_applicable",
            "action_code": "device.operation_not_supported",
            "record_count": record_count,
        }

    def _rights_holders(self) -> tuple[SubjectStateHolder, ...]:
        """Return the bridges that hold subject state, in the order their fields appear."""
        return (self.apple_watch, self.garmin_whoop, self.huawei, self.emotibit, self.terra)

    def forget_biometric(self, user_id: str) -> int:
        """Drop ``user_id``'s readings; returns how many samples, sessions and events went.

        Removes the HealthKit samples the companion app pushed, the watch sessions with the
        heart rates and RR intervals fed into them, and the Terra webhook events retained for
        the account's Terra connections. Registered watches and provider connections stay:
        they are connected-device records, not readings. Simulated providers generate their
        values from a seed and hold none of a person's.
        """
        return self.apple_watch.forget_readings(user_id) + self.terra.forget_readings(user_id)

    # Pre-split method names. Each delegates to its provider bridge unchanged, so code
    # written against the single service keeps working; new code calls the bridge.

    def apple_status(self, user_id: str | None = None) -> dict[str, Any]:
        """Pre-split alias of :meth:`AppleWatchBridge.status`."""
        return self.apple_watch.status(user_id)

    def apple_register_device(self, user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Pre-split alias of :meth:`AppleWatchBridge.register_device`."""
        return self.apple_watch.register_device(user_id, payload)

    def apple_connect_simulated(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`AppleWatchBridge.connect_simulated`."""
        return self.apple_watch.connect_simulated(user_id)

    def apple_get_devices(self, user_id: str) -> list[dict[str, Any]]:
        """Pre-split alias of :meth:`AppleWatchBridge.get_devices`."""
        return self.apple_watch.get_devices(user_id)

    def apple_start_session(
        self, user_id: str, device_id: str, workout_type: str
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`AppleWatchBridge.start_session`."""
        return self.apple_watch.start_session(user_id, device_id, workout_type)

    def apple_stop_session(self, user_id: str, session_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`AppleWatchBridge.stop_session`."""
        return self.apple_watch.stop_session(user_id, session_id)

    def apple_get_session_state(self, user_id: str, session_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`AppleWatchBridge.get_session_state`."""
        return self.apple_watch.get_session_state(user_id, session_id)

    def apple_sync_healthkit(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`AppleWatchBridge.sync_healthkit`."""
        return self.apple_watch.sync_healthkit(user_id, days_back)

    def apple_push_data(
        self, user_id: str, data_type: str, samples: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`AppleWatchBridge.push_data`."""
        return self.apple_watch.push_data(user_id, data_type, samples)

    def apple_daily_summary(self, user_id: str, day: date) -> dict[str, Any]:
        """Pre-split alias of :meth:`AppleWatchBridge.daily_summary`."""
        return self.apple_watch.daily_summary(user_id, day)

    def wearable_status(self, user_id: str | None = None) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.status`."""
        return self.garmin_whoop.status(user_id)

    def wearable_connect_simulated(self, user_id: str, provider: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.connect_simulated`."""
        return self.garmin_whoop.connect_simulated(user_id, provider)

    def wearable_auth_url(self, user_id: str, provider: str, redirect_uri: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.auth_url`."""
        return self.garmin_whoop.auth_url(user_id, provider, redirect_uri)

    def wearable_complete_auth(
        self, user_id: str, provider: str, code: str, redirect_uri: str, state: str
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.complete_auth`."""
        return self.garmin_whoop.complete_auth(user_id, provider, code, redirect_uri, state)

    def wearable_connection_status(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.connection_status`."""
        return self.garmin_whoop.connection_status(user_id)

    def wearable_stress(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.stress`."""
        return self.garmin_whoop.stress(user_id, days_back)

    def wearable_recovery(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.recovery`."""
        return self.garmin_whoop.recovery(user_id, days_back)

    def wearable_sleep(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.sleep`."""
        return self.garmin_whoop.sleep(user_id, days_back)

    def wearable_activity(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.activity`."""
        return self.garmin_whoop.activity(user_id, days_back)

    def wearable_strain(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.strain`."""
        return self.garmin_whoop.strain(user_id, days_back)

    def wearable_readiness(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`GarminWhoopBridge.readiness`."""
        return self.garmin_whoop.readiness(user_id)

    def huawei_status(self) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.status`."""
        return self.huawei.status()

    def huawei_connect_simulated(self, user_id: str, device_type: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.connect_simulated`."""
        return self.huawei.connect_simulated(user_id, device_type)

    def huawei_connection_status(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.connection_status`."""
        return self.huawei.connection_status(user_id)

    def huawei_disconnect(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.disconnect`."""
        return self.huawei.disconnect(user_id)

    def huawei_auth_url(self, user_id: str, redirect_uri: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.auth_url`."""
        return self.huawei.auth_url(user_id, redirect_uri)

    def huawei_complete_auth(
        self, user_id: str, code: str, redirect_uri: str, state: str
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.complete_auth`."""
        return self.huawei.complete_auth(user_id, code, redirect_uri, state)

    def huawei_heart_rate(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.heart_rate`."""
        return self.huawei.heart_rate(user_id, days_back)

    def huawei_hrv(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.hrv`."""
        return self.huawei.hrv(user_id, days_back)

    def huawei_stress(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.stress`."""
        return self.huawei.stress(user_id, days_back)

    def huawei_spo2(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.spo2`."""
        return self.huawei.spo2(user_id, days_back)

    def huawei_sleep(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.sleep`."""
        return self.huawei.sleep(user_id, days_back)

    def huawei_activity(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.activity`."""
        return self.huawei.activity(user_id, days_back)

    def huawei_workouts(self, user_id: str, days_back: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.workouts`."""
        return self.huawei.workouts(user_id, days_back)

    def huawei_daily_summary(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`HuaweiBridge.daily_summary`."""
        return self.huawei.daily_summary(user_id)

    def emotibit_status(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.status`."""
        return self.emotibit.status(user_id)

    async def emotibit_discover(self) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.discover`."""
        return await self.emotibit.discover()

    def emotibit_connect_simulated(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.connect_simulated`."""
        return self.emotibit.connect_simulated(user_id)

    def emotibit_disconnect(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.disconnect`."""
        return self.emotibit.disconnect(user_id)

    def emotibit_start_streaming(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.start_streaming`."""
        return self.emotibit.start_streaming(user_id)

    def emotibit_stop_streaming(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.stop_streaming`."""
        return self.emotibit.stop_streaming(user_id)

    def emotibit_snapshot(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.snapshot`."""
        return self.emotibit.snapshot(user_id)

    def emotibit_snapshots(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.snapshots`."""
        return self.emotibit.snapshots(user_id, minutes)

    def emotibit_ppg(self, user_id: str, seconds: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.ppg`."""
        return self.emotibit.ppg(user_id, seconds)

    def emotibit_eda(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.eda`."""
        return self.emotibit.eda(user_id, minutes)

    def emotibit_heart_rate(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.heart_rate`."""
        return self.emotibit.heart_rate(user_id, minutes)

    def emotibit_stress(self, user_id: str, minutes: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`EmotiBitBridge.stress`."""
        return self.emotibit.stress(user_id, minutes)

    def dexcom_status(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`DexcomBridge.status`."""
        return self.dexcom.status(user_id)

    def dexcom_connect(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`DexcomBridge.connect`."""
        return self.dexcom.connect(user_id)

    def dexcom_disconnect(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`DexcomBridge.disconnect`."""
        return self.dexcom.disconnect(user_id)

    def dexcom_current(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`DexcomBridge.current`."""
        return self.dexcom.current(user_id)

    def dexcom_readings(self, user_id: str, hours: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`DexcomBridge.readings`."""
        return self.dexcom.readings(user_id, hours)

    def dexcom_start_polling(self, user_id: str, interval: int) -> dict[str, Any]:
        """Pre-split alias of :meth:`DexcomBridge.start_polling`."""
        return self.dexcom.start_polling(user_id, interval)

    def dexcom_stop_polling(self, user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`DexcomBridge.stop_polling`."""
        return self.dexcom.stop_polling(user_id)

    def terra_status(self, user_id: str | None = None) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.status`."""
        return self.terra.status(user_id)

    def terra_providers(self) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.providers`."""
        return self.terra.providers()

    def terra_generate_widget(
        self,
        user_id: str,
        providers: list[str] | None,
        success_url: str | None,
        failure_url: str | None,
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.generate_widget`."""
        return self.terra.generate_widget(user_id, providers, success_url, failure_url)

    def terra_connect_simulated(self, user_id: str, provider: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.connect_simulated`."""
        return self.terra.connect_simulated(user_id, provider)

    def terra_users(self, caller_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.users`."""
        return self.terra.users(caller_id)

    def terra_disconnect_user(self, caller_id: str, terra_user_id: str) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.disconnect_user`."""
        return self.terra.disconnect_user(caller_id, terra_user_id)

    def terra_sleep(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.sleep`."""
        return self.terra.sleep(caller_id, user_id, start_date, end_date)

    def terra_daily(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.daily`."""
        return self.terra.daily(caller_id, user_id, start_date, end_date)

    def terra_activity(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.activity`."""
        return self.terra.activity(caller_id, user_id, start_date, end_date)

    def terra_body(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.body_data`."""
        return self.terra.body_data(caller_id, user_id, start_date, end_date)

    def terra_nutrition(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.nutrition`."""
        return self.terra.nutrition(caller_id, user_id, start_date, end_date)

    def terra_comprehensive(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.comprehensive`."""
        return self.terra.comprehensive(caller_id, user_id, start_date, end_date)

    def terra_process_webhook(
        self,
        payload: str,
        signature: str,
        *,
        may_retain: Callable[[str], bool] = _retain_nothing,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Pre-split alias of :meth:`TerraBridge.process_webhook`."""
        return self.terra.process_webhook(payload, signature, may_retain=may_retain, now=now)


_service: WearablesCompatibilityService | None = None
_service_lock = Lock()


def get_wearables_compat_service() -> WearablesCompatibilityService:
    """Return the process-wide compatibility service."""
    global _service
    with _service_lock:
        if _service is None:
            _service = WearablesCompatibilityService()
        return _service


def forget_wearable_readings(user_id: str, db: Session) -> int:
    """Drop the wearable readings this process holds for ``user_id``; returns how many went.

    They live in process memory, so ``db`` is not needed, and the service is not created when
    it was never used.
    """
    del db
    if _service is None:
        return 0
    return _service.forget_biometric(user_id)
