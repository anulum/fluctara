<!-- SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Studio audio export API -->

# Saved Studio audio and audiovisual exports

All routes require current authentication and use `/api/v1/studio/exports`. An optional `X-Fluctara-Account-ID` must match that authenticated account. Owner identity and renderer identity cannot be supplied by callers.

| Method and path | Behaviour |
| --- | --- |
| `POST /api/v1/studio/exports` | Freeze and admit an exact owned saved revision; return 202, including original replay. |
| `GET /api/v1/studio/exports/capabilities` | Discover actual audiovisual admission, bounded geometry and server-owned figure choices; reserves no job. |
| `GET /api/v1/studio/exports?limit=25&after=OPERATION` | Read 1–100 owned jobs with an exclusive operation cursor. |
| `GET /api/v1/studio/exports/{operation_id}` | Read original input, current durable state and completed provenance. |
| `POST /api/v1/studio/exports/{operation_id}/cancel` | Request cancellation; running work remains charged until confirmed quiescence. |
| `POST /api/v1/studio/exports/{operation_id}/download-access` | Obtain a purpose-specific ticket expiring after 120 seconds. |
| `GET /api/v1/studio/exports/{operation_id}/download` | Deliver the completed file with current authentication and `X-Fluctara-Export-Ticket`. |

Submission includes `idempotency_key`, `project_id`, positive `revision`, exact `content_sha256`, and `settings`: `format` (`wav`, `flac`, `mp3`), `bit_depth` (16, 24, 32), `cycles` (1–32). Defaults are WAV, 24-bit and one cycle. Float FLAC and unauthored repetition refuse. Linked sources refuse rather than produce an incomplete mix. Timeline admission requires both maintained native Studio stream interfaces; compressed admission verifies the actual installed FFmpeg encoder before reserving quota. Generator admission uses the existing six normalised generator owners. MP3 preserves 320 kbps only at 32000, 44100 and 48000 Hz; other saved rates refuse rather than silently reduce bitrate or resample.

A retry key is scoped to the account. Identical input returns the same original job before current admission, renderer or space checks; changing frozen input under that key returns 409. Each job retains an encrypted original portable revision, explicit quality, measured source/runtime hashes and derived frame declarations. State is `queued`, `running`, `succeeded`, `failed` or `cancelled`. `cancellation_requested` acknowledges intent; it is not proof of worker exit. Only succeeded jobs carry a completed receipt; only failed jobs carry an authored failure reason.

Completed receipts bind the manifest, operation, filename, encoded bytes and canonical PCM SHA-256. They retain rate, frames, stereo channels, master precision, codec and actual pre-clamp sample observations. No extra normalisation or loudness claim is made. Download responses use `private, no-store`, attachment names, exact content length/media type and file/PCM digest headers. Permission travels in a header, never in the URL; a ticket does not replace current authentication or account ownership.

Missing/foreign input returns 404; changed input/state returns 409; invalid settings return 422; exhausted export capacity returns 429; disabled admission, unqualified renderer/codec or unavailable custody returns 503. A retired account returns 403 even with an older valid token or ticket. Exceptions use fixed caller-safe sentences.

## Audiovisual request and delivery

An explicit `settings.format: "audiovisual"` adds a `video` record while preserving the original standalone audio settings and canonical manifests. Example settings, alongside the same owned `project_id`, `revision`, `content_sha256` and retry key:

```json
{
  "format": "audiovisual",
  "bit_depth": 24,
  "cycles": 1,
  "video": {
    "width": 1280,
    "height": 720,
    "frame_rate": {"numerator": 30000, "denominator": 1001},
    "scenes": [
      {"start_audio_frame": 0, "figure": "spiral-right", "seed": 0}
    ]
  }
}
```

