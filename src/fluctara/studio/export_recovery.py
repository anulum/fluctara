# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fenced Studio export settlement
"""Recover only verified published results or kernel-proven abandoned work."""

from __future__ import annotations

from fluctara.billing.resource_ledger import ResourceConflict, ResourceLedger
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.resource_workers import (
    ResourceWorkerGuard,
    inheritable_resource_worker_guard,
    resource_worker_guard,
    verify_inherited_resource_guard,
)
from fluctara.contracts.studio_export import StudioExportJob
from fluctara.db.field_seal import PHISealCorruption
from fluctara.studio.export_attempts import studio_export_attempt_identity
from fluctara.studio.export_leases import (
    StudioExportLease,
    re_lease_custody,
    read_studio_export_lease,
    studio_export_slot_path,
)
from fluctara.studio.export_store import StudioExportStore


def _settle_fenced_started(
    ledger: ResourceLedger,
    results: ResourceResults,
    jobs: StudioExportStore,
    owner: str,
    operation_id: str,
    worker: str,
    lease: StudioExportLease | None,
    *,
    allow_re_lease: bool,
    max_crash_re_leases: int,
) -> StudioExportJob:
    """Finish a verified publication, re-lease once after abnormal crash, or settle terminally."""
    try:
        stream = results.open_verified(owner, operation_id)
    except KeyError:
        cancelled = jobs.cancellation_requested(owner, operation_id)
        if (
            not cancelled
            and allow_re_lease
            and lease is not None
            and not lease.clean_exit
            and lease.lease_count <= max_crash_re_leases
        ):
            ledger.requeue_abandoned(
                owner,
                operation_id,
                worker=worker,
                within=re_lease_custody(operation_id, max_crash_re_leases=max_crash_re_leases),
            )
            return jobs.job(owner, operation_id)
        ledger.release(
            owner,
            operation_id,
            worker=worker,
            within=jobs.terminal_custody(
                "cancelled" if cancelled else "failed",
                None if cancelled else "Studio export stopped before retaining a complete file",
            ),
        )
    else:
        try:
            prepared = jobs.prepared_receipt(owner, operation_id)
            retained = stream.receipt
            if (
                prepared is None
                or retained.worker != worker
                or retained.sha256 != prepared.artifact.artifact_sha256
                or retained.size != prepared.artifact.byte_length
                or retained.media_type != prepared.media_type
            ):
                raise PHISealCorruption("Retained Studio export differs from prepared output")
            ledger.finish(
                owner, operation_id, worker, artifact=operation_id, sha256=retained.sha256
            )
        finally:
            stream.close()
    return jobs.job(owner, operation_id)


