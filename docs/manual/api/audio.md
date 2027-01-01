# Audio Generation

**Module:** `src/fluctara/api/v1/audio.py` **Prefix:** `/api/v1/audio`

The audio API generates binaural, monaural, isochronic, noise, carrier-mix, environmental-mix, and governed procedural-source packages. Compute routes are rate-limited (30 requests per 60 s), except the separately bounded ambient chunk transport below.

For the underlying synthesis theory, see [Audio Synthesis](../theory/audio-synthesis.md).

## Audio operation admission and recovery

All POST generators require authentication and an Idempotency-Key header containing 1 to 128 letters, digits, dots, underscores, colons or hyphens. Preserve that key when retrying an uncertain request. The server binds it to the account, route and normalised validated parameters. Reusing a key for changed work returns 409. Missing or malformed keys return 428. X-Fluctara-Account-ID optionally checks that authentication still belongs to the account that opened the editor; it does not grant access.

Each new generation reserves one unit from the shared audio_generations technical capacity. An account's first admission starts a durable 86400-second window. Restart does not reset it. Reserved and running operations count until their outcome is confirmed; successful operations count once. Confirmed failed or cancelled operations release capacity, while unknown worker outcomes are not refunded automatically. Capacity exhaustion returns 429 with Retry-After. These technical units are separate from weekly listening starts and subscription billing cycles.

Admission reserves the unit and stores the validated request, encrypted with FLUCTARA_PHI_ENCRYPTION_KEY, in the same billing-database transaction; without the key nothing is admitted and the request returns 503. A server render worker then runs the render independently of the HTTP request. The request waits up to FLUCTARA_AUDIO_RENDER_WAIT_SECONDS (0 to 25, default 20) and returns 200 with the original bytes and X-Fluctara-Operation-ID when the render finishes in time. Otherwise it returns 202 Accepted with Location, Retry-After: 2, X-Fluctara-Operation-ID, X-Fluctara-Operation-State and a JSON body containing operation_id, status, state and queued_ahead. A client disconnect, reload or timeout does not cancel admitted work. Retrying with the same key never reserves again or starts a second worker: it waits for the same operation, or returns a completed result at once without an entitlement lookup. When a worker confirms that a render failed, it records the public reason and then releases the reservation; the waiting request receives the original status and detail with X-Fluctara-Operation-State: released and X-Fluctara-Failure-Recorded: true, and later retries return 409 with the same detail and headers. A released operation without a recorded reason returns 409 without X-Fluctara-Failure-Recorded; its detail is a technical explanation, not a render failure reason. A deliberate new render requires a new key. A missing result after successful settlement, malformed retained content or unverifiable encryption returns 503. Corruption neither releases the accounted unit nor starts replacement generation. Local Stop waiting only aborts waiting; retry the same request identity to reconnect to its eventual result.

GET /api/v1/audio/usage returns verified tier, limit, remaining, reserved, running, completed, window_start and resets_at. Times are UTC epoch seconds. Null bounds mean the next admission starts a new window. Reading does not create a window or consume units. Membership or clock failure reports unavailable rather than invented spare capacity.

GET /api/v1/audio/operations lists the authenticated account's retained receipts. limit is 1 to 100, default 25; after accepts next_cursor. Pages use stable operation-identifier order, not chronological order. Each receipt includes state (queued, waiting, running, completed or released), queued_ahead (earlier queued renders across all accounts, otherwise null) and failure (the status and detail recorded for a failed render, otherwise null). waiting marks a reservation without a stored request, such as one admitted before the render queue existed; retrying its original request queues it, and recovery can release it. GET /api/v1/audio/operations/{operation_id} reads one receipt; add wait=1 to 25 to hold that request until the state or queue position changes, which follows queued work within the rate limit without occupying a server worker thread; GET /api/v1/audio/operations/{operation_id}/result recovers its original WAV or ZIP. For file-backed custody, the server validates every encrypted chunk plus the complete size and SHA-256 before starting a successful response. It copies only those verified encrypted envelopes into an unlinked temporary file beside the billing database, closes the validation transaction, then decrypts one bounded chunk at a time. No plaintext temporary file or response-sized byte buffer is created. A spool allocation or write failure returns 503 before delivery. Result recovery requires ownership, not a currently paid subscription, and consumes no new generation unit. A published result can reconcile unfinished settlement. Foreign or unknown operations return 404; released work without a result returns 410; unfinished work returns 409. Retained custody whose receipt names a worker the ledger did not admit returns 409 and is never settled; missing, incomplete or changed retained custody returns 503 and is never refunded or rendered again. Private records and recovered bytes use Cache-Control: private, no-store. The browser still assembles the completed response into one Blob.

Resource ledger and result tables use independent version-one entries in the existing billing schema_version table. Opening an exact unversioned schema adds metadata without rewriting retained bytes. Unsupported versions, incomplete tables or changed definitions refuse initialisation with 503; startup never downgrades or repairs them by deleting data. Before changing schema, stop resource writers and preserve a consistent billing backup and its encryption key. Rollback must use a compatible application release and retain operation/result tables; do not reset version markers to force admission.

Queued requests run in durable first-in first-out order across all accounts, at most FLUCTARA_AUDIO_RENDER_WORKERS at once per server process (1 to 8, default 1). This number bounds simultaneous native renders; it is not a measured memory or CPU ceiling, so size it from measurements of the actual host and workload. Render workers run outside the request handlers, so login, billing, usage, status and result downloads do not wait behind them. Application startup resumes queued work already stored in the billing database. Shutdown stops new claims and waits up to FLUCTARA_AUDIO_RENDER_SHUTDOWN_SECONDS (0 to 3600, default 30) for running renders; queued work stays for the next start, and stores stay open for any render still running after that wait. Workers claim an operation only through the ledger's reserved-to-started transition while holding the shared kernel guard, so several processes on one database never render the same operation twice. A stored request is erased when its render starts. The resource-queue schema component is version one and follows the same refusal rules. Invalid queue settings return 503 before admission. A stored request that cannot be decrypted or no longer matches its admission stays queued and charged and is never rendered from guessed input; restore the original key or investigate before resolving it.

FLUCTARA_RESOURCE_STORAGE_BYTES sets the per-database retained ciphertext budget in bytes (default 1073741824, positive integer; restart all workers together after changing it). This operator capacity is shared across accounts and is not a subscription allowance. It counts encrypted receipts and chunks, not total SQLite file size, indexes, journals or other billing data. Before computing audio, the server rejects a minimum PCM payload whose frame count, channel count and bit depth already exceed the available ciphertext budget. This is a conservative lower bound, not a process-memory limit or byte reservation; WAV headers and encryption increase the final size. The current uncompressed ZIP routes include every emitted WAV: binaural carriers contribute two mono stems, isochronic carriers one, environmental mixes three stereo tracks, and soundscape packages mono 16/24/32-bit variants. ZIP metadata, WAV headers and encryption are excluded from this conservative pre-computation bound; publication still checks their actual stored size. Published results replay without applying the new-computation check. Publication rechecks actual encrypted lengths inside its write transaction. Overflow rolls back the complete new result and returns 503 with X-Fluctara-Operation-State: released. Download and identical replay of existing results remain available even above a lowered limit. No automatic expiry or deletion is introduced. Monitor filesystem capacity separately; configure every worker using the same database with the same budget.

Result publication verifies the current admitted worker inside the same database write transaction as the encrypted result. A released or different worker cannot publish new custody. Conversely, reservation release refuses any already-published result, including output awaiting settlement. These checks serialise cancellation against publication; elapsed time alone never authorises refund or replacement computation. Standalone custody mode cannot bypass the worker check when operation tables exist in the database.

POST /api/v1/audio/operations/{operation_id}/reconcile explicitly recovers owned output or releases proven abandoned work. Published bytes are verified before settlement; corruption remains 503 without refund. Running local workers hold a shared kernel lock beside the SQLite database; recovery requires exclusive quiescence and the exact persisted lock identity. Live workers return 409 with Retry-After; legacy admissions without guard provenance return 409 and require operator investigation. Undispatched reservations without a stored request can be released atomically. Queued work waiting for a render worker is not abandoned: recovery returns 409 with Retry-After and leaves it queued. No worker is killed, no timeout is treated as proof, and no replacement render starts. The resource-workers schema component records version-one guard provenance independently of existing ledger/result versions. This protocol requires a local POSIX filesystem and all dispatchers using it; do not remove or replace the database .resource-workers.lock file, and stop all workers before backup/restore or rollback. Volatile in-memory databases cannot prove abandoned-worker quiescence. Old application workers without this protocol must not run concurrently with recovery.

