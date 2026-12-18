# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility
"""Standalone-compatible wearable bridge services backed by FLUCTARA adapters."""

from __future__ import annotations

import hmac
import json
import os
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time
from hashlib import sha256
from typing import TYPE_CHECKING, Any, NamedTuple

from fluctara.devices.wearables_compat_bridges.apple_watch import AppleWatchBridge
from fluctara.devices.wearables_compat_bridges.common import (
    SubjectSummary,
    iso,
    now_utc,
    rights_value,
    stable_seed,
    unavailable,
)
from fluctara.devices.wearables_compat_bridges.dexcom import DexcomBridge
from fluctara.devices.wearables_compat_bridges.emotibit import EmotiBitBridge
from fluctara.devices.wearables_compat_bridges.garmin_whoop import GarminWhoopBridge
from fluctara.devices.wearables_compat_bridges.huawei import HuaweiBridge
from fluctara.webhooks.replay_store import (
    REPLAY_ACQUIRED,
    REPLAY_IN_FLIGHT,
    REPLAY_PROCESSED,
    TERRA_PROCESSED_RETENTION_S,
    WEBHOOK_IN_FLIGHT_LEASE_S,
    claim_webhook_replay,
    finish_webhook_delivery,
    release_webhook_delivery,
    reset_webhook_replay_cache,
    signatures_match,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


# Terra signs ``t=<unix seconds>,v1=<hex>`` and the payload ``f"{t}.{raw_body}"``.
# https://docs.tryterra.co/destinations/webhooks.md (Manual verification, step 2–4).
# Five minutes is the tolerance Terra's own help centre calls sensible.
TERRA_SIGNATURE_TOLERANCE_S = 300


def reset_terra_replay_cache() -> None:
    """Drop remembered Terra deliveries. Tests use this between cases."""
    reset_webhook_replay_cache("terra")


def _claim_terra_delivery(key: str, now: float) -> tuple[str, str]:
    """Claim this delivery for the in-flight lease.

    The signature tolerance is checked before this call. The lease is short so
    a hard-killed worker does not block the provider's next attempt. The
    processed marker lasts one second past that inclusive window, because a
    later ``t`` is a different delivery and the stores drop a row at
    ``expires_at <= now``.
    """
    claim = claim_webhook_replay(
        "terra",
        key,
        expires_at=now + WEBHOOK_IN_FLIGHT_LEASE_S,
        now=now,
    )
    return claim.state, claim.token


class WebhookDeliveryInProgress(Exception):
    """Another worker is still processing this signed delivery."""


class WebhookConfigurationError(RuntimeError):
    """A webhook cannot be processed because the server is not configured to verify it.

    Raised when an inbound machine-to-machine webhook arrives but the signing secret
    needed to authenticate it is absent from the environment. This is a server-side
    misconfiguration, not a client error, so the route maps it to 503 rather than 400.
    The service refuses to process the webhook (fail-closed) rather than trusting an
    unverifiable payload.
    """


def _retain_nothing(owner: str) -> bool:
    """Keep no webhook readings: the default when no caller decides for the account."""
    del owner
    return False


TERRA_SUPPORTED_PROVIDERS = (
    "GARMIN",
    "FITBIT",
    "OURA",
    "WHOOP",
    "POLAR",
    "WITHINGS",
    "APPLE",
    "GOOGLE",
    "SAMSUNG",
    "DEXCOM",
    "EIGHT_SLEEP",
    "PELOTON",
    "SUUNTO",
    "COROS",
    "WAHOO",
    "HUAWEI",
    "XIAOMI",
    "AMAZFIT",
    "FREESTYLELIBRE",
    "CRONOMETER",
    "NUTRACHECK",
    "IFIT",
    "LEZYNE",
    "HAMMERHEAD",
    "ZWIFT",
    "TRAININGPEAKS",
    "TEMPO",
    "TONAL",
    "RENPHO",
    "OMRON",
    "DEXCOMV3",
    "CLUE",
    "HEALTH_MATE",
)

TERRA_PROVIDER_CATEGORIES = {
    "smartwatches": [
        "GARMIN",
        "FITBIT",
        "POLAR",
        "SUUNTO",
        "COROS",
        "SAMSUNG",
        "HUAWEI",
        "XIAOMI",
        "AMAZFIT",
    ],
    "recovery": ["OURA", "WHOOP", "EIGHT_SLEEP"],
    "cgm": ["DEXCOM", "DEXCOMV3", "FREESTYLELIBRE"],
    "fitness_apps": ["APPLE", "GOOGLE", "PELOTON", "ZWIFT", "TRAININGPEAKS", "WAHOO"],
    "nutrition": ["CRONOMETER", "NUTRACHECK"],
    "scales": ["WITHINGS", "RENPHO", "OMRON"],
}

TERRA_DATA_TYPES = ("activity", "sleep", "body", "daily", "nutrition", "menstruation", "athlete")


@dataclass
class TerraUserRecord:
    """A Terra user owned by one account, simulated or authorised by webhook."""

    user_id: str
    provider: str
    reference_id: str | None = None
    scopes: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=now_utc)
    last_webhook_update: datetime | None = None
    simulated: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return the record's public fields."""
        return {
            "user_id": self.user_id,
            "provider": self.provider,
            "reference_id": self.reference_id,
            "last_webhook_update": iso(self.last_webhook_update)
            if self.last_webhook_update
            else None,
            "scopes": list(self.scopes),
            "created_at": iso(self.created_at),
            "simulated": self.simulated,
        }


