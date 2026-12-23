<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — studio documentation
-->

# Audio Studio projects

Creating or changing saved projects requires Studio writes to be enabled on the server. Existing saved projects remain readable when writes are disabled, provided their storage and encryption key are available. They store generator settings and source references, or independent frame-domain carrier compositions, without generated audio files. Raw generator output and mixed programmes are separate workflows.

## Save and reopen

Open Audio Studio, choose Saved projects, then New project. Name the project and choose its generator and parameters. Settings are checked against the server catalogue before saving. Save project writes immediately; edits also autosave after a short pause. Wait for Saved and its revision number before leaving. Unsaved drafts and Undo history live only in the current page; reloading or closing it can lose them.

Open an existing project from the library. Refresh projects reloads the list; Load more projects retrieves older entries. While a project is opening, importing or duplicating, its editing fields and Undo are temporarily locked. A failed operation restores editing with the existing draft retained. Duplicate project copies the committed revision into a separate project. Renaming or editing the copy does not change the original. Undo edit restores a prior draft, not a deleted project or an older server revision.

## Failures and account changes

A conflict means another tab changed the saved head. Your draft remains visible; Reload saved project asks before discarding unsaved edits. Export is available only for a committed, currently saved revision. If the network fails, Retry save reuses the original uncertain operation; newer draft edits remain separate. Offline does not mean the draft is backed up locally.

Changing accounts clears private in-memory project state. A late response from the former account must not repopulate the new account workspace. If generator settings cannot load, keep the draft and use Retry settings before saving.

## Portable files and audition

Export project downloads a versioned JSON document containing canonical content_json and its SHA-256. Import validates that exact content text and creates a new project owned by the signed-in account; a file does not convey ownership, source rights or rendering admission. Unknown schema versions and corrupt hashes are rejected. Keep exported files private if their settings or source references are sensitive.

Generate saved revision uses the committed settings. Draft edits cannot relabel previously generated audio. Playback requires an explicit Play action. Source references retain their authority, identifier, version and digest; Check sources again refreshes availability without replacing references. Linked-source audition is currently unavailable. A source marked available is metadata evidence, not permission to play or export it.

## Delete and recovery

Delete project asks for confirmation and removes the project and saved content from normal reads. There is no project Undelete action. Server deletion erases stored revision payloads and retains non-content replay tombstones; it is not proof of physical disk, WAL or backup erasure. Maintain backups and retention procedures separately.

## Operator configuration

The Studio migration c0d1e2f3a4b5 creates project roots and encrypted revision rows in the application ORM database. Deploy through the existing migration procedure after validating backups and database compatibility. Set FLUCTARA_STUDIO_WRITES_ENABLED=true only with configured FLUCTARA_PHI_ENCRYPTION_KEY and the intended application database. The default is false. Do not rotate or discard encryption keys without a qualified data migration.

For application rollback, disable Studio writes while retaining the schema and encryption key so previous revisions remain readable. Write blocking also prevents deletion. Schema downgrade is always refused, including when the tables are empty, so an already admitted write cannot lose its schema during rollback. Do not bypass this guard to force rollback. Independent-process revision conflict and exact-retry behaviour are locally qualified on SQLite and PostgreSQL 16.14. Verify migration, backup and deployment compatibility for the actual target environment separately.

The authenticated API is /api/v1/studio/projects: create/list, import, and project read/revise/delete/export. Writes carry caller-generated idempotency keys; revisions and deletion compare the expected head. Ownership comes from authentication, never a supplied owner field. Export pins a revision. List uses an owner-scoped creation-order cursor; edits do not move the pagination boundary. A newly created project appears on refresh. Saving settings does not authorise a render.

## Render capacity and earlier results

The render panel shows current server capacity, work in progress and completed operations. Rendering does not use a listening start. Refresh retrieves current values; if capacity is unavailable, the app does not display an invented remaining count. Stop waiting does not cancel server computation. An unchanged retry retains its operation identity until a result or confirmed failure is known. For a signed-in account, this tab keeps only a request fingerprint and random retry ID in session storage, so reconstructing the client can reuse an unresolved request. It stores no audio or settings there. Explicitly clearing functional browser data removes retry metadata; recover any existing result from Retained renders before deliberately starting another render. Do not rely on retry metadata surviving closure of the tab or a new browser session.

When the server is busy, Generate shows Queued with the number of renders ahead, then Rendering on the server. The render continues if you stop waiting, reload the page or close the tab, and it keeps its capacity reservation. Generate the same settings again in the same tab to reconnect to it, or download it later from Retained renders. Queued renders start in order and cannot be released with Recover interrupted render. If a render fails, the app shows the server's reason and the reservation is returned.