def recover_studio_export(
    ledger: ResourceLedger,
    results: ResourceResults,
    jobs: StudioExportStore,
    owner: str,
    operation_id: str,
    *,
    export_guard: ResourceWorkerGuard | None = None,
    slot_index: int = 0,
    allow_re_lease: bool = False,
    max_crash_re_leases: int = 1,
) -> StudioExportJob:
    """Settle published output, re-lease an abnormally crashed job once, or release abandoned work.

    Parameters
    ----------
    ledger : ResourceLedger
        Real shared billing custody. The caller keeps all stores open.
    results : ResourceResults
        Real shared billing custody. The caller keeps all stores open.
    jobs : StudioExportStore
        Real shared billing custody. The caller keeps all stores open.
    owner : str
        Exact owned job; this function neither admits nor renders replacement work.
    operation_id : str
        Exact owned job; this function neither admits nor renders replacement work.
    export_guard : ResourceWorkerGuard | None
        Already-held exclusive export slot lease. When omitted, recovery acquires its
        own lease, refusing any live child or controller.
        Optional.
    slot_index : int
        Zero-based worker slot corresponding to ``export_guard`` (default ``0``).
        Optional.
    allow_re_lease : bool
        When ``True``, an abnormally terminated (``clean_exit == False``) started job
        with no published output and ``lease_count <= max_crash_re_leases`` is returned
        to ``queued`` once instead of settling terminally as failed. Defaults to
        ``False`` so direct operator/test recovery settles terminally.
        Optional.
    max_crash_re_leases : int
        Maximum automatic re-leases allowed per job when ``allow_re_lease`` is ``True``.
        Optional.

    Returns
    -------
    StudioExportJob
        Verified terminal state, re-queued job, or unchanged unstarted/terminal operation.

    Raises
    ------
    ResourceConflict
        The launch guard does not match the export being recovered.

    Notes
    -----
    ``ResourceWorkersBusy`` — A worker or encoder still holds the incompatible
    kernel guard.

    ``ResourceConflict, PHISealCorruption`` — Admission, guard identity, encrypted
    result or prepared provenance cannot prove the outcome. Its reservation remains
    charged and custody survives.
    """
    operation = ledger.get(owner, operation_id)
    lease = read_studio_export_lease(ledger.storage_path, operation_id)
    if operation.status == "reserved":
        identity = studio_export_attempt_identity(ledger.storage_path, owner, operation_id)
        if identity is None:
            return jobs.job(owner, operation_id)
        effective_slot = lease.slot_index if lease is not None else slot_index
        slot_path = studio_export_slot_path(ledger.storage_path, effective_slot)
        if export_guard is None:
            with inheritable_resource_worker_guard(slot_path, exclusive=True) as held:
                return recover_studio_export(
                    ledger,
                    results,
                    jobs,
                    owner,
                    operation_id,
                    export_guard=held,
                    slot_index=effective_slot,
                    allow_re_lease=allow_re_lease,
                    max_crash_re_leases=max_crash_re_leases,
                )
        actual = verify_inherited_resource_guard(slot_path, export_guard.descriptor, exclusive=True)
        if actual != identity:
            raise ResourceConflict("Studio export launch guard identity changed")
        cancelled = jobs.cancellation_requested(owner, operation_id)
        ledger.release(
            owner,
            operation_id,
            within=jobs.terminal_custody(
                "cancelled" if cancelled else "failed",
                None if cancelled else "Studio export stopped before dispatch",
            ),
        )
        return jobs.job(owner, operation_id)
    if operation.status != "started":
        return jobs.job(owner, operation_id)

    # Per-slot kernel fencing: when the caller holds this job's exclusive slot guard
    # matching the persisted slot lock identity, quiescence of this child and its
    # encoders is proven without blocking other parallel export slots.
    if export_guard is not None and lease is not None and lease.slot_index == slot_index:
        slot_path = studio_export_slot_path(ledger.storage_path, slot_index)
        actual = verify_inherited_resource_guard(slot_path, export_guard.descriptor, exclusive=True)
        if actual != lease.slot_lock_identity:
            raise ResourceConflict("Studio export slot guard identity changed")
        with resource_worker_guard(ledger.storage_path, exclusive=False) as main_guard:
            worker = ledger.guarded_worker(owner, operation_id, main_guard)
            return _settle_fenced_started(
                ledger,
                results,
                jobs,
                owner,
                operation_id,
                worker,
                lease,
                allow_re_lease=allow_re_lease,
                max_crash_re_leases=max_crash_re_leases,
            )

    # Global exclusive guard fallback for legacy unleased jobs or direct calls.
    with resource_worker_guard(ledger.storage_path, exclusive=True) as guard:
        operation = ledger.get(owner, operation_id)
        if operation.status != "started":
            return jobs.job(owner, operation_id)
        worker = ledger.guarded_worker(owner, operation_id, guard)
        return _settle_fenced_started(
            ledger,
            results,
            jobs,
            owner,
            operation_id,
            worker,
            lease,
            allow_re_lease=allow_re_lease,
            max_crash_re_leases=max_crash_re_leases,
        )
