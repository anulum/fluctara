# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy-Sovereign Edge Runtime
"""Fail-safe local compiler, regulator, and selective-disclosure orchestration."""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from fluctara.contracts.protocol_package import (
    ProtocolCompilationRequest,
    ProtocolCompilationResult,
)
from fluctara.edge_runtime.codec import canonical_json, sha256_hex
from fluctara.edge_runtime.contracts import (
    EdgeAttestation,
    EdgePackageUpdate,
    EdgeRuntimeStatus,
    RuntimeEventKind,
    RuntimeState,
)
from fluctara.edge_runtime.runtime_policy import (
    project_disclosure_fields,
    runtime_time,
    verify_runtime_attestation,
)
from fluctara.edge_runtime.store import EdgeRuntimeStore, EdgeStoreError
from fluctara.edge_runtime.sync_contracts import (
    EdgeDisclosureItem,
    EdgeDisclosurePolicy,
    EdgeSyncAcknowledgement,
    EdgeSyncBatch,
    edge_sync_batch_digest,
)
from fluctara.embed.contract import BiometricReading, RegulationDecision
from fluctara.embed.session import ChannelSamples, RegulationSession
from fluctara.protocol_compiler.compiler import compile_protocol_package

MAX_SIGNAL_CHANNELS = 32
MAX_SAMPLES_PER_CHANNEL = 262_144
_ZERO_DIGEST = "0" * 64


class EdgeRuntimeError(RuntimeError):
    """An edge operation failed closed before widening local authority."""