Open Retained renders to download an earlier result without generating it again. Check result asks whether a running render has produced recoverable output. Recover interrupted render, offered for rendering and waiting rows, asks the server to resolve unfinished work: it preserves a finished result or releases the reservation only when the work is confirmed no longer running. It does not stop an active worker or start another render. After a reservation is released, an earlier tab may still hold its original retry. Generate first confirms that the old render ended; follow the displayed Generate again instruction to start a new render. Recovery never starts it automatically. If recovery remains unavailable, retry later or contact support; do not assume that waiting a fixed time returns capacity. Load more retrieves another page; the list is not sorted by completion time. A result request must return headers within 15 seconds. Once download data starts, each received chunk renews a separate 15-second inactivity limit, so an active slow transfer may continue for longer; a stalled transfer fails and deliberate navigation or account change still cancels it. Retrying the download does not consume another generation unit. Reloading the page loses local draft and playback state, but owned server results can be recovered from this panel. Another signed-in account cannot retrieve them.

## Timeline compositions

New timeline is a separate saved composition. It uses binaural, isochronic, solfeggio or noise scenes in a contiguous carrier lane. Set the sample rate to 44100 or 48000 Hz. Durations, entry transitions and annotations use integer sample frames; changing the rate retains those frame counts. Every transition spans at least 20 ms and stays inside its scene. Move scene earlier/later, Duplicate scene, Remove scene, Mute scene and Solo scene are keyboard-accessible controls. Mute and solo silence output while preserving each scene’s duration and oscillator phase. Global annotations remain pinned to their frame when scenes move; fix or remove an annotation that falls outside a shortened composition.

Volume automation multiplies the carrier before its existing boundary envelope. Each scene starts with a point at frame zero. Add ordered points inside the scene: Step holds the previous value until the new point, while Linear ramps into the new value. Gain 1 preserves the authored carrier level; gain 0 silences it. Trimming a scene through a ramp retains the interpolated terminal gain. Carrier frequency and duty are fixed within a scene; use scene boundaries to change them. Ambient and authored visual lanes remain unavailable. Optional signal visuals observe the existing playback without creating a visual timeline stimulus or export stem.

Inspect frame shows the current draft’s carrier, phase, automation multiplier, master level, renderer version and stereo identity route. Independent carriers have no external source version. It identifies the latest stored revision separately. Inspection refuses fractional or out-of-range frames; seeking also requires a frame inside the active saved revision. Save timeline and autosave retain encrypted server revisions; Undo timeline edit restores a previous local draft. The same conflict, retry, import, export and account-lifecycle rules apply as for generator projects.

Play saved timeline is explicit and uses one real player at the authored rate. A new start uses the existing account listening admission and the complete authored duration. The display shows the server-counted allowance; saving, inspection, pause, resume and seek consume no additional start. Failed admission retains the current valid player. Stop or leaving during preparation cancels the unstarted reservation. Each deliberate replacement is a new start tied to its saved revision and digest; an uncertain admission response retains its intent for retry. Free starts require the server connection, and paid offline rights follow the existing verified policy. Pause, Resume, Seek to inspected frame and Stop control that player. Draft edits and later saves retain the active revision until you deliberately play a saved replacement. The transport displays the revision and current frame it is playing. A device that cannot provide the authored rate refuses playback. Invalid replacement content leaves the valid player intact; playback or transport failures stop the affected player and display their reason. Account changes and leaving the editor dispose the player. Export project retains portable project JSON. Export saved audio separately creates an owned job. The optional audiovisual review package uses separately chosen server export fields; live signal visuals are not export stems.

Generator projects retain fluctara.studio-project.v1 and fluctara.studio-export.v1. Timelines use fluctara.studio-project.v2 and fluctara.studio-export.v2, with no source or ownership authority in the portable file. Content and envelope versions must match. Timeline content is bounded to 64 scenes, 128 volume points per scene, 128 annotations, six hours and 65536 canonical UTF-8 bytes. Unknown fields, versions and interpolation rules are refused. Existing v1 canonical content and digests remain readable and importable. Disabling Studio writes prevents new revisions without removing the schema, saved history or existing player.

If cancellation or its allowance refresh cannot be confirmed, playback stays stopped and the timeline shows Retry allowance update. This retries the same reservation and verifies the account allowance before another start. A lost acknowledgement does not imply that the server failed to cancel; an already-started session remains counted.

## Export saved audio

Export saved audio uses the committed revision, including its original sample rate and stereo routing. Choose WAV with a 16-bit or 24-bit integer master or 32-bit float master; FLAC supports 16-bit and 24-bit masters. MP3 uses 320 kbps compression of the selected master and requires a saved rate of 32000, 44100 or 48000 Hz. Export does not resample the project. A looping timeline can export an explicit 1–32 cycles; other projects export one cycle. Linked source audio, ambient and visual stems are unavailable.

