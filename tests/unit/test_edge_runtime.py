# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy-Sovereign Edge Runtime Tests
"""End-to-end local package, compiler, signal, sync, and deletion tests."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from fluctara.contracts.qualification import QualificationStatus
from fluctara.edge_runtime import (
    AttestationLevel,
    DisclosureField,
    EdgeDisclosurePolicy,
    EdgeRuntime,
    EdgeRuntimeError,
    EdgeRuntimeStore,
    RuntimeEventKind,
    RuntimeState,
)
from fluctara.edge_runtime.contracts import EdgePackageUpdate, edge_package_update_digest
from fluctara.edge_runtime.runtime import MAX_SAMPLES_PER_CHANNEL
from fluctara.embed.contract import BiometricReading
from tests.unit.edge_runtime_test_support import (
    EXAMPLES,
    NOW,
    PUBLIC_KEY_B64,
    TRUSTED_KEYS,
    acknowledgement,
    attestation,
    compilation_request,
    package_update,
)

KEY = b"r" * 32


def _runtime(tmp_path: Path) -> tuple[EdgeRuntimeStore, EdgeRuntime]:
    store = EdgeRuntimeStore(tmp_path / "edge.db", KEY, "runtime-1")
    return store, EdgeRuntime(store, TRUSTED_KEYS)


def _policy(*kinds: RuntimeEventKind) -> EdgeDisclosurePolicy:
    return EdgeDisclosurePolicy(
        policy_id="owner-policy-1",
        purpose_id="support-receipts",
        event_kinds=tuple(sorted(kinds)),
        fields=(
            DisclosureField.EVENT_KIND,
            DisclosureField.PACKAGE_SHA256,
            DisclosureField.RESULT_SHA256,
        ),
        max_items=32,
        expires_at=NOW + timedelta(days=1),
    )


def test_real_local_flow_compiles_conditions_syncs_and_deletes(tmp_path: Path) -> None:
    store, runtime = _runtime(tmp_path)
    try:
        update = package_update()
        assert runtime.install_update(update, now=NOW)
        assert not runtime.install_update(update, now=NOW)
        result = runtime.compile(compilation_request())
        assert result.package_sha256 == update.package.package_sha256
        derived = runtime.observe(BiometricReading(coherence=0.4))
        assert 1.0 <= derived.target_beat_hz <= 30.0

        phase = np.linspace(0.0, 8.0 * np.pi, 256, endpoint=False)
        streamed = runtime.observe_stream(
            (np.sin(phase).tolist(), np.sin(phase + 0.1).tolist()),
            64.0,
        )
        assert streamed.coherence is not None
        assert 0.0 <= streamed.coherence <= 1.0
        pending = store.pending_events(tuple(RuntimeEventKind), 32)
        derived_payloads = [
            event.payload
            for event in pending
            if event.header.kind is RuntimeEventKind.REGULATION_DERIVED
        ]
        assert derived_payloads
        assert all(
            "coherence" not in payload and "channels" not in payload for payload in derived_payloads
        )

        batch = runtime.build_sync_batch(
            _policy(
                RuntimeEventKind.PACKAGE_INSTALLED,
                RuntimeEventKind.PROTOCOL_COMPILED,
                RuntimeEventKind.REGULATION_DERIVED,
            ),
            now=NOW,
        )
        assert all(
            set(item.fields)
            <= {
                DisclosureField.EVENT_KIND,
                DisclosureField.PACKAGE_SHA256,
                DisclosureField.RESULT_SHA256,
            }
            for item in batch.items
        )
        status = runtime.acknowledge_sync(batch, acknowledgement(batch))
        assert status.acknowledged_events == len(batch.items)
        event_ids = tuple(item.header.event_id for item in batch.items)
        receipt = runtime.delete_acknowledged_payloads(event_ids)
        assert len(receipt) == 64
        assert runtime.status().deleted_payloads == len(event_ids)
        assert runtime.restart_safe().state is RuntimeState.IDLE
        assert runtime.status().current_package_sha256 == update.package.package_sha256
    finally:
        store.close()


def test_package_install_rejects_time_key_and_attestation_mismatch(tmp_path: Path) -> None:
    store, runtime = _runtime(tmp_path)
    try:
        with pytest.raises(EdgeRuntimeError, match="not current"):
            runtime.install_update(package_update(issued_at=NOW + timedelta(seconds=1)), now=NOW)
        with pytest.raises(EdgeRuntimeError, match="not current"):
            runtime.install_update(package_update(expires_at=NOW), now=NOW)
        untrusted = EdgeRuntime(store, {"edge-release": "A" * 44})
        with pytest.raises(EdgeRuntimeError, match="not pinned"):
            untrusted.install_update(package_update(), now=NOW)
        with pytest.raises(EdgeRuntimeError, match="at least one"):
            EdgeRuntime(store, {})

        required = package_update(required=AttestationLevel.HOST_VERIFIED)
        with pytest.raises(EdgeRuntimeError, match="stronger"):
            runtime.install_update(required, now=NOW)
        wrong = attestation().model_copy(update={"device_id": "different-device"})
        with pytest.raises(EdgeRuntimeError, match="does not match"):
            runtime.install_update(required, attestation=wrong, now=NOW)
        stale = attestation().model_copy(update={"expires_at": NOW})
        with pytest.raises(EdgeRuntimeError, match="stale"):
            runtime.install_update(required, attestation=stale, now=NOW)
        future = attestation().model_copy(update={"observed_at": NOW + timedelta(seconds=1)})
        with pytest.raises(EdgeRuntimeError, match="stale"):
            runtime.install_update(required, attestation=future, now=NOW)
        assert runtime.install_update(required, attestation=attestation(), now=NOW)
        with pytest.raises(EdgeRuntimeError, match="sequence"):
            runtime.install_update(
                package_update(
                    sequence=3,
                    previous=required.package.package_sha256,
                    required=AttestationLevel.HOST_VERIFIED,
                ),
                attestation=attestation(),
                now=NOW,
            )
    finally:
        store.close()


def test_compile_and_runtime_state_fail_closed(tmp_path: Path) -> None:
    store, runtime = _runtime(tmp_path)
    try:
        request = compilation_request()
        with pytest.raises(EdgeRuntimeError, match="no current"):
            runtime.compile(request)
        with pytest.raises(EdgeRuntimeError, match="fresh successful"):
            runtime.observe(BiometricReading(coherence=0.5))
        runtime.install_update(package_update(), now=NOW)

        wrong_payload = deepcopy(EXAMPLES["package_v1"])
        wrong_payload["package_id"] = "package.audio.other"
        wrong_payload["package_sha256"] = "0" * 64
        wrong_request = request.model_copy(
            update={"package": request.package.model_construct(**wrong_payload)}
        )
        with pytest.raises(EdgeRuntimeError, match="installed package"):
            runtime.compile(wrong_request)

        rejected = request.model_copy(
            update={
                "qualification": request.qualification.model_copy(
                    update={"status": QualificationStatus.REJECTED}
                )
            }
        )
        with pytest.raises(EdgeRuntimeError, match="rejected the runtime evidence"):
            runtime.compile(rejected)
        assert runtime.status().state is RuntimeState.STOPPED

        runtime.compile(request)
        assert runtime.enter_offline().state is RuntimeState.STOPPED
        with pytest.raises(EdgeRuntimeError, match="fresh successful"):
            runtime.observe(BiometricReading(coherence=0.5))
        for reason in ("", "x" * 129):
            with pytest.raises(EdgeRuntimeError, match="stop reason"):
                runtime.stop(reason)
    finally:
        store.close()


def test_signal_and_selective_disclosure_bounds(tmp_path: Path) -> None:
    store, runtime = _runtime(tmp_path)
    try:
        runtime.install_update(package_update(), now=NOW)
        runtime.compile(compilation_request())
        with pytest.raises(EdgeRuntimeError, match="channel count"):
            runtime.observe_stream((), 64.0)
        with pytest.raises(EdgeRuntimeError, match="shared non-trivial"):
            runtime.observe_stream(((1.0,),), 64.0)
        with pytest.raises(EdgeRuntimeError, match="shared non-trivial"):
            runtime.observe_stream(((1.0, 2.0), (1.0, 2.0, 3.0)), 64.0)
        oversized = (0.0,) * (MAX_SAMPLES_PER_CHANNEL + 1)
        with pytest.raises(EdgeRuntimeError, match="sample count"):
            runtime.observe_stream((oversized,), 64.0)

        expired = _policy(RuntimeEventKind.PROTOCOL_COMPILED).model_copy(update={"expires_at": NOW})
        with pytest.raises(EdgeRuntimeError, match="policy is expired"):
            runtime.build_sync_batch(expired, now=NOW)
        with pytest.raises(EdgeRuntimeError, match="UTC offset"):
            runtime.build_sync_batch(
                _policy(RuntimeEventKind.PROTOCOL_COMPILED),
                now=datetime(2026, 7, 30),
            )
        with pytest.raises(EdgeRuntimeError, match="no pending events"):
            runtime.build_sync_batch(_policy(RuntimeEventKind.PAYLOADS_DELETED), now=NOW)
    finally:
        store.close()


def test_sync_acknowledgement_and_deletion_require_exact_local_events(tmp_path: Path) -> None:
    store, runtime = _runtime(tmp_path)
    try:
        runtime.install_update(package_update(), now=NOW)
        batch = runtime.build_sync_batch(_policy(RuntimeEventKind.PACKAGE_INSTALLED), now=NOW)
        ack = acknowledgement(batch)
        wrong_ack = ack.model_copy(update={"batch_sha256": "f" * 64})
        with pytest.raises(EdgeRuntimeError, match="complete batch"):
            runtime.acknowledge_sync(batch, wrong_ack)
        runtime.acknowledge_sync(batch, ack)
        with pytest.raises(EdgeRuntimeError, match="pending local events"):
            runtime.acknowledge_sync(batch, ack)
        with pytest.raises(EdgeRuntimeError, match="only acknowledged"):
            runtime.delete_acknowledged_payloads(("evt-missing",))
    finally:
        store.close()


def test_unsigned_constructed_update_is_rejected_at_runtime(tmp_path: Path) -> None:
    store, runtime = _runtime(tmp_path)
    try:
        valid = package_update()
        unsigned_package = valid.package.model_copy(update={"signature": None})
        provisional = valid.model_copy(update={"package": unsigned_package})
        update = EdgePackageUpdate.model_construct(**provisional.__dict__)
        update_sha = edge_package_update_digest(update)
        object.__setattr__(update, "update_sha256", update_sha)
        with pytest.raises(EdgeRuntimeError, match="unsigned"):
            runtime.install_update(update, now=NOW)
    finally:
        store.close()


def test_runtime_rejects_naive_operator_time(tmp_path: Path) -> None:
    store, runtime = _runtime(tmp_path)
    try:
        with pytest.raises(EdgeRuntimeError, match="UTC offset"):
            runtime.install_update(package_update(), now=datetime(2026, 1, 1))
        assert TRUSTED_KEYS["edge-release"] == PUBLIC_KEY_B64
    finally:
        store.close()
