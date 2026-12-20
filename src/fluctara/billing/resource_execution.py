# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Resource dispatch and result reconciliation
"""Coordinate render work with persistent admission and result custody."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from fluctara.billing.resource_ledger import (
    ResourceConflict,
    ResourceIntent,
    ResourceLedger,
    ResourceOperation,
    ResourceReleased,
    TransactionCustody,
)
from fluctara.billing.resource_result_stream import VerifiedResultStream
from fluctara.billing.resource_results import ResourceResults, ResultReceipt
from fluctara.billing.resource_workers import ResourceWorkersBusy, resource_worker_guard
from fluctara.db.field_seal import PHISealCorruption, PHISealKeyUnset, phi_seal_enabled
from fluctara.logging import get_logger

logger = get_logger(__name__)

RenderedContent = bytes | Iterable[bytes]
"""A complete result as one byte string, or as ordered chunks produced while it is published."""

Render = Callable[[], tuple[RenderedContent, str] | tuple[RenderedContent, str, dict[str, str]]]
"""Renderer returning content, media type and optional retained headers.

Chunked content is consumed while it is sealed; an exception raised while producing a
chunk is a confirmed render failure and publishes nothing.
"""


class ResourcePending(RuntimeError):
    """A worker owns this operation; no complete retained result proves its outcome yet."""


class ResourceQueueWaiting(ResourceConflict):
    """Reserved work still holds a runnable queued request, so it is not abandoned."""


@dataclass(frozen=True)
class ResourceOutput:
    """Deliverable bytes and public operation receipt, excluding worker credentials."""

    operation: ResourceOperation
    data: bytes
    media_type: str
    headers: dict[str, str]


@dataclass(frozen=True)
class ResourceStream:
    """Verified bounded delivery and public receipt without worker credentials."""

    operation: ResourceOperation
    chunks: Iterator[bytes]
    media_type: str
    headers: dict[str, str]
    size: int
    sha256: str
    close: Callable[[], None]


def _settle_retained(
    ledger: ResourceLedger, operation: ResourceOperation, receipt: ResultReceipt
) -> ResourceOperation:
    """Match or atomically settle one fully verified retained receipt."""
    if operation.status == "succeeded":
        if (operation.artifact, operation.artifact_sha256) != (
            operation.operation_id,
            receipt.sha256,
        ):
            raise PHISealCorruption("Ledger settlement does not match retained result custody")
        return operation
    return ledger.finish(
        operation.owner,
        operation.operation_id,
        receipt.worker,
        artifact=operation.operation_id,
        sha256=receipt.sha256,
    )


def _retained(
    ledger: ResourceLedger, results: ResourceResults, operation: ResourceOperation
) -> ResourceOutput:
    """Verify a stored result and reconcile the publish-before-settle crash boundary."""
    if operation.status == "released":
        raise ResourceReleased("Resource work was cancelled before dispatch")
    try:
        receipt, data = results.read(operation.owner, operation.operation_id)
    except KeyError as exc:
        if operation.status in {"reserved", "started"}:
            raise ResourcePending("Resource work has no confirmed result yet") from exc
        raise PHISealCorruption("A completed resource result is missing") from exc
    operation = _settle_retained(ledger, operation, receipt)
    return ResourceOutput(operation, data, receipt.media_type, dict(receipt.headers))


def retrieve_resource(
    ledger: ResourceLedger, results: ResourceResults, owner: str, operation_id: str
) -> ResourceOutput:
    """Recover owned retained bytes without new admission, policy lookup or dispatch.

    Published-but-unsettled work reconciles using its retained worker receipt.
    Missing or unverifiable results never trigger replacement computation.
    """
    return _retained(ledger, results, ledger.get(owner, operation_id))


def retrieve_resource_stream(
    ledger: ResourceLedger, results: ResourceResults, owner: str, operation_id: str
) -> ResourceStream:
    """Verify and reconcile retained custody before returning bounded chunks.

    A file-backed result is validated in a stable dedicated SQLite transaction before
    the iterator can expose its first byte. Its verified encrypted envelopes move to
    an anonymous spool before that transaction closes. Closing the stream releases
    the spool; missing or corrupt custody never starts a successful response.
    """
    operation = ledger.get(owner, operation_id)
    if operation.status == "released":
        raise ResourceReleased("Resource work was cancelled before dispatch")
    stream: VerifiedResultStream
    try:
        stream = results.open_verified(operation.owner, operation.operation_id)
    except KeyError as exc:
        if operation.status in {"reserved", "started"}:
            raise ResourcePending("Resource work has no confirmed result yet") from exc
        raise PHISealCorruption("A completed resource result is missing") from exc
    try:
        operation = _settle_retained(ledger, operation, stream.receipt)
    except BaseException:
        stream.close()
        raise
    return ResourceStream(
        operation=operation,
        chunks=stream,
        media_type=stream.receipt.media_type,
        headers=dict(stream.receipt.headers),
        size=stream.receipt.size,
        sha256=stream.receipt.sha256,
        close=stream.close,
    )


def execute_resource(
    ledger: ResourceLedger,
    results: ResourceResults,
    intent: ResourceIntent,
    *,
    now: int,
    render: Render,
) -> ResourceOutput:
    """Dispatch once, retain the actual bytes and reconcile retries without rerendering.

    Parameters
    ----------
    ledger : ResourceLedger
        Shared operation admission store, owned by the application.
    results : ResourceResults
        Shared encrypted result custody, owned by the application.
    intent : ResourceIntent
        Server-derived policy and account-bound canonical render identity.
    now : int
        Server UTC epoch seconds for new admission.
    render : Render
        Generator returning content and media type. It must not persist external
        assets or perform irreversible side effects itself. Failure before its
        content is exhausted confirms this callback produced no retained asset.

    Returns
    -------
    ResourceOutput
        Verified retained output, including on a restarted worker's retry.

    Raises
    ------
    PHISealKeyUnset
        The key required to encrypt resource results is missing.
    ResourcePending
        An earlier worker owns an unresolved operation; do not automatically retry dispatch.

    Notes
    -----
    ``ResourceConflict`` — Admission conflicts or the original operation was
    explicitly released.

    ``PHISealError`` — Encryption or retained content cannot be verified; no
    replacement render occurs.
    """
    if not phi_seal_enabled():
        raise PHISealKeyUnset("Resource execution requires encrypted result custody")
    try:
        with resource_worker_guard(ledger.storage_path) as guard_identity:
            return _execute_guarded(ledger, results, intent, now, render, guard_identity)
    except ResourceWorkersBusy as exc:
        raise ResourcePending(str(exc)) from exc


def _execute_guarded(
    ledger: ResourceLedger,
    results: ResourceResults,
    intent: ResourceIntent,
    now: int,
    render: Render,
    guard_identity: str,
) -> ResourceOutput:
    """Keep the process guard held from admission through native work and settlement."""
    operation = ledger.reserve(intent, now=now)
    if operation.status == "released":
        raise ResourceReleased("Released resource intent requires a new deliberate operation")
    if operation.status in {"started", "succeeded"}:
        return _retained(ledger, results, operation)
    worker = ledger.start(intent.owner, operation.operation_id, guard_identity=guard_identity)
    if worker is None:
        return _retained(ledger, results, ledger.get(intent.owner, operation.operation_id))
    return _retained(ledger, results, render_started(ledger, results, operation, worker, render))


def render_started(
    ledger: ResourceLedger,
    results: ResourceResults,
    operation: ResourceOperation,
    worker: str,
    render: Render,
    *,
    before_release: Callable[[Exception], None] | None = None,
) -> ResourceOperation:
    """Render claimed work, publish it before settlement and return the settled operation.

    The result is sealed while the renderer produces it and is never read back: the
    publication receipt carries the digest that settles the ledger. Delivery verifies
    custody again when it opens the result.

    Parameters
    ----------
    ledger : ResourceLedger
        Application-owned admission and encrypted custody stores.
    results : ResourceResults
        Application-owned admission and encrypted custody stores.
    operation : ResourceOperation
        Operation whose ``start`` transition returned ``worker`` to this caller.
    worker : str
        Private settlement token; the caller must still hold its shared kernel guard.
    render : Render
        Generator; failure before its content is exhausted confirms no retained asset.
    before_release : Callable[[Exception], None] | None
        Receives a confirmed failure immediately before its reservation is
        released, so an observer never sees the release without its reason.
        Its own errors are suppressed and never prevent the release.

    Returns
    -------
    ResourceOperation
        The operation settled with the published result's digest.

    Raises
    ------
    Exception
        The renderer's own failure after the reservation was released, or a
        publication failure. Publication failure releases only when the result
        is confirmed absent; otherwise the operation stays charged for recovery.
    """
    owner, operation_id = operation.owner, operation.operation_id
    try:
        results.ensure_capacity()
        rendered = render()
        content, media_type = rendered[0], rendered[1]
        headers = rendered[2] if len(rendered) == 3 else {}
    except Exception as exc:
        _confirmed_failure(before_release, exc)
        ledger.release(owner, operation_id, worker=worker)
        raise
    chunks = (content,) if isinstance(content, bytes) else content
    try:
        receipt = results.publish_stream(
            owner, operation_id, worker, chunks, media_type, headers=headers
        )
    except Exception as exc:
        # A failed commit response can conceal successful publication. Only a
        # confirmed absent result permits releasing this completed callback.
        try:
            results.receipt(owner, operation_id)
        except KeyError:
            _confirmed_failure(before_release, exc)
            ledger.release(owner, operation_id, worker=worker)
        raise
    return _settle_retained(ledger, ledger.get(owner, operation_id), receipt)


def _confirmed_failure(observer: Callable[[Exception], None] | None, exc: Exception) -> None:
    """Report a confirmed failure without letting the observer block its release."""
    if observer is None:
        return
    try:
        observer(exc)
    except Exception:
        logger.exception("resource_failure_observer_failed")


def reconcile_resource(
    ledger: ResourceLedger,
    results: ResourceResults,
    owner: str,
    operation_id: str,
    *,
    keep_reserved: TransactionCustody | None = None,
) -> ResourceOperation:
    """Recover published output or release work proven abandoned under an exclusive guard.

    Caller authorization supplies the owner. Kernel quiescence and persisted guard
    identity are required for started work; unknown legacy workers remain charged.
    Corrupt retained bytes never authorize refund. No automatic redispatch occurs.
    ``keep_reserved`` runs inside the release transaction; a durable render queue
    uses it to refuse releasing reserved work that is waiting for a worker, which
    surfaces as ``ResourcePending``.
    """
    operation = ledger.get(owner, operation_id)
    if operation.status == "released":
        return operation
    try:
        return retrieve_resource(ledger, results, owner, operation_id).operation
    except ResourcePending:
        pass
    try:
        with resource_worker_guard(ledger.storage_path, exclusive=True) as identity:
            operation = ledger.get(owner, operation_id)
            if operation.status == "released":
                return operation
            try:
                return retrieve_resource(ledger, results, owner, operation_id).operation
            except ResourcePending:
                worker = (
                    ledger.guarded_worker(owner, operation_id, identity)
                    if operation.status == "started"
                    else None
                )
                try:
                    return ledger.release(owner, operation_id, worker=worker, within=keep_reserved)
                except ResourceQueueWaiting as exc:
                    raise ResourcePending(str(exc)) from exc
    except ResourceWorkersBusy as exc:
        raise ResourcePending(str(exc)) from exc
