# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fenced Studio export settlement
"""Recover only verified published results or kernel-proven abandoned work."""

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
from fluctara.studio.export_store import StudioExportStore


def recover_studio_export(
    ledger: ResourceLedger,
    results: ResourceResults,
    jobs: StudioExportStore,
    owner: str,
    operation_id: str,
    *,
    export_guard: ResourceWorkerGuard | None = None,
) -> StudioExportJob:
    """Settle published output or release work only after real worker quiescence.

    Parameters
    ----------
    ledger, results, jobs
        Real shared billing custody. The caller keeps all stores open.
    owner, operation_id : str
        Exact owned job; this function neither admits nor renders replacement work.
    export_guard : ResourceWorkerGuard, optional
        Already-held exclusive export lease for pre-dispatch recovery. When omitted,
        recovery acquires its own lease, refusing any live child or controller.

    Returns
    -------
    StudioExportJob
        Verified terminal state, or an unchanged unstarted/terminal operation.

    Raises
    ------
    ResourceWorkersBusy
        A worker or encoder still holds the shared main resource guard.
    ResourceConflict, PHISealCorruption
        Admission, guard identity, encrypted result or prepared provenance cannot
        prove the outcome. Its reservation remains charged and custody survives.
    """
    operation = ledger.get(owner, operation_id)
    if operation.status == "reserved":
        identity = studio_export_attempt_identity(ledger.storage_path, owner, operation_id)
        if identity is None:
            return jobs.job(owner, operation_id)
        if export_guard is None:
            with inheritable_resource_worker_guard(
                ledger.storage_path + ".studio-export", exclusive=True
            ) as held:
                return recover_studio_export(
                    ledger, results, jobs, owner, operation_id, export_guard=held
                )
        actual = verify_inherited_resource_guard(
            ledger.storage_path + ".studio-export", export_guard.descriptor, exclusive=True
        )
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
    # This main guard also fences rights erasure and every other resource worker.
    with resource_worker_guard(ledger.storage_path, exclusive=True) as guard:
        operation = ledger.get(owner, operation_id)
        if operation.status != "started":
            return jobs.job(owner, operation_id)
        worker = ledger.guarded_worker(owner, operation_id, guard)
        try:
            stream = results.open_verified(owner, operation_id)
        except KeyError:
            cancelled = jobs.cancellation_requested(owner, operation_id)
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