The existing sqlite-backup, sqlite-verify-backup and sqlite-restore commands include resource operations, encrypted receipts and chunks when the billing database is selected. Restore into an isolated destination and supply the original FLUCTARA_PHI_ENCRYPTION_KEY through protected configuration; the SQLite manifest does not contain this key and database integrity alone does not prove decryptability. Verify an owned result byte-for-byte and replay its original intent without new computation. Published but unsettled output can be verified and settled after restore. Undispatched reservations can be reconciled. Queued requests are included; after restore they run once the application starts with the original encryption key, and with a different key they stay queued without being rendered or refunded. A started operation with no retained result stays charged if its recorded guard identity differs from the restored filesystem: copying a lock file does not transfer its inode or prove worker death. Do not edit guard provenance, erase the admission or reset schema markers to force a refund; investigate the original execution environment before resolving that case. Stop all resource writers before any live restore. A local isolated roundtrip does not establish production backup retention, recovery time or disaster-recovery readiness.

On x86-64, the bundled ONNX Runtime requires AVX2. If the host lacks AVX2,
`POST /api/v1/audio/generative` returns HTTP 503 and releases the reservation.
The request consumes no audio allowance. Other synthesis modes remain available.

Generative soundscapes require a configured ONNX model and an available native engine. The model takes one float tensor named input with shape [1, latent_dim] and returns one float tensor named output, whose length must equal duration_s times sample_rate. Missing configuration, a missing or unreadable model, invalid input, inference failure, a missing or non-float output, empty or nonfinite output, or a duration mismatch fails without manufacturing silent audio. The native Rust generate method returns Result; the Python binding propagates failures as RuntimeError and the API reports 503. The engine's own authored refusals (model unavailable, nonfinite input, missing output, output with no valid audio, a duration mismatch) are returned as written; any other engine text, such as an inference runtime message or a missing native module, is logged for operators and the caller reads "The audio engine cannot render this request right now. Please try again later." The same holds for environmental mixes and soundscape library builds, and an unknown soundscape source version is a 404 reading "soundscape source version not found". In this release the latent passed to the model is zero for every request, so carrier_hz and beat_hz do not reach the model and output is not conditioned on them. Contract test graphs exercise these checks; they are not a trained model, and a configured file alone is not model, conditioning or output qualification.

Status and list responses verify each owned reserved request's sealed payload and original admission digest before calling it `queued`. If that custody cannot be read or validated, those routes, same-key POST replay and explicit reconciliation return 503 "Audio result custody is unavailable" rather than a runnable queue state. The reservation remains charged, the worker does not render guessed input, and no replacement is started. `queued_ahead` counts earlier stored reservations, including any whose custody is unreadable; it is a position indicator, not a promise that every earlier request will render. Restore the original encryption key or investigate the stored row before operator-led recovery; do not edit a row or refund it solely to clear the status.

## Endpoints

### Studio generator settings

`GET /api/v1/audio/generators` requires authentication and returns
`schema_version: "audio-generators.v1"` and a `generators` map keyed by
`binaural`, `isochronic`, `noise`, `chaos`, `binaural/chaos`, and
`isochronic/chaos`. Each entry is the JSON Schema generated from the same
Pydantic request model used by its POST route. Numeric bounds, integer fields
and enums therefore follow server validation. This read-only catalogue does
not render audio or consume an audio generation allowance.

Studio supports those six entries and rejects unavailable, incomplete or
incompatible settings before submission. Its draft is separate from the
submitted request: each result retains its original parameters, revision and
configuration SHA-256. The client checks returned stereo PCM or IEEE float WAV structure,
sample rate, bit depth and frame-derived duration before exposing Play or
Download. This checks the digital file, not listening quality or biological
effects. The existing POST routes retain their authentication, rate limits
and generation accounting.

Cancellation stops the client waiting and discards late responses; it does
not guarantee that server computation stopped or reverse accounting. The current frontend sends required operation keys; coordinate backend and frontend rollout.
Drafts and browser object URLs are ephemeral and cleared when the account changes
or the workspace unmounts. Retained server render results remain separately
recoverable through the authenticated operation API.

### Render routes