class _RightsPart(NamedTuple):
    """One provider's answers to a privacy rights request about one subject."""

    summary: Callable[[str], SubjectSummary]
    export: Callable[[str], dict[str, Any]]
    purge: Callable[[str], None]


class WearablesCompatibilityService:
    """In-process state behind the retained wearable compatibility routes."""

    def __init__(self) -> None:
        """Start with no devices, connections, sessions or retained webhooks."""
        self._terra_users: dict[str, TerraUserRecord] = {}
        self._terra_webhooks: dict[str, list[dict[str, Any]]] = {}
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

    def terra_status(self) -> dict[str, Any]:
        """Report the Terra bridge, which serves simulated users only."""
        return {
            "service": "TerraUnifiedAPI",
            "version": "1.0.0",
            "status": "simulated_only",
            "simulated_mode": True,
            "connected_users": len(self._terra_users),
            "supported_providers": list(TERRA_SUPPORTED_PROVIDERS),
            "data_types": list(TERRA_DATA_TYPES),
            "api_configured": bool(
                os.getenv("FLUCTARA_TERRA_DEV_ID") and os.getenv("FLUCTARA_TERRA_API_KEY")
            ),
        }

    def terra_providers(self) -> dict[str, Any]:
        """List Terra provider names and categories."""
        return {
            "providers": list(TERRA_SUPPORTED_PROVIDERS),
            "count": len(TERRA_SUPPORTED_PROVIDERS),
            "categories": TERRA_PROVIDER_CATEGORIES,
        }

    def terra_generate_widget(
        self,
        user_id: str,
        providers: list[str] | None,
        success_url: str | None,
        failure_url: str | None,
    ) -> dict[str, Any]:
        """Refuse a Terra widget link; a real link needs a Terra API session."""
        del user_id, success_url, failure_url
        for provider in providers or []:
            self._terra_validate_provider(provider)
        raise unavailable("terra", "Terra connection widget")

    def terra_connect_simulated(self, user_id: str, provider: str) -> dict[str, Any]:
        """Create a simulated Terra user owned by the caller."""
        normalized_provider = self._terra_validate_provider(provider)
        terra_user = TerraUserRecord(
            user_id=f"sim_{uuid.uuid4().hex[:12]}",
            provider=normalized_provider,
            reference_id=user_id,
            scopes=["activity", "sleep", "daily", "body", "nutrition"],
            simulated=True,
        )
        self._terra_users[terra_user.user_id] = terra_user
        return {
            "status": "connected",
            "message": f"Simulated {normalized_provider} user connected",
            "user": terra_user.to_dict(),
        }

    def terra_users(self, caller_id: str) -> dict[str, Any]:
        """List the Terra users the caller owns, oldest first."""
        users = sorted(
            (item for item in self._terra_users.values() if item.reference_id == caller_id),
            key=lambda item: item.created_at,
        )
        return {"count": len(users), "users": [user.to_dict() for user in users]}

    def terra_disconnect_user(self, caller_id: str, terra_user_id: str) -> dict[str, Any]:
        """Remove one of the caller's Terra users and its retained webhooks."""
        # Only the caller who owns the Terra connection (its ``reference_id``)
        # may disconnect it; a foreign or missing id is refused identically.
        record = self._terra_users.get(terra_user_id)
        if record is None or record.reference_id != caller_id:
            raise ValueError(f"Unknown Terra user: {terra_user_id}")
        self._terra_users.pop(terra_user_id, None)
        self._terra_webhooks.pop(terra_user_id, None)
        return {"status": "disconnected", "user_id": terra_user_id}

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
        parts = self._rights_parts()
        summaries = [part.summary(subject_id) for part in parts]
        counts = {name: count for summary in summaries for name, count in summary.counts.items()}
        record_count = sum(counts.values())

        if operation in {"access", "portability"}:
            providers: set[str] = set()
            for summary in summaries:
                providers.update(summary.providers)
            artifact: dict[str, Any] = {"providers": sorted(providers), "counts": counts}
            for part in parts:
                artifact.update(part.export(subject_id))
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
            for part in parts:
                part.purge(subject_id)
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

    def _rights_parts(self) -> tuple[_RightsPart, ...]:
        """Return each provider's rights answers in the order their fields appear."""
        return (
            _RightsPart(
                self.apple_watch.subject_summary,
                self.apple_watch.export_subject,
                self.apple_watch.purge_subject,
            ),
            _RightsPart(
                self.garmin_whoop.subject_summary,
                self.garmin_whoop.export_subject,
                self.garmin_whoop.purge_subject,
            ),
            _RightsPart(
                self.huawei.subject_summary,
                self.huawei.export_subject,
                self.huawei.purge_subject,
            ),
            _RightsPart(
                self.emotibit.subject_summary,
                self.emotibit.export_subject,
                self.emotibit.purge_subject,
            ),
            _RightsPart(self._terra_subject_summary, self._terra_export, self._terra_purge),
        )

    def _terra_ids_of(self, subject_id: str) -> set[str]:
        """Return the Terra user ids whose connection belongs to the subject."""
        return {
            terra_id
            for terra_id, record in self._terra_users.items()
            if record.reference_id == subject_id
        }

    def _terra_subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's Terra connections and retained webhook events."""
        terra_ids = self._terra_ids_of(subject_id)
        return SubjectSummary(
            providers=frozenset(self._terra_users[terra_id].provider for terra_id in terra_ids),
            counts={
                "terra_connections": len(terra_ids),
                "terra_webhook_events": sum(
                    len(self._terra_webhooks.get(terra_id, [])) for terra_id in terra_ids
                ),
            },
            reconciliation_required=any(
                not self._terra_users[terra_id].simulated for terra_id in terra_ids
            ),
        )

    def _terra_export(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's Terra connections and retained webhook events."""
        terra_ids = sorted(self._terra_ids_of(subject_id))
        return {
            "terra_users": [
                rights_value(self._terra_users[terra_id].to_dict()) for terra_id in terra_ids
            ],
            "terra_webhooks": rights_value(
                {terra_id: self._terra_webhooks.get(terra_id, []) for terra_id in terra_ids}
            ),
        }

    def _terra_purge(self, subject_id: str) -> None:
        """Drop the subject's Terra connections and their retained webhook events."""
        for terra_id in self._terra_ids_of(subject_id):
            self._terra_users.pop(terra_id, None)
            self._terra_webhooks.pop(terra_id, None)

    def terra_sleep(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Generate labelled simulated sleep for a simulated Terra user."""
        terra_user = self._require_terra_user(caller_id, user_id)
        data = [
            self._terra_sleep_entry(terra_user, current_day)
            for current_day in self._terra_dates(start_date, end_date)
        ]
        return {"user_id": user_id, "data_type": "sleep", "count": len(data), "data": data}

    def terra_daily(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Generate labelled simulated daily data for a simulated Terra user."""
        terra_user = self._require_terra_user(caller_id, user_id)
        data = [
            self._terra_daily_entry(terra_user, current_day)
            for current_day in self._terra_dates(start_date, end_date)
        ]
        return {"user_id": user_id, "data_type": "daily", "count": len(data), "data": data}

    def terra_activity(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Generate labelled simulated activity for a simulated Terra user."""
        terra_user = self._require_terra_user(caller_id, user_id)
        data = [
            self._terra_activity_entry(terra_user, current_day)
            for current_day in self._terra_dates(start_date, end_date)
        ]
        return {"user_id": user_id, "data_type": "activity", "count": len(data), "data": data}

    def terra_body(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Generate labelled simulated body data for a simulated Terra user."""
        terra_user = self._require_terra_user(caller_id, user_id)
        data = [
            self._terra_body_entry(terra_user, current_day)
            for current_day in self._terra_dates(start_date, end_date)
        ]
        return {"user_id": user_id, "data_type": "body", "count": len(data), "data": data}

    def terra_nutrition(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Generate labelled simulated nutrition for a simulated Terra user."""
        terra_user = self._require_terra_user(caller_id, user_id)
        data = [
            self._terra_nutrition_entry(terra_user, current_day)
            for current_day in self._terra_dates(start_date, end_date)
        ]
        return {"user_id": user_id, "data_type": "nutrition", "count": len(data), "data": data}

    def terra_comprehensive(
        self, caller_id: str, user_id: str, start_date: date, end_date: date | None = None
    ) -> dict[str, Any]:
        """Combine every simulated data type for a simulated Terra user."""
        end = end_date or start_date
        sleep = self.terra_sleep(caller_id, user_id, start_date, end)
        daily = self.terra_daily(caller_id, user_id, start_date, end)
        activity = self.terra_activity(caller_id, user_id, start_date, end)
        body = self.terra_body(caller_id, user_id, start_date, end)
        return {
            "user_id": user_id,
            "date_range": {"start": start_date.isoformat(), "end": end.isoformat()},
            "sleep": {"count": sleep["count"], "data": sleep["data"]},
            "daily": {"count": daily["count"], "data": daily["data"]},
            "activity": {"count": activity["count"], "data": activity["data"]},
            "body": {"count": body["count"], "data": body["data"]},
        }

    def terra_process_webhook(
        self,
        payload: str,
        signature: str,
        *,
        may_retain: Callable[[str], bool] = _retain_nothing,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Verify a Terra webhook's signature, track auth and deauth events, and retain it.

        The event is retained only for a connection owned by an account (its ``reference_id``,
        from the known Terra user or else from the event) for which ``may_retain`` says yes;
        the route passes the account's biometric choice. The default keeps nothing. A
        ``deauth`` or ``access_revoked`` event removes the Terra user together with the events
        retained for it, which no account could reach once the user is gone. A verified
        delivery that was already processed returns ``already processed`` and does not run
        the handler again. An invalid signature raises ``ValueError``.
        """
        if not payload.strip():
            raise ValueError("Invalid Terra webhook payload")
        signing_secret = os.getenv("FLUCTARA_TERRA_SIGNING_SECRET")
        if not signing_secret:
            raise WebhookConfigurationError(
                "Terra webhook signing secret is not configured; refusing to process "
                "an unverifiable webhook"
            )
        state, delivery_key, token, signed_at = self._terra_delivery_state(
            payload, signature, signing_secret, now=now
        )
        if state == REPLAY_IN_FLIGHT:
            raise WebhookDeliveryInProgress()
        if state == REPLAY_PROCESSED:
            return {"detail": "already processed", "ok": True, "provider": "terra"}
        if state != REPLAY_ACQUIRED:
            raise ValueError("Invalid webhook signature")
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            release_webhook_delivery("terra", delivery_key, token)
            raise ValueError("Invalid Terra webhook payload") from exc

        try:
            event_type = str(data.get("type") or "unknown")
            user = data.get("user") or {}
            user_id = str(user.get("user_id") or "")
            provider = str(user.get("provider") or "UNKNOWN").upper()
            timestamp = now_utc()

            known = self._terra_users.get(user_id)
            owner = known.reference_id if known is not None else user.get("reference_id")
            retained = bool(user_id and isinstance(owner, str) and owner and may_retain(owner))
            if retained:
                self._terra_webhooks.setdefault(user_id, []).append(
                    {
                        "event_type": event_type,
                        "timestamp": iso(timestamp),
                        "data": data,
                    }
                )

            if event_type == "auth" and user_id:
                normalized_provider = (
                    provider if provider in TERRA_SUPPORTED_PROVIDERS else "GARMIN"
                )
                existing = self._terra_users.get(user_id)
                self._terra_users[user_id] = TerraUserRecord(
                    user_id=user_id,
                    provider=normalized_provider,
                    reference_id=user.get("reference_id"),
                    scopes=list(
                        user.get("scopes") or ["activity", "sleep", "daily", "body", "nutrition"]
                    ),
                    created_at=existing.created_at if existing else timestamp,
                    last_webhook_update=timestamp,
                )
            elif event_type in {"deauth", "access_revoked"} and user_id:
                self._terra_users.pop(user_id, None)
                self._terra_webhooks.pop(user_id, None)
                retained = False
            elif user_id and user_id in self._terra_users:
                self._terra_users[user_id].last_webhook_update = timestamp

            result = {
                "event_type": event_type,
                "user_id": user_id,
                "provider": provider if provider != "UNKNOWN" else user.get("provider"),
                "data_type": data.get("type"),
                "processed_at": iso(timestamp),
                # Reaching here means both the secret and the signature checks passed
                # (either raises otherwise), so the payload is always verified.
                "signature_verified": True,
                "retained": retained,
            }
        except Exception:
            release_webhook_delivery("terra", delivery_key, token)
            raise
        observed_at = time.time() if now is None else now
        # signed_at + tolerance + 1. The window includes t+300, and the stores
        # prune a row whose expires_at is less than or equal to now.
        finish_webhook_delivery(
            "terra",
            delivery_key,
            expires_at=float(signed_at) + TERRA_PROCESSED_RETENTION_S,
            now=observed_at,
        )
        return result

    def forget_biometric(self, user_id: str) -> int:
        """Drop ``user_id``'s readings; returns how many samples, sessions and events went.

        Removes the HealthKit samples the companion app pushed, the watch sessions with the
        heart rates and RR intervals fed into them, and the Terra webhook events retained for
        the account's Terra connections. Registered watches and provider connections stay:
        they are connected-device records, not readings. Simulated providers generate their
        values from a seed and hold none of a person's.
        """
        return self.apple_watch.forget_readings(user_id) + self._terra_forget_readings(user_id)

    def _terra_forget_readings(self, user_id: str) -> int:
        """Drop the retained webhook events of the subject's Terra connections; return how many."""
        forgotten = 0
        for terra_id, record in self._terra_users.items():
            if record.reference_id == user_id:
                forgotten += len(self._terra_webhooks.pop(terra_id, []))
        return forgotten

    def _terra_validate_provider(self, provider: str) -> str:
        normalized = provider.strip().replace(" ", "_").upper()
        normalized = normalized.replace("FREESTYLE_LIBRE", "FREESTYLELIBRE")
        normalized = normalized.replace("DEXCOM_V3", "DEXCOMV3")
        if normalized not in TERRA_SUPPORTED_PROVIDERS:
            raise ValueError(f"Unsupported Terra provider: {provider}")
        return normalized

    def _require_terra_user(self, caller_id: str, terra_user_id: str) -> TerraUserRecord:
        # A Terra connection's data is confined to the caller who owns it (its
        # ``reference_id``); a foreign or unknown id is refused identically so a
        # Terra user id cannot be probed for existence across accounts.
        user = self._terra_users.get(terra_user_id)
        if user is None or user.reference_id != caller_id:
            raise ValueError(f"Unknown Terra user: {terra_user_id}")
        if not user.simulated:
            # Webhook payloads are retained, but no Terra API retrieval converts them.
            raise unavailable("terra", "Terra data retrieval")
        return user

    def _terra_dates(self, start_date: date, end_date: date | None) -> list[date]:
        end = end_date or start_date
        if end < start_date:
            raise ValueError("end_date must be on or after start_date")
        return [
            start_date + timedelta(days=offset) for offset in range((end - start_date).days + 1)
        ]

    def _terra_identity(self, terra_user: TerraUserRecord) -> str:
        return terra_user.reference_id or terra_user.user_id

    def _terra_float(
        self,
        terra_user: TerraUserRecord,
        current_day: date,
        metric: str,
        low: float,
        high: float,
    ) -> float:
        identity = self._terra_identity(terra_user)
        fraction = (
            stable_seed(identity, "terra", terra_user.provider, current_day.isoformat(), metric)
            % 10_000
        ) / 10_000.0
        return low + (high - low) * fraction

    def _terra_sleep_entry(self, terra_user: TerraUserRecord, current_day: date) -> dict[str, Any]:
        start_hour = 22 + int(
            self._terra_float(terra_user, current_day, "sleep_start_hour", 0, 1.99)
        )
        start_minute = int(
            self._terra_float(terra_user, current_day, "sleep_start_minute", 0, 59.99)
        )
        duration_hours = self._terra_float(terra_user, current_day, "sleep_duration", 6.4, 8.7)
        start_time = datetime.combine(
            current_day - timedelta(days=1),
            dt_time(hour=start_hour, minute=start_minute),
            tzinfo=UTC,
        )
        duration_seconds = int(duration_hours * 3600)
        end_time = start_time + timedelta(seconds=duration_seconds)
        deep_pct = self._terra_float(terra_user, current_day, "sleep_deep", 0.15, 0.24)
        rem_pct = self._terra_float(terra_user, current_day, "sleep_rem", 0.18, 0.26)
        awake_pct = self._terra_float(terra_user, current_day, "sleep_awake", 0.04, 0.1)
        deep_seconds = int(duration_seconds * deep_pct)
        rem_seconds = int(duration_seconds * rem_pct)
        awake_seconds = int(duration_seconds * awake_pct)
        light_seconds = max(0, duration_seconds - deep_seconds - rem_seconds - awake_seconds)
        avg_hr = round(self._terra_float(terra_user, current_day, "sleep_avg_hr", 50, 64), 1)
        min_hr = max(
            36, int(avg_hr - self._terra_float(terra_user, current_day, "sleep_min_hr", 4, 11))
        )
        max_hr = int(avg_hr + self._terra_float(terra_user, current_day, "sleep_max_hr", 9, 19))
        return {
            "start_time": iso(start_time),
            "end_time": iso(end_time),
            "duration_seconds": duration_seconds,
            "duration_hours": round(duration_seconds / 3600, 2),
            "sleep_efficiency": round(
                self._terra_float(terra_user, current_day, "sleep_efficiency", 85, 96), 1
            ),
            "stages": {
                "awake_seconds": awake_seconds,
                "light_seconds": light_seconds,
                "deep_seconds": deep_seconds,
                "rem_seconds": rem_seconds,
            },
            "respiratory_rate": round(
                self._terra_float(terra_user, current_day, "sleep_resp", 12, 17), 1
            ),
            "heart_rate": {"avg": avg_hr, "min": min_hr, "max": max_hr},
            "avg_hrv_rmssd": round(
                self._terra_float(terra_user, current_day, "sleep_hrv", 28, 78), 1
            ),
            "temperature_delta": round(
                self._terra_float(terra_user, current_day, "sleep_temp_delta", -0.5, 0.6),
                2,
            ),
            "spo2_avg": round(self._terra_float(terra_user, current_day, "sleep_spo2", 95, 99), 1),
            "sleep_score": int(self._terra_float(terra_user, current_day, "sleep_score", 70, 95)),
            "provider": terra_user.provider,
            "simulated": True,
        }

    def _terra_daily_entry(self, terra_user: TerraUserRecord, current_day: date) -> dict[str, Any]:
        steps = int(self._terra_float(terra_user, current_day, "daily_steps", 4500, 16500))
        distance_meters = round(
            steps * self._terra_float(terra_user, current_day, "daily_stride", 0.68, 0.82), 1
        )
        calories_total = round(
            self._terra_float(terra_user, current_day, "daily_cal_total", 1800, 3000), 1
        )
        calories_active = round(
            self._terra_float(terra_user, current_day, "daily_cal_active", 250, 900), 1
        )
        calories_bmr = round(max(1200.0, calories_total - calories_active), 1)
        active_duration_seconds = int(
            self._terra_float(terra_user, current_day, "daily_active_sec", 1800, 7800)
        )
        low_intensity = int(
            active_duration_seconds
            * self._terra_float(terra_user, current_day, "daily_low_pct", 0.35, 0.55)
        )
        medium_intensity = int(
            active_duration_seconds
            * self._terra_float(terra_user, current_day, "daily_medium_pct", 0.2, 0.35)
        )
        high_intensity = max(0, active_duration_seconds - low_intensity - medium_intensity)
        avg_hr = round(self._terra_float(terra_user, current_day, "daily_avg_hr", 62, 88), 1)
        return {
            "date": current_day.isoformat(),
            "steps": steps,
            "distance_meters": distance_meters,
            "distance_km": round(distance_meters / 1000, 2),
            "calories": {
                "total": calories_total,
                "active": calories_active,
                "bmr": calories_bmr,
            },
            "activity_duration": {
                "total_seconds": active_duration_seconds,
                "low_intensity_seconds": low_intensity,
                "medium_intensity_seconds": medium_intensity,
                "high_intensity_seconds": high_intensity,
            },
            "heart_rate": {
                "resting": int(self._terra_float(terra_user, current_day, "daily_rest_hr", 48, 70)),
                "avg": avg_hr,
                "max": int(self._terra_float(terra_user, current_day, "daily_max_hr", 118, 182)),
                "min": int(self._terra_float(terra_user, current_day, "daily_min_hr", 42, 58)),
            },
            "hrv": {
                "avg_rmssd": round(
                    self._terra_float(terra_user, current_day, "daily_hrv_rmssd", 28, 78), 1
                ),
                "avg_sdnn": round(
                    self._terra_float(terra_user, current_day, "daily_hrv_sdnn", 38, 98), 1
                ),
            },
            "stress": {
                "avg": int(self._terra_float(terra_user, current_day, "daily_stress_avg", 18, 58)),
                "max": int(self._terra_float(terra_user, current_day, "daily_stress_max", 52, 90)),
            },
            "scores": {
                "recovery": int(
                    self._terra_float(terra_user, current_day, "daily_recovery", 58, 96)
                ),
                "readiness": int(
                    self._terra_float(terra_user, current_day, "daily_readiness", 60, 94)
                ),
                "body_battery": int(
                    self._terra_float(terra_user, current_day, "daily_body_battery", 35, 100)
                ),
            },
            "spo2_avg": round(self._terra_float(terra_user, current_day, "daily_spo2", 95, 99), 1),
            "respiratory_rate_avg": round(
                self._terra_float(terra_user, current_day, "daily_resp", 13, 19), 1
            ),
            "floors_climbed": int(
                self._terra_float(terra_user, current_day, "daily_floors", 2, 28)
            ),
            "provider": terra_user.provider,
            "simulated": True,
        }

    def _terra_activity_entry(
        self, terra_user: TerraUserRecord, current_day: date
    ) -> dict[str, Any]:
        activity_types = (
            ("running", "Run"),
            ("walking", "Walk"),
            ("cycling", "Ride"),
            ("strength_training", "Strength"),
            ("yoga", "Yoga"),
        )
        index = stable_seed(
            self._terra_identity(terra_user),
            "terra",
            terra_user.provider,
            current_day.isoformat(),
            "activity_type",
        ) % len(activity_types)
        activity_type, activity_name = activity_types[index]
        duration_seconds = int(
            self._terra_float(terra_user, current_day, "activity_duration", 1800, 5400)
        )
        distance_meters = round(
            self._terra_float(terra_user, current_day, "activity_distance", 0, 22000)
            if activity_type not in {"strength_training", "yoga"}
            else 0.0,
            1,
        )
        start_time = datetime.combine(
            current_day,
            dt_time(
                hour=int(self._terra_float(terra_user, current_day, "activity_hour", 6, 19.99)),
                minute=int(self._terra_float(terra_user, current_day, "activity_minute", 0, 59.99)),
            ),
            tzinfo=UTC,
        )
        avg_speed_kmh = (
            round(
                distance_meters / 1000 / max(duration_seconds / 3600, 1 / 3600),
                2,
            )
            if distance_meters
            else None
        )
        avg_pace = round(60 / avg_speed_kmh, 2) if avg_speed_kmh else None
        return {
            "start_time": iso(start_time),
            "end_time": iso(start_time + timedelta(seconds=duration_seconds)),
            "activity_type": activity_type,
            "activity_name": activity_name,
            "duration_seconds": duration_seconds,
            "distance_meters": distance_meters,
            "distance_km": round(distance_meters / 1000, 2) if distance_meters else None,
            "calories_burned": round(
                self._terra_float(terra_user, current_day, "activity_calories", 180, 780), 1
            ),
            "heart_rate": {
                "avg": int(self._terra_float(terra_user, current_day, "activity_avg_hr", 96, 162)),
                "max": int(self._terra_float(terra_user, current_day, "activity_max_hr", 132, 192)),
            },
            "pace": {"avg_min_per_km": avg_pace, "avg_speed_kmh": avg_speed_kmh},
            "elevation_gain_meters": round(
                self._terra_float(terra_user, current_day, "activity_elevation", 0, 450), 1
            ),
            "steps": int(self._terra_float(terra_user, current_day, "activity_steps", 2500, 12000))
            if activity_type in {"running", "walking"}
            else None,
            "avg_power_watts": round(
                self._terra_float(terra_user, current_day, "activity_power", 95, 320), 1
            )
            if activity_type in {"running", "cycling"}
            else None,
            "training_load": round(
                self._terra_float(terra_user, current_day, "activity_load", 35, 180), 1
            ),
            "provider": terra_user.provider,
            "simulated": True,
        }

    def _terra_body_entry(self, terra_user: TerraUserRecord, current_day: date) -> dict[str, Any]:
        timestamp = datetime.combine(current_day, dt_time(hour=7, minute=0), tzinfo=UTC)
        weight_kg = round(self._terra_float(terra_user, current_day, "body_weight", 62, 92), 1)
        height_cm = round(self._terra_float(terra_user, current_day, "body_height", 160, 192), 1)
        bmi = round(weight_kg / ((height_cm / 100) ** 2), 1)
        return {
            "timestamp": iso(timestamp),
            "weight_kg": weight_kg,
            "height_cm": height_cm,
            "bmi": bmi,
            "body_composition": {
                "body_fat_percent": round(
                    self._terra_float(terra_user, current_day, "body_fat", 10, 28), 1
                ),
                "muscle_mass_kg": round(
                    self._terra_float(terra_user, current_day, "body_muscle", 25, 42), 1
                ),
                "bone_mass_kg": round(
                    self._terra_float(terra_user, current_day, "body_bone", 2.2, 4.2), 1
                ),
                "water_percent": round(
                    self._terra_float(terra_user, current_day, "body_water", 49, 66), 1
                ),
                "visceral_fat_level": int(
                    self._terra_float(terra_user, current_day, "body_visceral", 3, 15)
                ),
            },
            "metabolic": {
                "metabolic_age": int(
                    self._terra_float(terra_user, current_day, "body_met_age", 22, 54)
                ),
                "basal_metabolic_rate": int(
                    self._terra_float(terra_user, current_day, "body_bmr", 1350, 2050)
                ),
            },
            "provider": terra_user.provider,
            "simulated": True,
        }

    def _terra_nutrition_entry(
        self, terra_user: TerraUserRecord, current_day: date
    ) -> dict[str, Any]:
        timestamp = datetime.combine(current_day, dt_time(hour=12, minute=0), tzinfo=UTC)
        return {
            "timestamp": iso(timestamp),
            "macros": {
                "calories": int(
                    self._terra_float(terra_user, current_day, "nutrition_cal", 1800, 2800)
                ),
                "protein_g": int(
                    self._terra_float(terra_user, current_day, "nutrition_protein", 70, 180)
                ),
                "carbs_g": int(
                    self._terra_float(terra_user, current_day, "nutrition_carbs", 120, 360)
                ),
                "fat_g": int(self._terra_float(terra_user, current_day, "nutrition_fat", 45, 120)),
            },
            "water_ml": int(
                self._terra_float(terra_user, current_day, "nutrition_water", 1500, 3800)
            ),
            "provider": "CRONOMETER"
            if terra_user.provider not in {"CRONOMETER", "NUTRACHECK"}
            else terra_user.provider,
            "simulated": True,
        }

    def _terra_verify_signature(
        self,
        payload: str,
        signature: str,
        secret: str,
        *,
        now: float | None = None,
    ) -> bool:
        """Return whether this worker acquired the signed delivery.

        An in-flight or already processed delivery is not acquired. Callers that
        must answer a retry use :meth:`_terra_delivery_state`.
        """
        state, _key, _token, _signed_at = self._terra_delivery_state(
            payload, signature, secret, now=now
        )
        return state == REPLAY_ACQUIRED

    def _terra_delivery_state(
        self,
        payload: str,
        signature: str,
        secret: str,
        *,
        now: float | None = None,
    ) -> tuple[str, str, str, int]:
        """Verify Terra's ``t=<seconds>,v1=<hex>`` header and claim it.

        The signed string is the timestamp, a dot, and the raw body, as Terra's
        webhook guide specifies. Every ``v1`` signature is compared as bytes.
        A timestamp outside five minutes is refused. The claim is in flight
        until processing finishes or fails. Schemes other than ``v1`` are ignored.
        """
        if not signature or not secret:
            return "invalid", "", "", 0
        timestamp: str | None = None
        candidates: list[str] = []
        for part in signature.split(","):
            if "=" not in part:
                continue
            prefix, value = part.split("=", 1)
            prefix = prefix.strip()
            value = value.strip()
            if prefix == "t" and timestamp is None:
                timestamp = value
            elif prefix == "v1" and value:
                candidates.append(value)
        if timestamp is None or not candidates:
            return "invalid", "", "", 0
        try:
            signed_at = int(timestamp)
        except ValueError:
            return "invalid", "", "", 0
        current = time.time() if now is None else now
        if abs(current - signed_at) > TERRA_SIGNATURE_TOLERANCE_S:
            return "invalid", "", "", 0
        expected = hmac.new(
            secret.encode("utf-8"),
            f"{timestamp}.{payload}".encode(),
            "sha256",
        ).hexdigest()
        matched = False
        for candidate in candidates:
            matched = matched or signatures_match(candidate, expected)
        if not matched:
            return "invalid", "", "", 0
        # A fresh ``t`` is a new delivery, including a healthcheck or a repeated
        # deauth. The same signed ``t`` and body stays one delivery.
        delivery_key = sha256(f"{timestamp}.{payload}".encode()).hexdigest()
        state, token = _claim_terra_delivery(delivery_key, current)
        return state, delivery_key, token, signed_at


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
