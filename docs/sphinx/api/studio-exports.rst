.. SPDX-License-Identifier: AGPL-3.0-or-later
   Commercial license available
   © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
   © Code 2020–2026 Miroslav Šotek. All rights reserved.
   ORCID: 0009-0009-3560-0851
   Contact: www.anulum.li | protoscience@anulum.li
   Fluctara — Studio audio export API

Saved Studio audio exports
==========================

The authenticated job API freezes exact saved revisions, reserves existing account
export capacity and delivers verified owned WAV, FLAC or MP3 files. See
:doc:`../userguide/studio` for controls and receipt interpretation.

HTTP routes
-----------

All paths below are relative to ``/api/v1/studio/exports``; the collection has no
trailing slash. Current authentication is required for every request.

* ``POST`` submits ``idempotency_key``, ``project_id``, ``revision``,
  ``content_sha256`` and ``settings`` (format, bit depth, cycles); returns 202.
* ``GET`` pages owned jobs with ``limit`` (1–100) and exclusive ``after`` cursor.
* ``GET /{operation_id}`` reads actual original state and provenance.
* ``POST /{operation_id}/cancel`` requests cancellation, retaining charge until
  computation stops; published completion wins a later cancellation.
* ``POST /{operation_id}/download-access`` signs 120-second file/account permission.
* ``GET /{operation_id}/download`` requires current authentication plus
  ``X-Fluctara-Export-Ticket``; private no-store output declares length/type/digests.

Exact retries return original custody even when admission is disabled. Foreign
or missing records return 404, changed identity 409, invalid settings 422,
capacity exhaustion 429, unavailable renderer/codec/custody or disabled admission
503, and retired-account processing 403. Raw exception text is never returned.

Supported execution and custody
-------------------------------

WAV supports 16/24-bit integer and 32-bit float masters; FLAC supports 16/24 bits;
MP3 compresses the selected master at 320 kbps only at saved rates ``32000``, ``44100``
and ``48000`` Hz, refusing implicit bitrate reduction or resampling.
Looping timelines permit an explicit 1–32 cycles. Linked audio, ambient, visual
and video sources remain unavailable. Admission verifies both native timeline
interfaces and the actual compressed encoder before quota reservation.

Configure explicit private non-system-filesystem billing/export storage and the
existing PHI key. Supported filesystems are ext2/3/4, XFS, Btrfs, F2FS and ZFS;
RAM-backed and kernel pseudo filesystems refuse before storage initialization.
Admission defaults off; default bounds are 300 seconds of audio,
128 MiB of PCM master and 120 seconds of execution. Codec artifacts use Linux ``prlimit`` for a kernel file limit. Diagnostics from
the encoder and supervisor share a bounded pipe drain (master bound plus65536bytes);
compressed output is fsynced before publication. Retain schema, keys, encrypted
originals and named partials during rollback. Disabling admission leaves owned
reads/downloads and original-work restart recovery available. Account retirement
blocks optional processing under the existing billing retention decision, including
when a component hold retains its content; it does
not claim physical or backup erasure. Backups preserve retirement fences, launch
attempts and original job and result custody. The startup deadline is armed before
renderer imports and is not renewed after imports. A durable launch attempt
precedes child creation; restart recovers it under the original exclusive export
guard instead of redispatching an uncertain reservation. Pre-dispatch failure
releases capacity only after actual guard quiescence. A changed guard inode refuses
recovery and preserves the reservation. Parallel rendering runs against the file-backed SQLite ledger (``BEGIN IMMEDIATE``) bounded by ``FLUCTARA_STUDIO_EXPORT_WORKERS`` (1–8, default 1) with independent per-slot exclusive guard files (``.studio-export`` for slot 0 and ``.studio-export.slot-<k>`` for slots 1–7); restarting with fewer slots recovers abandoned higher-slot leases under their original guards and counts still-live inherited higher-slot children toward the reduced slot limit so concurrent renders never exceed ``FLUCTARA_STUDIO_EXPORT_WORKERS``. Optional kernel ``RLIMIT_CPU`` (``FLUCTARA_STUDIO_EXPORT_CPU_SECONDS``) and ``RLIMIT_AS`` (``FLUCTARA_STUDIO_EXPORT_MEMORY_BYTES``, 32 MiB–64 GiB) enforcement is armed by the bootstrap prior to renderer imports, with bounded crash re-leasing via ``FLUCTARA_STUDIO_EXPORT_MAX_RELEASES`` (0–3, default 1) into a new ``<operation_id>.attempt-<n>`` workspace that preserves earlier partials.