Dimensions are even, width 640–1920 and height 360–1080. Frame-rate numerator is 1–60000, denominator 1–1001, the fraction is reduced and its value lies in 1–60 FPS. One to 64 cues begin at zero, strictly increase, remain inside original audio and each reach a video frame. Seeds are unsigned 32-bit integers. `GET /capabilities` supplies actual field identifiers and titles from the existing deliverable server palette/vocabulary. Unknown, browser-only and consent-gated fields refuse. This artistic exporter does not admit deliberate modulation. Supported original AAC rates are 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200 and 96000 Hz; other rates refuse without resampling.

New frozen manifests use `fluctara.studio-audiovisual-export.v1`, renderer `fluctara.studio-audiovisual-renderer.v1` and receipts `fluctara.studio-audiovisual-export-receipt.v1`. Mismatched format/schema/renderer declarations refuse. The same encrypted stores retain these versioned records; no new database migration or historical-row rewrite is required. Same-key original replay precedes current admission checks, including disabling audiovisual admission. Frozen identity includes the complete scene settings and actual field-source, native/runtime and FFmpeg/ffprobe identities.

For N audio frames at R Hz and p/q FPS, video count is ceil(N*p/(R*q)); frame k maps to floor(k*R*q/p). A cue begins on its original sample coordinate, and its decorative angle is 2π*((seed/2^32 + elapsed_audio_frames/(16*R)) mod 1). First/last/transition pixels reconstruct independently of seek history. Every encoded video packet PTS is checked against this rational clock. MP4 video timescale is p; movie timescale is R so AAC edit durations retain exact original sample ticks. Preview audio is trimmed to min(N, floor(preview_video_count*q*R/p)) samples; it is not implicitly resampled. The lossless master's actual decoded PCM bytes and SHA-256 must match the original master exactly. MP4 AAC remains explicitly lossy.

Completed files use `application/zip` with a `.zip` attachment. The fixed-role ZIP_STORED package contains `master.nut`, `upload.mp4`, `preview.mp4`, `poster.png`, `audio.wav`, `delivery.json` and `review.txt`. Entries use fixed timestamps and ordinary-file permissions; no caller-provided archive paths or extraction are accepted. The lossless master retains original full-range RGB values; its NUT container does not embed a colour profile, so the delivery document declares the sRGB palette interpretation explicitly. MP4 carries BT.709 tags. The package binds the original manifest, every asset's byte count/SHA-256, sources, software licence, measured duration/frame/screening observations and a publication draft for owner review. This grants no source-media permissions or publication authority. Exact cross-platform encoded-byte equality and physical display qualification are not claimed.

All actual decoded frames, including scene transitions, must retain the original digital screening limits. An individually deliverable figure does not qualify every abrupt transition. Missing, changed or interrupted media refuses success; named partials remain in original job custody. Downloads and client previews use the existing authenticated expiring ticket and whole-file digest. The client additionally checks the fixed archive structure, original inner manifest and selected poster/preview hashes before creating bounded temporary Blob URLs.

## Operator custody and rollback

Configure `FLUCTARA_BILLING_DB_PATH` and `FLUCTARA_STUDIO_EXPORT_ROOT` explicitly on approved durable storage outside the system filesystem. Supported filesystems are ext2/3/4, XFS, Btrfs, F2FS and ZFS; RAM-backed and kernel pseudo filesystems refuse before storage initialisation. The export root must be private (0700); encrypted retained assets use the existing billing database and `FLUCTARA_PHI_ENCRYPTION_KEY`. Working files remain in named operation directories, including failures. Studio exports add no separate membership policy or quota ledger. Schema initialisation adds versioned Studio job and retirement tables without rewriting existing resource operations.