class EdgeRuntime:
    """Run authenticated packages locally without retaining source signals."""

    def __init__(
        self,
        store: EdgeRuntimeStore,
        trusted_package_keys: Mapping[str, str],
        *,
        regulation_session: RegulationSession | None = None,
    ) -> None:
        """Bind the local runtime to the store and trusted package keys."""
        if not trusted_package_keys:
            raise EdgeRuntimeError("at least one trusted package key must be pinned")
        self.store = store
        self._trusted_package_keys = dict(trusted_package_keys)
        self._session = regulation_session or RegulationSession()
        self._state = RuntimeState.IDLE
        self._compiled: ProtocolCompilationResult | None = None

    def install_update(
        self,
        update: EdgePackageUpdate,
        *,
        attestation: EdgeAttestation | None = None,
        now: datetime | None = None,
    ) -> bool:
        """Authenticate and install a fresh monotonic protocol package."""
        try:
            instant = runtime_time(now)
        except ValueError as exc:
            raise EdgeRuntimeError(str(exc)) from exc
        if update.issued_at > instant or update.expires_at <= instant:
            raise EdgeRuntimeError("package update is not current")
        signature = update.package.signature
        if signature is None:
            raise EdgeRuntimeError("edge package update is unsigned")
        trusted_key = self._trusted_package_keys.get(signature.key_id)
        if trusted_key is None or not hmac.compare_digest(trusted_key, signature.public_key_b64):
            raise EdgeRuntimeError("package signing key is not pinned for this runtime")
        try:
            verify_runtime_attestation(update, attestation, instant)
        except ValueError as exc:
            raise EdgeRuntimeError(str(exc)) from exc
        try:
            changed = self.store.install_package(update)
        except EdgeStoreError as exc:
            raise EdgeRuntimeError(str(exc)) from exc
        if changed:
            self.store.append_event(
                RuntimeEventKind.PACKAGE_INSTALLED,
                {
                    "package_sha256": update.package.package_sha256,
                    "release_sequence": update.release_sequence,
                    "update_sha256": update.update_sha256,
                },
                created_at=instant,
            )
            self._compiled = None
            self._state = RuntimeState.IDLE
        return changed

    def compile(self, request: ProtocolCompilationRequest) -> ProtocolCompilationResult:
        """Compile through the same constraint engine used by the server."""
        update = self._current_update(request.compile_at)
        if request.package.package_sha256 != update.package.package_sha256:
            raise EdgeRuntimeError("compilation request does not use the installed package")
        try:
            result = compile_protocol_package(request)
        except ValueError as exc:
            self._compiled = None
            self._state = RuntimeState.STOPPED
            raise EdgeRuntimeError("edge compilation rejected the runtime evidence") from exc
        self._compiled = result
        self._state = RuntimeState.COMPILED
        self.store.append_event(
            RuntimeEventKind.PROTOCOL_COMPILED,
            {
                "package_sha256": result.package_sha256,
                "result_sha256": result.ir_sha256,
            },
            created_at=request.compile_at,
        )
        return result

    def observe(self, reading: BiometricReading) -> RegulationDecision:
        """Process one derived reading and persist only its derived decision."""
        self._require_runnable()
        decision = self._session.observe(reading)
        return self._record_decision(decision)

    def observe_stream(
        self,
        channels: Sequence[ChannelSamples],
        sample_rate: float,
    ) -> RegulationDecision:
        """Condition bounded transient samples without retaining source values."""
        self._require_runnable()
        if not 1 <= len(channels) <= MAX_SIGNAL_CHANNELS:
            raise EdgeRuntimeError("signal channel count is outside the edge bound")
        lengths = tuple(len(channel) for channel in channels)
        if not lengths or min(lengths) < 2 or len(set(lengths)) != 1:
            raise EdgeRuntimeError("signal channels must have one shared non-trivial length")
        if lengths[0] > MAX_SAMPLES_PER_CHANNEL:
            raise EdgeRuntimeError("signal sample count exceeds the edge bound")
        decision = self._session.observe_stream(channels, sample_rate)
        return self._record_decision(decision)

    def enter_offline(self, reason: str = "transport_offline") -> EdgeRuntimeStatus:
        """Stop active local output when transport or authority is unavailable."""
        return self.stop(reason)

    def stop(self, reason: str) -> EdgeRuntimeStatus:
        """Clear runnable state and record an encrypted, bounded stop reason."""
        if not reason or len(reason) > 128:
            raise EdgeRuntimeError("stop reason must contain between 1 and 128 characters")
        self._compiled = None
        self._session.reset()
        self._state = RuntimeState.STOPPED
        self.store.append_event(RuntimeEventKind.OUTPUT_STOPPED, {"stop_reason": reason})
        return self.status()

    def restart_safe(self) -> EdgeRuntimeStatus:
        """Reopen only verified custody and require a fresh compilation."""
        self.store.verify_integrity()
        self._compiled = None
        self._session.reset()
        self._state = RuntimeState.IDLE
        return self.status()

    def build_sync_batch(
        self,
        policy: EdgeDisclosurePolicy,
        *,
        now: datetime | None = None,
    ) -> EdgeSyncBatch:
        """Project only fields explicitly allowed for one current purpose."""
        try:
            instant = runtime_time(now)
        except ValueError as exc:
            raise EdgeRuntimeError(str(exc)) from exc
        if policy.expires_at <= instant:
            raise EdgeRuntimeError("selective-disclosure policy is expired")
        events = self.store.pending_events(policy.event_kinds, policy.max_items)
        if not events:
            raise EdgeRuntimeError("no pending events match the disclosure policy")
        items = tuple(
            EdgeDisclosureItem(
                header=event.header,
                fields=project_disclosure_fields(
                    event.header.kind,
                    event.payload,
                    policy.fields,
                ),
            )
            for event in events
        )
        provisional = EdgeSyncBatch.model_construct(
            schema="fluctara.edge-runtime-sync-batch.v1",
            batch_id=f"batch-{uuid.uuid4().hex}",
            runtime_id=self.store.runtime_id,
            policy_id=policy.policy_id,
            purpose_id=policy.purpose_id,
            generated_at=instant,
            items=items,
            head_event_sha256=items[-1].header.event_sha256,
            batch_sha256=_ZERO_DIGEST,
        )
        payload = provisional.model_dump(mode="json", by_alias=True)
        payload["batch_sha256"] = edge_sync_batch_digest(provisional)
        return EdgeSyncBatch.model_validate(payload)

    def acknowledge_sync(
        self,
        batch: EdgeSyncBatch,
        acknowledgement: EdgeSyncAcknowledgement,
    ) -> EdgeRuntimeStatus:
        """Apply an authentic acknowledgement only to its exact local batch."""
        expected_ids = {item.header.event_id for item in batch.items}
        if (
            acknowledgement.batch_sha256 != batch.batch_sha256
            or set(acknowledgement.acknowledged_event_ids) != expected_ids
        ):
            raise EdgeRuntimeError("sync acknowledgement does not match the complete batch")
        try:
            self.store.acknowledge(acknowledgement.acknowledged_event_ids)
        except EdgeStoreError as exc:
            raise EdgeRuntimeError(str(exc)) from exc
        return self.status()

    def delete_acknowledged_payloads(self, event_ids: Sequence[str]) -> str:
        """Redact acknowledged ciphertext and retain a value-free deletion receipt."""
        ordered_ids = tuple(sorted(event_ids))
        receipt = sha256_hex(canonical_json({"deleted_event_ids": ordered_ids}))
        try:
            self.store.redact_with_deletion_receipt(ordered_ids, receipt)
        except EdgeStoreError as exc:
            raise EdgeRuntimeError(str(exc)) from exc
        return receipt

    def status(self) -> EdgeRuntimeStatus:
        """Return value-free local state and queue counters."""
        pending, acknowledged, deleted, head = self.store.counts()
        update = self.store.current_package()
        return EdgeRuntimeStatus(
            runtime_id=self.store.runtime_id,
            state=self._state,
            current_package_sha256=(update.package.package_sha256 if update else None),
            pending_events=pending,
            acknowledged_events=acknowledged,
            deleted_payloads=deleted,
            head_event_sha256=head,
        )

    def _current_update(self, now: datetime) -> EdgePackageUpdate:
        update = self.store.current_package()
        if update is None or update.expires_at <= now:
            self._state = RuntimeState.STOPPED
            raise EdgeRuntimeError("no current authenticated package is installed")
        return update

    def _require_runnable(self) -> None:
        if self._compiled is None or self._state not in {
            RuntimeState.COMPILED,
            RuntimeState.RUNNING,
        }:
            raise EdgeRuntimeError("a fresh successful compilation is required")
        self._current_update(datetime.now(UTC))

    def _record_decision(self, decision: RegulationDecision) -> RegulationDecision:
        payload: dict[str, Any] = {
            "adjusted": decision.adjusted,
            "at_ceiling": decision.at_ceiling,
            "at_floor": decision.at_floor,
            "delta_hz": decision.delta_hz,
            "target_beat_hz": decision.target_beat_hz,
        }
        payload["result_sha256"] = sha256_hex(canonical_json(payload))
        self.store.append_event(RuntimeEventKind.REGULATION_DERIVED, payload)
        self._state = RuntimeState.RUNNING
        return decision


__all__ = ["EdgeRuntime", "EdgeRuntimeError"]
