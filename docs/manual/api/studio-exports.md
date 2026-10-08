<!-- SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Studio audio export API -->

# Saved Studio audio exports

All routes require current authentication and use `/api/v1/studio/exports`. An optional `X-Fluctara-Account-ID` must match that authenticated account. Owner identity and renderer identity cannot be supplied by callers.

| Method and path | Behavior |
| --- | --- |
| `POST /api/v1/studio/exports` | Freeze and admit an exact owned saved revision; return 202, including original replay. |
| `GET /api/v1/studio/exports?limit=25&after=OPERATION` | Read 1–100 owned jobs with an exclusive operation cursor. |
| `GET /api/v1/studio/exports/{operation_id}` | Read original input, current durable state and completed provenance. |
| `POST /api/v1/studio/exports/{operation_id}/cancel` | Request cancellation; running work remains charged until confirmed quiescence. |
| `POST /api/v1/studio/exports/{operation_id}/download-access` | Obtain a purpose-specific ticket expiring after 120 seconds. |
| `GET /api/v1/studio/exports/{operation_id}/download` | Deliver the completed file with current authentication and `X-Fluctara-Export-Ticket`. |

Submission includes `idempotency_key`, `project_id`, positive `revision`, exact `content_sha256`, and `settings`: `format` (`wav`, `flac`, `mp3`), `bit_depth` (16, 24, 32), `cycles` (1–32). Defaults are WAV, 24-bit and one cycle. Float FLAC and unauthored repetition refuse. Linked sources refuse rather than produce an incomplete mix. Timeline admission requires both maintained native Studio stream interfaces; compressed admission verifies the actual installed FFmpeg encoder before reserving quota. Generator admission uses the existing six normalized generator owners. MP3 preserves 320 kbps only at 32000, 44100 and 48000 Hz; other saved rates refuse rather than silently reduce bitrate or resample.

A retry key is scoped to the account. Identical input returns the same original job before current admission, renderer or space checks; changing frozen input under that key returns 409. Each job retains an encrypted original portable revision, explicit quality, measured source/runtime hashes and derived frame declarations. State is `queued`, `running`, `succeeded`, `failed` or `cancelled`. `cancellation_requested` acknowledges intent; it is not proof of worker exit. Only succeeded jobs carry a completed receipt; only failed jobs carry an authored failure reason.

Completed receipts bind the manifest, operation, filename, encoded bytes and canonical PCM SHA-256. They retain rate, frames, stereo channels, master precision, codec and actual pre-clamp sample observations. No extra normalization or loudness claim is made. Download responses use `private, no-store`, attachment names, exact content length/media type and file/PCM digest headers. Permission travels in a header, never in the URL; a ticket does not replace current authentication or account ownership.

Missing/foreign input returns 404; changed input/state returns 409; invalid settings return 422; exhausted export capacity returns 429; disabled admission, unqualified renderer/codec or unavailable custody returns 503. A retired account returns 403 even with an older valid token or ticket. Exceptions use fixed caller-safe sentences.

## Operator custody and rollback

Configure `FLUCTARA_BILLING_DB_PATH` and `FLUCTARA_STUDIO_EXPORT_ROOT` explicitly on approved durable storage outside the system filesystem. Supported filesystems are ext2/3/4, XFS, Btrfs, F2FS and ZFS; RAM-backed and kernel pseudo filesystems refuse before storage initialization. The export root must be private (0700); encrypted retained assets use the existing billing database and `FLUCTARA_PHI_ENCRYPTION_KEY`. Working files remain in named operation directories, including failures. Studio exports add no separate membership policy or quota ledger. Schema initialization adds versioned Studio job and retirement tables without rewriting existing resource operations.

`FLUCTARA_STUDIO_EXPORTS_ENABLED` defaults to `false`. Defaults are 300 seconds of authored output (`FLUCTARA_STUDIO_EXPORT_DURATION_SECONDS`), 128 MiB of PCM master (`FLUCTARA_STUDIO_EXPORT_MASTER_BYTES`) and 120 seconds of worker execution (`FLUCTARA_STUDIO_EXPORT_JOB_SECONDS`). Limits are finite; filesystem and encrypted-result budgets can still refuse publication. Each codec artifact and diagnostic file has a kernel-enforced size ceiling of the configured master bound plus 65536 bytes, and compressed output is fsynced before publication. `FLUCTARA_STUDIO_EXPORT_FFMPEG` and `FLUCTARA_STUDIO_EXPORT_TIMEOUT` select installed local FFmpeg and GNU timeout executables; the Linux `prlimit` utility must also be installed. WAV needs neither. One worker lease fences the controller and its inherited child/encoder descriptors. Recovery settles only verified publication after actual process quiescence; unknown or corrupt custody stays charged for review.

Disable new admission for rollback, retain storage/schema/keys and allow existing jobs to drain or confirm cancellation. Application restart resumes original queued/started work independently of new admission. Changing active execution configuration requires restart. Never delete retained assets or partials as a rollback shortcut. Privacy export includes frozen inputs and prepared/completed receipts. Billing's current owner retention decision preserves those records; retirement blocks new optional processing without claiming deletion, including under a component retention hold. Backup/restore procedures must preserve retirement fences, launch attempts and original job and result custody. The startup deadline is armed before renderer imports and is not renewed after imports. A durable launch attempt precedes child creation; restart recovers it under the original exclusive export guard instead of redispatching an uncertain reservation. Pre-dispatch failure releases capacity only after actual guard quiescence. A changed guard inode refuses recovery and preserves the reservation.

## Procedural parity and cost measurements

`fluctara.studio.export_streams` exposes bounded `TonalStream` and `NoiseStream` calls with frozen `TonalConfiguration` and `NoiseConfiguration`. The native backend uses the maintained `RustStudioTonalStream` and `RustStudioNoiseStream` bindings. Each call generates at most 65536 frames; consecutive calls retain phase or random/filter state, and reset restores the original state. The explicitly selected Python backend is a numerical reference. Native absence or an older extension cannot silently substitute that reference for required timeline rendering. Shipped browser worklets retain the same PCM for a duplicate quantum and refuse contradictory same-quantum output shapes.

`benchmarks/benchmark_studio_exports.py`, the Rust `studio_stream` Criterion benchmark, and the frontend `benchmarks/studio-exports.mjs` measure the same nine 48000-frame workloads. The Python and Node commands require an explicit absolute output path and refuse overwriting an existing receipt. These stream measurements exclude codecs, encrypted publication and network work; different compiler profiles and concurrent host load must be stated with comparisons. Complete local pipeline observations separately exercise 1-, 30- and 300-second WAV/FLAC/MP3 jobs through admission, native execution, encrypted publication, renewed download permission and decode. Local measurements establish observed behavior on that host, not hosted capacity or an unlimited-export promise.
