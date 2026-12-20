# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One bounded Studio export child
"""Execute exactly one admitted frozen job under inherited kernel custody."""

from __future__ import annotations

import argparse
import signal
import time
from collections.abc import Iterator

from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.resource_workers import (
    inheritable_resource_worker_guard,
    verify_inherited_resource_guard,
)
from fluctara.contracts.studio_audiovisual import StudioAudiovisualSettings
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_leases import (
    mark_studio_export_clean_exit,
    read_studio_export_lease,
    studio_export_slot_path,
    studio_export_workspace,
)
from fluctara.studio.export_render import StudioExportRenderError, render_studio_export
from fluctara.studio.export_runtime import StudioExportRuntime
from fluctara.studio.export_store import StudioExportStore


class StudioExportCancelled(RuntimeError):
    """The admitted job has requested cancellation before complete publication."""


def execute_studio_export(
    runtime: StudioExportRuntime,
    operation_id: str,
    export_guard_descriptor: int,
    *,
    slot_index: int = 0,
) -> None:
    """Render one durable input, prepare provenance, publish bytes, then settle once.

    Parameters
    ----------
    runtime : StudioExportRuntime
        Explicit finite storage/execution settings supplied by the owned controller.
    operation_id : str
        Original ledger-selected input. Account and worker secrets are never argv.
    export_guard_descriptor : int
        Actual inherited exclusive export slot lease; never reopen a supposed live lease.
    slot_index : int
        Zero-based worker slot owning ``export_guard_descriptor`` (default ``0``).
        Optional.

    Raises
    ------
    Exception
        Dispatch, rendering or custody failed. The controller performs fenced
        recovery after real child/encoder quiescence; this child never guesses a refund.
    StudioExportRenderError
        The frozen render configuration cannot be honoured.

    Notes
    -----
    The independent process alarm bounds computation after controller death. Encoder
    processes inherit both guards and their own deadline. A SIGALRM-killed renderer
    therefore cannot permit redispatch while an encoder remains alive.
    """
    verify_inherited_resource_guard(
        studio_export_slot_path(runtime.billing_path, slot_index),
        export_guard_descriptor,
        exclusive=True,
    )
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    remaining, _ = signal.getitimer(signal.ITIMER_REAL)
    seconds = min(remaining, runtime.job_seconds) if remaining > 0 else runtime.job_seconds
    signal.setitimer(signal.ITIMER_REAL, seconds)
    deadline = time.monotonic() + seconds
    ledger = ResourceLedger(runtime.billing_path)
    results: ResourceResults | None = None
    jobs: StudioExportStore | None = None
    try:
        results = ResourceResults(runtime.billing_path)
        jobs = StudioExportStore(runtime.billing_path)
        owner = jobs.dispatch_owner(operation_id)
        with inheritable_resource_worker_guard(runtime.billing_path) as guard:
            worker = ledger.start(
                owner, operation_id, guard_identity=guard.identity, within=jobs.dispatch_custody()
            )
            if worker is None:
                return
            manifest = jobs.manifest(owner, operation_id)
            runtime.check_input(manifest)
            ffmpeg, timeout_command = runtime.codec_paths(manifest.settings.format)
            ffprobe = (
                runtime.audiovisual_probe_path()
                if isinstance(manifest.settings, StudioAudiovisualSettings)
                else None
            )
            current = studio_renderer_identity(
                ffmpeg=ffmpeg if manifest.settings.format != "wav" else None,
                ffprobe=ffprobe,
            )
            if current != manifest.renderer:
                raise StudioExportRenderError("Frozen Studio renderer identity is unavailable")

            def checkpoint() -> None:
                """Refuse requested cancellation or elapsed time before any further work."""
                assert jobs is not None
                if jobs.cancellation_requested(owner, operation_id):
                    raise StudioExportCancelled("Studio export cancellation requested")
                if time.monotonic() >= deadline:
                    raise StudioExportRenderError("Studio export execution budget elapsed")

            lease = read_studio_export_lease(runtime.billing_path, operation_id)
            workspace = studio_export_workspace(
                runtime.export_root,
                operation_id,
                lease.lease_count if lease is not None else 1,
            )
            rendered = render_studio_export(
                operation_id,
                manifest,
                workspace,
                checkpoint=checkpoint,
                max_master_bytes=runtime.max_master_bytes,
                max_audiovisual_bytes=runtime.max_audiovisual_bytes,
                codec_seconds=max(1, int(deadline - time.monotonic())),
                guard_descriptors=(export_guard_descriptor, guard.descriptor),
                ffmpeg=ffmpeg,
                ffprobe=ffprobe or runtime.ffprobe,
                timeout_command=timeout_command,
            )
            checkpoint()
            jobs.prepare_receipt(owner, operation_id, worker, rendered.receipt)

            def artifact_chunks() -> Iterator[bytes]:
                """Publish complete original bytes in bounded chunks, honoring cancellation."""
                with rendered.path.open("rb") as source:
                    for chunk in iter(lambda: source.read(262144), b""):
                        checkpoint()
                        yield chunk

            receipt = results.publish_stream(
                owner,
                operation_id,
                worker,
                artifact_chunks(),
                rendered.receipt.media_type,
                headers={"Content-Disposition": f'attachment; filename="{rendered.path.name}"'},
            )
            if (receipt.sha256, receipt.size) != (
                rendered.receipt.artifact.artifact_sha256,
                rendered.receipt.artifact.byte_length,
            ):
                raise StudioExportRenderError(
                    "Published Studio artifact differs from measured output"
                )
            # Publication wins cancellation. No post-publication cancellation check.
            ledger.finish(owner, operation_id, worker, artifact=operation_id, sha256=receipt.sha256)
    except Exception:
        mark_studio_export_clean_exit(runtime.billing_path, operation_id)
        raise
    finally:
        if jobs is not None:
            jobs.close()
        if results is not None:
            results.close()
        ledger.close()
        signal.setitimer(signal.ITIMER_REAL, 0)


def main() -> int:
    """Consume controller-only arguments without printing private input or exception text."""
    parser = argparse.ArgumentParser(description="Execute one owned Studio export")
    parser.add_argument("--runtime", required=True)
    parser.add_argument("--operation", required=True)
    parser.add_argument("--guard", type=int, required=True)
    parser.add_argument("--slot", type=int, default=0)
    arguments = parser.parse_args()
    try:
        runtime = StudioExportRuntime.model_validate_json(arguments.runtime)
        execute_studio_export(
            runtime,
            arguments.operation,
            arguments.guard,
            slot_index=arguments.slot,
        )
    except Exception:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