| Method | Path                                                        | Request Model                                  | Description                                                                                                                                                                                             |
|--------|-------------------------------------------------------------|------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/binaural`                                                 | `BinauralRequest`                              | Stereo WAV of a binaural beat at `sample_rate` and `bit_depth`: the left channel at the carrier, the right at carrier + beat. |
| POST   | `/monaural`                                                 | `MonauralRequest`                              | WAV of both carriers summed into each channel, scaled so the whole render peaks at `amplitude`. |
| POST   | `/isochronic`                                               | `IsochronicRequest`                            | WAV of a carrier pulsed at `pulse_hz` with raised-cosine edges (`edge_samples`, or opt-in sample-rate-invariant `edge_ms` in `0–100 ms`), the same in both channels. |
| POST   | `/noise`                                                    | `NoiseRequest`                                 | WAV of seeded white, pink, brown, blue or violet noise, the same in both channels. |
| POST   | `/chaos`                                                    | `ChaosRequest`                                 | WAV of an attractor's modulation, normalised to ±1 over the whole render, in both channels. `attractor_type` (and `chaos_type` of the chaos beats) is `lorenz`, `rossler`, `chen`, `sprott`, `chua`, `halvorsen`, `thomas` or `aizawa`; another name is refused with 422 before admission, a `dt` at which the attractor diverges with 422 after it. |
| POST   | `/binaural/chaos`                                           | `BinauralChaosRequest`                         | A binaural beat whose level follows `amplitude × max(0, 1 + chaos_intensity × value / 20)`, where `value` is the projection `0.5x + 0.3y + 0.2z` of the `chaos_type` attractor at step 0.01. |
| POST   | `/isochronic/chaos`                                         | `IsochronicChaosRequest`                       | An isochronic tone whose level follows the same chaos law; accepts opt-in `edge_ms` (`0–100 ms`). |
| POST   | `/mix`                                                      | `MixRequest`                                   | Sum binaural and isochronic carriers into one stereo WAV with equal-loudness balance, golden-angle phases, a raised-cosine fade, and `normalisation_mode` (`"rms"` default or opt-in `"peak_safe"`; see MixRequest below). |
| POST   | `/multichannel`                                             | `MixRequest`                                   | Return a stored ZIP with one stereo WAV per carrier channel: `ch_i_L.wav` and `ch_i_R.wav` for a binaural carrier, `ch_i.wav` for an isochronic carrier, in carrier order and with fixed timestamps. |
| POST   | `/environmental-mix`                                        | `EnvironmentalMixRequest`                      | Return carrier, environmental, and composite WAV stems plus a canonical objective carrier-preservation receipt. A pass is not evidence of audibility, unchanged impact, hardware fidelity, or efficacy. |
| GET    | `/soundscape-library`                                       | authenticated                                  | List seven active repository-owned procedural/synthetic source versions. `include_withdrawn=true` exposes immutable withdrawal history; `include_extended=true` includes the `1.1.0` eight-hour (`28,800 s`) releases. |
| GET    | `/soundscape-library/{source_id}/versions/{source_version}` | authenticated                                  | Resolve one exact version without silently following supersession.                                                                                                                                      |
| POST   | `/soundscape-library/build`                                 | `SoundscapeLibraryBuildRequest`; authenticated | Export deterministic mono PCM16, PCM24, and float32 WAV files plus a hash-bound source passport. Structural, provenance, quality, lifecycle, allocation, or carrier-receipt failure returns no package. |
| GET    | `/functional-carriers/catalogue`                            | authenticated                                  | List claim-governed tuning anchors (`440 Hz`, `432 Hz`, `136.10 Hz`, `7.83 Hz`, golden-ratio `phi`), three-voice chord voicings, velvet-pink bounds, and `-16 LUFS` / `-1 dBTP` mastering defaults. |
| POST   | `/functional-carriers/render`                               | `FunctionalCarrierRenderRequest`; authenticated | Render a stereo harmonic triad or narrowband `1/f^alpha` velvet-pink WAV normalised linearly to `target_lufs` / `ceiling_dbtp` with `X-Fluctara-Integrated-LUFS`, `X-Fluctara-True-Peak-dBTP`, `X-Fluctara-LAeq-dBA`, and `X-Fluctara-Claim-Stage` headers. |
| POST   | `/functional-carriers/dose`                                 | `AcousticDoseProjectionRequest`; authenticated | Project uncalibrated nominal `LEX,8h` and daily `80 dBA` eight-hour exposure percentage from `estimated_laeq_dba` and `elapsed_seconds`. |

### Neo-Riemannian 5-Limit Just-Intonation Tonnetz Harmony

`fluctara_audio::tonnetz_harmony` (`TonnetzHarmonyEngine`, `TonnetzConfig`, `TriadState`, `TriadMode`, `TonnetzTransform`, `TonnetzEntrainmentMode`), its PyO3 binding (`fluctara_engine.RustTonnetzHarmonyEngine`), its numeric-ABI WebAssembly export (`WasmTonnetzHarmonyEngine`), and `fluctara.audio.functional_carriers.generate_tonnetz_harmony_bed` synthesise endless, click-free, three-voice 5-limit just-intonation chord beds driven by Neo-Riemannian involutions (`P`, `L`, `R`, `N`, `S`). Each chord anchors its root on the canonical 12-class 5-limit lattice (preventing cumulative `81/80` comma drift) and tunes its third (`5/4` or `6/5`) and fifth (`3/2`) pure relative to that root so all 24 major and minor triads are wolf-free.

- **Bounded tonic lattice:** Every chord root snaps to the canonical 12-class 5-limit Ptolemaic ratio table (`1/1, 16/15, 9/8, 6/5, 5/4, 4/3, 45/32, 3/2, 8/5, 5/3, 9/5, 15/8`) anchored to a user-selected tonic frequency (`anchor_hz`, e.g. `440 Hz`, `432 Hz`, or `136.10 Hz`), preventing cumulative `81/80` (`21.51 c`) syntonic-comma pitch drift over arbitrary 30-minute or longer sessions.
- **Parsimonious voice leading & entrainment coupling:** Voices map via minimum-cent permutation into `[0.5 * anchor_hz, 2.5 * anchor_hz]` with phase-continuous raised-cosine glides and support `binaural`, `am`, and `hybrid` entrainment coupling alongside linear `-16 LUFS` / `-1 dBTP` mastering.
- **Claim firewall (`TONNETZ_HARMONY_GOVERNANCE`):** Classified strictly as `exploratory_wellbeing` (zero clinical or disease-treatment efficacy claims).

### Rendering in bounded memory

`/binaural`, `/monaural`, `/isochronic`, `/noise`, `/chaos`, `/binaural/chaos`, `/isochronic/chaos`, `/mix` and `/multichannel` render and encode one block of 65 536 frames at a time, and the render worker seals each block as it is written, so a render's memory does not grow with its duration. Every response declares its exact `Content-Length`, which is also the size checked against the storage budget before rendering. The bytes are those of the earlier whole-file renders: tests compare each generator, the three bit depths and the five noise colour across a block boundary on both backends. The archive of `/multichannel` now has fixed timestamps, so a request always gives the same file; it is 16 bytes per stem larger than before, for the data descriptor of each stored entry.

Each render reads its signal once to check it before any byte is written — every sample finite and exactly the declared number of frames — and once to encode it; `/chaos` first reads its attractor once more to normalise the whole trajectory. A render therefore takes about twice the computation of a single pass. An attractor name other than the eight both backends integrate is refused with 422 before admission; before, it was an unhandled 500 with the engine, and a capitalised name rendered only without it. A `dt` at which the attractor leaves the finite numbers (for example `chen` at 0.1 or `lorenz` at 1.0) is refused with 422 and releases the unit; before, it wrote a file of undefined samples. A noise `seed` above 2^64 − 1, which the engine cannot hold, is refused with 422 before admission. A render whose data would not fit the 4 GiB size field of a WAV file — for example an hour at 192 kHz in 32-bit float; the longest at that format is 2 796 s — is refused with 422 before admission, where it previously failed only after rendering.

Measured on 2026-09-14 in fresh processes with the compiled engine (Intel Core i5-11600K, 6 cores and 12 threads, under a load average of 13–21), extra peak resident memory beyond the imported application was 8–17 MB for every shape, among them 3 600 s at 44.1 kHz for each generator, `/mix` with 32 carriers for 3 600 s, `/multichannel` with 32 binaural carriers for 300 s (a 3.39 GB archive) and single files of 4.15 GB (3 600 s at 192 kHz, 24-bit) and 4.29 GB (2 796 s at 192 kHz, 32-bit). The whole-file renders had needed about 21 times a stereo file (1.13 GB for 300 s of `/binaural`) and 3.5 GB for 30 s of that `/multichannel` request. Elapsed times on the loaded host were 14 s for 3 600 s of `/binaural`, 43–53 s for the chaos generators and 127 s for the 32-carrier mix. `/environmental-mix` and `/soundscape-library/build` still render in memory within their sample budgets; at their largest admitted size they took 253 MB and 170 MB. The `/generative` model returns one block, which the route writes in memory.

### Queued compatibility renders

The compatibility routes `POST /api/v3/clinical-protocols/gamma`, `/vagus`, `/hrv-coherence` and `/tinnitus` are queued generators under the same admission and recovery contract as the routes above: they require an Idempotency-Key, reserve one `audio_generations` unit, answer 200 with the WAV, 202 while rendering, 409 for a reused key with changed parameters, 428 without a key and 429 at capacity, and their operations appear in `GET /api/v1/audio/operations`. Every render is 44.1 kHz stereo 16-bit PCM; its exact size, 44 bytes plus four bytes per frame, is checked against the storage budget before rendering. The worker renders and seals the file one block at a time, so its memory does not grow with the requested duration (at most 60 minutes). The `/vagus` body also accepts `carrier_hz` (whole hertz, 100–600) and `delivery` (`amplitude_modulation`, the default, or `binaural`), defined as for [`/api/v1/protocols/vagus/generate`](protocols.md#vagal-rhythm-delivery). The protocol rhythms are anti-stress 0.1 Hz, anti-inflammatory 10 Hz (sounding one second in two), digestive 30 Hz and sleep preparation 0.08 Hz starting at its quietest point. Without `carrier_hz` each protocol keeps the carrier of the original engine — anti-stress 500 Hz, digestive 240 Hz, sleep preparation 180 Hz — and amplitude-modulated renders are sample-identical to the previous release; anti-inflammatory, whose 10 Hz rhythm was an inaudible tone in the original engine, sounds on the 432 Hz default carrier. The `/tinnitus` body's `protocol_type` is `notched`, `masking` or `residual_inhibition`; `neuromodulation`, which played tones at the tinnitus pitch and at half of it, is refused with 422 and its reason before anything is queued or charged (since 2026-11-25). The catalogue and GENUS routes of the same family remain plain JSON routes.

### VIBRANA session state

The app at `/sacred-geometry` reads `GET /api/v1/vibrana/colors/{mode}`.
Use `isoluminant_colors` for the projected sRGB palette and `audible_signal`
for the carrier frequencies and optional beat. The original `colors` are
reference values. The app combines geometry and selected petals with the
local field and checks every frame before display.

HTTP and WebSocket updates share the signed-in account's session.
Each `POST /api/v1/vibrana/session/start` starts a new measurement window.
`POST /api/v1/vibrana/session/stop` reports the highest coherence received
during that window as `peak_coherence`. It returns zero without samples.
The current display keeps the latest reading.

Send a frequency from 0.1 to 100 Hz and coherence from 0 to 1 as JSON
numbers. Mode and pattern changes apply together. Invalid configuration,
sync data or a bad `GET /api/v1/vibrana/geometry` pattern returns HTTP 422.
On `/ws/vibrana` an invalid message returns an error frame and leaves the
connection and the previous state intact.

### Queued VIBRANA render

`POST /api/v1/vibrana/audio` is a queued generator under the same contract. Its body is `duration_s` (0.1–3600), `sample_rate` (8000–192000), `bit_depth` (16, 24 or 32), `mode` (`theurgic`, `healing`, `meditation`, `cosmic`, `focus` or `creativity`, default `meditation`) and `field_strength` (0–1, default 0.5). The render depends only on this body, not on the caller's engine state that `/api/v1/vibrana/configure` changes. That state (mode, pattern, session, coherence, petals) belongs to each account: the VIBRANA state routes, `/ws/vibrana` and the VIBRANA-entrainment status read and change the caller's own visualizer, so one account's configuration never reaches another. A mode whose base frequency is below 20 Hz (theurgic 7.83 Hz, meditation 4 Hz, focus 14 Hz, creativity 10 Hz) is a binaural beat at that frequency on its octave carrier, both ears at 0.8. The carrier is the base raised by whole octaves into 100–1000 Hz, the cosmic-octave band of `fluctara.cosmic.cgp.planetary_frequency_hz` (Cousto): theurgic 125.28 Hz, meditation 128 Hz, focus 112 Hz, creativity 160 Hz. Earlier versions put it twenty times higher, at 80 Hz for meditation, and the visualizer played focus as inaudible 14 Hz and 18 Hz tones. Healing (528 and 432 Hz) and cosmic (136.1 and 272.2 Hz) mix their base and harmonic tones, already in that band, in both ears with the compiled multi-carrier mixer's rules: field strength over √2, relative ISO 226 equal-loudness gains, golden-angle phases and a 2 s raised-cosine fade. One rule, `fluctara.sacredgeometry.visualizer.mode_signal`, serves this route and the visualizer and refuses any carrier outside 20–20 000 Hz. Every mode's render equals the compiled engine's whole-buffer output byte for byte. The output size is `44 + frames × 2 × bit_depth / 8` bytes and is checked against the storage budget before rendering.

### VIBRANA entrainment bridge

`/api/v2/vibrana-entrainment` turns audio state into visual parameters for the caller's visualizer: `/configure` sets the sync mode, phase offset and harmonic divisor, `/sync/audio` and `/sync/audio-biometric` compute the visual frequency (capped for photosensitivity) and keep the last result, and `/feedback` scores a subjective rating. In the `biometric_adaptive` mode the visual frequency is scaled by HRV. Heart rate, HRV and an EEG band are biometric, so `/sync/audio-biometric` with `biometrics` needs the explicit `PUR-BIOMETRIC` choice and otherwise answers 403 `privacy_choice_required` (reason `missing_grant`); audio alone needs no choice. Withdrawing `PUR-BIOMETRIC` clears the caller's last visual parameters and keeps the sync settings. Until 2026-11-19 the readings were used without checking the choice.

### Queued protocol template render and stream cache

`POST /api/v1/protocols/templates/{protocol_id}/audio` is a queued generator under the same contract. An unknown template id is answered with 404 before admission. The body is `duration_s` (seconds, at most 3600; omitted, the template's own length), `sample_rate` (8000–192000), `bit_depth` (16, 24 or 32) and `amplitude_scale` (0–1); a render whose phase would be empty or whose file would exceed the 4 GiB a WAV header can describe is refused with 422. Each phase is the compiled engine's wavetable binaural beat (a 32-bit phase accumulator reading an 8 192-entry sine table) at `volume × modulation depth × amplitude_scale`, starting from phase zero with a 5 ms raised-cosine fade at each end. The render is written block by block and is byte-identical to the file the catalogue build sells, with or without the compiled engine; each phase keeps `int(samples / rate × rate)` samples, the length rule of the delivered files.

`GET /api/v1/stream/audio` serves an admitted stream from an on-disk cache. A cache miss renders the same template stream block by block into a temporary file, published atomically; concurrent Range requests for the same file wait for one render. `POST /api/v1/stream/tokens` refuses with 422 a stream that could not be written as one WAV file.

The admission records each part of the file before it is sent. `POST /api/v1/membership/listening/admissions/{admission_id}/cancel` gives the place of a Free account back only while less than half of the file, or of the metered ambient audio, was served; a preparation cancelled earlier is not sent to its end.

### Queued immersive renders

`POST /api/v3/immersive/spatial-audio` (`duration_minutes` 1–60, `journey_type` `orbit`/`spiral`/`random_walk`/`figure_eight`/`vertical`, `base_frequency` 50–500 Hz), `/colored-noise` (`duration_minutes` 1–120, `noise_color` `white`/`pink`/`brown`/`blue`/`violet`/`grey`, `volume` 0.1–1), `/asmr` (`duration_minutes` 5–60, `trigger_type` `tapping`/`scratching`/`water`/`rain`/`whisper`/`nature`/`fire`, `intensity` 0.1–1) and `/journey` (`duration_minutes` 10–60, `theme` `forest`/`ocean`/`space`/`temple`/`cave`/`mountain`, `intensity` 0.3–1) are queued generators under the same contract, rendered block by block as 44.1 kHz stereo 16-bit PCM and validated before admission (422). A request always renders the same file: every random choice is seeded from the request (the previous renderer seeded some sounds from Python's per-process string hash).

The sounds follow the original Phase 38 engine. Coloured noise peaks at `volume`: white Gaussian noise, pink as 16 held Gaussian octaves weighted `1/(i + 1)`, brown as the compiled engine's 16 Hz leaky high-pass brown integrator, blue and violet as the first and second difference of Gaussian noise, grey as Gaussian noise weighted by the inverse A-weighting curve (held above 20 kHz, silent below 20 Hz). Spatial audio moves a tone between the ears at 0.3 along the path's left–right position (random walk glides between positions drawn once a second). ASMR triggers peak at `0.8 × intensity`: tapping, scratching (1–8 kHz), water (below 2 kHz with drops) and nature (wind with bird chirps) as in the original, and rain, whisper and fire as new designs for triggers the original named but never rendered. Journeys peak at `intensity / 1.2`: forest (wind, five delayed birds, leaves, stream), ocean (brown swell every 6 s, seagulls), space (50 Hz drone, shimmers, twinkles) and temple (432 Hz singing bowl, 528 Hz bell every 30 s) as in the original, and cave (55 Hz drone, rumble, echoing drips) and mountain (gusting wind, distant birds, 65 Hz tone) as new designs for themes the original played as forest. The renderer's module documentation lists every level and rate. Filters run forward twice, the squared magnitude response of the original's zero-phase filtering.

### Queued legacy generation renders

`POST /generate-multicarrier`, `/generate-multichannel` and `/generate-multichannel/full-body` (the CCW Standalone routes, mounted at the root) are queued generators under the same contract, validated before admission (422) and rendered block by block.

`/generate-multicarrier` takes 1–8 `carriers` (`carrier_hz` 20–1000, `beat_hz` 0.01–100, `audio_type` `binaural`/`isochronic`/`hybrid`, `amplitude` 0.1–1, `enabled`, `duty_cycle` 0.1–0.9; at least one enabled), `duration_minutes` 1–360, `sample_rate` 22050–96000, `bit_depth` 16/24/32 (default 32), `mixing_strategy` `golden`/`harmonic`/`fibonacci`/`adaptive`, `master_amplitude` 0.1–0.95, `habituation_prevention`, `drift_percent` 0–10, `use_session_phases` and `ramp_in_seconds`/`ramp_out_seconds` 0–60. It returns one stereo WAV. A binaural carrier puts its beat between the ears, an isochronic carrier gates its tone in both ears with 5 ms raised-cosine edges, a hybrid carrier is 0.6 binaural plus 0.4 isochronic. `golden` weights carriers `1/(1 + 0.1 log2(f/f_min))` at golden-angle phases, `harmonic` `1/round(f/f_min)` at zero phase, `fibonacci` by reversed Fibonacci numbers, `adaptive` equally; the session fades in and out and is scaled so its loudest sample equals `master_amplitude`. With `habituation_prevention`, each beat drifts after 20 minutes as `beat × (1 + drift_percent/100 × sin(2π (t − 20 min)/300 s))` with continuous phase — a FLUCTARA design, since the original declared the drift but never applied it.

`/generate-multichannel` takes the ear pair (`ear_enabled`, `ear_carrier_hz` 20–1000, `ear_beat_hz` 0.01–100), up to 32 `body_channels` (`metatron_node` one of the seven regions, `carrier_hz` 20–2000, `modulation_hz` 0.01–100, `amplitude` 0.1–1, `waveform` `sine`/`triangle`/`square`/`sawtooth`/`isochronic`/`am`/`fm`, `element` `Wood`/`Fire`/`Earth`/`Metal`/`Water`, `scpn_layer` `L1`–`L16`, `enabled`), up to 32 `ultrasonic_channels` (`metatron_node`, `ultrasonic_hz` 20000–50000, `modulation_hz` 0.01–1000, `amplitude` 0.1–1, `enabled`), `duration_minutes` 1–360, `sample_rate` 22050–96000, `bit_depth`, `master_amplitude`, `element_harmonics`, `scpn_layer_targeting`, `acupuncture_modulation` (accepted; the original never loaded its acupuncture data, so it has no effect) and the fades. It returns a stored ZIP (ZIP64 when needed) with `ears_stereo.wav`, one mono `bc_<node>_<index>.wav` per enabled body channel, one mono 192 kHz `us_<node>_<index>.wav` per enabled ultrasonic channel and `manifest.json`. A layer's frequency replaces a body channel's modulation and an element multiplies it by its harmonic ratio when `element_harmonics` is on. Body waveforms other than `isochronic` and `fm` are amplitude-modulated by `½(1 + sin 2π m t)`; `fm` swings ±5 % of the carrier; triangle, square and sawtooth are not band-limited. `/generate-multichannel/full-body` takes query parameters `duration_minutes`, `scpn_layer` and `include_ultrasonic` and renders the original layout: ears at 400/410 Hz, the seven regions at their default carriers with 7.83 Hz modulation, their elements and amplitude 0.8, optionally the 20–50 kHz array, at 44.1 kHz 32-bit.

Every WAV must fit the 4 GiB RIFF limit, so for example a 32-bit 192 kHz array element is limited to 93 minutes and 44.1 kHz 32-bit ears to 202 minutes; longer requests are refused with 422 naming the files. Archives can be large (the default 30-minute full-body archive is 2.9 GB), so the storage budget (`FLUCTARA_RESOURCE_STORAGE_BYTES`) decides whether they can be kept. Compared with the original, time is `k / sample_rate` (the original stretched it), disabled carriers do not change weights, fades shorten to the render, WAVs are valid at the requested bit depth (the original wrote float samples under a PCM header) and `fm` is real frequency modulation. These signals are for transducers; nothing here establishes an effect of region, element or layer targeting.

### Queued clinical expansion renders

`POST /api/v3/clinical-expansion/pain-management`, `/endorphin-release`, `/psychedelic-session`, `/psychedelic-integration`, `/addiction-support`, `/ptsd-support`, `/autism-sensory`, `/parkinson-gait` and `/session` are queued generators under the same contract. Every render is 44.1 kHz stereo 16-bit PCM (the previous compatibility renderer used 2 kHz) whose exact size is checked against the storage budget before rendering; both channels share one normalisation scale. Every parameter is validated before admission and refused with 422:

| Route | Parameters |
|---|---|
| `/pain-management` (JSON) | `duration_minutes` 10–60, `pain_type` (`chronic_general`, `neuropathic`, `inflammatory`, `fibromyalgia`, `migraine`, `acute`, `phantom`, `cancer`), `intensity` 1–10, `location` |
| `/endorphin-release` (query) | `duration_minutes` 10–45 |
| `/psychedelic-session` (JSON) | `substance`, `dose_level`, `duration_hours` 1–6.75, `setting`, `delivery` |
| `/psychedelic-integration` (query) | `duration_minutes` 15–60, `delivery` |
| `/addiction-support` (JSON) | `duration_minutes` 5–30, `addiction_type`, `protocol` `craving_reduction` or `neuroplasticity` |
| `/ptsd-support` (JSON) | `duration_minutes` 10–60, `protocol` `vagal_toning`, `grounding` or `bilateral` (rendered as grounding), `intensity` `gentle`/`moderate`, `delivery` (grounding) |
| `/autism-sensory` (query) | `state` (1–40 letters, digits, `_` or `-`; `overstimulated`, `understimulated`, anything else a steady tone), `duration_minutes` 5–30 |
| `/parkinson-gait` (JSON) | `duration_minutes` 5–45, `target_cadence` 40–150, `cue_type` `metronome`/`drum`/`tone`, `adaptive`, `starting_cadence` 40–120 |
| `/session` (JSON) | `clinical_type` and `params` bounded as the dedicated route of that type; `social_anxiety_support` 5–30 minutes; `gait_entrainment` reads `cadence` before `target_cadence`. Keys a type does not read are dropped. |

A psychedelic session is limited to 6.75 hours because a longer 44.1 kHz stereo 16-bit file exceeds the 4 GiB size a WAV header can describe. `delivery` is `amplitude_modulation` (default) or `binaural` and sets how the 7.83 Hz Schumann rhythm of grounding, psychedelic integration and a session's integration phase is heard: as the loudness of its carrier (100 Hz, 136.1 Hz) or as the frequency difference between the ears (headphones). For the integration route, binaural delivery replaces its 10 Hz binaural beat with the 7.83 Hz one. A heartbeat is a loudness envelope beating once a second (grounding and the session's onset). The pain management binaural's right ear is `528 Hz + beat`, with the beat alternating, pulsing or waving between the pain type's two frequencies as an integrated phase.

### Queued advanced sleep renders

`POST /api/v3/advanced-sleep/induction`, `/dream/rem-enhancement`, `/dream/lucid`, `/polyphasic/power-nap` and `/session` are queued generators under the same contract. Every render is 44.1 kHz stereo 16-bit PCM whose exact size, 44 bytes plus four bytes per frame, is checked against the storage budget before rendering; both channels share one normalisation scale. Every parameter is validated before admission and refused with 422:

| Route | Parameters |
|---|---|
| `/induction` (JSON) | `duration_minutes` 15–60, `start_stage` `wake`/`n1`/`n2`, `end_stage` `n1`/`n2`/`n3` |
| `/dream/rem-enhancement` (query) | `duration_minutes` 30–120 |
| `/dream/lucid` (query) | `wake_duration` 15–60, `return_duration` 30–120 (whole minutes), `delivery` `amplitude_modulation` (default) or `binaural` |
| `/polyphasic/power-nap` (query) | `duration_minutes` 10–30 (whole minutes) |
| `/session` (JSON) | `session_type`, `duration_minutes` 10–405 and `additional_params`: `start_stage`/`end_stage` (any stage) for `sleep_induction`; `wake_duration`, `return_duration` and `delivery` bounded as for `/dream/lucid` for `wbtb`; `interval` 5–120 minutes for `reality_check`. Keys a type does not read are dropped. |

A session is limited to 405 minutes because a longer 44.1 kHz stereo 16-bit file exceeds the 4 GiB size a WAV header can describe; at that length a render is 4.29 GB, so the retained-result budget (`FLUCTARA_RESOURCE_STORAGE_BYTES`, default 1 GiB) must be sized for the longest sessions offered.

- **Sleep induction** glides carrier, binaural beat and volume linearly from the start stage (wake 200 Hz / 10 Hz / 0.40, N1 180 / 6 / 0.30, N2 150 / 4 / 0.25, N3 100 / 2 / 0.20, REM 160 / 8 / 0.15) to the end stage, with the end stage's noise (brown for N2 and N3, pink otherwise) rising from 0.05 to 0.15.
- **REM enhancement** is a 6 Hz binaural beat (200 / 206 Hz) with 40 Hz bursts whose loudness follows a 6 Hz cycle.
- **Wake back to bed** is a 200 Hz carrier with a 10 Hz rhythm while awake and a 6 Hz rhythm with a 40 Hz loudness ripple on return; over 30 s the rhythm glides from 10 Hz to 6 Hz. `amplitude_modulation` renders the rhythm as the carrier's loudness (both channels equal); `binaural` renders it as the frequency difference between the ears and needs headphones.
- **Power nap** is a 200 Hz binaural whose beat glides from 10 Hz to 4 Hz over the first quarter, holds 4 Hz over the middle half and rises to 12 Hz over the last quarter.
- **Core sleep** is a 150 Hz binaural following 90-minute cycles of 6, 4, 2, 4 and 8 Hz (5, 20, 30, 15 and 20 minutes).
- **Reality check** is quiet pink noise with a 3 s stereo cue every interval, a sweep rising linearly from 200 Hz to 400 Hz (10 Hz higher on the right).

### Queued generative soundscape render

`POST /api/v3/ai-voice/generative-soundscape` is a queued generator under the same contract. Its body is `duration_minutes` (5–60, default 10), `style` (`ambient`, `nature`, `cosmic`, `minimal`, `drone` or `generative`), `mood` (`calm`, `focus`, `energize`, `meditative` or `dreamy`) and `evolution_rate` (0.1–1, default 0.5). The soundscape is mono at 2 kHz, written as 16-bit stereo with equal channels; every partial lies below 450 Hz. It sums a harmonic bed on the mood's carrier (calm 136.1 Hz, focus 180 Hz, energise 220 Hz, meditative 110 Hz, dreamy 96 Hz) pulsing at the mood's beat, the compiled engine's pink noise lowpassed at the style's cutoff, a slow motion tone and the style's ornaments (bells for minimal and generative, sweeps for cosmic and generative, chirps for nature), lowpasses the sum again, fades 4 s at each end and normalises it to a peak of 0.72. Random choices are seeded by the request, so a request always renders the same file, and the Python floor used without the compiled engine renders identical samples. The output size is `44 + duration_minutes × 60 × 2000 × 4` bytes (28.8 MB at 60 minutes). Time is float64: the previous in-memory renderer used float32 time, whose phase error grew with the hour and moved samples by up to 6 121 of 32 767 codes at 60 minutes; the streamed render matches that renderer with float64 time within one code.

## Request Models

### Ambient binary chunks

`POST /api/v1/audio/ambient/chunks` requires authentication and, for cookie authentication, the existing CSRF token. It returns `application/octet-stream` with `Cache-Control: private, no-store`. It does not restart or generate a carrier. Background playback and signal qualification remain client concerns.

The body uses `fluctara.ambient-chunk-request.v1` and contains `source_id`, exact `source_version`, `sample_rate_hz` (44100 or 48000), `start_frame`, `frame_count` (at most two seconds), `request_id`, `playback_epoch` and `selection_revision`. Unknown fields and unsafe/noninteger frame identities are rejected. The source version owns its seed and finite use window.

Wire layout: four-byte unsigned little-endian JSON-header byte length, UTF-8 header (at most 65536 bytes), then exactly `frame_count * 4` bytes of mono little-endian float32 PCM. Header schema `fluctara.ambient-chunk.v1` echoes the request identity, source kind, decimal-string seed, generator version, window, `channels=1`, `encoding=f32le` and raw `pcm_sha256`. The separate `source_manifest_sha256` identifies the native source record, not the raw PCM. The schemas live in `schemas/fluctara.ambient-chunk*.schema.json`.

The process-local sliding limits are 120 admissions per minute per authenticated principal and 1200 per process, with at most two active renders per principal and four per process. No render queue is admitted beyond these slots. Cancelled HTTP callers retain their slot until native work finishes. Multiple API workers multiply process-local limits. Aggregate observations contain no user identifiers.

Chunks do not consume the full-file `audio_generations` quota or the legacy 30/min audio throttle. When `X-Fluctara-Listening-Admission` names an active (`reserved` or `started`) listening admission owned by the authenticated account, two-second chunks meter against that admission's `duration_s` (plus 64 s prefetch slack) so eight-hour (`14,400`-chunk) sessions do not exhaust the daily HTTP request quota; unadmitted or exhausted requests fall back to the general daily HTTP quota. Existing export quotas and other audio routes are unchanged. Responses use 404 for an unknown source/version, 410 for inactive sources, 422 for invalid intervals, 429 with `Retry-After` for admission limits and 503 for unavailable/invalid native output. Detected pre-render disconnects return 499 without admission.

::: fluctara.contracts.ambient_playback

::: fluctara.audio.ambient_chunks

## Captured-carrier interval qualification

The local command `tools/qualify_ambient_interval.py` accepts `--request` (versioned JSON), `--carrier` (channel-major little-endian float32: left then right) and `--output` (a new JSON evidence file). Use the project virtual environment. Exit code 0 means the exact interval passed; 2 means bed refusal or command input rejection. Existing evidence files are never overwritten.

Version 1 captures contain exactly two seconds at 44,100 or 48,000 Hz. The request binds its raw PCM SHA-256, source version, absolute source interval and declared probe frequencies. Isochronic probes require 2–100 Hz modulation; slower cases use version 2 (`fluctara.ambient-qualification-request.v2`). Version 2 requires at least two seconds and four periods of the declared pulse or binaural beat, rounded up to whole sample frames. Its range is 0.1–100 Hz and at most forty seconds: a 0.1 Hz measurement requires forty seconds. Four periods define the measurement window, not evidence of biological efficacy or general runtime qualification. Arbitrary longer sessions still need separate admission evidence.

The native source is assembled from contiguous, at-most-two-second chunks; the network playback contract and buffers do not change. Results bind all chunks in `source_intervals`; `source` retains the first chunk's metadata. Version 2 returns `fluctara.ambient-qualification.v2`. Unknown, inactive and out-of-window sources are refused. Capture memory is bounded by forty seconds, not session duration. The largest accepted carrier payload is 15,360,000 bytes at 48 kHz; the CLI may read one additional byte to detect oversized input.

Carrier gain is fixed at unity. The policy first checks the sum of carrier and bed absolute peaks against -1 dBFS, then uses the native mixer's -1 dBTP ceiling, 6 dB spectral margin, and (for isochronic audio) 6 dB temporal margin. Native gain, phase, frequency and reconstruction checks remain unchanged. The library and mixer must produce identical scaled bed samples; the native receipt must verify and bind the supplied carrier bytes.

This is evidence for the native sum of captured pre-output samples and one stationary bed, not permission to enable a runtime overlay. A pass does not qualify other frames, output routes, level ramps, scene overlaps or source crossfades. Declared probe frequencies do not prove synthesis provenance. Browser composite hashes, hardware delivery, audibility and biological effects are not claimed. No new HTTP route is introduced by this command.

::: fluctara.audio.ambient_policy

### Aggregate captured-window observations

`fluctara.ambient-window-request.v1` accepts a captured post-route stereo window and up to 64 uniquely named binaural/isochronic probes. Each probe runs over the entire aggregate, including samples containing multiple scenes. The window requires 2–40 seconds and at least four periods of every declared cycle. These duration checks do not establish four periods within each individual scene. Short transition-specific margins require separate analysis.

Use the same qualification command with `--capture-metadata PATH`. The exact nonempty metadata bytes are bounded to 65,536 bytes and must match `capture_metadata_sha256`. This binds documentary provenance; the command does not interpret or attest the plan, phase map or route receipts in that file. `carrier_pcm_sha256` independently binds the actual channel-major f32le PCM. The two `bed_route_gain_db` values express fixed output-channel attenuation after the independent `bed_gain_db`. Both must be between -120 and 0 dB. The captured carrier is never scaled again. Time-varying output routes and master ramps cannot be represented by these two constant values.

The result schema is `fluctara.ambient-window-observation.v1` with authority `aggregate_window_observations_not_scene_or_runtime_permission`. A pass means the exact native sum passed all declared whole-window probes and unchanged peak/reconstruction gates. It does not prove per-scene isolation, local masking through every fade, browser composite identity or permission for later frames. Legacy qualification requests reject supplied window metadata rather than silently applying their pre-output interpretation to a post-route capture.

::: fluctara.contracts.ambient_qualification

::: fluctara.audio.ambient_admission

**Oscillator tone ceilings (since 2026-12-01).** A request's highest oscillator tone must be at most 20,000 Hz, the upper edge of hearing, and strictly below 0.45 × `sample_rate`, which keeps it below Nyquist with room for the reconstruction filter. Otherwise the request is a 422 before admission.

- The highest oscillator tone is `carrier_hz + beat_hz` for binaural, monaural, binaural-chaos and generative requests, because the right-ear or upper tone sits `beat_hz` above the carrier.
- It is `carrier_hz` for isochronic and isochronic-chaos requests.
- A 20 kHz carrier with a 100 Hz beat used to reach 20.1 kHz, and at 8 kHz a 20 kHz carrier aliased.
- **What this does not bound.** These are checks on the requested oscillators, not on every component of the rendered output.
  - An isochronic pulse adds sidebands at `carrier_hz` plus or minus multiples of the pulse rate. A 19,950 Hz carrier pulsed at 100 Hz still has a line at 20,050 Hz.
  - A generative render's model output is not shaped by `carrier_hz` or `beat_hz`.
- A chaos `initial_state` takes three finite numbers, each between −100 and 100.

**BinauralRequest:**

``` json
{
  "carrier_hz": 400.0,
  "beat_hz": 10.0,
  "duration_s": 60.0,
  "amplitude": 0.8
}
```

**IsochronicRequest:**

``` json
{
  "carrier_hz": 340.0,
  "pulse_hz": 10.0,
  "duty_cycle": 0.5,
  "edge_ms": 5.0,
  "duration_s": 60.0,
  "amplitude": 0.8
}
```

Optional `edge_ms` (`0–100 ms`, finite) overrides `edge_samples` (`0–4410`, default `220`) using `floor(edge_ms * 1e-3 * sample_rate + 0.5)` so raised-cosine edge duration stays constant in milliseconds across sample rates. Omitting `edge_ms` preserves the 220-sample default.

**NoiseRequest:**

``` json
{
  "color": "pink",
  "duration_s": 60.0,
  "amplitude": 0.15
}
```

Supported `color` values: `white`, `pink`, `brown`, `blue`, `violet`.

**MixRequest:**

``` json
{
  "carriers": [
    {
      "type": "binaural",
      "carrier_hz": 400.0,
      "beat_hz": 10.0,
      "amplitude": 0.25
    }
  ],
  "master_amplitude": 0.85,
  "normalisation_mode": "peak_safe",
  "ramp_seconds": 2.0,
  "duration_s": 300.0,
  "sample_rate": 48000,
  "bit_depth": 24
}
```

A request combines at most 32 carriers. Every carrier needs `type` (`binaural` or `isochronic`), `carrier_hz` (20–20000 Hz), `beat_hz` and `amplitude` (0–1). For a binaural carrier `beat_hz` is 0–100 Hz and `phase_offset` (±2π) is accepted but not used; an isochronic carrier's `beat_hz` is its pulse rate (0.1–100 Hz) and it may add `duty_cycle` (0–1, default 0.5), `edge_samples` (0–4410 sample frames, default 220 — giving `~5.0 ms` at `44.1 kHz` and scaling inversely with `sample_rate`), and/or opt-in `edge_ms` (`0–100 ms`, finite; when supplied it overrides `edge_samples` with `floor(edge_ms * 1e-3 * sample_rate + 0.5)` sample frames so rise/fall duration stays constant in milliseconds across `44.1–192 kHz`). Standalone `/isochronic` and `/isochronic/chaos` accept the same opt-in `edge_ms` (`0–100 ms`) alongside default `edge_samples = 220`. Other top-level or carrier fields (such as a misspelt `normalization_mode`), non-finite numbers and a carrier whose highest tone (`carrier_hz + beat_hz` for binaural, `carrier_hz` for isochronic) is above 20,000 Hz or not strictly below 0.45 × the sample rate are refused with 422 before admission (since 2026-12-01; unknown top-level `MixRequest` fields refused since 2026-12-05; before 2026-12-01, the limit was half the sample rate and there was no audible ceiling). By default (`normalisation_mode: "rms"`), `/mix` scales carrier `i` of `n` by `amplitude × master_amplitude / √n` and by its ISO 226 equal-loudness gain relative to the carrier that needs the most boost, starts it at the golden-angle phase `i × 2π(1 − 1/φ)` (so `phase_offset` is not used), and fades both ends over `ramp_seconds`; note that this default `1/√n` incoherent-power scaling can exceed full scale (`±1.0`) when `n > 1` carriers add coherently. Callers requiring guaranteed headroom can opt into `normalisation_mode: "peak_safe"`, which scales by `master_amplitude / max(Σ(|amplitude_i| × gain_i), 1.0)` so `|sample| <= master_amplitude` for arbitrary carrier counts and coherent phases; unknown `normalisation_mode` values are refused with HTTP 422. An isochronic carrier in `/mix` is gated with raised-cosine edges of the resolved `edge_samples`. `/multichannel` renders each carrier at `amplitude × master_amplitude` from phase zero, without loudness balance or fade. A mix without carriers is silence. Deployments without the compiled engine render the same samples: the NumPy implementation is an exact port of the engine's wavetable generators and mixer.

## Soundscape Source Library

The `2026.07.30` library contains rain, forest, stream, ocean, wind, fire, and night textures generated by `fluctara-procedural-environment-v1`. Every record says `source_class=procedural_synthetic` and `field_recording=false`. Capture location and microphone are therefore `null`; the API never fabricates natural-capture or third-party licence provenance.

Source versions define immutable seeds, generator identity, edits, lifecycle, approved use window, absent loop points, semantic/startle exclusions, accessibility labels, and supported codec variants. Absolute-frame synthesis uses continuation rather than a repeated loop. The passport reports exact one-second PCM block identity only; it does not convert that observation into an audible-repetition claim.

**SoundscapeLibraryBuildRequest:**

``` json
{
  "source_id": "procedural-gentle-rain",
  "source_version": "1.0.0",
  "sample_rate_hz": 48000,
  "start_frame": 0,
  "duration_seconds": 10.0,
  "purpose": "standalone_asset"
}
```

`standalone_asset` exports are explicitly not qualified for a programme mix. `programme_mix` requires an intact, passing `fluctara.environmental_mix_receipt.v1` bound to the exact source identity, seed, algorithm, and source PCM hash. Even then, the status is objective signal preservation only; human non-interference remains a separate release gate. To obtain a bindable receipt through the public API, set `soundscape_source_id` on `POST /environmental-mix` to one of the seven active library IDs. The route then resolves the immutable kind and seed server-side; the older `soundscape_kind` and `seed` fields remain the unqualified compatibility path.

The package contains deterministic `wav_pcm_s16le`, `wav_pcm_s24le`, and `wav_ieee_float32le` variants. Each codec observation reports decoded-sample error and is not a perceptual-transparency claim. The passport also embeds the Rust build manifest, v2 Audio Quality Kernel receipt, provenance, source and container hashes, loudness, true peak, spectrum, channel count, duration, transient/repetition observations, accessibility labels, and carrier boundary.

## Schema and Fixture

- `schemas/fluctara.soundscape-library.v1.schema.json` is Draft 2020-12.
- `tests/fixtures/soundscape_library_v1_examples.json` pins catalogue identities and exact Rust, quality, passport, and archive hashes.

## Python API

### Native PCM buffers

The Python engine returns an owned `array('d')` for each rendered channel from
`RustSpatialProcessor.spatialize`, the stereo Spatial-AM, virtual bass and DC
blocker processors, `py_limit_stereo_true_peak`, `py_render_grains`, and the
`generate` methods of `RustNoiseGenerator`, `RustBinauralGenerator`,
`RustIsochronicGenerator` and `RustGenerativeEngine`. These four returned
Python lists before; code that needs a list calls `list(channel)`.
Stereo calls return a pair of independently writable arrays. Each buffer
contains the same samples in native-endian double precision. For NumPy
float32 output, use `numpy.asarray(channel, dtype=numpy.float32)`. For a
Python list, use `list(channel)`. The `AudioSynthesizer` methods return
NumPy float32 arrays.

### EBU Mode Loudness, Per-Channel Spectra and Ultrasonic Guard

The file-based EBU Mode surface and linear loudness normalisation (`normalise_lufs_dbtp`) support every declared native rate profile (`44.1`, `48`, `88.2`, `96` and `192 kHz`) using exact bilinear ITU-R BS.1770 K-weighting and rate-matched true-peak oversampling (`4x` at `44.1 / 48 kHz`, `2x` half-sample FIR at `88.2 / 96 kHz`, and `1x` at `192 kHz` to reach `>= 176.4 kHz`), while rejecting unsupported sample rates. Official v5 EBU test vectors remain bounded to the `48 kHz` corpus; the referenced test sequences are © EBU and FLUCTARA does not distribute the licensed corpus.

Multi-channel quality reports (`fluctara.audio.quality.analyze_pcm` and Rust `fluctara_audio::analyze_quality`) retain the mono summary while adding per-channel (`channels`), mid/side (`mid_side`) and `max_channel_high_band_fraction` spectral observations so opposite-polarity high-frequency signals never vanish in a mono average. Mono reports omit those multi-channel fields to preserve canonical mono soundscape passport digests.

In `fluctara-audio::soundscape`, `apply_ultrasonic_bed_guard`, `generate_soundscape_guarded` and `mix_environmental_soundscape_guarded` offer an opt-in linear-phase Kaiser-windowed sinc low-pass guard keeping audible soundscape bed leakage below `-60 dB` (typically `< -70 dB`) above `17.5 kHz` across `44.1–192 kHz`. Studio export manifests (`fluctara.contracts.studio_export`) and codec supervision (`fluctara.studio.export_codec`) enforce lossless-only (`wav` or `flac`) containers at `48 kHz` or `96 kHz` whenever a track declares a high-frequency control subcarrier (`>= 17.5 kHz`).

### Virtual Bass, Native Monaural / Spatial-AM, Lookahead True-Peak Limiter & Symmetric DC Blocker

- **Virtual Bass (`fluctara_audio::virtual_bass::VirtualBassProcessor`, `RustVirtualBassProcessor`, `WasmVirtualBassProcessor`):** Opt-in (`enabled=false` default bit-for-bit bypass for calibrated headphones and subwoofers) psychoacoustic missing-fundamental processor using a 4th-order Linkwitz–Riley crossover (`80–140 Hz`, default `100 Hz`), a 40 ms sliding-window sub-bass peak tracker driving exact Chebyshev `2f`/`3f`/`4f` (`T_2`, `T_3`, `T_4`) harmonic synthesis band-limited inside `[0.65 * crossover_hz, upper_band_hz]` (default upper bound `360 Hz`, zero upper-band aliasing), and measured RMS energy-compensated wet/dry blending for small transducers.
- **Native Monaural Beat & Spatial-AM (`fluctara_audio::monaural::{MonauralBeatGenerator, SpatialAmProcessor}`, `RustMonauralBeatGenerator`, `RustSpatialAmProcessor`, `WasmMonauralBeatGenerator`, `WasmSpatialAmProcessor`, `AudioSynthesizer.{monaural_native, spatial_am}`):** Coherent dual-tone additive monaural beats (`f_c ± f_b/2`, bit-identical L/R) and phase-locked raised-cosine `Spatial-AM` envelope modulation with 12 ms per-sample linear smoothing (unwrapping interaural phase offsets along the shortest circular arc), mirrored across Rust, PyO3, WebAssembly, and TypeScript (`audio-dsp-parity.ts` and `public/tonal-worklet.js`).
- **Lookahead True-Peak Limiter (`LookaheadTruePeakLimiter`, `limit_stereo_true_peak`, `RustLookaheadTruePeakLimiter`, `WasmLookaheadTruePeakLimiter`):** Extends the crate's existing ITU-R BS.1770 rate-dependent oversampling filters (`TRUE_PEAK_FIR` `4x` at `<= 48 kHz`, `TRUE_PEAK_FIR_2X` `2x` at `<= 96 kHz`, and sample-peak `1x` above `96 kHz`) with stereo-linked `5 ms` lookahead monotonic-queue gain smoothing held across the 12-tap FIR footprint to guarantee `<= -1.0 dBTP` under the ITU-R BS.1770 rate-dependent true-peak estimator on `+12 dBFS` step impulses at all declared EBU rates (`44.1–192 kHz`); ultrasonic inter-sample peaks evaluated at higher oversampling factors (such as `16x`) on `96`/`192 kHz` signals are outside the BS.1770 `2x`/`1x` basis.
- **Phase-Matched Stereo DC Blocker (`SymmetricDcBlocker`, `RustSymmetricDcBlocker`, `WasmSymmetricDcBlocker`):** Applies one identical 2nd-order Butterworth high-pass coefficient set (`10 Hz` default) symmetrically to both left and right channels, rejecting DC below `-80 dBFS` while guaranteeing `< 1e-6 rad` interaural phase skew at `20–40 Hz`.

### Partitioned-FFT Impulse-Response Convolution & Microtonal Cultural Tuning Lattices

- **Canonical Non-Uniform Gardner Partitioned Overlap-Save FFT Convolver (`fluctara_audio::convolution_ir::{PartitionedConvolver, StereoPartitionedConvolver, convolve_stereo_loudness_compensated}`, `RustPartitionedConvolver`, `RustStereoPartitionedConvolver`, `WasmPartitionedConvolver`, `WasmStereoPartitionedConvolver`):** Real-time `128`-frame (`AudioWorklet`-safe, zero added latency) 4-stage Gardner (`128 / 512 / 2048 / 8192`) pure-`libm` radix-2 FFT overlap-save convolver with precomputed twiddle tables supporting bounded IR lengths up to `8.0 s` (`<= 384,000` samples at `48 kHz`) with zero heap allocation per audio block, $H_\infty$ peak-spectral-magnitude real-time wet normalisation paired with a linear-convex wet/dry blend (`(1 - wet) * dry + wet * wet_norm`, `-6 dB` dry at `wet_mix = 0.5`, guaranteeing `<= 0 dB` resonant modal gain through `process_stereo_block_128`), and EBU R128 loudness-compensated offline wet/dry mixing (`±0.5 LUFS`, `<= -1.0 dBTP` so convolution never elevates `LAeq`).
- **Synthetic Modal Room Presets (`generate_synthetic_room_ir`, `fluctara.audio.archaeoacoustics.SYNTHETIC_ROOM_PRESETS`):** Four deterministic synthetic modal room-acoustics models (`hypogeum_modal`, `stone_dome_modal`, `timber_hall_modal`, `intimate_chamber_modal`), all explicitly declared `field_recording=False` with provenance `synthetic_modal_acoustics_model_not_archival_field_recording` (no unverified archival recordings).
- **Microtonal Cultural & Mathematical Tuning Lattices (`fluctara_audio::tuning_lattice::TuningLatticeKind`, `fluctara.audio.archaeoacoustics.MICROTONAL_LATTICES`):** Exact rational ratio lattices for 5-limit Ptolemaic Just Intonation, 3-limit Pythagorean, 22-Shruti Indian classical, and 13-step Bohlen–Pierce (`3:1` tritave), alongside theoretical quarter-tone notation models for Arabic Maqam Rast / Hijaz / Bayati (24-TET notation) and representative Javanese Gamelan reference-cent models for Pelog (`0, 120, 270, 540, 670, 785, 960 c`, after Kunst 1973 / Surjodiningrat et al. 1993) and equidistant idealised 5-tone Slendro (`0, 240, 480, 720, 960 c`), noting that living gamelan and regional maqam intonations vary across ensembles and regions; each lattice is badged explicitly as `cultural_tradition` or `mathematics`.

::: fluctara.audio.conformance

::: fluctara.audio.rate_profiles

### Local Bring-your-own-track Analysis

`fluctara.audio.track_analysis.analyse_track` reads one bounded regular local WAVE and returns objective loudness, sample/true peak, DC, silence, spectrum, channel and caller-declared seam observations. The module performs no network request, stores no input after return, omits the local path and raw samples from its report, and invokes no codec subprocess. A content digest and an optional audio fingerprint remain identifying derivatives and should be handled as user data.

Version one deliberately accepts only RIFF/WAVE PCM16, PCM24 and IEEE-float32. Unsupported containers fail closed instead of being handed to an external parser. Callers may tighten the 256 MiB, two-hour and 128-seam caps through `TrackAnalysisLimits` but cannot raise them.

``` bash
PYTHONPATH=src python tools/track_analyser.py recordings/example.wav \
  --seam-frame 48000 \
  --reference downloads/owned-programme-reference.json