`FLUCTARA_STUDIO_EXPORTS_ENABLED` defaults to `false`. Defaults are 300 seconds of authored output (`FLUCTARA_STUDIO_EXPORT_DURATION_SECONDS`), 128 MiB of PCM master (`FLUCTARA_STUDIO_EXPORT_MASTER_BYTES`) and 120 seconds of worker execution (`FLUCTARA_STUDIO_EXPORT_JOB_SECONDS`). Limits are finite; filesystem and encrypted-result budgets can still refuse publication. Each codec artefact and diagnostic file has a kernel-enforced size ceiling of the configured master bound plus 65536 bytes, and compressed output is fsynced before publication. `FLUCTARA_STUDIO_EXPORT_FFMPEG` and `FLUCTARA_STUDIO_EXPORT_TIMEOUT` select installed local FFmpeg and GNU timeout executables; the Linux `prlimit` utility must also be installed. WAV needs neither. Up to `FLUCTARA_STUDIO_EXPORT_WORKERS` (`1–8`, default `1`) parallel export slots run concurrently against the file-backed SQLite ledger (`BEGIN IMMEDIATE`), each fenced by its own exclusive per-slot kernel guard file (`.studio-export` for slot `0` and `.studio-export.slot-<k>` for slots `1–7`) alongside a shared main guard. Restarting with a lower worker count recovers any abandoned higher-slot leases under their original slot guards and counts still-live inherited higher-slot children against the reduced worker limit so total active renders never exceed `FLUCTARA_STUDIO_EXPORT_WORKERS`. (`fluctara.studio.export_leases.POSTGRESQL_SKIP_LOCKED_CLAIM_SQL` records the matching SQL template for a future PostgreSQL port and is not executed by the current SQLite controller.) Optional per-job kernel limits `FLUCTARA_STUDIO_EXPORT_CPU_SECONDS` (`RLIMIT_CPU`) and `FLUCTARA_STUDIO_EXPORT_MEMORY_BYTES` (`RLIMIT_AS`, `32 MiB–64 GiB`) are armed by the bootstrap before importing renderer dependencies. Recovery settles verified publication after actual process quiescence; an abnormally killed unpublished job (`clean_exit = 0`, e.g. `SIGKILL`) is re-leased up to `FLUCTARA_STUDIO_EXPORT_MAX_RELEASES` times (`0–3`, default `1`) into a fresh `<operation_id>.attempt-<n>` workspace without deleting prior partials, while deterministic errors, cancellations, and resource-limit exits settle terminally; unknown or corrupt custody stays charged for review.

Disable new admission for rollback, retain storage/schema/keys and allow existing jobs to drain or confirm cancellation. Application restart resumes original queued/started work independently of new admission. Changing active execution configuration requires restart. Never delete retained assets or partials as a rollback shortcut. Privacy export includes frozen inputs and prepared/completed receipts. Billing's current owner retention decision preserves those records; retirement blocks new optional processing without claiming deletion, including under a component retention hold. Backup/restore procedures must preserve retirement fences, launch attempts and original job and result custody. The startup deadline is armed before renderer imports and is not renewed after imports. A durable launch attempt precedes child creation; restart recovers it under the original exclusive export guard instead of redispatching an uncertain reservation. Pre-dispatch failure releases capacity only after actual guard quiescence. A changed guard inode refuses recovery and preserves the reservation.

Audiovisual admission additionally requires `FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED=true` (default `false`) while ordinary exports are enabled. `FLUCTARA_STUDIO_AUDIOVISUAL_PACKAGE_BYTES` is a finite whole-package ceiling, default/maximum 256 MiB and minimum 1 MiB. `FLUCTARA_STUDIO_EXPORT_FFPROBE` selects the installed probe. Actual FFV1, H.264, AAC, PNG and original PCM capabilities plus GNU timeout and Linux prlimit are checked before admission. The original duration/master/worker budgets also apply; audiovisual media and diagnostics use the package file bound. Before admission, both working and encrypted-result storage need free space for the original master plus four times the package ceiling and 2 MiB of metadata margin. This covers all four bounded media partials; a successful package's media, ZIP and encrypted copy occupy fewer copies. The default ceiling therefore requires 1 GiB plus the master and margin, independently of the actual short candidate's size. Capability discovery does not reserve capacity or promise a large job will fit its byte/time budget.