If you select MP3 and then open a project with an unsupported sample rate, choose WAV or FLAC before creating its export. Switching from a looping timeline to another project also requires setting Loop cycles back to one.

Create audio export reserves one unit from the existing account export capacity. The panel shows actual queued, running, completed, failed or cancelled state. Cancellation is a request until the worker confirms it stopped; a completed file remains completed. A lost submission response can be retried with the same original settings. After a confirmed terminal result, another deliberate creation starts a new operation. Closing the page stops waiting while the server retains its original job. A worker startup failure ends the original job once its process custody is confirmed stopped. It does not silently retry or charge a replacement; another deliberate creation starts a new operation.

Your saved exports lists owned original jobs. Refresh export history and Load more exports recover earlier records without generating them again. Download verified audio renews a two-minute account-bound permission and verifies the completed file length, media type and SHA-256 before saving. The receipt also names the original frame count, master precision, PCM digest, observed sample peak and number of samples clipped before encoding. A peak above one is not a loudness or true-peak measurement, and export applies no additional normalisation. Account changes clear the private panel state and pending requests.

Before displaying an export, the client recomputes the frozen manifest's SHA-256 from its complete canonical UTF-8 representation and verifies the receipt's binding to that manifest. Altered settings or renderer metadata refuse validation even when the job and receipt advertise the same digest.

Export processing can be disabled while original jobs and completed downloads remain readable. Privacy portability includes original frozen settings and measured receipts. Under the current billing retention policy, account erasure retires optional export processing while retained encrypted inputs, completed assets and named partial files await the owner's retention decision; this does not claim physical or backup erasure.

## Export a saved audiovisual package

Save the desired project revision, then choose **Check audiovisual export availability**. The server supplies its current export fields; this does not translate the live signal visualiser into a different pattern. Live analyser and seeded-point scenes are unavailable in this exporter. When available, choose the master precision, even pixel dimensions and reduced frame-rate fraction. Supported output is 640–1920 pixels wide and 360–1080 high, at 1–60 frames per second; 30000/1001 is supported. AAC derivatives require an original saved rate of 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200 or 96000 Hz. The exporter does not resample.

The first visual cue begins at original audio frame zero. Add further cues at increasing whole audio-frame positions inside the saved duration. Each cue must occupy an output video frame. The panel shows its first video frame and initial field angle. The unsigned phase seed sets the initial fraction of one turn; geometry turns once per 16 seconds. This is decorative motion. Unsupported or incomplete visible edits disable creation rather than silently submitting the previous valid value.

**Create audiovisual export** uses the same owned job, capacity, cancellation and retry rules as audio export. Every actual decoded frame and transition is checked. Individually available fields can still form an abrupt transition that fails screening; adjust the authored cue rather than assuming every combination is deliverable. A failed attempt does not publish a partial package. Keep its original operation when retrying an uncertain request; another deliberate creation after a confirmed terminal result starts a new attempt.

**Download verified review package** saves the complete ZIP after file length, media type and SHA-256 verification. The package contains `master.nut` (lossless FFV1 video and original PCM), `audio.wav` (original audio master), `upload.mp4` (H.264/AAC derivative), `preview.mp4` (first up-to-ten-second prefix), `poster.png`, `delivery.json` and `review.txt`. The MP4 soundtracks are compressed; exact original PCM belongs to the two masters. The poster and preview use the same original revision and server renderer as the final file.

Choose **Load verified video preview** to verify the original package and display its poster and native video controls. Playback is explicit, initially muted, and has no autoplay. **Open motionless poster** offers the static alternative. Stop other audio before unmuting. Reopening an original job from export history preserves its revision even after a newer project save. Account changes stop the preview, clear pending actions and release its media source and temporary URLs.

The delivery document records exact frame mapping, dimensions, colour interpretation, renderer and dependency hashes, original audio digest, measured stream/duration/screening observations, asset hashes, source attribution and claim labels. For N original audio frames at R Hz and frame rate p/q, the video has ceil(N*p/(R*q)) frames; video frame k maps to floor(k*R*q/p). The final image may remain until the end of that video frame, beyond the last audio sample. A preview uses whole video frames up to ten seconds and the corresponding whole original audio-sample prefix. Lossless RGB values retain the server palette; compressed MP4 colour is tagged BT.709. These digital checks do not establish physical display calibration, tolerability or a medical outcome. Encoded byte equality across different operating systems or encoder builds is not promised.