```

The default output is a colour-free labelled text summary suitable for a terminal or screen reader. Add `--output-format json` for the closed machine-readable report.

The optional reference comparison uses the offline programme-authenticity contract. Similarity remains candidate triage, never proof of authorship, ownership, purchase, entitlement or copyright status. All metrics are engineering observations rather than therapeutic-quality, efficacy, safety or audibility evidence. The closed Draft 2020-12 wire contract is `schemas/fluctara.track-analysis-report.v1.schema.json`.

::: fluctara.audio.track_analysis

::: fluctara.audio.soundscape_library
    options:
      show_if_no_docstring: true

## Commercial Audio Candidate Gate

`tools/audio_release_gate.py` applies the same fail-closed quality and exact approved-master checks to generated, manual-upload, UI-upload, and migration sources at every commercial tier. The `build` command writes only `master.wav` and `release-receipt.json` into a new candidate directory; it does not publish, sell, deploy, tag, or otherwise release the asset.

The receipt binds the closed request, programme and asset identities, programme passport hash, quality configuration and receipt, decoded and container audio hashes, exact gate/kernel source hashes, runtime versions, and output bytes. Verification rejects unknown fields, modified or rehashed semantic links, unexpected files, and symlinks. `rollback` moves a verified candidate into recoverable custody without deleting the master. `verify-rollback` checks the release and rollback receipts together with the retained bytes.

The gate records objective digital-signal evidence only. It does not establish listening acceptance, audibility, sound pressure at the ear, hearing safety, efficacy, EBU conformance, publication approval, or sale authority.

For a complete sellable-file candidate, the audio receipt is embedded by [Programme Catalogue](programmes.md) into a programme build manifest and must bind the same `programme_id`, version, asset, release ID, passport hash, and exact master bytes. Public YouTube or audiovisual samples remain platform-transcoded previews; they are never substitutes for the authenticated commercial WAV.

::: fluctara.audio.release

## Allocation-Free `#![no_std]` Real-Time DSP Core (`fluctara-dsp-core`)