Disable only the audiovisual flag to stop new AV admission while retaining audio creation, original retries, completed package reads and previews. Keep storage, keys and toolchain custody. Existing active jobs retain their original configuration; changing paths, budgets or tools still requires normal recovery/restart. These software controls do not approve a production export volume, backup destination or deployment.

## Procedural parity and cost measurements

`fluctara.studio.export_streams` exposes bounded `TonalStream` and `NoiseStream` calls with frozen `TonalConfiguration` and `NoiseConfiguration`. The native backend uses the maintained `RustStudioTonalStream` and `RustStudioNoiseStream` bindings. Each call generates at most 65536 frames; consecutive calls retain phase or random/filter state, and reset restores the original state. Live frequency and amplitude retuning (`set_frequencies_and_amplitude`, `set_amplitude`, browser worklet `update` messages, and `WasmAudioSynthesizer` block transitions) glides linearly per sample across 12 ms (`studio_parameter_ramp_frames`) so parameter steps emit no click or zipper artefact while constant-parameter renders stay bit-identical. Scene crossfade boundaries use correlation-aware curve selection (`boundary_curve` / `scenes_are_correlated`): authored `raised-cosine` boundaries keep equal-power `sin`/`cos` weights for uncorrelated scenes and switch to the C1-smooth `equal-gain` Hann pair (`0.5 * (1 ∓ cos(π·p))`, unity sum) whenever adjacent tonal scenes share a carrier within `0.5 Hz`. On a binaural boundary where only one ear matches within `0.5 Hz`, both channels use `equal-gain` to preserve peak safety on the correlated ear, accepting an approximate `-3 dB` midpoint power dip on the uncorrelated ear. The explicitly selected Python backend is a numerical reference. Native absence or an older extension cannot silently substitute that reference for required timeline rendering. Shipped browser worklets retain the same PCM for a duplicate quantum and refuse contradictory same-quantum output shapes.

`benchmarks/benchmark_studio_exports.py`, the Rust `studio_stream` Criterion benchmark, and the frontend `benchmarks/studio-exports.mjs` measure the same nine 48000-frame workloads. The Python and Node commands require an explicit absolute output path and refuse overwriting an existing receipt. These stream measurements exclude codecs, encrypted publication and network work; different compiler profiles and concurrent host load must be stated with comparisons. Complete local pipeline observations separately exercise 1-, 30- and 300-second WAV/FLAC/MP3 jobs through admission, native execution, encrypted publication, renewed download permission and decode. Local measurements establish observed behaviour on that host, not hosted capacity or an unlimited-export promise.

On 2026-10-20, the existing Python reference, loaded Rust bindings and shipped
JavaScript worklets produced identical PCM hashes for all nine workloads, with
one warmup and five measured calls per lane. Rust was measured through the
installed bindings; its compiler optimisation profile was not independently
qualified. Public Python and TypeScript video clocks also produced identical
binary64 count, sample, cue, seed and angle results across the eight shared
vectors and a 300-second, 64-cue plan (47 seeks per iteration).

A separate complete-pipeline comparison on 2026-10-22 used three observations per profile:
one-second, 44100 Hz stereo, 24-bit WAV from published baseline `2f99be4` and
current source, plus current 640×360, 30 FPS audiovisual output. Median times
from admission through verified download, decode and controller cleanup were
2.647 s, 2.265 s and 9.662 s respectively. All nine original PCM hashes matched;
WAV files were 264644 bytes and audiovisual packages 1432501 bytes. These are
observations on a shared Intel i5-11600K Samsung workstation, Python 3.12.14,
without CPU isolation, using the default 256 MiB package ceiling and corrected
working-space admission. Concurrent load prevents attributing the WAV difference
to a speedup. They establish neither production capacity nor a duration SLA.