`review.txt` supplies an editable title/description draft. The ZIP also includes the saved project settings and annotations in `delivery.json`; review them before sharing it. Review the actual media, source permissions and attribution before uploading. The renderer's software licence does not grant a new distribution licence for source media. Creating or downloading this offline candidate never uploads or publishes it. Disabling new audiovisual admission leaves completed jobs, verified downloads and original previews accessible.

## Signal inspection

Choose Show signal inspector beside saved timeline playback. Signal maps actual
native connections, ports, configured channels, gains, sample rate, audio frame
and transport epoch. Search and accessible tables support bounded pages of
256 nodes and 512 connections; omitted connections are counted. Opening,
closing or paging inspection does not start or modify audio. Escape closes it
and returns focus to its opener.

Parameters distinguishes values at the selected authored frame from current
native configuration, with units, bounds, automation parents and explicit
unavailable readings. Current emitted phase and acoustic latency are unavailable;
browser latency values are estimates. Edit selected scene in Studio uses the
ordinary editor. Structure distinguishes draft, stored and frozen playing
project revisions and SHA-256 digests. Generated worklet references are shown
without inventing external assets, separate layers or absent parent history.
Account changes clear the former player and inspection data.

Temporary preview mode and pan use the existing validated player command.
Phase-sensitive stereo refuses mono; rejected commands retain valid playback
and its accepted route. New playback and saved exports retain identity routing.
Inspection reports configuration rather than delivered PCM or biological effects.
Rollback can remove optional inspection wiring while retaining saved projects,
the editor, listening admission and exports.

## Signal visuals

Choose Show signal visuals beside a saved timeline or generated result. The view observes the existing post-route audio through its own stereo branch; opening it never starts playback or reserves another listening unit. Hide signal visuals releases that branch. Waveform, spectrum, spectrogram and Lissajous show actual samples; wave and field are seeded artistic interpretations. Select the channel, native Blackman FFT window (512, 2048 or 4096 frames), quality, palette, seed and RMS, measured-band, relative-phase or elapsed-time artistic binding. Settings change pixels only.

RMS and peak use digital full-scale units. Native spectrum is analyser dB, not acoustic SPL; frequency resolution is sample rate divided by window length. Silence has no invented spectral peak. Band energy sums squared linear native FFT magnitudes in the selected lower-inclusive, upper-exclusive Hz band. Relative phase is right minus left at the selected channel's strongest native bin; correlation describes paired sample products. Spectrogram history is bounded and resets on seek, source replacement and observation-setting changes. Seeded elapsed-time geometry reconstructs from content frame; a live signal binding measures a new window after seeking.

Pause visuals, Static snapshot and Resume visuals operate independently of audio. A snapshot taken while audio is paused labels its held native window and frozen content frame, with no drawing-lag estimate; elapsed-time geometry can reconstruct the inspected seek position. Reduced motion starts static and a later reduced-motion preference pauses animation without automatically resuming when it turns off. Fullscreen includes the existing transport where available; Exit visual fullscreen or Escape returns to the embedded view. A hidden tab releases observation and stale samples. Slow scheduling decreases visual quality within the selected ceiling, leaving audio untouched. Context loss or drawing failure stops optional rendering; close and reopen visuals to retry while the existing Stop stays available.

Context, read and draw clocks are observations. Available native output timestamps provide a signed host mapping estimate, not exact analyser sample boundaries, physical display latency or emitted-light qualification. No private signal or timing telemetry is persisted or uploaded. Browser-only scenes add no export stem, sale authority or modulation endpoint. Audio export retains its original settings and receipt. Rollback can hide optional visuals without changing audio, listening admission, saved history or downloads.

## Portable experiences

After a completed saved export, choose a private working file or a redacted
teaching file in the experience controls. Private files retain project text and
can attach existing source or purchase metadata. Teaching replaces identifying
project labels and excludes these private companions. Review the choice before
sharing the downloaded file; downloaded copies cannot be recalled.

Open **Local experience workspace** from Studio, then select the ZIP. Its issuer
must already be independently trusted; connect once to retain this installation's
public verification keys. Verification reads the complete file and starts no
output or server save. Inspect the original settings or timeline, PCM receipt and
source explanation. Playback uses deliberate native audio/video controls; the
poster offers the static visual alternative. Only original synthesised media is
included. Companions are metadata, never paid-file copies or mixed audio inputs.
Offline opening cannot check later source revocation.

When connected and signed in, **Verify references and save as a new project**
checks current reference ownership and permission before creating an independent
Studio project. Keep the original file for its media, receipt and companion
context. An uncertain save retries the same identity. Closing or changing account
releases this workspace's media and pending actions. Existing project JSON import
remains available. These files add no hardware or background execution.

See [the experience bundle API](../api/experience-bundles.md) for file limits,
issuer trust, retry behaviour and read-preserving rollback.