Pure sample-processing primitives are extracted into the workspace crate `fluctara-dsp-core` (`#![no_std]`, `#![forbid(unsafe_code)]`, `#![deny(missing_docs)]`, pure-Rust `libm` transcendentals, zero heap allocations on the audio thread) and re-exported from `fluctara-audio` with 100% existing API compatibility:

- **Unified zero-allocation interface:** `StereoBlockProcessor::process_block(&mut self, left: &mut [f32], right: &mut [f32])` shared across `StudioTonalCore`, `StudioNoiseCore`, `NoiseCore`, `BinauralCore`, `IsochronicCore`, `KWeightingStereo`, `StereoBiquad`, `VelvetPinkCore`, and `DeclickSlew`.
- **Extracted kernels:** Per-sample `LinearParameterRamp` and `DeclickSlew` (Zölzer 2011), Direct Form II Transposed `Biquad` and analytical ITU-R BS.1770-5 `KWeightingFilter` / `k_weighting_coefficients` across `44.1–192 kHz`, rate-scaled Paul Kellet 3-tap $1/f$ pink + 16 Hz leaky high-pass brown and white/blue/violet noise (`NoiseCore`, `StudioNoiseCore`), Kasdin (1995) 16th-order fractional-differencing + Välimäki et al. (2013) velvet-pink filter with 64-bit frame index (`VelvetPinkCore`), and wrapping 32/64-bit phase accumulators (`PhaseAccumulator32`, `PhaseAccumulator64`).
- **Audio-thread guarantee:** Verified via a global-allocator counting integration test (`crates/fluctara-dsp-core/tests/zero_alloc.rs`) proving `0` heap allocations across steady-state `process_block` execution, and compiled with `--no-default-features` on both native and `wasm32-unknown-unknown` targets. `fluctara-closedloop` and `fluctara-wasm` consume the `#![no_std]` core directly.
