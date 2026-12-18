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

from typing import TYPE_CHECKING, Any

from fluctara.devices.wearables_compat_bridges.apple_watch import AppleWatchBridge
from fluctara.devices.wearables_compat_bridges.common import SubjectStateHolder
from fluctara.devices.wearables_compat_bridges.dexcom import DexcomBridge
from fluctara.devices.wearables_compat_bridges.emotibit import EmotiBitBridge
from fluctara.devices.wearables_compat_bridges.garmin_whoop import GarminWhoopBridge
from fluctara.devices.wearables_compat_bridges.huawei import HuaweiBridge
from fluctara.devices.wearables_compat_bridges.terra import TerraBridge

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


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


_service: WearablesCompatibilityService | None = None


def get_wearables_compat_service() -> WearablesCompatibilityService:
    """Return the process-wide compatibility service."""
    global _service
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