Native endpoint and contract reference
--------------------------------------

.. automodule:: fluctara.api.v1.studio_exports
   :members: submit_export, list_exports, read_export, cancel_export, download_access, download_export

.. automodule:: fluctara.contracts.studio_export
   :members: ExportSettings, ExportRendererIdentity, StudioExportManifest, StudioExportReceipt, StudioExportJob, StudioExportPage, StudioExportDownloadAccess, SubmitStudioExport, studio_export_manifest_digest

.. automodule:: fluctara.studio.export_runtime
   :members: StudioExportRuntime, StudioExportRuntimeUnavailable

.. automodule:: fluctara.studio.export_codec
   :members: encode_studio_master, StudioExportRenderError

Worker lifecycle and recovery
-----------------------------

The application owns its billing connections until the worker confirms exit.
A shutdown timeout preserves those connections; a later join cannot withdraw
an earlier cancellation. Launch metadata records technical process custody,
not another quota or worker token.

.. automodule:: fluctara.studio.export_lifecycle
   :members: StudioExportStores, open_studio_export_stores, studio_export_worker, resume_studio_exports, stop_studio_exports

.. automodule:: fluctara.studio.export_worker
   :members: StudioExportWorker

.. automodule:: fluctara.studio.export_attempts
   :members: record_studio_export_attempt, studio_export_attempt_identity, unstarted_studio_export_attempts

.. automodule:: fluctara.studio.export_leases
   :members: StudioExportLease, POSTGRESQL_SKIP_LOCKED_CLAIM_SQL, studio_export_slot_path, studio_export_workspace, read_studio_export_lease, mark_studio_export_clean_exit, unstarted_attempts_for_slot, started_operations_for_slot, orphaned_lease_slots, re_lease_custody

.. automodule:: fluctara.studio.export_recovery
   :members: recover_studio_export

Procedural parity and cost measurements
----------------------------------------

The native backend uses the maintained ``RustStudioTonalStream`` and
``RustStudioNoiseStream`` bindings. Each call generates at most 65536 frames;
consecutive calls retain phase or random/filter state, and reset restores the
original state. Live frequency and amplitude retuning
(``set_frequencies_and_amplitude``, ``set_amplitude``, browser worklet
``update`` messages, and ``WasmAudioSynthesizer`` block updates) glides
linearly per sample across 12 ms so parameter steps emit no click or zipper
artefact while constant-parameter renders remain bit-identical. Scene crossfade
boundaries apply correlation-aware curve selection (``boundary_curve`` /
``scenes_are_correlated``): authored ``raised-cosine`` boundaries retain
equal-power ``sin``/``cos`` weights for uncorrelated scenes and switch to the
C1-smooth ``equal-gain`` Hann pair when adjacent tonal scenes share a carrier
within 0.5 Hz (on a binaural boundary where only one ear matches within 0.5 Hz,
both channels use ``equal-gain`` to keep the correlated ear peak-safe, trading
an approximate -3 dB midpoint power dip on the uncorrelated ear). The explicitly selected Python backend is a numerical reference.
Native absence or an older extension cannot silently substitute that reference
for required timeline rendering. Shipped browser worklets replay a duplicate
quantum's PCM and refuse contradictory same-quantum output shapes.

.. automodule:: fluctara.studio.export_streams
   :members: TonalConfiguration, NoiseConfiguration, TonalStream, NoiseStream, StudioNativeUnavailable

The Python ``benchmarks/benchmark_studio_exports.py``, Rust ``studio_stream``
Criterion benchmark and frontend ``benchmarks/studio-exports.mjs`` measure the
same nine 48000-frame workloads. Python and Node require an explicit absolute
output path and refuse overwriting an existing receipt. These stream measurements
exclude codecs, encrypted publication and network work; comparisons disclose
compiler profiles and concurrent host load. Separate complete local pipeline
observations exercise 1-, 30- and 300-second WAV/FLAC/MP3 jobs through admission,
native execution, encrypted publication, renewed permission/download and decode.
Local measurements establish observed behaviour on that host, not hosted capacity
or an unlimited-export promise.
