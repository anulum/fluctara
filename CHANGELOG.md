<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Changelog
-->

# Changelog

All notable changes to Fluctara are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.5.5] — 2027-01-02

A pause of biometric processing now hides the saved readings of both monitors and the effectiveness scores too,
recovery drills notice an account that was erased after the backup, and Polar trials bring the listening rights of
their plan.

### Before you upgrade

- While biometric processing is paused or a grant has expired, the monitors and the effectiveness routes answer 403
  privacy_choice_required where they still returned the person's own results.
- A recovery drill needs the current rights journal: pass --rights-journal. Without it the drill fails.
- Recovery from a PostgreSQL archive refuses libpq defaults in the environment (PGHOST, PGSERVICE and others) and a
  target that already holds tables.
- Upgrading a PostgreSQL installation older than 0.2.0: back up first and pause writes to generic_store, because one
  upgrade removes duplicate rows.
- This release adds no Alembic revision. Install the server and the website together.

### Fixed (2027-01-01 — Stalled film and database commands)

- Channel films now stop a stalled master, upload, PNG or inspection
  command after 15 minutes. Each SQLite migration rehearsal or smoke
  check can run for up to an hour. A timeout stops the rehearsal before
  the next command runs.

### Fixed (2027-01-01 — Database backups and upgrades)

- SQLite backups now read all files at a common point. If the sources
  stay busy or keep changing during acquisition, the command stops
  before copying the first file.
- Concurrent PostgreSQL startups now take turns upgrading a schema.
  The service leaves missing tables in a versioned database to Alembic.
  Two older upgrades now build indexes concurrently on PostgreSQL and
  check existing indexes on retry. The unique index migration removes
  duplicate rows in batches. Back up first and pause writes to
  `generic_store` during that upgrade.

### Fixed (2027-01-01 — reading the manuals on narrow screens)

- Long paths and settings in the Sphinx reference wrap inside the page.
  Code blocks keep their line breaks. Inline formulas in the manual
  keep their screen reader text without widening the page.
- Readers can use the arrow keys to scroll wide tables in either manual
  and the browser compatibility table on the sensory map. On phones,
  that table keeps the browser names above their columns.
- Code examples use stronger contrast in both manuals. The browser now
  checks accessibility on small and large screens and reports pages
  that scroll sideways at 320, 390 or 1280 CSS pixels.

### Fixed (2027-01-01 — intelligence monitor)

- Pausing biometric processing or letting a grant expire now hides
  readings, trends and session summaries in the intelligence monitor.
  Both monitors discard changes if permission ends during the request.
  Confirming a valid grant preserves the current session. Withdrawing
  permission and granting it again removes the old readings.

### Fixed (2027-01-01 — monitor privacy choices)

- Pausing biometric processing or letting permission expire now blocks
  the monitor's session details, baseline, alert acknowledgements and
  session summaries. If permission ends during a request, the monitor
  responds with 403 and discards the pending change. Granting permission
  again after withdrawal cannot restore old readings. The monitor asks
  browsers to discard replies.

### Fixed (2027-01-01 — deletions after a backup)

- Recovery drills now check the restored records against the current SQLite
  rights journal supplied with `--rights-journal`. An older backup that
  still contains an erased account can no longer pass on the strength of
  its own empty deletion list. Missing evidence fails the drill.
- PostgreSQL recovery now passes the database name and connection options
  separately to the native clients. It refuses inherited libpq defaults and
  multiple endpoints so the check and restore use the same server. The drill
  checks for existing tables before restoring an archive in a single transaction.

### Fixed (2027-01-01 — effectiveness scores)

- Pausing biometric processing or letting permission expire hides saved
  baselines, session scores and statistics. A calculation interrupted by
  that change keeps the previous score and its place in the history.
  Withdrawing permission clears the account's records. The definitions
  of metrics, levels and goals stay available.

### Fixed (2027-01-01 — Polar trials)

- Polar trials now include the chosen plan’s listening time and offline
  access until the trial ends. Members with a separate access grant keep
  that access afterwards.

## [0.5.4] — 2027-01-01

The sleep gate for slow-wave cues is part of the engine itself, samples that a sensor marks as invalid no longer
reach a score, and messages, notifications and exports hold only finite numbers. The built-in dashboard shows
names and records exactly as they are stored, and its logout ends the session.

### Before you upgrade

- Add --ws-max-size 8388608 to the start command in the unit of an existing host, then reload systemd before the
  service starts again. Without it the server still reads messages of up to 16 MiB.
- Logout in the built-in dashboard of an earlier version left the browser signed in. Sign in and out again there, or
  sign out all devices on the security page of the web application.
- A native host of the closed-loop engine that configures no sleep gate gets the default. Slow-wave cues require at
  least 60 s of sustained N2/N3-like activity.
- RustEVSScorer refuses a scoring window of more than 131,072 samples.
- A research export as JSON or CSV, also the CSV for spreadsheets, stops with an error when a selected record holds a
  number that is not finite.
- This release adds no Alembic revision. The store of weekly listening places adds two columns by itself when it is
  first opened. Install the server and the website together.

### Fixed (2027-01-01 — sensor and audio limits)

- The Atlas explains that the breathing calculation offers a suggested
  pace limit from a supplied reading. Capnograph integration is planned.
  The calculation cannot prevent hyperventilation or control a device.
  Its explanation now preserves the reading, threshold and returned pace
  limit even when those values are close together.
- The evidence page and the Atlas describe when the web app can play
  slow-wave cues and what stops them. All nine translations of the
  evidence page include the same signal and timing limits.
- The slow-wave demonstration distinguishes total sensor-to-ear latency
  from the acoustic loopback check. It shows how far apart the two pulses
  are. The simulator labels its quality threshold and phase estimate as
  examples and explains when Bluetooth audio is refused.

### Fixed (2027-01-01 — Default sleep gate of the native engine)

- The closed-loop engine plays slow-wave sleep cues only behind a sleep gate. A
  host that configures none gets the default: 60 s of sustained N2/N3 activity
  before the first cue and a 30 s pause at each sign of waking. Until now such
  a host got cues from the first slow wave. The web app has attached the gate
  itself since 0.5.3; this covers native hosts and direct users of the engine.
- A pause of more than 2 s in the EEG, also while another sensor goes on,
  unplugging the sensor or clearing a stop of the engine begins the 60 s entry
  again. A gate that was open before the interruption used to stay open.

### Fixed (2027-01-01 — Finite numbers in messages and research exports)

- The notification inbox and its live feed refuse non-finite numbers before
  storing a message. Older messages keep their fields and show `null` for
  each unreadable number.
- A non-finite reading in a selected JSON or CSV record stops the research
  export before the account spends a unit. This includes JSON inside a CSV
  cell and the CSV files offered for spreadsheets.
- A room refuses a non-text protocol or chat message without interrupting
  the next message. An old room with an unreadable protocol can start again.

### Fixed (2027-01-01 — Invalid samples in sessions)

- A listening session no longer scores EEG samples or beat intervals that the
  sensor marks as invalid, such as those of an optical sensor without skin
  contact. The values as sent stay in the `frame` of the reading.
- Samples marked as invalid no longer move the phase filters of their channel,
  so they cannot colour the readings of the valid samples after them.
- The combined EEG estimate names the right channels when a device sends other
  signals before its EEG.
- A channel that is released from the oscillator model stops driving it at once.
  Its last observation stayed active until the next session.

### Fixed (2027-01-01 — routes in the manuals)

- The configuration guides show how to set up the EVS scorer on an
  authenticated WebSocket. The first session uses a synthetic signal
  and explains which scorer holds a baseline and a session summary.
- Both manuals distinguish protocol session records from WAV generation
  and show how to retrieve one recorded outcome as a FHIR Observation.
  The examples use the signed-in account for history, goals, notifications
  and saved content.
- Integration tests compare the HTTP and WebSocket operations named in
  the two manuals with the mounted application and send the printed
  scoring messages through the EVS socket.

### Fixed (2027-01-01 — Window limit of the native EVS scorer)

- The native EVS scorer refuses a scoring window of more than 131,072 samples
  instead of reserving the memory for it. `EVSScorer` in Python has refused it
  since 0.5.3; `RustEVSScorer` now does so as well.

### Fixed (2027-01-01 — offline cross-references)

- The Sphinx reference now checks local copies of the Python, NumPy, FastAPI and
  SQLAlchemy inventories. A publisher outage no longer interrupts the build.
  Links in the reference still lead to the publishers' documentation.

### Changed (2027-01-01 — One invalid sensor channel)

- A sensor channel marked as invalid switches off only itself when the closed
  loop does not read it. Until now one such channel held the whole frame, and a
  lasting fault stopped the loop. The loop still stops for a channel that it
  reads, for a fault of the whole frame and when no valid channel is left.

### Fixed (2027-01-01 — dashboard text and charts)

- The built-in dashboard preserves angle brackets, quotation marks and
  ampersands in conversation history, study titles, agreements and other
  records. The Knowledge Atlas now searches the contents of templates.
  You can open a result with the keyboard and clear it from the search box.
- The certification panel shows the status and sources supplied by the
  service. It no longer invents a budget, time estimate or checklist
  status. Analytics shows the direction and sample count of a trend.
- WebXR lists the available environments and distinguishes the saved
  session from the local visual choice. The integration directory shows
  the key identifier when available.
- In the SCPN phase ring, select a layer with a tap or the arrow keys
  to read its angle in degrees and radians. Selection follows live
  updates. The chart clears on reset. The panel explains when a
  plan is required or the native engine is unavailable.
- Without the native extension, a classic `init` on `/ws/scpn`
  now returns `scpn_engine_unavailable` and keeps the connection
  open for other commands. The tutorial shows how to read both
  frames of a step and the final sound settings of a run.

### Fixed (2027-01-01 — Weekly place of a fetched recording)

- A Free account gets the weekly place of a session back only when the session
  did not start. Until now the whole recording could be fetched first and the
  place still be given back. From half of the audio on, the place is used; a
  session that fails to start earlier gives it back as before.

### Fixed (2027-01-01 — dashboard sign-out)

- Logout now asks the server to end the browser session and clears
  the built-in dashboard's sign-in fields and profile details. If the
  server cannot confirm sign-out, the dashboard warns that the session
  may still be active and offers a retry.

### Changed (2027-01-01 — Largest message of a socket)

- The server closes a WebSocket connection with code 1009 on a message of more
  than 8 MiB instead of reading up to 16 MiB. `/ws/cymatics` promises 8 MiB for a
  recorded signal; other sockets may accept less. A host that runs the service
  already adds `--ws-max-size 8388608` to the start command in its unit before the
  next release.

## [0.5.3] — 2026-12-31

Every request costs the server less, live channels and several requests have upper limits where they had
none, and a local model loads only with its digest. Slow-wave cues in the browser now wait for measured deep
sleep; that repair is in the web application 0.5.3.

### Before you upgrade

- A server with FLUCTARA_GENERATIVE_MODEL_PATH or FLUCTARA_ARCANE_MODEL needs the SHA-256 of the file in
  FLUCTARA_GENERATIVE_MODEL_SHA256 or FLUCTARA_ARCANE_MODEL_SHA256. Without it the model does not load.
- The EVS socket and EVSScorer take a window of 0.5–30 s, an interval of 100–60,000 ms and a threshold of
  1–10,000 µV. A client that asked for more gets an error that names the field.
- Rendered streams take at most 8 GiB on the disk. FLUCTARA_STREAM_CACHE_MAX_BYTES sets another size.
- An admin of a tenant no longer deletes it or makes somebody an owner, and nobody sets its plan by PATCH.
- No migration runs. Install the server and the website together.
- A JPL file that is named in the settings and missing is logged as an error. The optional setting
  FLUCTARA_SKYFIELD_EPHEMERIS_SHA256 lets only the file with that digest serve.
- Code that calls dispatch() of a request layer calls the layer as an ASGI application instead.

### Changed (2026-12-31 — coherence auditor of the validation extra)

- The extra `validation` asks for scpn-phase-orchestrator 2 and works on
  Python 3.14. The checks on Python 3.14 run against the released package;
  they left its two tests out before. It has no release for Python 3.15 yet.

### Fixed (2026-12-31 — Limits of the EVS socket)

- `/ws/evs` checks every number of a frame and answers one outside its range with
  an error that names the field. It ended the connection, or took the number.
- The scoring window is 0.5–30 s, the interval 100–60 000 ms and the artefact
  threshold 1–10 000 µV, also for `EVSScorer` in Python. A frame carries at most
  65,536 voltages and a baseline 600 s of signal.
- The scoring runs in a thread, so other connections do not wait for it. The
  sockets count towards the 20 sensor sockets of an account.

### Fixed (2026-12-31 — Size of a federated release)

- `POST /api/v1/federated/aggregate` takes at most 1,000 updates that name at
  most 1,000 different parameters together. More is refused with 422.

### Fixed (2026-12-31 — First read of a new worker thread)

- The account, second-factor and email verification stores check their database
  once instead of in every new worker thread. A request no longer waits for
  another write, or fails with "database is locked", only because its thread is new.

### Fixed (2026-12-31 — JPL file for the sky)

- DE430, DE440 and DE441 serve the positions of the sky too. They leave out the
  centre of Mars, and the server went back to its approximate model with only a
  line in the log. The barycentre of Mars, a few centimetres away, stands in.
- A file that is named and missing is an error now. The setting
  `FLUCTARA_SKYFIELD_EPHEMERIS_SHA256` lets only the file with that digest serve.
  `GET /api/v1/cgp/realtime/status` answers `kernel_state`: `in_use`, `absent`
  or `unusable`.

### Fixed (2026-12-31 — Length of a command)

- Ten sockets answer a command longer than 2,097,152 characters with an error and
  stay open. The longest one they need, 65,536 EEG voltages, takes about 1.5
  million.

### Fixed (2026-12-31 — Mail provider lock)

- Mail provider teardown, shutdown cleanup, and transport creation now share the
  module lock with store and service lookups, and unbind cached handles before
  closing SQLite connections.

### Removed (2026-12-31 — No rule makes playback louder)

- The closed loop no longer lists the default rule `no_response_boost`. It was to
  raise the amplitude when a session had little effect. It read a value that no
  signature carries, so it never fired. No default rule changes the amplitude.

### Fixed (2026-12-31 — Length of three lists)

- A request of the breath pacer carries at most 4,096 beat intervals and a
  resonance test at most 32 breathing rates. The somatic mapping takes at most
  1,024 frequencies. Longer lists are answered with 422.

### Fixed (2026-12-31 — Privacy texts name every recipient)

- The privacy policy names WebHouse, s.r.o., which carries our email, and Polar
  Software, Inc., which sells the memberships and programmes. It says that a
  purchase without an account sends the buyer's email address to the seller.
- The record of processing activities and the data flow no longer name Stripe and
  Google fonts, which are not in use.

### Fixed (2026-12-31 — Readings without a frame)

- The `data` of a session tick and of `ingest` on `/ws/closedloop` holds at most
  256 channels of each kind, 65,536 samples of a channel, 4,096 heart intervals
  and 4,096 glucose readings. More, or a reading that is no finite number, is
  refused with the name of the field, and the socket stays open. A frame had
  such limits already.

### Added (2026-12-31 — Repository domain descriptor)

- Added `repository-domain.json` and its closed JSON Schema declaring the
  Fluctara server and engine boundary, all 71 wire schema files, Python and
  Rust language floors, and the biometric third-party sharing boundary.

### Changed (2026-12-31 — Lighter request layers)

- Eight layers around every request (trace, request id, access log, sign-in, daily
  quota, input check, security headers and the optional tracing) pass it on
  directly. Each of them opened a task and a message queue for every request
  before. Answers, headers and log lines are the same.

### Changed (2026-12-31 — Rust 1.101.0)

- CI, both containers and the WebAssembly engines use Rust 1.101.0. The two
  engines were built twice with the same bytes and are slightly smaller. Their
  JavaScript interface has not changed.

### Fixed (2026-12-31 — Isolated SCPN solver loading)

- Loading an external SCPN solver now runs under a lock across the temporary
  import and restores `sys.path` and `sys.modules` on both success and failure,
  preventing concurrent cross-talk and persistent path pollution.

### Fixed (2026-12-31 — Steps of one solver call)

- `POST /api/v1/scpn/step` and the `step` action of `/ws/scpn` refuse more than
  100,000 steps for every solver, as the manual says. Only the compiled Kuramoto
  solver did. Without the compiled engine a call takes at most 10,000 steps.

### Fixed (2026-12-31 — Number of simulated devices)

- An account runs at most 8 simulated devices over REST and 8 over its sockets.
  One more is refused until another one is disconnected. The simulated pulse is
  at most 300 beats a minute and the simulated EEG rhythm at most 128 Hz.

### Fixed (2026-12-31 — Size of the stream cache)

- The rendered files of `GET /api/v1/stream/audio` stay within 8 GiB together, or
  within `FLUCTARA_STREAM_CACHE_MAX_BYTES`. The files that nobody asked for
  longest make room. Before, only files older than an hour were deleted.

### Fixed (2026-12-31 — Rights of a tenant's owner)

- Only an owner of a tenant deletes it and gives, changes or removes the role
  `owner`. An admin could do all of it. The roles are `owner`, `admin` and
  `member`; another word is refused.
- `PATCH /api/v1/tenants/{tenant_id}` refuses a `plan`. No paid function reads
  the plan of a tenant.

### Fixed (2026-12-31 — Terra date span)

- Simulated Terra data routes (`/api/v2/terra/data/*`) accept an inclusive date
  range of at most 90 days, matching the neighbouring wearable routes, and
  answer 400 for a longer span.

### Fixed (2026-12-31 — Verified ONNX model loading)

- Both `GenerativeEngine` and `ArcaneSapienceEngine` now load ONNX models
  exclusively through `fluctara_onnx::load_verified_session`, verifying
  bounded file size, constant-time SHA-256 digest, and protobuf wire structure
  in memory before constructing a single-threaded session.
- Added `FLUCTARA_GENERATIVE_MODEL_SHA256` and `FLUCTARA_ARCANE_MODEL_SHA256`
  server settings; missing or mismatched digests fail closed without loading
  weights.
- Workspace Clippy policy now denies `SessionBuilder::commit_from_file`.

## [0.5.2] — 2026-12-31

A security release. Sign-up and sign-in with a passkey refuse CBOR that refers to its own parts
(GHSA-99m7-8jhv-5j97), and what an account can keep in the memory of the server has a limit. The buttons
of the built-in dashboard work again. The website is available in nine more languages; its safety and
consent texts stay in English until a person has reviewed the translations.

### Before you upgrade

- Update a server that can be reached from the internet now. Before 0.5.2 a passkey answer of a few
  hundred bytes can hold up the whole server.
- No migration runs. Install the server and the website together.
- The compatibility routes and sockets keep the last 16 records of a kind for an account and answer a
  record above 64 KiB with an error. The API reference lists the limit of each route.
- cbor2 6.4.0 is a direct dependency.

### Changed (2026-12-31 — compatibility records in server memory)

- The compatibility APIs now limit how many items one account can keep
  in a server process. Most histories keep the last 16 items per kind
  and release the oldest item and its dependent data first. A variable
  record over 64 KiB returns HTTP 422 without replacing earlier data.
  The API reference lists each route's limits and which totals survive.

### Fixed (2026-12-31 — safety information in language editions)

- Safety warnings, contraindications and consent requests stay in English
  until each translation has been reviewed separately. This also applies
  when the preview changes mode. The site marks these passages as English
  for screen readers. Changing the system motion preference while the
  warning is open refreshes the text and clears any previous selection.
  Private previews no longer request live statistics.

### Changed (2026-12-31 — newest releases)

- Move FastAPI to 0.170.8, boto3 and boto3-stubs to 1.45.11, wcwidth to 0.9.7
  and vulture to 2.17 (the last two run in checks only).

### Security (2026-12-31 — passkey answers)

- Sign-up and sign-in with a passkey refuse CBOR that refers to its own parts,
  as the advisory GHSA-99m7-8jhv-5j97 of cbor2 advises for data from outside.
  cbor2 is raised to 6.4.0 and declared as a dependency. Update a server that
  can be reached from the internet now.

### Added (2026-12-31 — website in nine more languages)

- The website is published in Czech, German, French, Italian, Japanese,
  Polish, Russian, Simplified Chinese and Slovak beside English. The English
  text decides when a translation differs. Native speakers have not reviewed
  the translations yet; corrections are welcome.

### Fixed (2026-12-30 — website language drafts)

- All nine language editions now include the device guides,
  programme descriptions and purchase terms. The 3D atlas opens in
  each edition and links back to the same language. The coherence
  slider announces its value in that language as it changes.

### Fixed (2026-12-30 — sessions of the compatibility sockets)

- An account keeps at most 16 sessions of each kind on `/ws/biometrics`,
  `/ws/adaptation` and `/ws/audio`, and at most 64 KiB in one of them. Before,
  every client ID and every setting stayed in memory until the server stopped.
- `data` and `params` that are no object are refused by name. The sockets
  reported an update although they had taken nothing from them.

### Fixed (2026-12-30 — built-in dashboard controls)

- Session, Audio Generator and other dashboard buttons now work under
  the site's existing page policy. You can use the keyboard to select a
  protocol, breathing pattern, device or suggestion.
- The session panel shows when it is connected and ready for a command.
  Breath Pacer follows the phases of the session you started. Saved
  blueprints reopen the selected stages.
- The dashboard now asks for confirmation before deleting a session.
  Mobile devices and notifications use the signed-in account.
- The voice demo asks before saving an empty history entry. It uses no
  audio and marks the six voice indicators as unavailable.
- Audio Generator waits for the WAV when the server queues a job.
  You can retry an interrupted download in the same tab. Playback starts
  when you choose Play. You can pause, seek, adjust volume and stop.
- On a narrow screen, open Panels to change sections. Labels now focus
  their fields and messages leave the controls underneath clickable.
- Notifications can watch a score and show an in-app alert. Operators can
  create a federated experiment from its panel.

### Fixed (2026-12-30 — programme descriptions)

- Programme pages now distinguish total listening time from the length
  of each phase. The afternoon session has the fastest beat, while the
  ten-minute session is the shortest. The home page explains how the
  audio sample is made. The visual guide distinguishes each profile's
  nominal frequency from the rate shown in the preview. The phase tables
  for Instant Calm and Pre-Performance Peak State explain centring and
  the return to balance.

### Added (2026-12-30 — optional session score estimate)

- Protocol recommendations can include an uncalibrated EVS estimate for
  a planned duration. This uses the caller's own scored sessions and
  requires both biometric and personalisation choices. The existing order
  and the response without a duration stay the same.

### Added (2026-12-30 — test order diagnostics)

- Run pytest with `-p tests.module_state` to see which test file left
  changes in Fluctara globals after teardown. The report lists names
  and keeps the original test result.

### Fixed (2026-12-30 — navigation in the language editions)

- The nine translated editions give longer menu labels a second row
  at tablet widths. Links within a page now scroll to the lower edge
  of the menu, even after a window resize.

### Fixed (2026-12-30 — translated headings and body map links)

- Long headings in the language editions now wrap within their columns,
  including Japanese and Simplified Chinese lines without spaces.
  The anatomical atlas keeps long structure names next to their icons
  without covering the neighbouring column.
- On narrow screens, long profile options and statistics labels stay
  within the page. The Czech, Polish, Russian and Slovak motion profiles
  show the full unit of the selected measure.
- On small screens the script name in the atlas validation instructions
  now wraps when the instructions are open, including in English.

## [0.5.1] — 2026-12-30

A release of repairs. One wrong frame no longer ends a socket, a second tab keeps its place in a group
session, and a tab that stops reading no longer holds up the notifications of the others. Somebody who
locks the sign-in of an account from outside can no longer keep its signed-in owner from protecting it.
The Sensory map and the Human Holonomic Atlas show the reference bodies more clearly, and each device has
a guide with its connection, account and terms. No device has been verified on hardware yet.

### Before you upgrade

- Update a server that can be reached from the internet soon. In 0.5.0 five wrong passwords from outside
  keep a signed-in owner from changing the email address, a passkey or the second factor.
- No migration runs. Install the server and the website together.
- A socket answers a frame that is no command with an error frame and stays open. A client that waited for
  the end of the connection has to read that frame.
- A session of the breath pacer lasts at most 60 minutes over its socket too, as it does over REST.
- The extra `billing` installs the client of Stripe. New checkouts through Stripe stay closed.
- The signatures of the release files come from the workflow `release-signatures.yml`. The contributing
  guide shows how to verify them.

### Fixed (2026-12-30 — BrainFlow sample times)

- Report backwards steps within a block and between successive blocks
  of the same preset, even if the final timestamp catches up.
- Keep signal samples when a timestamp is invalid. Omit the affected
  block's timing without disturbing the clock used by subsequent blocks.

### Added (2026-12-30 — Sensory device guides)

- Open a model name in the Sensory directory to check its connection,
  account requirements, terms, availability and regional limits against
  dated sources. The recording guide distinguishes local adapters, file
  replay and unsupported board IDs. All four guides work without scripts.

### Added (2026-12-30 — device access and local recording formats)

- The device catalogue now includes dated protocol, account and regional
  information with links to the sources. It distinguishes a local adapter from
  a reader for an existing BrainFlow file, including formats with no live
  device entry. Opening the catalogue does not scan for hardware or read files.

### Fixed (2026-12-30 — device connections)

- The built-in Devices panel now uses the selected model ID and checks for a
  discovered device before offering a physical connection. Look up file formats
  and account requirements separately. The panel reads the signed-in account’s
  connections, marks simulated readings and clears them on account changes.
- Wearables v2 points to Settings for supported account imports. Device
  connections distinguish plan limits from missing privacy choices.

### Fixed (2026-12-30 — manual links)

- The synthetic EEG and heart rate entries now open the published FLUCTARA
  manual and name the Device Integration section. The link stays valid
  when a new version of the manual replaces the previous one.

### Fixed (2026-12-30 — measure qualification evidence)

- Measure qualification now checks whether the cited evidence and corrections
  still support the decision. When support lapses, the next read or write
  records the suspension of the affected stage and its active dependants.
  A stage that reaches its own deadline still expires.
- Python callers can still use `unresolved_measure_adverse(evidence, stage)`.
  It checks corrections at the current UTC time. Pass `now` by keyword to
  check a past decision. A correction without a deadline does not expire.

### Fixed (2026-12-30 — device catalogue)

- The API and Sensory directory now distinguish the Movesense HR2 and Flash
  frame decoders from live browser pairing. Both models remain searchable,
  with links to the protocol and terms. The guide no longer recommends
  them for live feedback.

### Changed (2026-12-30 — newest releases of the dependencies)

- Move FastAPI to 0.170.6. It no longer repeats the values of a request parameter
  whose list type has a name of its own, and reads such a name in the return type
  of a stream.
- Move boto3-stubs to 1.45.10 and types-jsonschema to 4.26.0.20261230 (type
  check only).

### Fixed (2026-12-30 — notification storage)

- Direct notifications and alerts sent through REST or WebSocket now appear
  in the same database inbox without leaving a second copy in server memory.
  Withdrawing consent still removes messages that carry body readings.

### Fixed (2026-12-30 — navigation on phones)

- On a narrow screen, use **Panels** to open Devices and the other built-in
  panels. Escape closes the list. Turning the screen keeps the selected
  panel and its filters. A late server status response leaves the selection
  in place. The sidebar marks the current panel visually and by name
  for screen readers. Search announces how many devices and recording
  layouts match.

### Security (2026-12-30 — password proof of a signed-in account)

- Wrong passwords that a signed-in account gives before a sensitive change are
  counted apart from the sign-in. Somebody who locks the sign-in of an account
  from outside can no longer keep its owner, who is signed in, from changing
  the email address, the passkeys or the second factor.

### Fixed (2026-12-30 — qualification claim evidence)

- A qualification claim loses its active status when the last cited positive
  observation expires or an adverse result loses its correction. The claim
  and its audit trail now record the suspension together. A later observation
  must be part of a new decision before it can sustain the claim.

### Fixed (2026-12-30 — Sensory map)

- The Sensory map now measures the height of the reader’s font before
  placing device labels and status lines. Tall letters have room on
  narrower screens. Sensor positions stay fixed when the text moves.

### Fixed (2026-12-30 — sensory atlas controls)

- The sensory atlas now finds both body views in local language previews.
  Filtering the map, device catalogue or manufacturer directory keeps the
  counts in the selected language. The public site remains in English.

### Fixed (2026-12-30 — website translation drafts)

- Corrected mistranslated device names, recording lengths, consent text and
  safety warnings in the nine draft languages. Website tests now check the
  drafts for stray translation notes and changes to commands, routes and
  evidence identifiers. The public site remains in English.

### Fixed (2026-12-30 — frames of the sockets)

- A text that is no JSON, a binary frame or a list no longer ends a socket. The
  client receives an error frame, and what the socket holds for it stays: the
  seat in a group session, a running measurement, the subscription.
- The breath pacer names an unknown pattern, a wrong duration or a wrong test,
  and a group session a wrong visibility, room or name. Before, each of them
  ended the socket. A session of the pacer lasts at most 60 minutes, as over
  REST.
- A sample rate or a coherence input that no float can hold is refused by name.

### Changed (2026-12-30 — Stripe client)

- Move the Stripe client to 17.2.0 and its checkout call to the current
  interface. The new extra `billing` installs the client. New checkouts
  through Stripe stay closed until this provider is qualified.
- Report a checkout that Stripe refuses as an unavailable provider.

### Fixed (2026-12-30 — tracker documentation)

- The data flow, threat model and processing record now describe the five
  supported tracker connections. The privacy summary explains what happens
  to saved readings when you withdraw permission, disconnect or delete a
  reading.

### Fixed (2026-12-30 — sockets that wait)

- A tab that stops reading no longer keeps the notifications of an account from
  its other tabs, and a tab that opens or closes meanwhile no longer ends the
  delivery.
- The notification socket asks the database outside the event loop. A busy
  database holds up only the client that asked.
- The socket of the coherence steps does the same, and gives its database
  connection back before it answers. Steps from two tabs of one account still
  follow one after the other.

### Changed (2026-12-29 — anatomical reference views)

- The Sensory map shows distinct front and back relief. A colour key identifies
  each reference layer. The optional body outline keeps the peripheral nerves
  in context and switches off during depth inspection.
- The Human Holonomic Atlas shows both HuBMAP references at the same scale,
  with links to the source models. Pointing to a structure or focusing its name
  highlights it in each reference that contains it.

### Changed (2026-12-29 — benchmark records)

- The benchmark scripts no longer write the name of the computer into their records, and the two published records no longer carry it. No measured value changed.

### Fixed (2026-12-29 — Closed-loop observations)

- Keep EEG channel profiles, the stream membership log and admission
  decisions intact when Python callers edit returned data. Asking for
  zero or fewer admission receipts now returns an empty list.
- Exercise scoring, rule selection, sensor admission and EEG pooling
  with the production signal processors. Check strap recovery and
  disconnection with both the native and Python projectors.

### Fixed (2026-12-29 — first requests after a start)

- Requests that arrive together right after a start share one session store,
  one sign-in guard and one of every other object that the server creates at
  its first use. Before, each of them could create its own, and what the first
  one kept in memory was lost.

### Fixed (2026-12-29 — HEAD requests)

- An API route answers a HEAD request only when it declares HEAD. FastAPI 0.170 would run the GET function of every route for it, and a paid route would run without the plan check.

### Changed (2026-12-29 — newest releases of the dependencies)

- Move httpx2 and httpcore2 to 2.18.4 (test client and optional SCPN comparison).
- Move boto3 and botocore to 1.45.10.
- Move anyio to 4.17.0. A program that is started from a single path no longer
  goes through the shell; Fluctara starts none that way.
- Move FastAPI to 0.170.4. Its automatic answer to HEAD stays off for routes that do not declare it.
- Move maturin to 1.17.3 in the project, the deployment script and every lock.
- Move coverage to 7.18.1 and typeguard to 4.8.0 (tests only), python-debian
  to 1.2.0 (licence check only) and hadolint to 2.19.0 (Dockerfile check only).

### Changed (2026-12-29 — weekly dependency check for a Python prerelease)

- When a dependency has no wheel yet for the Python prerelease, the weekly
  dependency check ends with a warning that says "Not tested" and names the
  project. Every other failure still turns the run red.

### Fixed (2026-12-29 — qualification, membership and wearable tests)

- Qualification and experiment studio tests can still create drafts after the
  published example expires on 30 July 2027. A separate check confirms that
  an expired request leaves the claim ID available.
- The membership check compares two current plans over HTTP in both orders
  and checks that paid access ends after the renewal grace period.
- The wearable compatibility check compares the same day's readings when
  midnight falls between the two interfaces.

### Changed (2026-12-29 — Cross-worker delivery checks)

- Verify that an alert reaches the signed-in user once and that a room
  message reaches the host through the room's Redis channel.
- Check that the same group connection receives messages before and after
  Redis restarts, including one from a newly started worker.

### Changed (2026-12-29 — release files)

- The GitHub release of 0.5.0 carries the packages with their signatures and build provenance. The provenance page, the threat model and the OSPS Baseline record say so.

### Changed (2026-12-29 — release provenance)

- The job that attests a release does only that. It takes the compared files, checks their digests and writes the provenance. The Sigstore signatures moved to the separate workflow `release-signatures.yml`, which has no permission to attest. A verification of the signatures names that workflow; the guide says which name the releases up to 0.5.0 carry.

### Changed (2026-12-29 — supported platforms)

- The installation guide names the supported platforms: Linux with glibc 2.39 or newer on x86-64 and ARM64, with CPython 3.14, free-threaded 3.14 and 3.15. It also says that no other system is tested. A test compares the list with the wheels of the release build.

### Fixed (2026-12-29 — WebSocket delivery)

- Keep the new group connection subscribed when an older tab for the
  same account closes on that worker. Other members no longer see a
  false departure.
- Keep a tab in its room when an older tab of the same account moves to
  another room at the same moment.
- Repeated or concurrent starts of one Redis backplane now share a
  single reader. One stop releases its subscriptions, including after
  recovery from an outage.
- Check room membership, private scores, feelings and synchrony on
  authenticated sockets across a real Redis relay.

## [0.5.0] — 2026-12-28

A release about memberships, purchases and measuring devices. One table decides which tools belong to a
plan, and the server checks it. A consumer can withdraw from a contract on the website, and the terms of
sale list every reason for a refund. Accounts of Google Health, Oura, WHOOP, Withings and Polar can be
linked where the operator has registered the application. More EEG, EMG and ECG devices have a local
adapter; none of them has been verified on a physical device yet. A recording of BrainFlow can be played
back, and a stream of the Lab Streaming Layer keeps the order and the units of its channels.

### Before you upgrade

- This release closes a gap in the limit of sign-in attempts, which earlier versions have. A server that can
  be reached from the internet should be updated soon.
- Three migrations run: `c8d9e0f1a2b3` adds the time of the first download, `d9e0f1a2b3c4` the statements of
  withdrawal, and `e0f1a2b3c4d5` lets a server on PostgreSQL store the order of payment messages.
- Install the server and the website together. The purchase form sends a new version of the contract, which
  an older server refuses, and the footer links to the withdrawal form of this server.
- Tools of a plan answer 402 with `membership_required`, and a fourth device on Premium with
  `device_limit_reached`. Sockets send the same reason in a frame. Until now some of these tools were open
  on every plan.
- The membership webhook at Polar has to receive `order.refunded` and `subscription.uncanceled`.
  `POLAR_ACCESS_TOKEN` needs the scopes `checkouts:write`, `customers:read`, `customer_sessions:write` and
  `subscriptions:write`.
- The sleep journal needs the biometric choice. The upgrade deletes nothing: older sleep records, dreams and
  morning reports of an account without that choice stay hidden until it is given, and the personal export
  still contains them. A refusal or a withdrawal deletes them.
- The address in `FLUCTARA_MAIL_SUPPORT` receives every statement of withdrawal. Somebody has to read it.
- Behind a proxy, start the service with `--timeout-keep-alive 130`. An existing unit file is not changed by
  the update.
- `FLUCTARA_MOVE_PYTHON=1` moves the host to CPython 3.14.11, which closes vulnerabilities.
- Local connections of an EmotiBit are refused until BrainFlow limits the size of its packets. Sign-in and
  data of the Fitbit Web API have ended, because Google has retired it.
- Eight public Python names of the membership code are gone, among them `API_GATES` and `expert_mode`.
  `tools/python_api_removals.toml` names each with its reason. `MFAAttemptGuard.record_failure` is gone too;
  `claim` takes its place.

### Security (2026-12-28 — denial of service in a package that builds the manual)

- The manual is built with pymdown-extensions 14.1. It repairs three published
  flaws that let crafted Markdown stop the build. The server and the published
  pages do not contain the package.

### Fixed (2026-12-28 — Bluetooth LE discovery and connection ownership)

- Read signal strength and missing device names from Bluetooth LE
  advertisements. Apply the requested service UUID alongside the name
  filter and support snapshots from a running Bleak scanner. Accept the
  service numbers used by the existing Bluetooth profiles.
- Keep one active client per transport. Reject a concurrent connection
  and release the link if setup fails or is cancelled during service discovery.

### Fixed (2026-12-28 — Session telemetry and recorded conditions)

- Protect stored session events from edits to tick results and history
  reads. Discard events and scores that arrive after their session ends,
  including when another session has already started.
- Keep the conditions recorded at the start intact through completion.
  Python sessions can also use a recorded space-weather observation.

### Fixed (2026-12-28 — Sleep journal consent)

- Require biometric consent for sleep records, dreams and morning recall reports. Declining or
  withdrawing consent clears these reports and preserves clock preferences and learning plans.

### Fixed (2026-12-28 — Official BIDS validator reports)

- Reject an official BIDS validation run with an unreadable issue list or a failed command that reports no errors. Keep the reported errors when the validator explains the failure. Invalid command arguments now appear in the validation report.
- Review saved validator output with its exit status and set separate waiting limits for the version query and dataset check. The defaults remain 15 and 60 seconds.

### Fixed (2026-12-28 — Interrupted Bluetooth connections)

- Ask the Bluetooth LE client to disconnect if setup fails or is cancelled.
  The link may already be open while the client is still discovering services.

### Fixed (2026-12-28 — BLE decimal sensor words)

- Decode signed mantissas and exponents correctly when BLE SIG and
  Cosinuss readings come from unsigned integer arrays. Both decoders
  reject booleans and non-integer inputs with their profile errors.

### Fixed (2026-12-28 — Clinical audio render checks)

- When a clinical audio request returns HTTP 202, the route tests follow
  the original operation. They check the downloaded WAV against the
  recorded checksum and the expected audio format.

### Fixed (2026-12-28 — Adapter conformance evidence)

- Keep captured replay data independent of the adapter's buffers. Check
  the collection limits during capture and revalidate the full suite
  before replay so an invalid edit cannot produce a passing receipt.

### Fixed (2026-12-28 — LSL marker events)

- Reject empty channel lists during direct marker conversion. A single
  empty string still produces a text marker labelled `empty`.
- Convert saved LSL marker streams with `LslMarkerEventFactory` using
  the recorded metadata, arrival times and clock measurements.

### Fixed (2026-12-28 — Session scores and visual synchronisation)

- Retain the scorer's grade, mean and peak when a session ends. Completed
  and aborted sessions previously recorded grade F and zero scores even
  after verified windows. Visual synchronisation now follows the scored
  target frequency.

### Fixed (2026-12-27 — Sensory figure orientation)

- Turning the illustrated figure now keeps the arm, hand and head markers
  on the same anatomical side as the 3D references. Front and back views
  also keep the same primary ear and hand. Each feedback path follows the
  updated marker positions in all three body shapes and frame widths.

### Changed (2026-12-27 — Atlas synchronisation)

- The atlas synchroniser prepares the standalone pages before copying layers
  into Devices. If a source layer is missing, existing pages and model files
  stay intact until the source is restored.

### Fixed (2026-12-27 — Selecting sites in the 3D feedback view)

- Select a sensor or output by tapping its name beside the 3D body.
  The camera and cut stay in place when the selection changes.

### Changed (2026-12-27 — 3D volume preparation)

- Skip empty space when smoothing the skin and reuse distances within each
  cross section. The viewer prepares the same skin, airway, circulation
  and nerve layers with smaller temporary buffers.
  The atlas sync command also checks the density file in Devices.

### Fixed (2026-12-27 — Sensory figure layout)

- The Sensory map keeps the three steps of a feedback loop together.
  The figure fits below the controls on phones and laptops. Site names
  remain readable when a different pathway is selected.

### Fixed (2026-12-27 — Reference links in the 3D view)

- Following an organ link and comparing the female and male references
  now reuses the meshes in the open view. Returning to the 2D atlas
  releases both models.

### Fixed (2026-12-27 — Sensor placement in the 3D view)

- Replacing or rejecting a calibration file lets the viewer release
  unused coordinates while the reference skin stays open. The site and
  the Devices view now share the same calculations for sensor placement
  and depth.
- Opening two structures in the same reference now shares the work
  of loading their meshes. A late result cannot restore a closed view.

### Fixed (2026-12-28 — LSL marker samples)

- Keep receiving LSL markers after an invalid numeric sample. The inlet
  counts rejected samples separately. Valid events keep their original
  timestamps and receive consecutive sequence numbers.

### Changed (2026-12-28 — constraint types of request models)

- The server uses annotated-types 0.9.0, which Pydantic reads the limits of
  request fields from. Accepted and refused values stay the same.

### Fixed (2026-12-28 — First requests after a start)

- Open the membership database once when several requests arrive right
  after a start. Some of them could fail with a server error before.

### Fixed (2026-12-27 — BIDS event tables)

- Report unreadable behavioural event tables and HED sidecars while
  continuing to validate other recordings and annotations.
- Check event timing and HED annotations in a single pass through each
  EEG or behavioural event table. Keep the independent privacy scan.

### Fixed (2026-12-27 — EEG dataset validation)

- Report unreadable EEG telemetry during the BIDS privacy scan and keep
  checking the other files. An incomplete scan blocks publication.
- Check Parquet columns in batches so the scan can find participant
  identifiers containing non-ASCII text, quotes and backslashes without
  converting the entire dataset to a second copy in JSON.

### Changed (2026-12-27 — BrainFlow channel selection)

- BrainFlow selects the rows with verified units separately from
  building the channel list. Changing electrode labels preserves
  channel order, units and warnings for missing readings.
  The supported boards and recording formats stay the same.

### Fixed (2026-12-27 — BrainFlow installation guidance)

- Device logs now show the source installation command if the BrainFlow
  package or its native library is missing. Bench tools also give this
  advice when they cannot read the installed version. Public REST and
  WebSocket errors stay the same.

### Fixed (2026-12-27 — Calibration reference profiles)

- The calibration guide now distinguishes the 60 positions in the
  three reference profiles from the 57 in earlier files. It shows
  which profile to open for each skin and how to check older files.

### Fixed (2026-12-27 — Device benchmark input length)

- Count the original capture bytes in the device benchmark receipt.
  Files with CRLF line endings now report their full length.

### Changed (2026-12-27 — Device cloud clients)

- Terra and the device OAuth clients now share one check for the
  optional HTTP library. You can still load the clients without
  installing it. A network request reports the missing library
  before sending data or renewing a token.

### Fixed (2026-12-27 — Device disconnection)

- Release live sensor projections, EEG windows and EVS scoring when the
  last contributing device disconnects or its account withdraws consent.
  This includes recording presets and frames from local bridges.
- Keep a shared stream active for its remaining sources. A refused frame
  cannot keep the stream alive. Changing coordinators retires the previous
  coordinator's projections.

### Fixed (2026-12-27 — Device listeners)

- Stop pending samples from reaching a device listener after removal,
  even when the same queue subscribes again.
- Keep other listeners running when a queue closes. Mark discarded
  samples as complete so a consumer can finish waiting for its queue.

### Fixed (2026-12-27 — Local adapter subscriptions)

- Closing an EmotiBit, Spire, Mendi or Emotiv session releases its subscriber.
  Reopening leaves delivery stopped until a listener registers again.

### Fixed (2026-12-27 — BrainFlow connection refusals)

- Report an unknown BrainFlow version when the driver loads without its
  package metadata. REST, WebSocket and the recording inventory explain
  why the board stays closed until its release can be verified.

### Fixed (2026-12-27 — EEG recording validation)

- Reject non-finite event times, missing trial types and invalid EEG
  sampling frequencies during BIDS validation. Simultaneous events and
  zero durations remain valid.
- Return validation errors for malformed EEG sidecars and unreadable
  participant, channel and event tables. Continue inspecting other files.

### Changed (2026-12-27 — Research export responsibilities)

- Separate account consent, de-identification, variable definitions and
  archive writing. The existing Python imports and HTTP routes still work.
  JSON and CSV dictionaries in the same archive now use a single selection.

### Fixed (2026-12-27 — Research export dictionaries)

- Keep edits to a Python data dictionary local to the caller. A later
  export for any account retains the original variable descriptions in
  both the JSON and CSV files.

### Fixed (2026-12-27 — Research export measurements)

- Keep declared numeric measurements and boolean flags in research
  exports at the `full` level. EEG voltage and sampling rate now reach
  BrainVision recordings intact. Dates still move to the first day of
  the month.

### Fixed (2026-12-27 — Sensor fusion rounding)

- Add weights in input order and round exact half steps away from zero
  in Python sensor fusion. This matches the native engine for the fused
  value, confidence and device agreement.

### Fixed (2026-12-27 — Offline HRV replay)

- Accept 20 detected beats (19 intervals) and report the correct number of
  beats for shorter recordings. A non-finite reading now always fails the
  range check.

### Fixed (2026-12-27 — LSL profile acquisition)

- Live LSL acquisition now rejects a recording window if unit conversion
  produces an infinite value or a corrected timestamp is not finite.
  The error identifies the affected channel or the timestamp.

### Fixed (2026-12-27 — LSL bench recording)

- Ending an LSL recording during a write now keeps the packet and its
  frame digest together. The last packet can be replayed and verified
  even if the operator stops recording during that write. Frames that
  finish after disconnection stay out of the recording.

### Changed (2026-12-27 — LSL channel units)

- The LSL reader handles channel selection and unit conversion separately.
  Mixed streams keep their channel order and scale factors. When a unit
  belongs to another physical dimension, the reader keeps the raw values
  and adds a warning to the affected channel.

### Fixed (2026-12-27 — LSL clock bounds)

- LSL signals and markers keep arriving when a source timestamp overflows
  during clock correction. The affected frame uses the host receive time
  and carries a warning. The next valid timestamp resumes clock correction.

### Fixed (2026-12-27 — LSL subscriptions)

- Stopping or replacing a signal receiver inside the raw LSL callback
  now cancels delivery of that frame. A marker receiver that stops at
  the first event also drops the rest of that batch. A new receiver
  starts with the next batch.

### Fixed (2026-12-27 — LSL source discovery)

- Open an LSL signal or marker stream as soon as its type and optional
  name match. Previously the search always took the full timeout.
- Reject a non-positive or non-finite timeout before starting a search.
- Keep synthetic LSL recordings on their own outlet. Check the target
  and runtime before advertising it and stop publishing when recording ends.

### Fixed (2026-12-27 — LSL electrode positions)

- The live LSL adapter now converts electrode positions from metres and
  centimetres to millimetres, as the profile reader does. If a position
  uses an unknown unit or exceeds the numeric range, the adapter omits
  that position and keeps the signal and its units.

### Fixed (2026-12-27 — LSL inlet clock measurements)

- Signal and marker inlets now use the same clock measurement. A jump too
  large to record clears the previous estimate. Frames use the receive time
  until the next valid measurement restores the source clock.

### Fixed (2026-12-27 — LSL paired publication)

- LSL checks both halves of a snapshot before sending either. A rejected
  metric can no longer leave an unmatched stimulus on the other stream.
  Samples outside the declared float32 range and boolean codes are refused.
- Account-scoped outlets require both an owner and a current biometric
  consent check. A refusal closes both streams. A new grant requires an
  explicit reopen. Local sessions without an account can omit both settings.

### Changed (2026-12-27 — LSL profile reader)

- The LSL profile reader now recognises repeated channel tags without
  parsing each name again. Headers with attributes or other spellings
  follow the same rules for units, positions and nesting.

### Fixed (2026-12-27 — LSL research profiles)

- LSL profile mapping now rejects electrode coordinates that exceed the
  numeric range after conversion to millimetres. The API returns an error
  before it can include an infinite coordinate in the response.

### Fixed (2026-12-27 — LSL channel identifiers)

- LSL recordings now retain channels when a repeated label would generate
  an identifier already supplied by the device. Channel order and labels
  stay intact through recording and replay.

### Fixed (2026-12-27 — payment messages that never finished)

- A partial refund that failed five times could never be finished, because the
  provider shows such an order as paid. It is now recorded, and the access stays.
- When the provider cannot be asked about an order, its stored, signed message
  is applied. Until now an outage of the provider held it up.
- A message that waits for its next attempt no longer takes the place of a due
  one in the limit of the recovery, and `examined` no longer counts it.

### Fixed (2026-12-27 — orders in several server processes)

- Payment messages, claims, revocations and download grants of one order take
  turns, also between server processes that share the database. A refund that
  arrives in one process while another one applies its payment ends the access at
  once. Until now it could wait for an operator while the access stayed.
- A download that may be used once is given out once, also when two server
  processes are asked for it at the same time.

### Fixed (2026-12-27 — overtaken membership answers)

- When the payment provider says that an account has no membership, a slower
  answer to an earlier question no longer brings the old one back. Until now it
  could be used for a minute, and during an outage of the provider until the end
  of the paid period.

### Fixed (2026-12-27 — payments on PostgreSQL)

- A server on PostgreSQL could not store any payment, because the column for the
  order of the messages was too narrow. The migration `e0f1a2b3c4d5` widens it.
  Servers on SQLite were not affected.

### Fixed (2026-12-27 — a plan renewed between two readings)

- The biofeedback loop no longer ends when readings paused, the membership was
  renewed meanwhile and the last answer about the plan was from before. The
  server now asks once more before it ends the loop.

### Fixed (2026-12-27 — recovery beside other deliveries)

- The recovery of provider messages leaves an entry alone that another delivery
  has finished in the meantime. Until now it could mark a finished refund or
  payment as failed again.
- A refund that the database refuses to write down is no longer counted as a
  failure of its payment, and it does not stop the recovery of other entries.

### Added (2026-12-27 — recovery without an operator)

- The server finishes stored messages of the payment provider by itself: once a
  minute (`FLUCTARA_COMMERCE_RECOVERY_SECONDS`), up to 20 due messages in a
  round. Until now a payment or a refund that failed when it arrived waited for
  an operator. Of several server processes, one does the round.
- A message that failed five times is tried again after pauses that grow to one
  day, up to 100 times. The operator's recovery still takes it at once.
- `GET /ready` reports `workers` as `unavailable` while these rounds cannot
  reach the database.

### Fixed (2026-12-27 — refund of the monthly order)

- A member who changed from monthly to yearly payment within five minutes no
  longer loses the paid year when the monthly order is refunded in full.

### Fixed (2026-12-27 — Sensor projector settings)

- The Python sensor projector now recognises the same mode names
  as the Rust engine. Both `ibi` and `IBI` now calculate phase
  from the intervals between heartbeats. Both projectors reject
  fractional channel numbers and observation indices.

### Changed (2026-12-27 — Sensor socket checks)

- Tests now keep an EEG stream open while a second account
  encounters an incomplete engine installation. Both the device and
  closed-loop sockets must report the error, stay connected and leave the
  first account's projector unchanged.
  A separate check confirms that both sockets stop showing the
  previous session's readings when the account changes sessions.

### Added (2026-12-27 — number of sensor sockets)

- An account may hold 20 sockets of `/ws/devices` and `/ws/closedloop` open at
  a time. One more receives an error frame with the code
  `socket_limit_reached` and closes with 1013.

### Changed (2026-12-27 — Sensor stream admission)

- The Python projector now handles sampling rates and stream limits
  separately from phase calculations. The limit remains 64 active
  streams. Disconnecting one sensor makes room for another.

### Fixed (2026-12-27 — limit on sensor stream names)

- `/ws/devices` and `/ws/closedloop` answer the 129th name of a sensor stream
  with an error frame and stay open. The connection used to end there, and
  with it the devices that it held.

### Fixed (2026-12-27 — Breath Pacer inputs)

- The Sensory map now traces both the respiration belt and acoustic
  detector. Choose an input on the diagram to follow a single pacing cue
  across the diagram and 3D view. Both paths remain visible when motion
  is reduced.

### Fixed (2026-12-27 — Sensory device cards)

- Device cards distinguish receipt, record publication and verification.
  They link to available records and show missing measurements separately
  from zero. The offline laboratory schema checks each stage against its
  bench status.

### Added (2026-12-27 — Sensory body map schemas)

- The public Sensory export has a JSON Schema for the complete map and
  separate schemas for its anatomical layers, detail plates, feedback
  routes and laboratory. The accompanying guide covers offline validation.

### Fixed (2026-12-27 — Hardware qualification evidence)

- The Sensory device guide and laboratory now use the same qualification
  criteria. Hardware qualification requires a signed-off record, a usable
  link and an evidence digest. Published measurements must match the record
  and meet the limits shown for the device category.

### Fixed (2026-12-27 — Sensory feedback routes)

- The Sensory export now rejects missing or reversed endpoints, duplicate
  loops and mismatched controller settings. The simulator and rig builder
  must agree on each route, including secondary sites and required checks.

### Fixed (2026-12-27 — Sensory rig plans)

- The Sensory configurator now offers a local microphone or a belt for
  Breath Pacer. It names missing components, checks both RSA outputs
  and keeps the session screen separate from the equipment preview.
  It also shows when the selection reaches six components.

### Fixed (2026-12-27 — a session ends the loop that it started)

- Aborting a guided session stops the closed loop that the session started. The
  loop used to go on, and `/api/v1/closedloop/status` said that it was running.
- The cooldown and the abort of a session leave a closed loop alone that was
  started on its own while the session ran.
- A reading that is still being scored when a session is aborted no longer
  brings the session back.

### Fixed (2026-12-27 — a slow device connection holds back only itself)

- A command of `/ws/devices` or `/ws/closedloop` that waits for a device or for
  the payment provider no longer holds back the sensors of other accounts.
  Calls that may wait long have 32 threads of their own.
- The plan check of the paid routes, the paid sockets and the history lists
  waits in the same threads, eight questions of one account at a time.
- A connected device takes no server thread while its next sample is awaited.
- Closing a socket disconnects its devices beside the other connections. The
  whole server used to stand still until each device had stopped.

### Fixed (2026-12-27 — Apple Watch averages)

- Keep session and daily heart rate and RR averages finite when summing
  large readings overflows. Preserve small remainders when readings of
  opposite signs cancel.

### Fixed (2026-12-27 — Wearable subscriptions)

- Stopping a Bluetooth heart rate stream inside a callback no longer
  raises an error on the next beat. A new subscriber receives only
  new packets, even when it uses the same callback. This also keeps
  an Apple Watch sample with the subscription that received it.

### Fixed (2026-12-26 — BrainFlow import checks)

- Verify that a failed board import prevents connections, bench sessions
  and replay even when the installed package still reports the audited
  version. Check that no hardware profile offers a recording preset.

### Added (2026-12-26 — Muse S Athena recording presets)

- Replay Athena motion alongside the four fixed EEG sites and battery
  charge. Keep auxiliary voltages and raw optical counts separate, warn
  about possible padding and exclude those rows from automatic phase
  projection in both engines.

### Added (2026-12-26 — BioListener recordings)

- Read both BioListener presets offline. Frames distinguish sensor temperature
  from skin temperature and flag the initial missing battery voltage.

### Fixed (2026-12-26 — BrainFlow stream lifecycle checks)

- Check that a competing stream causes a native start error, the bench
  releases the session once and a retry records frames. Verify that stopping
  permits a restart and disconnecting stops the stream before release.

### Fixed (2026-12-26 — Device connection errors)

- Return HTTP 503 or a WebSocket error when BrainFlow cannot open a board.
  Keep driver details in server logs and allow a retry on the same socket.

### Fixed (2026-12-26 — BrainFlow block delivery)

- Preserve sample values and hardware timestamps when a raw recorder
  reuses the incoming BrainFlow array. Incomplete blocks reach neither
  the recorder nor the frame consumer.

### Fixed (2026-12-26 — BrainFlow bench recordings)

- Explain how to restore missing BrainFlow version metadata before recording
  a bench session. No board is opened or capture sealed without the version.

### Fixed (2026-12-26 — BrainFlow native library checks)

- Detect a missing native BoardController library before opening a board.
  Report unavailable recording presets and give installation guidance
  without exposing local file paths. Remove the obsolete Python 3.11
  resource workaround on supported Python versions.

### Fixed (2026-12-26 — Recording startup cancellation)

- Cancel playback if the device disconnected while a consent check
  was pending. The application reports the cancellation before calling
  the driver and can reopen the recording after a new grant.

### Fixed (2026-12-26 — Concurrent device withdrawal)

- Detach all of an account's physical devices and recordings before
  waiting for any of them to stop. A concurrent disconnect can no
  longer interrupt withdrawal and leave other recordings connected.

### Fixed (2026-12-26 — BrainFlow descriptor identity)

- Require a matching board ID and preset when parsing a known hardware
  descriptor. Omitting the ID could label raw samples as voltages or
  calibrated motion. Independent custom models retain their generic units.

### Fixed (2026-12-26 — EEG routing checks)

- Check sample counts and stream identity with the EVS scorer and closed-loop
  coordinator. Verify that replacing either component stops delivery to the
  previous one and that simulated frames retain their provenance.

### Fixed (2026-12-26 — Device lifecycle checks)

- Verify that unsupported devices never construct a transport and a late
  loss does not disconnect the serial adapter twice. Exercise owner isolation
  and withdrawal through connected streams and a listener race with real queues.

### Fixed (2026-12-26 — Device listener ownership)

- Route device samples to WebSocket queues for the owning account.
  Activity on another account can no longer evict a pending sample.
  The socket still checks ownership before sending each sample.

### Fixed (2026-12-26 — Distinct recording files)

- Reject a recording assigned to two BrainFlow presets, even through
  different links. This prevents BioListener electrical samples from
  also appearing as motion readings.

### Fixed (2026-12-26 — ANT Neuro recording limits)

- Explain the repeated impedance row in BrainFlow 5.24.0 for EE-215
  and EE-225 in the device catalogue and recording inventory. All
  14 eego models remain unavailable for recording and playback.

### Added (2026-12-26 — Galea auxiliary recordings)

- Replay Galea's optional 50 Hz file alongside its electrical channels.
  Read electrode voltage separately from conductance and preserve red
  and infrared optical counts and event markers.

### Fixed (2026-12-26 — gForceDual recording limits)

- Show the gForceDual packet length mismatch in the catalogue and
  recording inventory. Explain why a saved PiEEG voltage can have
  more than one original value.

### Fixed (2026-12-26 — Montage consent checks)

- Exercise consent withdrawal on a prepared BrainFlow synthetic board.
  Check session release and the selected EMG channel after a new grant.

### Fixed (2026-12-26 — Native board polling checks)

- Verify signed FreeEEG32 serial samples, event timing, empty reads and two-channel
  projection. Check that a lost session delivers its last complete block
  and reports a single transport failure.

### Fixed (2026-12-26 — Neurosity headset identification)

- Crown connections reject serial ports and Bluetooth addresses that OSC
  ignores. Frames warn that the sender is unverified. Electrode lookup
  distinguishes Notion 1 and 2 without enabling either model for streaming.

### Fixed (2026-12-26 — BrainFlow playback events)

- Preserve file timestamps and event markers in frames and capture blocks.
  Stop playback when a returned block no longer matches its source samples.

### Fixed (2026-12-26 — BrainFlow recording validation)

- Report a transport error when BrainFlow skips the last or only row of
  a recording because it has the wrong number of fields. Preserve recorded
  events across gaps between samples.

### Fixed (2026-12-26 — Recording availability)

- Identify Galea and Muse S Athena as local file playback only in the
  device guide. List all 15 recording-only BrainFlow IDs and explain
  why Notion recordings remain unavailable.

### Fixed (2026-12-26 — BrainFlow recording consent)

- Catalogue playback now requires an owner and a biometric consent checker.
  Both recording entry points check the grant before opening files and again
  before streaming. Missing consent raises `BiometricChoiceRequiredError`.

### Added (2026-12-26 — BrainFlow recording identity)

- Open audited recordings of eight boards outside the device catalogue by
  numeric ID. Frames retain the source model and simulated status. AAVAA V3
  frames report the assumed gain of 12 and exclude rotation and battery
  readings without confirmed units.

### Added (2026-12-26 — Local recording discovery and playback)

- List BrainFlow file presets and reasons for unavailable models. Replay a
  recording by board ID through the local device orchestrator with an active
  biometric grant. A recording connection accepts only its own file stream.

### Fixed (2026-12-26 — BrainFlow recording presets)

- Reject a recording before opening files if the board lacks an audited
  layout for any supplied preset. Catalogue playback now applies the same
  check as playback by board ID. Preset IDs must be integers.

### Fixed (2026-12-26 — Recording availability without the SDK)

- Explain when local playback needs BrainFlow 5.24.0 installed. Keep
  the reason for each unsupported board visible even without the SDK.

### Fixed (2026-12-26 — Recording version check)

- Report the required BrainFlow release when the installed version differs
  from the one used to verify a file-only board's units. An unavailable
  preset still has its own error.

### Fixed (2026-12-26 — Sensory brightness labels)

- The Sensory modality table, rig builder and visual limits panel now all
  show the existing 80% brightness cap.

### Fixed (2026-12-26 — Sensory page browser checks)

- Check the selected loop while its animation is moving and centre the
  audio route button before testing the blocked feedback diagram.

### Changed (2026-12-26 — Serial electrode assignments)

- Check EEG, ECG and EMG channel assignments over REST and WebSocket
  using the FreeEEG32 driver and generated serial packets. Verify that
  withdrawing consent closes the port and clears the previous assignment.

### Fixed (2026-12-26 — Serial connection checks)

- Exercise the native FreeEEG32 driver with generated serial packets.
  Check channel order, session release and continued heart rate simulation
  after disconnecting the serial device.

### Fixed (2026-12-26 — Stream loss during startup)

- Avoid reporting a successful connection when the device has already
  disconnected during startup, including a failure on the first read.

### Fixed (2026-12-26 — BrainFlow synthetic board identity)

- Mark generated BrainFlow samples as simulated in connection receipts,
  status, frames and bench reconstruction. Preserve board timestamps and
  keep live LSL streams separate.

### Fixed (2026-12-26 — BrainFlow row units)

- Keep a refused BrainFlow row out of the data stream when another
  descriptor key also lists it. A later label cannot supply a missing
  calibration for the first measurement.

### Added (2026-12-26 — Offline shield recordings)

- Decode stored Cyton WiFi, Cyton Daisy WiFi and NTL WiFi samples with
  their original signs. Flag possible repeated motion values on Cyton
  and the fixed gain on NTL. Live connections remain disabled.

### Changed (2026-12-27 — FastAPI 0.169.1)

- The server runs on FastAPI 0.169.1. Release 0.169.0 added a method for the
  Model Context Protocol, which Fluctara does not call. Release 0.169.1 reads
  the text of a request parameter in another mode of Pydantic; the parameters of
  Fluctara accept and refuse the same values as before.

### Security (2026-12-27 — limits of sign-in attempts)

- Guesses of a password or of a second-factor code that are sent at the same
  time share the limit of five. Until now each was compared with a count that
  did not contain the others, so that more than five could be checked.
- A failed attempt that was still under way when the account was locked no
  longer ends the lock.

### Changed (2026-12-27 — tests that a busy computer does not fail)

- The performance budgets of the test suite are compared with processor time
  instead of the time that passes. Their values are unchanged. The budget of a
  request also requires that the server waits for no other service meanwhile.
- A wait inside a test only stops a test that hangs: up to two minutes, and up
  to five for another program that has to start.

### Fixed (2026-12-27 — tests that would have failed from a fixed day on)

- The test suite no longer fails from March 2027 because a requested week lies
  more than a year in the past, or from 30 July 2027 because example evidence
  has expired. The dates follow the day of the run, and the limits themselves
  have tests of their own.

### Fixed (2026-12-27 — end of access to a claimed purchase)

- A purchase that was claimed into an account can be downloaded for ninety
  days, as the terms of sale say. The account kept the files without an end.

### Fixed (2026-12-27 — refund before its payment)

- A refund that the provider reports before the payment could be recorded ends
  the access together with the payment. Until now an operator had to finish it.
- One entry that cannot be finished no longer stops the recovery of the others.

### Fixed (2026-12-27 — install command of the device packages)

- Messages about missing device packages name a command that works in the
  source folder. They named a package that is on no index.

### Fixed (2026-12-27 — interrupted payments)

- A payment whose processing stopped, for example at a restart of the
  server, is finished when the provider sends the event again. An operator
  can finish it after five minutes. Until now the second delivery counted as
  a duplicate, and the buyer got no access.

### Fixed (2026-12-27 — end of a plan during a session)

- A running closed loop on own readings ends when its membership ends, also
  when the readings arrive over the device socket. Until now the plan was
  checked only at the start. The check runs beside the readings, and an
  outage at the payment provider does not end a running loop.
- A guided session that takes over a loop of an ended plan goes on without the
  adaptation rules, as on every other plan.

### Fixed (2026-12-27 — renewal of a membership)

- A membership that renews keeps its plan while the provider charges for the
  next period, for at most one hour. A cancelled membership ends on time.

### Fixed (2026-12-27 — membership notices)

- A notice of the payment provider is handled beside the other requests. A
  refund during an outage of the provider could stop the whole server for up
  to ten seconds.

### Fixed (2026-12-27 — request budget of the withdrawal form)

- The withdrawal form has a request budget of its own, so buyers and other
  clients cannot close it to a consumer. A refusal is a page that names the
  way by email.
- The form that recovers access to purchases shares the budget of the other
  purchase requests. It had none.

### Fixed (2026-12-27 — statements of withdrawal)

- Every statement of withdrawal is stored and reported to the support
  address. Five invented statements could stop the sixth, real one of the
  same address; now only the confirmations by email are limited, also across
  upper and lower case.
- The notice to the support address counts a download through an account,
  and says that no download is recorded instead of that none happened.

### Fixed (2026-12-27 — refund of a change to yearly payment)

- A full refund of the order that changed a membership from monthly to yearly
  payment ends the access, as every other full refund of the running period does.
- A refund of the monthly order of the same day keeps the yearly membership.

### Added (2026-12-26 — Atlas import limits)

- Use `--check-viewer-limits` with `compare_sensory_masks.py --surface-map`
  to check the grid, Hausdorff distance and complete HTML file size before
  saving a map for the atlas. Standalone exports still work without the flag.

### Fixed (2026-12-26 — BrainFlow hardware units)

- Preset discovery and offline replay now require audited units for
  hardware presets in BrainFlow 5.24.0. This prevents raw
  motion counts from appearing as calibrated acceleration.

### Fixed (2026-12-26 — Landmark cohort validation)

- The offline cohort validator keeps file paths and parser diagnostics
  out of error messages for landmark pairs and frozen plan receipts.
  It still identifies invalid fields and repeated acquisitions.

### Added (2026-12-26 — Landmark cohort replay)

- After verifying a frozen landmark plan, use `--record-run` to keep
  a private receipt for the completed pairs file and its results.
  Use `--verify-run` to reproduce the report before opening it in Atlas.

### Fixed (2026-12-26 — CT surface review)

- The atlas viewer rejects noncanonical Base64 surfaces and missing or
  impossible component counts before showing the map. Each count must be
  a positive integer within the number of boundary voxels on that surface.

### Changed (2026-12-26 — device allowance of the plans)

- The number of connected devices follows the plan: none on Free, three at a
  time on Premium, any number on Pro. Health services, devices opened by the
  server and browser sensors count; simulated sources do not.
- Existing connections stay when a plan ends. Disconnecting and stored
  measurements stay open on every plan.

### Changed (2026-12-26 — shown history of the plans)

- The lists of past sessions, those of analytics included, show the window of
  the plan: seven days on Free, ninety on Premium, everything on Pro. The
  session history says how many older entries it keeps.
- Nothing is deleted. The export, single entries and deletion cover the
  complete history on every plan.

### Changed (2026-12-26 — Interface language)

- The language selector on published editions explains when English
  takes precedence and which translations require review.

### Added (2026-12-26 — CT mask comparison)

- Two standalone schemas describe the organ metrics and private surface
  map produced by `compare_sensory_masks.py`. The registration guide
  explains the ten-byte records and the atlas viewer's import limits.

### Fixed (2026-12-26 — CT mask comparison)

- The offline comparison command rejects two paths to the same mask file
  and warns when an organ has identical voxels in separate files. Use
  `--require-distinct-masks` to reject exact matches.
- Mask read failures and surface map creation errors no longer print
  filesystem exception messages containing participant paths.

### Fixed (2026-12-26 — Bio Monitor)

- Start and stop manual monitoring from the signed-in account. The panel
  displays server averages and alerts, sends SDNN in milliseconds and
  calculates a baseline from accepted readings. If a stop request fails,
  the session stays available for a retry.

### Fixed (2026-12-26 — Motion validation)

- The offline motion validator reports missing or damaged masks and
  landmark series without printing participant paths in tracebacks.

### Added (2026-12-26 — Motion validation)

- Use `--record-run` to save a private comparison receipt. With
  `--verify-run`, the validator releases the phase report only when
  the measured inputs and results match the recorded run.

### Fixed (2026-12-26 — Multi-phase motion validation)

- The offline validator reads the landmark series once per report. All
  targets use the same reference points and held-out indices even if a
  later acquisition replaces the series file during mask comparison.
  The 256 KiB limit applies to the bytes read.

### Fixed (2026-12-26 — Readings after pairing a sensor again)

- A sensor that is unplugged and paired again shows its readings again also
  when more than two seconds lie between. Until now the server refused every
  later reading until a closed-loop session was started. During a session a
  gap of that length still stops its commands until the next start.

### Changed (2026-12-26 — plan check of the paid features)

- One table decides which routes belong to a paid plan, and the service
  checks it. Cymatics, biofeedback on own readings and analytics need
  Premium. The SCPN and SSGF workspaces and research export need Pro.
  Without the plan a route answers 402 with the feature and its plan.
- Reading, exporting and deleting own entries, the demonstration loop and
  stopping a tool stay open on every plan.

### Changed (2026-12-26 — items of the membership plans)

- The plans name only what the application has: "expert mode" and planned
  items without working code are gone from the catalogue, the pricing page
  and the answers. Enterprise shows a contact address instead of figures.

### Changed (2026-12-26 — privacy policy)

- The privacy policy names the health services that can be linked, the
  readings they send, what they receive, and what stays after a link ends.
- It states which records the application encrypts, and covers purchases
  without an account and the withdrawal form.

### Security (2026-12-26 — python-dotenv 1.2.5)

- python-dotenv 1.2.5 repairs CVE-2026-142609 (GHSA-3f4c-pq79-c39p). The
  command `dotenv list --format=shell` printed names of variables without
  escaping them. Fluctara does not call that command.

### Fixed (2026-12-26 — Recording directory)

- Keep Cyton in the first six mobile comparison cards. Show the file
  replay restriction on Synchroni and OB cards before opening the map.

### Fixed (2026-12-26 — Repeated pairing of a sensor)

- A sensor can be paired any number of times. Until now the server remembered
  16 pairings of each sensor and closed the connection at the seventeenth.

### Fixed (2026-12-26 — CT review builder)

- Building the CT review page with `--app` preserves the app startup
  script and creates a separate offline download. The `--check` option
  reports either stale copy without changing the files.

### Fixed (2026-12-26 — Scan registration)

- The standalone registration command withholds measurements until export
  succeeds and stops on user or runtime warnings. Diagnostics omit private
  paths and malformed DICOM identifiers from these errors.
- Registered OBJ files appear at their final path only after a complete
  write. Use a private directory on a filesystem with hard links. On POSIX
  the new file grants access only to its owner.
- NIfTI imports reject invalid original transform codes and malformed
  spacing or handedness in coded quaternion transforms.
- Offline CT mask comparisons report absent organs and invalid surface
  map templates without printing tracebacks or incomplete results.
- The shared `.nii.gz` reader checks the gzip checksum and size before
  releasing a volume. It accepts a single volume split across gzip members
  and rejects extra decompressed bytes after the last voxel.
- Offline CT segmentation validates the input before unpacking weights.
  Failures identify the processing stage without printing exception traces
  or participant paths. Organ options appear only after a verified export.
- Before reading the scan, the CT command checks whether a local model
  worker can create its Unix socket. If the temporary path is too long,
  choose a shorter private directory with `TMPDIR`.
- Registration now derives skin bounds from visible triangles and checks
  them again at OBJ precision. Unused vertices and collapsed faces cannot
  extend the frame used to accept an organ or a motion fit.
- Add `--check-viewer-frame` to check Sensory dimensions and coverage
  before exporting a registered OBJ for the browser.

### Fixed (2026-12-26 — Scan surface extraction)

- The offline registration script uses NumPy below 2.5 with scikit-image
  0.26 so that extracting a surface from a labelled scan works when
  deprecation warnings are treated as errors.

### Changed (2026-12-26 — supplier name)

- The footer of every website page and the updates feed name the supplier
  of the Terms of Service: Miroslav Šotek, Anulum Institute / ANULUM /
  Fortis Studio.

### Added (2026-12-26 — Synchroni and OB recordings)

- Replay local BrainFlow recordings from Sync-Trio, Sync-Octo, OB5000MAX,
  Sync-Neo, Sync-Uno and OB3000. Frames report missing sample loss flags
  and warn when ECG alignment cannot be verified. Live connections stay off.

### Added (2026-12-26 — Geometry, symbolic atlas and simulation)

- Read the projected palette and carrier frequencies for each geometry
  preset and the evidence category of each atlas entry. Coherence updates
  distinguish manual inputs from sensor-free steps on both transports.

### Changed (2026-12-26 — terms of sale and refunds)

- The terms of sale list every reason for a refund: a change of mind within
  fourteen days and before any download, a faulty or wrong file that cannot
  be repaired or replaced, a file never delivered, a purchase paid twice, and
  whatever the law requires. Until now the change of mind had thirty days.
- The pages name Miroslav Šotek as supplier and licensor and Polar Software,
  Inc. as seller. "Seller" no longer stands for both.
- The purchase form says that the right to withdraw ends with the first
  download, as the terms do. It named the request for delivery before.
- The Terms of Service say that a cancelled membership stays active until the
  end of the paid period, and that a started period is not refunded.
- The English text decides where a translation differs.

### Added (2026-12-26 — withdrawal from a contract)

- Every website page and every purchase page links to "Withdraw from contract
  here". The form needs no account and no reason. The sender gets the content
  of the statement with its date and time by email at once, and the support
  address gets the stored payment and first download that decide the case.
- The access message of a purchase confirms what the buyer accepted and the
  version of the terms of sale.

### Changed (2026-12-25 — Shading of the body volume)

- In the 3D view of the body the skin on its own is drawn more opaque.
  With inner layers shown it is more transparent, and the outline of
  the body stays visible in both cases. The light on the skin has more
  contrast.

### Fixed (2026-12-25 — depth inspection on small screens)

- Inspect depth on the body map keeps the crosshair on the screen when the list of layers wraps to several lines.

### Added (2026-12-25 — Recent device signals)

- Device status includes channel counts, simulation flags and remaining
  display time per signal on each connection. A faster stream can no longer
  hide a slower one. The latest data endpoint keeps its existing format.

### Added (2026-12-25 — time of the first download)

- **Purchases.** The time at which each purchased file is first downloaded is
  stored once and shown to the buyer beside the file. The terms of sale
  already said that this can be seen, but nothing recorded it. An opened
  purchase page, a prepared address and a refused range do not count. With an
  object store, which reports no transfer, the first prepared address counts.
- **Database.** The update runs the new migration `c8d9e0f1a2b3`. Files that
  were downloaded before it keep an empty time.

### Fixed (2026-12-25 — Electrode positions on fixed headsets)

- Keep valid EEG signals without assigning electrode positions when a
  BrainFlow description disagrees with the headset's wiring or lists
  invalid channel numbers.

### Added (2026-12-25 — OpenBCI Ganglion over native BLE)

- Use a firmware 3 Ganglion with the host Bluetooth adapter and the
  board's exact MAC address. Assign four inputs to EEG, ECG, EMG or
  EOG at 200 Hz. The live stream starts without motion. Replay keeps
  the recorded accelerometer rows. Hardware verification is pending.

### Fixed (2026-12-25 — Heart rate sample counts)

- Synthetic heart rate now counts each emitted R–R interval once. Empty
  generator ticks no longer advance the last sample time. Combined EEG
  and heart rate batches keep the original EEG sample count.

### Fixed (2026-12-25 — units of LSL motion)

- The compact device view shows the acceleration of an LSL source in g and
  its rotation in degrees per second. A source that declares m/s2 or rad/s
  showed its own numbers before. The recorded samples keep their unit.

### Changed (2026-12-25 — cancellation of a membership)

- **Membership.** A cancelled membership keeps its access until the paid
  period ends. With Polar the server ended it at once, although the Terms of
  Service promise the end of the billing period. Cancelling a second time
  changes nothing.
- **Membership.** The Polar checkout of a membership no longer accepts
  discount codes. The shop did not accept them before.

### Changed (2026-12-25 — change of a membership plan)

- **Membership.** A higher plan replaces the present one. An account with a
  paid Polar membership gets `409` instead of a second checkout, which would
  have charged for both plans.
- **Membership.** `POST /api/v1/billing/portal` returns the member's own page
  at Polar, where the plan is changed and the exact amount is shown first.

### Fixed (2026-12-25 — refund of a membership)

- **Membership.** A full refund of the running period ends a Polar membership
  at once. Polar returned the money and kept the subscription, and the server
  ignored the event. A partial refund, a refund of an earlier period and a
  refund of an upgrade keep access. The webhook endpoint at Polar has to
  receive `order.refunded` for this.

### Added (2026-12-25 — Mentalab Explore and Explore+)

- Connect a paired Explore (4 or 8 inputs) or Explore+ (8 or 32 inputs)
  locally over classic Bluetooth. The legacy driver requires all inputs
  enabled at 250 Hz. Physical qualification is pending.
- Assign EEG, EMG or ECG per input. Replay the electrical, motion and
  environment recordings at their own rates. The temperature reading
  belongs to the recorder.

### Added (2026-12-25 — NeuroPawn Knight and Knight IMU)

- Connect the 125 Hz firmware over USB serial. After consent, startup
  enables all eight EEG inputs at gain 12. Hardware verification is pending.
- Keep raw IMU samples in the frame and flag unavailable readings. The
  compact view omits motion for affected blocks.

### Fixed (2026-12-25 — Neurosity models in the sensor catalogue)

- Show Crown as the only Neurosity model with an adapter. Searching
  for Notion 1 or Notion 2 now explains why neither can be selected.

### Changed (2026-12-25 — newest releases of libraries and tools)

- Every Python lock was resolved again without a date limit. The runtime moves
  to Uvicorn 0.58.0, WebAuthn 3.1.0, boto3 1.45.8, Prometheus client 0.27.0,
  OpenTelemetry 1.46.2 and psycopg 3.3.11. The checks
  move to mypy 2.5.0, Ruff 0.17.8, ShellCheck 0.12.0 and PyMarkdown 0.9.43, the
  engine build to maturin 1.17.1.
- Registration with a passkey now offers ES384 before the algorithms offered
  until now. Keys that are already registered stay valid.
- Both Cargo locks moved to the newest compatible crates, and the browser engine
  was built again with wasm-bindgen 0.2.131 and wasm-pack 0.15.2. Both builds
  leave out reference types, so the engine of the audio thread still needs no
  import.
- Semgrep 1.190.0, Kani 0.69.0, Lean 4.37.1, the Codecov action 7.2.0 and three
  rebuilt base images replace their predecessors in the workflows.
- `stripe` stays at 15.6.1 in the typing lock: release 16 removed the parameter
  `payment_method_types` that the checkout call sends.

### Changed (2026-12-25 — Folded device lists on phones)

- On a phone, the panel of a body site shows its first five devices and
  opens the others on request. A device chosen from the directory is
  always shown. Wider windows list every device as before.

### Added (2026-12-25 — Polar AccessLink)

- Import saved exercise sessions, sleep intervals, time asleep and sleep
  scores from Polar Flow with consent. The operator must configure an
  AccessLink v3 client. The live Bluetooth paths for H10 and Verity Sense
  remain separate.

### Fixed (2026-12-25 — scheduled Rust coverage run)

- The scheduled Rust coverage run is above its floor again. Test modules had
  moved into files of their own, which the tool leaves out of its sum, so the
  share fell although the tests still run. The browser bindings for sensor
  cleaning, harmony, the oscillator solver, tactile output, convolution and the
  loopback measurement now have tests of their own.
- The run prints the measured share and the floor before it compares them.

### Fixed (2026-12-25 — Serial ports for local sensors)

- Check the port before opening a FreeEEG, IronBCI, OpenBCI, Shimmer3
  or BLED112 device. A blank port now returns a request error.
- Reject a Bluetooth address when the serial driver would ignore it.
  Ganglion and BrainBit dongles still accept an optional address.
  Playing a recording requires no port.

### Fixed (2026-12-25 — statements about stored data)

- `PRIVACY.md` and `README.md` no longer say that the disk of the server is
  encrypted or that readings are pseudonymised before storage. They name what
  the application does: stores with health data encrypt their records with
  AES-256-GCM.
- `PRIVACY.md` no longer lists counted page visits and hashed device
  addresses, which the application does not collect.

### Fixed (2026-12-24 — Adaptive session status)

- `GET /api/v2/adaptive/status` now counts only the signed-in account's
  unfinished sessions. Calling `status_payload()` in Python without an owner
  counts only sessions created without an owner.

### Fixed (2026-12-24 — Adaptive session stop)

- Stopping an adaptive session preserves its first summary and duration.
  Later starts, baseline changes, samples and simulator adjustments return
  HTTP 409. Create a new session to resume.

### Fixed (2026-12-24 — Advanced AI status)

- Advanced AI status now reports whether the signed-in account has a stored
  birth date and learned patterns. Activity on other accounts no longer
  changes those counts.

### Fixed (2026-12-24 — Analytics status)

- Only operators can read totals across all accounts at
  `GET /api/v3/analytics/status`. Personal session history remains available
  to its owner.

### Added (2026-12-24 — ANT Neuro eego signal modes)

- The catalogue identifies 14 ANT Neuro eego models. Recording and playback
  remain disabled. The driver can use the same rows for voltages in volts and
  impedance in ohms. Reading those rows as microvolts would give incorrect
  measurements.

### Fixed (2026-12-24 — ARSIS and Predictor status)

- ARSIS v1 and v2 and Predictor v2 now report only the signed-in
  account's loaded profile and session counts. Opening status leaves
  stored profiles untouched.

### Changed (2026-12-24 — 3D anatomy)

- Wide views of the 3D anatomy use smaller graphics buffers. The viewer
  skips empty columns on both sides and keeps the original sampling
  density for the body and the full width for sensor labels.

### Fixed (2026-12-24 — Atlas links)

- Check links to Sensory 3D structures and Human Holonomic Atlas sections
  against the selected reference. Flag encoded addresses that the viewer
  cannot open, while preserving ordinary links to HTML elements.

### Fixed (2026-12-24 — Atlas cross sections)

- Shade only closed outlines of the selected structure in the Human
  Holonomic Atlas. Open contours remain visible without an artificial
  fill across their endpoints, including in saved sections.

### Changed (2026-12-24 — Audio documentation)

- CI checks the entire Python audio package for missing docstrings, including
  loudness measurement, synthesis, routing analysis and release checks.

### Fixed (2026-12-24 — Bluetooth heart rate measurements)

- Reject a truncated heart rate, energy field or RR interval before sending
  any beat from that notification to a wearable stream.

### Added (2026-12-24 — Sensory device routes)

- Added surface EMG to the body map and calibration profiles. The device guide covers Muse 2016, Callibri Yellow, FreeEEG32, FreeEEG128, IronBCI32 and Enophone. Physical verification is pending.

### Added (2026-12-24 — Local BrainBit and Callibri recordings)

- BrainBit recordings preserve the four electrode positions with either
  the native BrainFlow driver or the legacy BLED112 dongle. Only the native
  driver reports electrode resistance and battery charge in verified units.
- Callibri Yellow supports one mode at a time with standard electrodes.
  Choose EEG at 250 Hz, EMG at 1,000 Hz or ECG at 125 Hz.
- Both families require a local runtime and biometric consent. Playback is
  labelled as simulated. Physical testing is still pending for each mode.

### Fixed (2026-12-24 — Raw audio capture)

- The routing probe now preserves another writer’s recording if both choose
  the same path. It refuses symbolic links at the destination and publishes
  only complete recordings. Optional raw capture requires a filesystem that
  supports hard links.

### Fixed (2026-12-24 — Coach status)

- Coach status now reports only the signed-in account's profile and
  retained sessions across v2 and v3.

### Changed (2026-12-24 — Commerce documentation)

- CI now requires docstrings throughout the Python commerce package, including
  checkout, payment events, purchase access and file delivery.

### Fixed (2026-12-24 — Community sessions)

- Ended community sessions stay closed to restarts, joins and new messages.
  Host retries preserve the original end time. Participants can still read
  the chat history and leave.

### Fixed (2026-12-24 — concurrent session sockets)

- Session commands run in worker threads so a device connection or weather
  request can finish without holding up other WebSockets. Each socket keeps
  its reply order. A second start for the same account is refused while
  the first is in progress.

### Fixed (2026-12-24 — Connector consent)

- Imported readings now identify the consent used by the connection.
  Withdrawing it stops further imports even if another grant covers the
  same measurements.

### Fixed (2026-12-24 — import of the consent recovery)

- The routers load without the mail and storage modules again. The recovery of
  interrupted erasures brought them in although only the running service needs
  them.

### Fixed (2026-12-24 — Consent recovery)

- Retry interrupted removal of readings, cognitive results and device
  connections after restart and before accepting a new grant. Protect
  affected reads and exports while removal is incomplete.

### Changed (2026-12-24 — numerical imports at service startup)

- The service can answer its health check before loading SciPy. The first
  request that uses a signal filter, a statistical test or a Bessel function
  now pays the cost of loading that part of SciPy.

### Added (2026-12-24 — Device inventory)

- Browse Sensory devices and manufacturer links by body site with or without JavaScript. The map links to each site and retains existing device shortcuts.

### Changed (2026-12-24 — device transport loading)

- Reading the device catalogue at service startup no longer loads the
  BrainFlow and LSL adapters. Device and session WebSockets initialise
  their managers in worker threads on first use.

### Changed (2026-12-24 — Device documentation)

- CI now requires docstrings throughout the Python devices package, including
  sensor acquisition, device compatibility and bench procedures.

### Security (2026-12-24 — EmotiBit connections)

- Disabled local EmotiBit connections. The BrainFlow 5.24.0 driver does
  not limit the size of an incoming EmotiBit packet. REST and WebSocket
  requests now explain why the device is unavailable. Connections will
  remain disabled until Fluctara uses a fixed release.

### Added (2026-12-24 — Local Enophone recordings)

- Connect paired Enophone headphones through local BrainFlow with biometric
  consent. On Linux, supply the Bluetooth address. EEG samples retain the
  driver's A2, A1, C4, C3 order at 250 Hz.
- The bench checks packet loss across counter wraparound. Playback is
  labelled as simulated. Physical testing is still pending.

### Changed (2026-12-24 — Fitbit cloud import)

- The device catalogue now directs Fitbit users to Google Health for
  saved readings. Direct connections remain unavailable and the cloud
  adapter still awaits hardware qualification.

### Fixed (2026-12-24 — Fitbit Web API retirement)

- Fitbit sign-in, data reads and connector binding now stop locally.
  [Google retired the Fitbit Web API and Fitbit OAuth on 2026-11-02](https://developers.google.com/health/about).
  The device catalogue and sensory map mark Google Health access as pending.
  The Python client retains its public names without loading credentials.

### Fixed (2026-12-24 — fNIRS calculations)

- The fNIRS activation and laterality endpoints now check the account's
  biometric consent before analysing submitted readings. Withdrawing consent
  blocks further submissions. The fixed examples remain available.

### Changed (2026-12-24 — Forehead inventory links)

- The device inventory distinguishes forehead fNIRS from headband PPG in both the single page and the grouped directory.

### Added (2026-12-24 — Local FreeEEG and IronBCI recordings)

- Connect FreeEEG32, FreeEEG128 or IronBCI32 through a local serial port
  with biometric consent. Inputs default to EEG. Assign an input to EMG
  or ECG for one connection without duplicating its samples.
- Playback remains labelled as simulated. Physical testing of the three
  boards is still pending.

### Fixed (2026-12-24 — Gamification status)

- Only operators can read the process totals at `GET /api/v3/gamification/status`.
  Signed-in accounts retain access to their own progress and the shared leaderboard.

### Fixed (2026-12-24 — UTC ownership dates)

- Choose the UTC year for new or changed public files across build hosts.
  Keep the original ownership year when the file is identical.

### Fixed (2026-12-24 — Ownership years for generated files)

- Preserve both ownership years when a public file is unchanged.
  New and updated files use the year of generation. The website and
  application check their own copies of the atlas sections separately.

### Added (2026-12-24 — gForce EMG units)

- The catalogue identifies OYMotion gForcePro and gForceDual. Their Windows
  drivers return raw EMG counts. Recording and playback stay disabled until
  channel mapping and conversion to microvolts can be verified.

### Added (2026-12-24 — Google Health)

- The wellness tracker API can link a Google Health account, import seven
  types of readings under a source consent and disconnect the account.
  Operators need an approved Google web client and encrypted storage.
  Signed change notifications flag late readings for the next sync.
  Heart rate uses complete UTC hours. Sync preserves local deletions,
  counts skipped readings and limits Google imports to 40,000 entries.
  Late uploads can correct an hourly mean, a weight reading or the times
  of a sleep session in place under the original permission.

### Security (2026-12-24 — guards read the address that the router matches)

- The checks for sign-in, request rate, quota, upload size and purchase pages
  now read the same address as the router. They used a form of it from which
  tabs and line breaks had been removed. No protected route was open.

### Fixed (2026-12-24 — Hardware evidence)

- Sensory now states that no physical device has been verified yet.

### Fixed (2026-12-24 — idle connections behind a proxy)

- The start commands of the service and the container keep idle connections for
  130 seconds. The former limit of five seconds was shorter than the two minutes
  of the Caddy proxy, so a POST could meet a connection that was just closing and
  end with status 502.

### Changed (2026-12-24 — Feedback loop routing)

- The Sensory map reuses matching feedback paths during generation while keeping each rhythm and path independently editable.

### Security (2026-12-24 — packages that build the manual)

- The manual is built with mkdocs-material 9.8.3. This release repairs
  published vulnerabilities, as pymdown-extensions 14.0 did before 14.1.

### Added (2026-12-24 — Sensory status labels)

- Shortened adapter labels on the body map. Planned and simulated badges now show each status once.

### Changed (2026-12-24 — maturin 1.17.0)

- The native engine is built with maturin 1.17.0. No other locked package
  changes.

### Fixed (2026-12-24 — Bio Monitor panel)

- Bio Monitor now fetches the signed-in account's active session count
  when opened and clears old counts if the service cannot be reached.

### Fixed (2026-12-24 — Continuous monitor status)

- `GET /api/v2/monitor/status` now counts only the signed-in account's
  active sessions, retained sessions and stored baseline.

### Added (2026-12-24 — Muse 2016 EEG and motion)

- Connect Muse 2016 locally over Bluetooth Low Energy or through the
  legacy BLED112 dongle with biometric consent. The bench checks the
  256 Hz EEG and 52 Hz motion streams independently of their arrival order.
- Playback remains labelled as simulated. Both transports await physical
  testing.

### Added (2026-12-24 — Muse S and Muse 2 via BLED112)

- Connect one discoverable Muse S or Muse 2 locally with biometric consent
  and the serial port of a BLED112 dongle. The legacy driver cannot select a
  headset by MAC address. Physical verification is pending.
- The default BrainFlow connection over native Bluetooth or BLED112 uses
  four EEG channels at 256 Hz and motion at 52 Hz. Optical counts remain
  available in recordings that include them.

### Fixed (2026-12-24 — Individual atlas tools saved from the application)

- Save the six comparison and review tools as standalone files. They
  open with their bundled examples, without asking for the application's
  startup script. Menu links open the other tools online.

### Fixed (2026-12-24 — ONNX processor compatibility)

- On x86-64 processors without AVX2, loading a model could stop the service.
  Fluctara now checks processor support before starting ONNX Runtime.
  Generative audio returns HTTP 503 and releases the reservation.

### Fixed (2026-12-24 — OpenBCI inputs)

- Cyton, Cyton+Daisy and Ganglion use the local dongle serial port.
  Ganglion also accepts an optional Bluetooth address.
- Assign shared inputs to ECG, EMG or EOG. The sensory map follows
  channels present in the latest frame from that board. EOG shows
  electrical measurements around the eyes. Optical gaze tracking
  and pupil measurements remain planned.

### Changed (2026-12-24 — Operations documentation)

- CI now requires docstrings throughout the Python operations package, including
  backup and recovery, mail readiness, monitoring and audio routing checks.

### Added (2026-12-24 — Oura tracker)

- Link Oura in Settings to import heart rate, steps, sleep and breathing
  rate. Operators can register signed change notifications. Oura and
  Google Health now share the cloud limit to keep space for manual entries.
  The connector requires operator credentials and awaits live qualification.

### Added (2026-12-24 — PiEEG signal limits)

- The catalogue lists PiEEG with recording and playback disabled. BrainFlow
  5.24.0 loses the sign of negative EEG samples. For a count of −1 (0xFFFFFF),
  unsigned subtraction wraps to 4294967295 before the driver scales the value.

### Changed (2026-12-24 — Device price evidence)

- Callibri, IronBCI32 and PiEEG have no price estimate until a dated listing is available.

### Changed (2026-12-24 — Privacy documentation)

- CI now requires docstrings throughout the Python privacy package, including
  the callbacks that remove readings while preserving other room members’ data.

### Changed (2026-12-24 — Whole-body projection between two sections)

- Draw the shaded whole-body projection of the Human Holonomic Atlas
  with even edges between two neighbouring sections instead of steps. The
  page says that these intermediate shapes are not measured. Parts that
  split or lie apart keep the shape of their own section.

### Changed (2026-12-24 — Rotation of the whole-body projection)

- Reuse the drawing buffers when rotating the shaded body in the
  Human Holonomic Atlas. Each section now finds its visible intervals
  once per view, including when two neighbouring sections share them.

### Security (2026-12-24 — Python 3.14.11 and 3.15.3)

- The container images, the interpreter that the deployment installs, the dev
  container and every check use CPython 3.14.11. Its release of 8 December 2026
  closes vulnerabilities, among them in `socket.getaddrinfo()`, the TLS support
  of `asyncio` and `http.cookies`. The tests on the next Python version run on
  3.15.3.

### Fixed (2026-12-24 — patch releases of Python on the host)

- `FLUCTARA_MOVE_PYTHON=1` moves the production host to a newer patch release of
  Python too. The update compared only the version series, so a host on 3.14.10
  stayed there and missed the security fixes of 3.14.11.
- A release that installs on an older patch release than the one it names says so
  at its end.

### Fixed (2026-12-24 — Scores in a room after a withdrawal)

- Hide a member's score and the averages that cover it from the other
  members of a group room while the removal after that member's
  withdrawal has not finished.

### Fixed (2026-12-24 — Rust component lists)

- Seven of the twenty published component lists of the Rust workspace missed a
  dependency that a later manifest change had added. The lists are generated
  again, and the check now compares them with every crate's manifest.

### Security (2026-12-24 — rustix 1.1.7)

- The Rust workspace uses rustix 1.1.7, which repairs three advisories of low
  severity. It needs libc 0.2.192.

### Fixed (2026-12-24 — Saved body sections)

- Offer the offline file in the application once both references load.
  When the saved page opens on its own, links to other atlas tools and
  the 3D body now lead back to the application. The full offline archive
  keeps its local navigation.

### Fixed (2026-12-24 — Sensory volume animation)

- Stop redrawing the 3D overlay when the section hides every moving
  source. Keep active feedback paths running and resume the animation
  when a source comes into view.

### Changed (2026-12-24 — 3D density generation)

- Reduce temporary storage for smoothing the 3D skin from three volume
  allocations to one 72 KiB plane. Keep all four texture channels intact.

### Fixed (2026-12-24 — 3D rotation)

- Rotate the Sensory model through the final pointer position, including
  quick drags where only the release carries the movement.

### Fixed (2026-12-24 — Sensory feedback motion)

- Move each 3D feedback signal at a steadier speed along its curve.
  Keep the same path, direction and travel time when the view changes.

### Fixed (2026-12-24 — Mobile feedback captions)

- Label visible 3D feedback connections on narrow screens where space
  permits. Wrap device names and keep sensor markers available for selection.

### Fixed (2026-12-24 — Sensory anatomy contours)

- Smooth the edges of still 3D anatomy on supported graphics devices.
  Keep the lighter rendering path while the camera moves.

### Fixed (2026-12-24 — 3D motion under load)

- Keep the first frame of a rotation or depth change lightweight even if
  rendering was delayed. Restore full detail once the motion stops.

### Fixed (2026-12-24 — 3D keyboard recovery)

- Return keyboard focus to the 3D volume button when graphics context loss
  closes the focused viewer. Leave focus alone if the reader has moved on.

### Changed (2026-12-24 — Sensory route search)

- Skip redundant turns when calculating sensory feedback paths.
  Keep the original routes, including the order of equally short paths.

### Fixed (2026-12-24 — 3D skin visibility)

- Keep hidden sensor markers and their labels marked behind the skin while
  rotating the 3D reference or adjusting a section.

### Fixed (2026-12-24 — Device status)

- Sensory distinguishes available adapters from hardware that has passed verification.

### Fixed (2026-12-24 — session start during withdrawal)

- A session that loses its account registration while starting can no
  longer reopen a device after biometric consent has been withdrawn.
  The caller receives a conflict and can request the current session state.

### Changed (2026-12-24 — route registration)

- Shared account, operator, privacy and database dependencies now expose
  their Python types directly. Registering routes no longer requires
  evaluating those type annotations from strings for each use.

### Fixed (2026-12-24 — Single atlas downloads)

- A viewer downloaded from the Human Holonomic Atlas website now links
  to the other tools online. The complete archive still opens them
  locally without a network connection.

### Security (2026-12-24 — Starlette 1.11.2)

- Starlette 1.11.2 no longer accepts an address with a trailing line break.
  A signed-in caller could use one to run a purchase request or an audio
  operation past the rate limit or the policy that compares the complete
  address. The release also closes two denial-of-service flaws in form
  parsing and in addresses with several parameters in one segment. The
  service has neither forms nor such addresses.
- `urllib3` 2.8.1 and `httpx2` 2.18.2 close flaws in reading compressed and
  chunked replies and in forwarding proxy headers.

### Fixed (2026-12-24 — Terra connection ownership)

- Terra now discards readings received before an account is linked.
  Changing the linked account clears earlier events and checks the new
  owner's biometric consent. An in-flight reading cannot follow the
  connection to another account.

### Fixed (2026-12-24 — Therapy status)

- Therapy status now counts only the signed-in account's open sessions
  and profile. It no longer opens sessions belonging to other accounts.
  Existing Python calls without a user ID report zero visible records.

### Changed (2026-12-24 — Wearable imports)

- The device catalogue and wrist guide now show how to import saved
  Oura, WHOOP and Withings readings. Each requires operator setup and
  OAuth consent. None provides a live stream or qualified hardware.

### Fixed (2026-12-24 — Tracker refresh)

- Preserve renewed tracker credentials when a provider identity lookup
  fails. The next sync checks identity before importing. A changed
  identity disconnects the account without deleting earlier readings.
- When disconnecting Oura, WHOOP or Withings, try to renew an expired
  access token once for remote cleanup after removing local access.

### Changed (2026-12-24 — uv 0.14.0)

- The lock files, the workflows and the production host use uv 0.14.0.

### Changed (2026-12-24 — first audio stream after startup)

- After sending the first successful readiness response, the service loads
  SciPy in a worker thread. A stream that arrives before the worker finishes
  can still wait for the import.

### Fixed (2026-12-24 — Apple Watch simulation)

- Connecting a simulated Apple Watch now leaves companion devices unchanged
  in the device list and account export. Reconnecting reuses the same simulated
  watch. A companion registration with its ID returns 409.

### Fixed (2026-12-24 — Apple Watch erasure)

- Apple Watch status, HealthKit sync and session stop now withhold
  retained counts and heart measurements while the account's biometric
  data awaits erasure. Device registration remains available.

### Fixed (2026-12-24 — HealthKit sample batches)

- A rejected heart rate or RR batch no longer leaves earlier samples
  in the daily summary or live session. Correcting and resending the
  batch therefore counts each reading once. Both views now use the same
  field when a sample contains several values, including zero.

### Fixed (2026-12-24 — HealthKit time windows)

- Apple Watch sync now counts samples within the requested interval.
  Daily summaries use the UTC day of each reading, including those
  recorded across midnight in another time zone. Invalid heart rate
  and RR timestamps are refused before any sample in the batch is stored.

### Fixed (2026-12-24 — Wearable status counts)

- Apple Watch, Garmin, WHOOP and Terra status counts now include only
  the signed-in account's devices, sessions and connections. Field names
  and types are unchanged.

### Fixed (2026-12-24 — WebXR sessions)

- Stopping a WebXR session now freezes its counters and duration. A restart
  or a late sample returns HTTP 409. Retrying a start before stop or repeating
  a stop preserves the original timestamps.

### Added (2026-12-24 — WHOOP tracker)

- Connect WHOOP in Settings to import selected sleep, recovery and
  workout readings. Signed notifications queue corrections for the next
  sync. The connector requires operator credentials and awaits live
  qualification.

### Added (2026-12-24 — Withings tracker)

- Connect Withings in Settings to import selected weight, heart rate,
  activity and sleep readings. Notifications queue a fresh read on sync.
  Unlink the app in Withings to revoke access. Operator credentials and
  live device qualification remain necessary.

### Fixed (2026-12-24 — XR fixation durations)

- Invalid gaze durations or a session total that would overflow now return
  HTTP 400 before any fixation in the batch is saved. Earlier measurements
  remain readable.

### Fixed (2026-12-24 — XR sessions)

- Ending an XR session now preserves the first end time and duration and
  removes it from the active count. Later gaze recordings and audio changes
  return HTTP 409.

### Fixed (2026-12-23 — erasure after a withdrawal covers requests already admitted)

- A request that had passed the check of a privacy choice could store its
  reading after the withdrawal had erased the account's data, and the
  reading stayed. The withdrawal now erases at once, waits for the requests
  and socket messages that were already admitted, and erases what they have
  stored meanwhile. This holds for every store of biometric and cognitive
  data and for device connections, within one server process.
- No reading is admitted while the erasure runs. A request in that moment is
  answered with `403` and the reason `choice_changed`.
- When an admitted request runs for more than ten seconds, the withdrawal is
  recorded, the stored data is erased and the answer is `503`. Repeating the
  request clears what was stored late.

### Fixed (2026-12-23 — choice checked again before outcomes, analytics and clinical sessions)

- Readings of a study outcome, of a session recorded for analytics and of a
  clinical session check the biometric choice again just before they are
  stored. A withdrawal in between could leave the reading in the database,
  also when the choice was given again meanwhile. The server now answers
  `403` with the reason `withdrawn` or `choice_changed`.
- The erasure after a withdrawal waits for an outcome or a session that is
  being stored, and clears it too.

### Changed (2026-12-23 — whole-body sections drawn as outlines)

- The sections come from the two original HuBMAP models, every 10 mm instead
  of every 15 mm, as outlines in whole millimetres instead of 4.5 mm cells.
  A link to a section height made before this change opens the nearest new
  section.
- The website and the application load the sections as a file of their own.
  A saved copy of the page and the offline archive still carry them inside.

### Fixed (2026-12-23 — default day of the watch summary and the cycle forecast)

- `GET /api/v2/apple-watch/daily-summary` without a `date` took the day from
  the time zone of the server, while the samples carry UTC. On a server in
  another zone it returned an empty summary around midnight. It now takes the
  current UTC day.
- The cycle values and their forecast start on the current day in the
  account's time zone, or in UTC when the account has none.

### Added (2026-12-23 — 21 more structures in the Human Holonomic Atlas)

- The whole-body sections show 39 structures instead of 18. New are the
  larynx, the mouth, the salivary glands, the tonsils, the thymus, the
  liver, the gallbladder, the bile and pancreatic ducts, the pancreas, the
  spleen, the small and the large intestine, the ureters, the urethra
  (male), the vagina, the breasts and the sternum (female), the vessels of
  the abdomen and pelvis, the leg bones, a thigh muscle and samples of
  abdominal fat. The page names the organs that the source does not hold.
- The card of an organ without a measurement of its own links to the nearest
  tissue that was measured, and names the species.

## [0.4.2] — 2026-12-23

A privacy and atlas release. Up to 0.4.1 a reading could be stored after the biometric choice had been
withdrawn, or without the choice inside the free `extra` field of a session recording, and a withdrawal
that failed half way was not repeated. All of these are repaired. The Human Holonomic Atlas starts with
the two reference bodies, and each of its structures opens on the 3D body.

### Before you upgrade

- A reading in a session recording, also one inside `extra`, needs the biometric choice and a session that
  belongs to the account of the caller. Without the choice the server answers 403, without an owner 404.
  Samples of the protocol alone need neither.
- A withdrawal that could not clear every store answers 503. Send the same request again.
- A tracker report that waited while its choice was withdrawn and given again answers 403 with the reason
  `choice_changed`. Send a new report.
- The first start adds one index to the database of the privacy choices.

### Fixed (2026-12-23 — Local adaptive learning)

- Learn daily response patterns in account time. Rebuild the three time periods from retained
  sessions when the time zone changes. Other profile settings stay in place.

### Added (2026-12-23 — Atlas links to the 3D body)

- Open the structure of a body section on the 3D body. The card of each
  of the 31 structures has the link, on the website, in the application
  and in the copy that a reader saves.

### Changed (2026-12-23 — atlas research tools)

- The menu of the Human Holonomic Atlas names the four tools that open a report of the reader as a group, "Research tools".
- Each of these tools opens with a synthetic example. Three examples are new and come out of the published exporters, run on invented shapes and landmarks. "Clear and restore example" removes an opened report.
- The CT surface review can be saved for use without a network, like the other viewers.

### Fixed (2026-12-23 — Atlas return link)

- Align the return link with the anatomical layer controls in Sensory.

### Fixed (2026-12-23 — Atlas links to a structure)

- Name the missing structure when a link or a change of the body asks the
  whole-body sections for one that the reference does not have. The page
  showed the heart without a word. A wrong link now leaves an open view as
  it is.

### Changed (2026-12-23 — atlas section format)

- The page with the whole-body sections is 9,618 bytes smaller. It holds the same contours in a new order of bytes, described by the version 2 schema. Copies saved earlier keep their own reader and the version 1 schema.

### Fixed (2026-12-23 — Links to a body section)

- A link to a body section or to a structure moves the page to the picture of
  that section when it lies outside the screen, as on a phone. The note about
  the origin of a linked section stands beside the picture.

### Added (2026-12-23 — atlas structures)

- The Human Holonomic Atlas starts with the female and the male reference body. A click on an organ, or on one of 18 names, opens its card.
- The card states where the structure lies and how large it is, which measured values the atlas holds, their source, licence and uncertainty, and where nothing is known.
- The links of a card open the named sample on the page with the measurements.

### Fixed (2026-12-23 — Way back from the atlas in the application)

- The link from the atlas overview back to the Devices page of the
  application led to a missing page. It has the right address now.

### Fixed (2026-12-23 — Retry consent cleanup)

- Retry cleanup on repeated withdrawals. Continue with other biometric stores
  or device connections after a failure and report incomplete cleanup to callers.

### Fixed (2026-12-23 — Local session goals)

- Use the account time zone for both the order of suggested goals and the suggested hour.

### Fixed (2026-12-23 — stored audio outputs)

- The server keeps the answers to the newest 50 observations of an audio output for an exact replay. It kept every one, and an open devices page observes its output every five minutes, so the record grew without end.

### Fixed (2026-12-23 — Protocol tuning)

- Apply the account time zone to learned protocol scores and the explanation of each prediction.

### Fixed (2026-12-23 — provider key answer)

- `POST /api/v3/advanced-ai/config/api-key` says that the key was not stored. It reported "API key set" although the key is only checked for its length.

### Fixed (2026-12-23 — Recording metadata)

- Require biometric consent and a session owner for batches containing
  non-empty `extra` metadata, including nested readings.

### Fixed (2026-12-23 — Sensory feedback curves)

- Separate the paths from the scalp and ear to the controller on wide
  screens. When a depth cut leaves one sensor on the body and two in
  the top row, route the outer connections around the middle one.

### Fixed (2026-12-23 — Sensory map labels)

- Keep sensor names and status text legible when the map narrows
  beside the inspector.

### Fixed (2026-12-23 — Sensory map labels with wide fonts)

- Keep the longest sensor names inside the map on systems whose font is
  wide, such as DejaVu Sans. A name that would cross the edge is condensed;
  the others keep their size.

### Fixed (2026-12-23 — Sensory feedback paths)

- Keep feedback paths in screen order when the depth cut places several
  sensors in one row. Selecting a different sensor keeps its connection
  on the same controller port. Leave space under dimmed markers so
  a line underneath cannot light up an unrelated sensor.

### Fixed (2026-12-23 — Sensory reference lighting)

- Light the edges of translucent reference skin so fingers and limbs
  stand out against the grid. Preserve the opacity setting and the
  lighting of the internal structures.

### Fixed (2026-12-23 — Sensory feedback labels)

- Enlarge both lines of the feedback controller and highlight blocked
  output on small maps. Keep the signal paths anchored in place.

### Fixed (2026-12-23 — Sensory display density)

- The signal graph and 3D annotations now redraw when the window
  moves between displays with different pixel densities.

### Fixed (2026-12-23 — Sensory touch controls)

- Keep the original drag active when another finger lifts from the 3D
  view. Stop rotation or probe movement when the original contact is
  cancelled.

### Fixed (2026-12-23 — Sensory 3D selection)

- Mark the selected sensor with an inner ring during feedback paths.
  Select an endpoint outside the cut by tapping its label or marker.

### Fixed (2026-12-23 — Isolated structures)

- When a link frames a single structure, unrelated sensor markers and
  feedback paths stay out of the view. Choose a body region to see them
  again with the same sensor selected.

### Fixed (2026-12-23 — Sensory volume detail)

- Keep more detail while rotating the 3D body on wide displays by
  leaving transparent side margins out of the volume render. Keep the
  sensor overlay and reference anatomy at full width.

### Fixed (2026-12-23 — Sensory 3D captions)

- Wrap long sensor names in the 3D cut view so the letters stay readable
  on narrow screens. Keep the route markers in their original positions.

### Fixed (2026-12-23 — Returning to an anatomical detail)

- Choose the linked organ again after viewing the whole body to see
  just that organ. Adding another layer by hand adjusts the view to
  show both structures.

### Fixed (2026-12-23 — Sensory signal paths)

- Pause a front-only path when the body turns away. Keep the selected
  step and show where to find the path. The two scalp loops continue
  to use their own back view.

### Added (2026-12-23 — Sensory structure links)

- Open one structure from a female or male reference in the 3D view.
  The camera fits the structure to the screen. Follow the link beside
  the layer controls to see its Human Holonomic Atlas card.
- If the reference lacks the requested structure, the current view stays
  in place. A change of view cancels a pending request.

### Fixed (2026-12-23 — Sensory wrist views)

- Keep the fingertips in view when rotating either wrist at default zoom
  on the female, male and BodyParts3D reference models.

### Fixed (2026-12-23 — Session prediction)

- The standalone SessionPredictor uses account time for the session hour and UTC for elapsed days across daylight saving changes. The application does not yet call it.

### Fixed (2026-12-23 — Session recording consent)

- Include in-flight readings when clearing a session recording after withdrawal.
  Require an account-linked session for readings. Protocol-only samples remain available.

### Fixed (2026-12-23 — Session storage)

- Roll back a failed session write before accepting another. A rejected recording batch
  leaves no partial samples for a later request to save.

### Fixed (2026-12-23 — Local bedtime)

- Select sleep protocols using the time zone of the signed-in account.

### Fixed (2026-12-23 — SQLite writes)

- A short clash between SQLite writers can now clear before a session record is saved. The store retries the lock once before writing and reports a persistent lock to the caller.

### Fixed (2026-12-23 — Tracker consent)

- Prevent a queued tracker report from being stored after consent is
  withdrawn and granted again. Renewals keep uninterrupted writes valid.

### Changed (2026-12-22 — Human Holonomic Atlas)

- Every page of the atlas has the same menu, which marks the open page. The surface review had no link back.
- The first page introduces each page in one sentence and separates the reference data from the tools that need a report of your own.
- Links and pages carry the same names. Text no longer touches the controls below it.

### Fixed (2026-12-22 — first two-factor set-up)

- Two-factor sign-in can be turned on in a new installation before anyone has used a passkey there. The
  request failed with status 500, because it needs a table that only the passkey routes created.

### Fixed (2026-12-22 — eye tracker records)

- An eye tracker record with a pupil diameter too large to convert to millimetres is refused. It gave an infinite diameter.

### Fixed (2026-12-22 — website menus)

- The top menu links the Human Holonomic Atlas and marks the page that is open.
- The footer links the atlas, the prices, the terms of sale and the statutory rights. The site check now refuses a published page that the footer omits.
- On a phone the footer links stand in two columns, so the page is shorter.

### Changed (2026-12-20 — Sensory rendering)

- Soften the illustrative body's silhouette and improve the separation
  of anatomical layers with directional lighting. Refine stationary
  views while keeping the interactive pixel limits during rotation.

## [0.4.1] — 2026-12-22

The packages of this release are signed. The service is the one of 0.4.0: read its
"Before you upgrade" below when you come from 0.3.3 or older.

### Fixed

- The release workflow signs the compared Python packages again. Its last step still expected the fifteen
  files of an earlier set of Python versions and refused the nine that a release holds now. The tag
  `v0.4.0` therefore has no signed packages; use `v0.4.1` instead.
- The release evidence tool accepts the packages of a present release. It still asked for native wheels of
  CPython 3.11, 3.12 and 3.13, which are no longer built.

## [0.4.0] — 2026-12-22

A sensory atlas, privacy and verification release. The body map opens in three dimensions and compares
devices, reference sections and local scans. People can run a double-blind personal study of a beat
against a matched sham. More results that describe a body are kept or computed only under the person's
own choice. The service needs Python 3.14, and a release can move a host to it and return.

### Before you upgrade

- **Python 3.14.** The service, its container and its wheels need CPython 3.14 or newer; 3.11, 3.12 and
  3.13 are no longer supported. On a host that runs an older Python, deploy with
  `FLUCTARA_MOVE_PYTHON=1`; `deploy/README.md` describes the move and the way back.
- **Downtime.** A release stops the service before it makes its restore point and starts it again when
  the new version is ready.
- **Database.** The update runs two new migrations, `b7c8d9e0f1a2` and `f9a0b1c2d3e4`.
  `deploy/rollback.sh` returns to the previous release.
- **Privacy choices.** Routes that take or return body data now need the person's biometric choice:
  EVS and individual alpha frequency, calibration, sleep, mood, questionnaires, wellness, tracker entries,
  the voice twin, readings in personal studies, measured SCIP synchrony, fNIRS mapping and stateless
  statistics. GENUS cognitive results need the new purpose `PUR-COGNITIVE`. Without the choice the
  answer is `403` with `privacy_choice_required`.
- **Consent notices.** A decision counts only under the present notice version of its own purpose. A
  decision made under an earlier notice is reported as `missing`.
- **Requests.** Many routes now refuse unknown fields, text or booleans in place of numbers, and values
  out of range with `422`. Both washout peak routes take `peak_evs` in a JSON body.
- **Removed.** `POST /api/v1/i18n/audit` and `GET /api/v1/i18n/audits` returned invented scores.
- **Python callers.** The generators of the compiled engine return `array('d')` buffers.
  `validate_registry_versions` needs `purpose_id`. `register_mobile_device` and the two washout functions
  take a request model. `genus.erase_user_data` and `personalization.submit_questionnaire` are gone.

### Security (2026-12-22 — Atlas file names)

- The anatomy endpoint reads the name of an atlas file from a fixed table and
  no longer builds it from the requested name. Unknown names were already
  refused before any file was opened.

### Added (2026-12-22 — Benchmark uncertainty)

- Benchmarks that repeat a timing record the mean with its standard and expanded
  uncertainty, evaluated as a GUM Type A uncertainty with 95 % coverage. The
  stored device record gained these values from the samples it retains.

### Added (2026-12-22 — Coupling potential proofs)

- Lean proofs in `formal/lean` show that the coupling term of the SEC functional
  equals its factored form, lies within its bounds and cannot increase when all
  natural frequencies are equal. CI checks the proofs and the axioms they use.

### Security (2026-12-22 — Docutils security update)

- The documentation and release tools use docutils 0.23.1, which fixes script
  injection through image text (GHSA-v94f-35v7-v735) and TeX injection through
  image addresses (GHSA-c3cf-rq9c-2hg9). Sphinx 9.2.0 and its theme 3.1.1 accept
  the new version.

### Fixed (2026-12-22 — Comparisons of unlike quantities)

- The effectiveness score no longer states a percentage change between the
  gamma power of the baseline and the entrainment ratio of the session. The
  two are different quantities, and a baseline holds no entrainment ratio,
  so the metric now has no baseline value and no change.
- A recorded session rating no longer stores the session's duration as a
  number of training epochs; the duration is kept under its own name.

### Changed (2026-12-22 — Evidence for API fields without a fixed unit)

- No numeric API field is without a statement of its unit any more. Of the
  sixty-six older fields marked undeclared, twenty-three now state the unit
  that the code uses. Fifteen are marked relative, because only the ratio of
  the supplied values counts, and twenty-eight are marked uninterpreted,
  because the service never calculates with them. Tests show both through
  the API, and no field may be marked undeclared again.

### Fixed (2026-12-22 — Home page translations)

- The research atlas sentence on the home page is present in all nine language
  tables. Its absence had stopped the deployment of the public site since
  2026-12-21.

### Changed (2026-12-22 — Moving the host to a newer Python)

- A release that needs a newer Python builds its environment beside the running
  service. Set `FLUCTARA_MOVE_PYTHON=1` to ask for it. The old environment stays
  for a rollback.
- The production CPython is installed in `/opt/fluctara/python`. The earlier
  guide placed it under `/home`, which the systemd units hide from the service.

### Added (2026-12-22 — Return to the previous release)

- `deploy/rollback.sh` returns the production host to the previous release. It
  saves the present databases, restores a named backup set on request, and
  requires a decision when the two releases have different migrations.

### Removed (2026-12-22 — Invented accessibility scores)

- `POST /api/v1/i18n/audit` and `GET /api/v1/i18n/audits`. The score came from a
  hash of each criterion's number; no page was ever inspected. The contrast
  check and the list of success criteria stay.

### Fixed (2026-12-22 — Licence of JSON files)

- Every JSON file added since 2026-10-01 has its licence and copyright in a
  file beside it, because JSON has no comments.

### Fixed (2026-12-22 — Migration rehearsal)

- `fluctara ops sqlite-safety-gate` now points the claim-lifecycle database at
  its restored copy too. The migration and the smoke test of a rehearsal ran
  with the setting of the live database.

### Added (2026-12-22 — Mix peak proofs)

- Lean proofs in `formal/lean` show that the peak rule for a bed under a carrier
  keeps every sample of the mix within the ceiling. CI checks the proofs and the
  axioms they use.

### Added (2026-12-22 — OSPS Baseline record)

- `docs/trust/osps-baseline.md` compares the project with each of the 62 level 3
  requirements of the OpenSSF OSPS Baseline and names the eight that are not met.
- `SECURITY.md` states which dependency and code findings fail CI, and
  `CONTRIBUTING.md` states when a change needs tests.

### Fixed (2026-12-22 — Passkey settings of a new installation)

- `deploy/setup.sh` writes the passkey domain and origin that production
  requires. The server of a new installation refused to start without them.
  Existing environment files stay as they are.

### Security (2026-12-22 — Pinned build and setup inputs)

- The container image names its Python and Rust base images by digest and
  installs maturin from the hash-locked list. Dependabot proposes newer digests
  each week.
- `deploy/setup.sh` downloads one version of the Rust installer and runs it only
  when its SHA-256 matches. It used to run the script of the day from the
  network.

### Added (2026-12-22 — Public coverage report)

- CI publishes the combined statement and branch coverage on Codecov after
  its own floors pass.

### Changed (2026-12-22 — Approved removals of public Python names)

- The interface check accepts a removed public Python name only when
  `tools/python_api_removals.toml` lists it with a reason. Every other removal
  or change still fails, and so does a comparison that did not finish.

### Added (2026-12-22 — DOI of the archived releases)

- The README and the citation file name the DOI under which Zenodo archives the releases since 0.3.2.

### Added (2026-12-22 — Release evidence as an RO-Crate)

- The release evidence archive carries `ro-crate-metadata.json` (RO-Crate 1.3). It names the release,
  the licence and every file, with a description, the size and the SHA-256, so that a research
  archive can read the evidence without knowing this project.

### Fixed (2026-12-22 — Restore point of a release)

- A release now stops the service and its timers before it makes the backup it
  can be restored from. The eight databases were copied one after another
  beside the running service, so a restore could have brought back data that a
  person had erased meanwhile. The API is down from that stop until the new
  release is ready.
- The restore point also holds the session, outcome and profile stores that the
  service creates beside the main database. Earlier release backups did not contain them.
- A trial backup, the installation, the build and the migration rehearsal run
  before the stop. A failure there leaves the old service running.

### Fixed (2026-12-22 — SEC functional claims)

- The documentation no longer says that the SEC functional guarantees stability.
  With different natural frequencies, which the layer catalogue has, the coupling
  term can increase. The documented entropy term and maximum now match the code.

### Security (2026-12-22 — Semgrep scan of the sources)

- CI scans the Python, JavaScript and shell sources with the public Semgrep rule packs. A
  finding fails the run unless `tools/semgrep_reviewed.json` lists it with the reason why it
  is safe.
- The session, MFA, passkey and account stores use fixed SQL statements where they had
  assembled them from column names.

### Added (2026-12-22 — supply-chain scorecard)

- OpenSSF Scorecard rates the default branch after every push and weekly, and publishes the result.

### Fixed (2026-12-22 — credits for adapted data and fonts)

- `NOTICE.md` names the source, holder, licence and files of all adapted anatomy, study data
  and fonts. `REUSE.toml` now states the CC BY and CC BY-SA parts of the atlas pages, which
  it had listed as AGPL only.

### Fixed (2026-12-22 — provenance page and threat model)

- The provenance page and the threat model describe the public repository and its source releases. They
  had still called the repository private and said that nothing is released.

### Added (2026-12-22 — Manual of each release)

- Each release publishes its manual at `fluctara.com/manual/`, beside the
  manuals of earlier releases. `latest` leads to the current one.
- The published pages load nothing from another host. The formula renderer
  comes with the manual and the pages use the reader's own fonts.

### Changed (2026-12-22 — website publication)

- The website is published on the `gh-pages` branch, where releases can add the versioned manual beside it.
- The website workflow requests the GitHub Pages build itself, because a push made with the workflow token does not start one.

### Added (2026-12-21 — Approval snapshots)

- Tests hold the canonical loopback timing report and the table of all
  2,465 documented HTTP operations to approved snapshots, so a changed
  report byte or an added, removed or renamed endpoint shows up as a
  reviewed diff. Set FLUCTARA_UPDATE_SNAPSHOTS=1 to approve a change.

### Added (2026-12-21 — Privacy choice state machine)

- The weekly defensive tests drive the privacy choice journal through
  generated sequences of grants, withdrawals, restrictions and purges and
  compare it with a model after every step, including that a new decision
  never reuses an earlier sequence number.

### Fixed (2026-12-21 — Physical constants)

- Physical constants now come from one module with named sources: SI and
  CODATA 2022 exact values, the IAU 2012 astronomical unit and a stated
  speed-of-sound convention. The ephemeris light-time constant is derived
  from them; it had been taken from an older astronomical unit than the
  one the same module used (a relative difference of 6e-11).

### Added (2026-12-21 — Continuous fuzzing)

- The weekly defensive tests fuzz the compiled program decoder with
  ClusterFuzzLite for twenty minutes under AddressSanitizer, seeded with the
  existing corpus. The decoder fuzzer's lock file now includes the DSP core
  crate the physics crate depends on, so its locked build works again.

### Added (2026-12-21 — Units of API fields)

- The OpenAPI document states the UCUM unit of every numeric field and
  query parameter as x-unit. Values whose unit their own record carries are
  marked contextual. Sixty-six older fields that never stated a unit are
  marked undeclared, and a new field without a unit is refused.

### Security (2026-12-21 — Rust unsafe code policy)

- Every Rust library now forbids unsafe code except the C ABI crate, where
  Clippy refuses an unsafe block without a SAFETY comment and an unsafe
  function without a Safety section. Allocation-counting tests that need
  unsafe code follow the same rule.

### Added (2026-12-20 — Anatomy delivery)

- Include the anatomy pack request in the application operation ledger.

### Changed (2026-12-20 — Atlas build checks)

- Verify the standalone CT review viewer and the Devices copy with
  `python scripts/build_sensory_review.py --check --app ../fluctara-app`.
  Enforce branch coverage for five Atlas publishing tools in CI.

### Fixed (2026-12-20 — Whole-body projection orientation)

- Align whole-body rotation with the Sensory camera. Choose the front, right,
  back or left view without rotating the transverse section. Anatomical
  side labels stay fixed on the section in the web and offline viewers.
- Repeat the live scale bar length as readable text below the section.

### Changed (2026-12-20 — Human Holonomic Atlas)

- Link the research tools from the atlas overview and share their visual
  theme offline. Choose a forearm section in the anatomical overview and
  switch between depth shading and the original whole-body contours.

### Added (2026-12-20 — Anatomical reference integrity)

- Verify installed reference assets during release packaging. Verify each
  response before caching it and return a non-cacheable 503 if the local
  reference is unavailable or differs from its published digest.

### Changed (2026-12-20 — Atlas publication)

- Verify the published Atlas against its source and build the offline edition
  before uploading the site. Run the Atlas browser checks alongside Sensory.

### Changed (2026-12-20 — Research themes)

- Follow the site theme in the eight Atlas viewers and Sensory 3D controls.
  Keep anatomical images and charts on their original dark backgrounds.

### Changed (2026-12-20 — Research pages)

- Use the site navigation across eight Human Holonomic Atlas pages. Keep
  the standalone viewers available for offline use and exclude the local
  review page from search indexing.

### Fixed (2026-12-20 — audio storage restart tests)

- Audio restart tests now stop the original workers before changing the shared
  storage budget. ZIP retries verify that the refused key stays closed and a
  fresh key consumes exactly one operation after capacity increases.

### Fixed (2026-12-20 — audio allowance rollover test)

- The rollover test reserves time for 100 ledger writes before checking refusal
  in the final eight seconds of the window. It verifies the retry delay against
  the actual request interval and keeps the previous receipts after rollover.

### Fixed (2026-12-20 — Biometric processing across workers)

- After a change of biometric consent on another worker, the next request
  discards the previous heart-rate variability buffer and closed-loop
  controller. A change during signal processing prevents the old result from
  being returned. Synthetic demonstrations keep their separate buffer.

### Fixed (2026-12-20 — Breathing session consent)

- A withdrawal on another worker now removes earlier heart scores from
  subsequent breathing session responses and socket updates. Renewing consent
  starts a fresh beat window. A decision that changes during scoring prevents
  the server from returning the old score. Pacing continues without heart data.

### Added (2026-12-20 — Reference calibration interoperability)

- Verify that the body map imports and re-exports all 19 sensor positions
  on each of three reference surfaces without changing their coordinates.

### Added (2026-12-20 — Sensory camera)

- Centre a catalogue site and check its line of sight against the visible skin before switching to a clear camera preset.

### Changed (2026-12-20 — CI dependency files)

- Moved CI dependency inputs and hash-locked requirements into
  `requirements/ci/`. For example, install the Python 3.14 environment with
  `python -m pip install --require-hashes -r requirements/ci/requirements-ci-py3.14.txt`.
  Package versions and hashes are unchanged.

### Added (2026-12-20 — Reference-only landmark plans)

- Record the planned fitting rows before target coordinates are available.
  Check the complete batch against that record before comparing optical,
  CT or MRI landmarks. The Atlas report format stays unchanged.

### Changed (2026-12-20 — Landmark comparison view)

- Show the reason for each rejected scan pair, the number of held-out
  matches used and signed changes on a shared scale. Explore a labelled
  synthetic example without loading a report. Keep each pair together
  on narrow screens and distinguish small changes from ties.

### Added (2026-12-20 — Compiled decoder conformance)

- Added a bounded libFuzzer and AddressSanitizer check for compiled Kuramoto programs to Defensive Testing. The `tools/qualification/fuzz/README.md` guide documents the synthetic corpus and single-input replay.

### Changed (2026-12-20 — unit and documentation coverage)

- The unit coverage minimum rises from 99.75 % to 99.76 % in CI and local preflight.
  The combined minimum stays at 99.94 %. The documentation minimum rises from
  88.982712 % to 89.736186 % based on 15,851 documented items out of 17,664
  in run 50566706179 at `61027a98`.

### Added (2026-12-20 — coverage evidence)

- CI records exact unit, combined and documentation counts. On a clean checkout
  of the latest successful main push, run `python tools/coverage_ratchet.py`
  with authenticated GitHub CLI access to print a reviewable patch for higher
  floors. Missing counts stop the proposal. No files are written.

### Added (2026-12-20 — Declared landmark cohorts)

- Check declared scan and participant separation before fitting 32 preselected landmarks per pair. Show the protocol in the Atlas and offline viewer while retaining v1 reports.
- Enable the sample picker after the study controls have loaded, so an early
  selection survives slow script delivery.

### Changed (2026-12-20 — deterministic sampling)

- Kuramoto V1, Kuramoto V2 and Tonnetz harmony now share one random number
  generator. Each engine keeps its existing seed handling and draw order so
  saved programs replay the same oscillator trajectories and audio samples.
- Corrected the four-organ Kuramoto benchmark to use the slow delay buffer
  only for the two low-frequency sources that meet its phase error limit.

### Added (2026-12-20 — Sensory device comparison)

- Compare two devices across catalogue searches, including qualification,
  body sites, feedback requirements, prices and platform support. Selections
  stay in the current page and are cleared when the page reloads.
- Show the number of visible devices separately from the number of matches.
  The mobile directory and interface headings follow the published data.
- On narrow screens, group inventory routes under each body site. Keyboard
  selection keeps focus on the chosen row and leaves product links usable.

### Fixed (2026-12-20 — Device command validation)

- Malformed WebSocket commands now return an error without dropping an active device stream. REST and WebSocket connections reject quoted or numeric qualification flags and require positive finite numbers for synthetic signal rates.

### Changed (2026-12-20 — Python documentation)

- Documented the remaining public Python entry points and aligned parameter,
  return and exception descriptions with the code. CI now checks public
  docstrings, NumPy formatting and signature consistency separately.

### Fixed (2026-12-20 — evidence graph transactions)

- Evidence graph corrections now check the stored history before appending a revision.
  If verification fails during creation or correction, the database rolls back the entire write.

### Added (2026-12-20 — Expanded sensory anatomy)

- Expand the live 3D view to the viewport. Keep the selected sensor, camera,
  anatomy, depth probe and cut when returning to the map.

### Changed (2026-12-20 — Motion registration)

- Check the residual derivative over the full spatial domain when the first
  Gaussian bound is inconclusive. Keep the original motion fit and reject
  unresolved fields in the exporter and both validation commands.

### Changed (2026-12-20 — Expanded sensory feedback)

- Follow sensor inputs, the controller and outputs inside expanded 3D anatomy.
  Selecting a phase pauses the illustration and keeps the inline view in sync.
  A closed decision gate disables stepping and identifies the blocked output.

### Changed (2026-12-20 — Sensory section contracts)

- Validate reference links against the specimen's height range. Reject
  reordered or displaced sections and malformed base64 in section packs.
- Enable local file selection when the public Atlas viewer is ready to
  handle the file, including on slow connections.

### Fixed (2026-12-20 — Inline Sensory volume)

- Show the whole 3D canvas when opening the Sensory volume on phones and
  desktops. Open with the keyboard to rotate immediately with the arrow keys.
  A delayed load respects navigation to another section.

### Fixed (2026-12-20 — backup integrity and export evidence)

- Validate the SQLite snapshot before replacing a restore target. Recheck
  staged databases after each rehearsal command to catch invalid stored rows.
- Preserve competing evidence files and close temporary file descriptors even
  when JSON publication fails. Include export conflicts and missing native
  audio support in coverage measurements.

### Added (2026-12-20 — Kuramoto V2 benchmark)

- The new `compiled_kuramoto_v2_n20_4organ_pac_h2` benchmark adds
  phase-to-amplitude coupling from node 6 to node 2 and second-harmonic
  coupling from node 6 to node 1. Before timing, it checks each effect
  against a first-harmonic control with the same gain and delay.
- The original `compiled_kuramoto_v2_n20_4organ` benchmark retains its
  108 local connections for comparisons with previous runs.

### Fixed (2026-12-20 — Closed-loop sensor bindings)

- A rejected `attach_kuramoto` request on `/ws/closedloop` now leaves the current bridge and sensor bindings intact, even when the invalid entry follows valid ones.

### Added (2026-12-20 — Landscape camera controls)

- Keep all four views and atlas zoom visible on short landscape screens.

### Fixed (2026-12-20 — Sensory reference navigation)

- Follow updated Sensory links and browser history in the open atlas.
  Show the vertical offset from the original site on the same reference.
  Switching specimens suppresses the comparison until the reference matches.

### Changed (2026-12-20 — Feedback path layout)

- Keep the controller on the same side of the anatomy as the camera turns.
  Separate nearby signal paths and label visible endpoints on wider screens.

### Added (2026-12-20 — Application API methods)

- Synchronise the maintained client snapshot and require a concrete
  matching server method for every app operation.

### Changed (2026-12-20 — Middleware documentation coverage)

- CI requires full docstring coverage in `fluctara.middleware`. The new documentation explains how JSON bodies are replayed, how rate limits are charged and when a WebSocket frame must be refused.

### Fixed (2026-12-20 — Motion evidence checks)

- Reject repeated landmark pairs in one cohort, including reversed or
  reordered copies. Warn when phases share the same selected label mask.
  Use `--require-distinct-masks` to reject such matches.

### Fixed (2026-12-20 — competing updates)

- Competing SQLite updates now wait for a busy writer and reload the record
  before retrying. Repeated conflicts use the observed transaction time to
  pace retries within the existing attempt limit.

### Changed (2026-12-20 — Nerve detail in the anatomy viewer)

- Refine fine branches in nerve and eye views after movement stops.
  The viewer keeps the same source meshes, sensor positions and depth
  controls. Hardware without compatible multisampling uses the existing
  single-sample renderer.

### Changed (2026-12-20 — offline atlas)

- Build all eight research pages into a reproducible offline ZIP and check
  them against the Devices atlas. Verify rendered sensors before rotation.
- Include the CC BY-SA 4.0 licence for the nerve layer and distinguish asset
  attribution strings from the licence of the surrounding Python source.

### Changed (2026-12-20 — Compact reference sections)

- Reduce the size of the whole-body viewer by 888 bytes while retaining
  every section and contour in both reference models.

### Fixed (2026-12-20 — Calibration passport consent)

- A change to biometric or personalisation consent during EEG analysis now
  prevents the result from entering the calibration passport.
- Saving a revision that retains a measured breathing rate also requires
  active biometric consent, even when the passport contains no alpha
  frequency.

### Changed (2026-12-20 — privacy rights journal)

- Separated processing decisions, consent proof retention, subject choices and legal evidence
  from job execution. The public rights API and SQLite schema are unchanged. All operations
  still share one connection and lock.

### Changed (2026-12-20 — probe routing)

- The server matches `/live`, `/ready` and `/health` before scanning application
  routes. The probes retain their dependency checks and response formats.
- The closed-loop concurrency test checks that a health response arrives while
  another process holds the account lock. It records individual request times,
  event-loop delay, CPU time and full garbage collections.

### Changed (2026-12-20 — Python module commands)

- Run the offer builders, catalogue exports, figure sweep and public site
  generators from the repository root as modules, for example
  `python -m tools.build_offer_videos --help`. The tools no longer modify
  the Python import path.
- Statistics load the SciPy implementation on demand when the compiled
  engine is unavailable.

### Changed (2026-12-20 — realtime space weather)

- Separated space-weather collection and observation reporting from astronomical calculations.
  Existing imports from `fluctara.cosmic.realtime` continue to work. The live-feed switch,
  cache expiry and reporting of unavailable measurements are unchanged.

### Changed (2026-12-20 — Database upgrades)

- When upgrading an older database through revision `f9a0b1c2d3e4`, fill
  missing values without updating complete rows in the generic store,
  notification escalation policies and questionnaire responses. Databases
  already at or beyond this revision need no additional migration.

### Fixed (2026-12-20 — Resonance test withdrawal)

- Withdrawing biometric consent now clears heart-beat intervals, coherence
  scores and the optimum from active and finished REST breathing tests.
- A change of consent during scoring prevents stale results from becoming
  a saved rate or calibration entry. Manually entered rates remain available.

### Fixed (2026-12-20 — HTTP error details)

- API requests that fail inside a library now receive an operation-specific
  message; explicit validation rules still explain which input to change.
  For example, malformed soundscape receipts no longer expose native decoder
  diagnostics.
- HTTP status codes are unchanged.

### Added (2026-12-20 — Local scan geometry)

- Document the shared scan reader’s layer metadata, units, triangle indices
  and vertex normals for the website and device viewer.

### Fixed (2026-12-20 — Bilateral scan orientation)

- Reject reversed or indistinguishable lung and kidney surface centres in
  registered scans and predicted phases. Preserve the current model and
  its layer selection when an import fails. A single organ remains usable
  without inventing the opposite side.

### Fixed (2026-12-20 — initial SQLite schema creation)

- New databases create ORM tables and indexes in one transaction, reducing
  startup writes. A failed index no longer leaves a partial schema or replaces
  an active engine.

### Fixed (2026-12-20 — SCPN calibration consent)

- REST and WebSocket compilation now exclude stored alpha frequencies and
  measured breathing rates when only personalisation is allowed.
- Hearing gains and manually entered breathing preferences remain available.
- Changing consent during compilation prevents installation of a stale program.

### Fixed (2026-12-20 — SCPN runtime consent)

- A running Kuramoto solver now checks consent changes made on another worker.
- A stale programme stops returning results, even after permission is granted
  again. The same protection applies to sensors added after compilation.

### Added (2026-12-20 — Sensory reference sections)

- Open the closest sampled section of the same female or male reference
  in a separate Atlas tab. Show the distance to the selected plane and
  keep local scans and personal adjustments out of the link.

### Changed (2026-12-20 — Whole-body sections)

- Show which sampled sections contain the selected structure and navigate
  directly between them. Keep the full section slider, improve mobile
  projection layout and limit contour selection to the visible area.

### Changed (2026-12-20 — Atlas reproducibility)

- Rebuild both sets of transverse sections from the shipped reference meshes
  using the Python standard library. Verify the result before website publication.

### Added (2026-12-20 — Atlas section contract)

- Define the grid, physical units, reference layers and binary ordering of
  the shared transverse sections. Check both exported representations.

### Changed (2026-12-20 — security metadata)

- Recorded Rust dependency policy and the public CodeQL, dependency review
  and runtime image checks in the Security Insights inventory.

### Changed (2026-12-20 — sensor fixtures)

- Use multimodal and thermal names for sensor fixture generation and verification.
  Existing Python imports, keyword arguments, fixture filenames and JSON bytes
  remain compatible. Route documentation describes the functions directly.

### Fixed (2026-12-20 — Local calibration)

- Keep the latest placement, reset or file choice when calibration reads
  overlap. Reject unexpected profile fields without replacing existing sites.

### Added (2026-12-20 — Sensory workflow coverage)

- Check Python scripts in the Makefile, preflight and CI lint commands.
  Include the landmark cohort command in the Atlas branch coverage gate.
- Run the Atlas section, page and offline archive checks in local preflight.
  Route the three additional Atlas browser modules to the browser lane.

### Changed (2026-12-20 — registration contracts)

- Add seven standalone schemas for local landmark inputs and registration
  reports. Rigid registration now rejects extra fields, booleans and numeric
  strings. All three landmark readers reject duplicate JSON member names.

### Changed (2026-12-20 — Sensory body map)

- Bring the figure closer to the map controls, separate local scan tools and
  label the selected site when space allows. Switch between four anatomical
  views without changing the section, framing, selection or layers.

### Added (2026-12-20 — Explore device sites)

- Open any mapped site from a device or goal recommendation, switch between
  the device's sites on the 2D or 3D atlas, and return to the card without
  losing the catalogue search or comparison. The pathway menu identifies
  loops that include the selected site. These are catalogue associations
  and do not imply a published hardware qualification.

### Added (2026-12-20 — Reference site height)

- Keep the original Sensory height visible on the body and section strip
  while browsing other planes. Hide the markers on a different reference.

### Changed (2026-12-20 — environmental mixing)

- Separated request validation, integrity probes and gain balancing from the soundscape mixer.
  Offline mirrored filtering now lives alongside streaming convolution. The ultrasonic guard
  retains its original precision, buffer thresholds and endpoint handling.

### Added (2026-12-20 — Expanded camera controls)

- Switch anatomical viewpoints, read yaw and tilt and adjust atlas zoom
  in the expanded view. Keep the same camera and magnification on return.

### Added (2026-12-20 — Local Atlas imports)

- Reject ambiguous JSON keys and malformed UTF-8 in local reports and
  sensor calibration files. Preserve existing placements on refusal.
- Show extreme cohort errors with a warning when a fit moves a point
  beyond the original coordinate range.

### Changed (2026-12-20 — tactile profiles)

- Split the tactile catalogue, biquad filters, vibration dose tracking, shaping and bone
  conduction routing into separate modules. Named specification fields replace positional
  catalogue entries. Existing Rust imports and profile identifiers remain available.

### Fixed (2026-12-20 — Sensory navigation on small screens)

- Reach every Sensory section and choose the map, session preview, direction,
  status and motion settings on a phone without scrolling sideways.

### Changed (2026-12-20 — WebAssembly bindings)

- Grouped the WebAssembly wrappers by domain, keeping the existing crate exports and JavaScript
  entry points for audio, convolution, harmony, physics, sensors, loopback and tactile devices.

### Changed (2026-12-20 — browser engine rebuild)

- Rebuilt the browser and audio worklet WebAssembly modules from the reorganised
  Rust sources. The JavaScript bindings, TypeScript declarations and exported
  interface remain unchanged. The audio worklet binary remains 118,523 bytes.

### Changed (2026-12-20 — deterministic browser sampling)

- Rebuilt the browser and audio worklet WebAssembly modules with the shared
  random number generator. The JavaScript bindings, TypeScript declarations
  and exported interfaces are unchanged. The worklet now uses 118,926 bytes.

### Changed (2026-12-20 — WebSocket documentation coverage)

- CI now checks every Python module in `fluctara.ws` for full docstring coverage. The check includes private functions and nested callbacks that handle sensor data, room membership and connection shutdown.

### Fixed (2026-12-19 — CLI module discovery and IMAP intake)

- Importing the CLI entry module during store discovery no longer parses the
  caller's arguments or exits the process.
- IMAP intake requires a readiness report for the configured host and port.
  Regenerate older reports with `ops mail-readiness` before polling. For a
  custom server, set `FLUCTARA_IMAP_HOST` and `FLUCTARA_IMAP_PORT` to match
  the probe. The default remains `mail.webhouse.sk:993`.

### Changed (2026-12-19 — lint every tracked Dockerfile)

- CI and local preflight run Hadolint 2.16.1 on all tracked Dockerfiles, including the development container.
  Run `bash tools/lint_dockerfiles.sh` to reproduce the check locally.

### Changed (2026-12-19 — separate collaboration stores)

- Each `ResearchCollabSuite` now keeps agreements, access requests, comments, dataset versions and sites
  in separate stores that write to one activity feed. Existing imports from
  `fluctara.researchcollab.suite` and the public method signatures are unchanged.

### Added (2026-12-19 — interactive sensory atlas)

- Explore sensory pathways on the public body map in two or three dimensions.
  Direction arrows and labels distinguish illustrative feedback from blocked
  paths. The diagram remains available when 3D rendering is unavailable.

### Changed (2026-12-19 — therapy modules)

- Separated scripted sessions, profiles and mood history, text analysis,
  exercise recommendations, content and questionnaire scoring into dedicated
  modules. Existing callers can continue to use `fluctara.therapy.suite` and
  `TherapySuite`. The stored session and profile formats are unchanged.

### Changed (2026-12-18 — the server's copy of the app's consumption snapshot follows the app's client split)

- `src/fluctara/api/v1/app_api_consumption.json` is copied again from the app's
  `config/api-consumption.json` at each step of the app's backend client split. That split
  moved the client out of `src/lib/api.ts` into one module per domain under
  `src/lib/api-client/`. The copies were taken at app commits `d118e23`, `bf9bec0` and
  `ed79315`, and at `be689e1`, which gave the context readiness evaluation its own module.
  `surface_ledger.py` records `be689e12d37dae63c8baf3ff0a2e12494c3a358d`. Each operation is now
  attributed to its domain module. No operation or method was added or removed.

### Changed (2026-12-18 — the command line is organised by area)

- `fluctara.cli` is now a package. `fluctara ops` has one module per area in
  `fluctara.cli.ops`: SQLite safeguards, disaster recovery, audio routing, the evidence
  store, mail and stored-data maintenance. Each area registers its own subcommands and
  handlers. `generate` and `calibrate` live in `fluctara.cli.session`, `conformance` and
  `edge-sync` in `fluctara.cli.replay`, and the artefact writer in
  `fluctara.cli.artefacts`.
- Every command, option, default and help text is unchanged, and so is
  `python -m fluctara.cli`. An ops command now imports only its own area's operations
  modules; the shared error handling still imports the SQLAlchemy, SQLite backup, safety
  gate, evidence-store and PHI seal error types for every ops command.

### Changed (2026-12-18 — the closed-loop engine's trust gate, RR baseline and slow-wave state get their own modules)

- Inside the Rust closed-loop engine, four parts move into modules of their own: the trust
  gate, the adaptive RR baseline, the slow-wave sleep stimulation state and the default
  oscillator programme. Behaviour does not change.
- The shipped WebAssembly engines are rebuilt from the reorganised sources with the recorded
  toolchain: the worklet engine is 118,490 bytes, still under its 120,000-byte budget. A
  clean rebuild reproduces both byte for byte.

### Changed (2026-12-18 — the closed-loop engine renders each quantum in named stages)

- The Rust closed-loop engine's render step is divided into one method per stage: the sensor
  readout, the route refusal, one renderer per mode, the phase advance, the oscillator twin
  and the safety scale. The rendered audio and telemetry are unchanged bit for bit.
- The shipped WebAssembly engines are rebuilt from these sources: the worklet engine is
  118,523 bytes, under its 120,000-byte budget. The worklet quantum benchmarks are re-measured
  as base/head pairs in the closed-loop benchmark page.

### Changed (2026-12-18 — the coverage and docstring floors rise to the last green measurement)

- The combined coverage floor rises from 99.87 % to 99.94 %: run 50250787526 at 39843cb8
  measured 162,579 of 162,665 statements and branches (99.9471 %).
- The unit-lane floor rises from 99.73 % to 99.75 %, under the 99.76 % that the same run
  reported at two decimals. `make coverage` uses the same floor.
- The interrogate docstring floor rises from 87.978618 % to 88.65754 % (15,414 of 17,386
  items). The target is 100 %: every green run that measures more raises a floor again,
  and no floor is ever lowered.

### Changed (2026-12-18 — the docstring floor rises to the share the last green run measured)

- The interrogate docstring floor rises from 88.65754 % to 88.982712 %: 15,596 of 17,527 items at `a94b6367`, whose run 50323370340 was green and reported 89.0 %. The documented wearables bridges brought most of the gain. The target stays 100 %, and no floor is ever lowered.

### Fixed (2026-12-18 — an experience import from a changed account is refused cleanly)

- `POST /api/v1/studio/experience-bundles/import` now applies its expected-account check (`X-Fluctara-Account-ID`) after the whole upload has been read. It used to refuse first and close the connection with upload bytes still unsent. A proxy writing those bytes then reported a connection reset, and the app showed its generic failure instead of "The project, reference or retry identity changed". The answer is still 409 with the same detail.
- Because the check now waits for the whole upload, a request from a changed
  account that has another fault gets that fault's answer first. That means 415
  for a file that is not ZIP, 413 or 422 for a declared or read length outside
  its bound, or the processing timeout. The 409 also comes after the server has
  created the signed-in owner's private working directory, if it was missing,
  and spooled the upload into private temporary custody. That custody is closed
  on the refusal, and nothing is imported or saved.

### Fixed (2026-12-18 — a group session socket that moves to another room leaves the previous one)

- A `/ws/group` socket that created or joined another room stayed registered in the room it came from:
  - it kept receiving that room's presence frames;
  - it kept the room's backplane channel open;
  - it lingered there after disconnecting.
- Moving now releases the previous room exactly as a disconnect does: the seat stays, and the others hear `participant_left`.
  - A refused create or join leaves the socket where it was.
  - Joining the same room releases nothing.
  - A membership the room had already dropped is cleared without a second announcement.
  - Another socket of the same account keeps its own presence.

### Fixed (2026-12-18 — an ops artefact path held by a dangling link is refused before any work)

- Every `fluctara ops` command that writes an evidence artefact checks the artefact path,
  and its temporary file, before it starts. That check used `Path.exists()`, which reports
  a symbolic link to a missing target as absent. A migration, rollback, drill, probe,
  re-seal or partner-key run therefore did all of its work and was refused only at the end,
  when the final hard link could not replace the link. The check now counts any link as
  existing, so the command stops before the work with the same "refusing to overwrite
  evidence artefact" message and leaves the link alone.

### Changed (2026-12-18 — the protocols router is organised by protocol family)

- `fluctara.api.v1.protocols` is now a package with one module per protocol family:
  generated audio, protocol information, templates, individual alpha frequency,
  theta-gamma coupling, the autonomic nervous system, the breath pacer and generic
  sessions. The pieces they share are in `fluctara.api.v1.protocols.routing`. Each
  family registers on its own router under `/api/v1/protocols`, and the package's
  `router` includes them in the former order.
- Every route, request model, response and OpenAPI operation is unchanged, and so are
  the four queued audio generators and the template audio render. The package
  re-exports every name the former module defined.

### Fixed (2026-12-18 — the Rust public API comparison checks every library crate)

- The CI step that compares the public Rust APIs with their Git base checked
  nothing. `cargo semver-checks --workspace` skips every crate with
  `publish = false`, and every crate in the workspace is unpublished, so the
  step cloned the base and exited 0 without a single check. The new
  `tools/check_rust_semver.py` names each library crate explicitly. It reads
  the library crates of both revisions from `cargo metadata`, the base's from
  its own copy of the workspace taken from Git, so a member anywhere counts
  and a binary-only package counts on neither side. It fails unless the
  report shows every named crate checked, when the comparison fails, when
  nothing is left to compare, and when a library crate present at the base
  has gone. A crate added since the base is listed and not compared.
- The gate now fails on real breaks. Run against 2026-12-04, it reports 19
  crates checked, the new worklet crate listed, and several breaking
  changes, among them a removed function and enum variants added. Those
  changes landed while the step was empty. Against the main commit of
  2026-12-18 it checks 20 of 20 crates and passes. A deliberate breaking change
  to a crate's public API now needs a new version of that crate.

### Changed (2026-12-18 — the theta-gamma session domain leaves the router)

- The theta-gamma session domain moved from `fluctara.api.v1.thetagamma` to the new
  package `fluctara.protocols.theta_gamma_sessions`. It covers the coupling modes,
  cognitive targets and phases, the parameter, protocol and session records, the six
  cited protocols, the IAF personaliser, the session manager and the coupling service.
- `fluctara.api.v1.thetagamma` keeps the process-wide service, the request models and
  the routes, and re-exports every name it defined. The routes, their OpenAPI operations
  and the session limits are unchanged, and the package imports nothing heavy.

### Fixed (2026-12-18 — the wearables compatibility surface keeps its pre-split public names)

- The split of the wearables compatibility service into one bridge per provider (`d1f77ef4..cb5e1394`) removed 158 public Python names. CI run 50307851213 on `cb5e1394` failed its public API comparison for that reason. They are importable again:
  - `fluctara.devices.wearables_compat` again exports the Terra constants, the two webhook errors, `reset_terra_replay_cache` and the six records.
  - Its `WearablesCompatibilityService` again has all 67 provider methods by their old names. Each delegates unchanged to its bridge.
  - `fluctara.api.v1.wearablescompat` again exports every route function and request model.
- New code calls the bridges (`service.apple_watch.status()`) and imports from the provider modules.

### Added (2026-12-17 — the development container is built and checked in CI)

- A new CI job, `development-container`, uses the container the way an editor does:
  - it builds the image from `.devcontainer` with its pinned base images;
  - it runs the post-create command as the non-root development user over the checkout;
  - it then runs the environment checks CONTRIBUTING lists (`fluctara --version`, `ruff --version` and the `fluctara-types` Rust tests).
- Until now the container was only checked by a one-off replay on real hardware.
- A test keeps the job, `devcontainer.json`, the Dockerfile and CONTRIBUTING in step.

### Changed (2026-12-17 — fNIRS mapping and the v3 clinical statistics under the biometric choice)

- `POST /api/v1/fnirs/mapping/activation` and `POST /api/v1/fnirs/mapping/heatmap`
  map supplied values that may be brain readings, so they now require the
  caller's `PUR-BIOMETRIC` choice and answer 403 `privacy_choice_required`
  without it (owner decision 2026-12-16). Their `GET` forms map a fixed example
  and stay open.
- `POST /api/v3/clinical/statistics/effect-size`, `/t-test` and
  `/responder-rate` require the same choice, like their
  `/api/v1/clinicalvalidation/statistics/*` twins. Nothing these routes receive
  is stored.

### Added (2026-12-17 — Pyright as a second type checker)

- CI's mypy job now also runs Pyright 1.1.414 over `src/fluctara`, in standard mode, and preflight runs it too.
  - The configuration lives in `[tool.pyright]`.
  - Pyright comes from a new hash-locked set, `requirements-ci-pyright-py3.14.txt`.
- Getting to zero errors took 266 fixes. None changes behaviour, and no suppression comment was added:
  - Optional imports are declared for type checkers through `TYPE_CHECKING`: the engine, pylsl, Prometheus, OpenTelemetry, BrainFlow, Bleak, Sentry, Redis and others.
  - Protocol methods get stub bodies.
  - Narrowing is made explicit where library annotations are incomplete.
- Three small robustness fixes came out of it:
  - The audio admission answers 429 instead of risking a NameError.
  - The password-breach check and the S3 recovery export import their clients before the `try` whose handlers name them.

### Added (2026-12-17 — ShellCheck for every tracked shell script)

- The configuration lint job now runs ShellCheck 0.11.0 over every tracked shell script.
  - It covers the deployment, development-container, operations and tool scripts: 19 today.
  - Before, ShellCheck only checked workflow run blocks.
  - The release comes from the hash-locked lint set (shellcheck-py 0.11.0.1). The step refuses an older copy on the runner.
- A frozen pre-commit hook runs the same release on staged scripts.
- All 19 scripts already pass the default rules, so no script changed.

### Added (2026-12-17 — tactile transducer profiles and the vibration-dose limiter)

- `fluctara-audio` gains `tactile_profiles`: primary-source calibration profiles for 17
  vibroacoustic transducers. They cover Woojer, SUBPAC, Dayton Audio, Clark Synthesis,
  ButtKicker, Sensiks, Razer and a generic bounded profile, plus Shokz air+bone phase routing.
- The profiles shape tactile output inside `[25, 80] Hz` and at or below `-12 dBFS`, ahead of
  a single physiological-safety scale point. Unpublished vendor figures stay explicitly
  `Unknown`.
- ISO 2631-1 (`W_k`, `W_d`) and ISO 5349-1 (`W_h`) vibration-dose tracking with a monotonic
  cosine taper. An uncalibrated transducer's dose carries a digital-proxy authority label.
- `fluctara.contracts.actuation` and the Python bindings expose the profiles, the shaper and the
  weighting.
- The worklet engine (`fluctara_worklet_wasm_bg.wasm`) gains a sample-accurate dose limiter
  (`tactile_dose_*`, 11 tests). It counts each sample with the level, the safety scale and the
  ceiling applied, then scales the sample by the taper. The taper never rises and reaches exact
  silence at the exposure limit value. Counting before the taper bounds the delivered dose from
  above, and counting stops once output is silent.
- The worklet binary stays under its `120,000`-byte budget (`118,443` bytes, no JavaScript
  imports).
- Both WebAssembly binaries were rebuilt with the recorded recipe on Rust 1.100.1. The
  provenance record matches the app's copy, and `wasm_provenance.py rebuild` reproduces every
  artefact byte for byte.

### Fixed (2026-12-16 — background drains and the in-memory auth database)

- With the auth stores in memory (the dev and test default), the security-notice
  worker and the passkey recovery drain no longer read the stores' one shared
  SQLite connection from their own threads. A store reset that closed that
  connection under a running drain crashed the interpreter with a segmentation
  fault. Requests still drain such a database; a named auth database, as in
  production, is drained in the background as before.

### Added (2026-12-16 — double-blind active versus sham personal studies)

- Personal studies can be created with `masking` `double_blind_active_sham`
  and an audio preset (`carrier_hz` 100-1000 Hz and `beat_hz` 1-30 Hz in 0.5 Hz
  steps, `session_minutes` 5-60) instead of two programmes. Arm A plays the
  binaural beat, arm B a matched sham without a beat; both are 20 s seamless
  loops at -16 LUFS within 0.05 LU and at most -1 dBTP true peak.
- The allocation is drawn with the system's cryptographic random generator,
  stored sealed, and committed to in the protocol, whose intervention periods
  read `concealed`. Snapshots, analyses and exports reveal it with its nonce
  once the study is completed or stopped; until then the analysis has no
  analysable period.
- New routes issue today's opaque playback ticket, return the period's sound
  without naming its arm, and confirm the playback, which the period's
  observation now needs. A database migration adds the sealed allocation and
  playback columns.

### Security (2026-12-16 — runtime image shadow-utils)

- The runtime image installs Debian's fixed shadow-utils packages, `login.defs`
  and `passwd` 1:4.17.5-0+deb13u1, for CVE-2026-150246; the base image still
  carried 1:4.17.4-2.

### Changed (2026-12-16 — SCIP synchrony and stateless statistics under the biometric choice)

- The stateless statistics that take numbers which may be body readings now
  require the caller's `PUR-BIOMETRIC` choice before they compute and answer 403
  `privacy_choice_required` without it (owner decision 2026-12-16):
  `/api/v3/research-core/analysis/ttest` and `/analysis/anova`,
  `/api/v1/clinicalvalidation/statistics/effect-size`, `/t-test` and
  `/responder-rate`, and `/api/v1/federated/stats/private`. Nothing they receive
  is stored.
- A SCIP session record (`POST /api/v3/scip/sessions/{session_id}/record`) that
  carries measured synchrony (`pre_session_r_global`, `post_session_r_global`,
  `peak_r_global`) needs the `PUR-BIOMETRIC` choice; a record of settings alone
  does not. The SCIP reads (timeline, history, recommendations, predictions,
  optimisation and protocol analytics) show the synchrony only while the choice
  allows collection; the right-of-access export still returns what is held.
- Withdrawing `PUR-BIOMETRIC` clears the synchrony of the account's SCIP session
  records and keeps the sessions and their settings.

### Changed (2026-12-16 — personal study health records under the biometric choice)

- Personal self-tracking studies keep observations, deviations and the text of
  adverse events and stops only while `PUR-BIOMETRIC` allows collection.
  Without it, recording an observation, a deviation or an adverse event below
  the stop threshold answers `403` `privacy_choice_required`.
- A manual stop, or an adverse event at or above the stop threshold, always
  stops the study. Without the choice only a fixed sentence is kept; an adverse
  event becomes a service-recorded safety stop with no description and no
  severity.
- Without the choice, study lists, snapshots, analyses and exports leave the
  observations, deviations and reported text out.
- Withdrawing or refusing `PUR-BIOMETRIC` deletes these health records and
  reduces stops to their fixed sentences; protocol, schedule, status and safety
  vetoes stay, so a study can continue after a new grant.

### Changed (2026-12-15 — GENUS cognitive results kept only under their own choice)

- A new optional purpose, `PUR-COGNITIVE` (explicit grant, notice version
  `2026-12-15.1`), governs the GENUS cognitive battery's results, as the owner
  decided for health data under GDPR Article 9. Every `/api/v1/genus/assess/*`
  and `/api/v1/genus/score/*` route answers 403 `privacy_choice_required`
  without it and keeps nothing.
- Kept results are stored, sealed at rest, survive a restart and remain the
  baseline of later results of the same test. They were held in process memory
  before and lost on every restart.
- Withdrawing or refusing `PUR-COGNITIVE` deletes the stored results
  (`RET-COGNITIVE`, retention registry `2026-12-15.1`); account erasure deletes
  them too. Each kept and erased result appears in `GET /api/v1/privacy/audit`
  without any score.
- `GET /api/v1/genus/results` now also names each result's `phase`.
- The purpose registry version is `2026-12-15.1`; clients sending context events
  read it from the context schema as before. Decisions for the other purposes
  keep their notice versions and stay valid.
- The group research export tool asks the processing gate with each purpose's
  own notice version instead of the registry version, so a current grant still
  counts after the registry version moved.
- `fluctara.api.v1.genus.erase_user_data` is removed: GENUS keeps no process
  memory, and account erasure deletes the stored results with the generic store.

### Changed (2026-12-15 — consent for EVS and individual alpha frequency)

- EVS and IAF inputs require biometric consent, including one-time calculations. Withdrawal removes scores and derived state while preserving separate session fields and safety flags.
- Clients must now post a JSON body containing `peak_evs` to both washout peak routes. A query value alone returns 422.

### Fixed (2026-12-15 — linear-time scans of card text and LSL headers)

- The resonance-card privacy scan matches e-mail addresses with bounded
  repetitions, and the LSL header reader strips comments and splits tags in one
  pass. Crafted input could make both take quadratic time.
- An LSL header with a `<` that is never closed is refused as malformed; it was
  skipped.

### Fixed (2026-12-15 — LSL header tags are parsed in one pass)

- The LSL header reader splits each tag into its parts with one forward scan.
  A tag with a long run of spaces could make the former pattern take
  quadratic time. Accepted and refused tags are unchanged.

### Changed (2026-12-15 — mail readiness probes require TLS 1.2)

- The SMTP and IMAP readiness probes set TLS 1.2 as the lowest protocol version
  they accept, instead of relying on the interpreter default.

### Changed (2026-12-15 — profile import reasons never echo decoder errors)

- A profile document that cannot be read is answered with a reason worded by
  the importer: the JSON position, or a fixed sentence when a decoder fails.
  The text of a library exception is no longer returned.

### Changed (2026-12-15 — each processing purpose has its own notice version)

- Every purpose in the privacy registry carries a `notice_version`, published
  in `GET /api/v1/privacy/registry`. A consent decision is current only under
  the version of its purpose, so revising one notice leaves the decisions for
  the other purposes in force.
- `POST /api/v1/privacy/consent` and `/processing/check` accept a request
  without `notice_version` and use the purpose's current one; a request naming
  an earlier version is refused as before.
- `GET /api/v1/privacy/consent` adds `current_notice_version` and reports a
  decision taken under an earlier notice as `missing`. It reported such a
  decision as `granted`.
- A `privacy_choice_required` refusal names the purpose's `notice_version`.
- A body-profile revision is checked against the notice version of its own
  purpose.

### Changed (2026-12-15 — dependency floors and typing objects for Python 3.14)

- The lowest supported pydantic is 2.12.1, NumPy 2.3.2 and SQLAlchemy 2.0.41:
  the first releases that install and run on CPython 3.14. pydantic 2.10 needs
  a pydantic-core that does not build for 3.14 and 2.12.0 cannot build one of
  the models; NumPy 1.26 does not build for 3.14; SQLAlchemy before 2.0.31
  fails on import and before 2.0.41 cannot build the mapped models.
- Public type aliases (`FrameEnvelope`, `ActuationContract`,
  `ActiveSensingContract`, `ParameterValue`, `ParameterPoint`,
  `ChannelSamples`, `EvidenceValue`, `MessageClass`,
  `OptionalMailPurpose`) are `type` statements, and `BaseRepository` and
  `AccountState` declare their type parameters in the class header instead
  of subclassing `typing.Generic`; the module-level `TypeVar` objects `T`
  and `Result` they replaced are gone. Code that subscripts these names in
  annotations is unaffected.

### Changed (2026-12-15 — Python 3.14 in production, 3.15 as the next version)

- Fluctara requires CPython 3.14 or newer (`requires-python = ">=3.14"`).
  Production, the container image, the dev container, coverage and every
  quality gate run 3.14.10; CI runs the full suite on 3.15.2 as the next
  version. CPython 3.11, 3.12 and 3.13 are no longer supported, and their
  locks, wheels and CI lanes are removed.
- The native engine wheels are built for CPython 3.14, free-threaded 3.14
  and 3.15.
- `deploy/setup.sh` installs the production interpreter through uv from the
  hash-locked `deploy/requirements-uv.txt`, because Ubuntu 24.04 ships no
  CPython 3.14. `deploy/update.sh` refuses, before any change, a release whose
  Python floor differs from the interpreter of the live environment;
  `deploy/README.md` describes moving an existing host.
- On CPython 3.15 the HDF5 test extra builds h5py 3.16.0 from its hash-locked
  source distribution, since no 3.15 wheel is published.

### Fixed (2026-12-14 — account stores can be dropped by any thread)

- An account store dropped by another thread than the one that opened a
  connection closes that connection.

### Fixed (2026-12-14 — account stores close their worker connections)

- The refresh-token, MFA, e-mail verification and passkey stores and the
  login and MFA attempt guards close a worker thread's SQLite connection when
  that thread exits, as the user store does.
- `LoginGuard`, `MFAAttemptGuard` and `AuthAuditStore` gain `close()`, and
  `reset_user_store()` closes them with the other account stores.

### Fixed (2026-12-14 — account stores no longer crash the interpreter when dropped)

- Creating and dropping account stores in the main thread while other threads
  used stores of their own could end the process with a segmentation fault.
  The defect was introduced on 2026-12-14 and never released.

### Fixed (2026-12-14 — account stores close a main-thread connection when dropped)

- An account store built and dropped in the main thread without `close()`
  closes that thread's SQLite connection when the store is dropped.

### Fixed (2026-12-14 — Alembic schema parity alignment and CI gate)

- Added reversible head migration `f9a0b1c2d3e4` creating `notification_preferences` and `notification_rules`, adding the seven extended `notifications` columns, backfilling and enforcing `nullable=False` on legacy server-defaulted columns across `generic_store`, `notification_escalation_policies`, and `questionnaire_responses`, and aligned ORM index declarations in `commerce.py` and `personalisation.py` so `alembic check` passes cleanly.
- Added `tools/check_alembic_drift.py` and wired it into `tools/preflight.py` and `.github/workflows/ci-static-analysis.yml` (plus live PostgreSQL verification in `tests/integration/test_postgres_parity.py`) so unmigrated ORM schema drift fails locally and in CI.

### Fixed (2026-12-14 — Audiovisual encoder timeout and subprocess tests)

- Wait on `encode_phase_cycle` with a validated positive finite `timeout_seconds` deadline before reading diagnostic `stderr` so stalled encoders cannot block indefinitely while holding `stderr` open, while preserving `close_process_pipes` cleanup and child reaping across broken pipes, partial scans, and timeouts.
- Replaced patched subprocess stubs in `tests/unit/test_programme_video_media.py` with real executable subprocess boundary, small-frame dead-encoder, and file-descriptor leak checks, completed audiovisual media docstrings, and documented audiovisual subprocess transport in `docs/manual/api/programmes.md` and `docs/sphinx/api/programmes.rst`.

### Fixed (2026-12-14 — resetting the account stores closes them)

- `reset_user_store()` closes the user, refresh-token, MFA, e-mail
  verification and passkey stores it drops: the calling thread's connection,
  and the shared connection of an in-memory store.

### Fixed (2026-12-14 — billing and export stores close when dropped)

- The listening store, the resource ledger, queue and results, and the Studio
  export store close their SQLite connection when the store is dropped
  without `close()`.

### Added (2026-12-14 — Live Redis service container job in integration CI)

- Added a pinned `redis:7.4-alpine` service container job (`redis`) to `.github/workflows/ci-integration-runtime.yml`, registered it in `tools/ci_workflow_policy.json` and `tools/ci_command_parity.json`, and added `tests/integration/test_redis_service_parity.py` to exercise shared counters, webhook replay storage, safety flight-bundle storage and cross-worker WebSocket pub/sub against live Redis without skip markers.

### Fixed (2026-12-14 — film renderers close the encoder's pipes)

- The film and programme-video renderers close the encoder's pipes and wait
  for the process on every path. A refused or interrupted encode left the
  error pipe open.

### Fixed (2026-12-14 — the ephemeris file is closed with its reader)

- `SpkEphemeris` closes its JPL file when the reader goes away, including when
  the process-wide cache that holds it is cleared, and gains `close()`.

### Changed (2026-12-14 — output generators return owned double buffers)

- `RustNoiseGenerator.generate`, `RustBinauralGenerator.generate`,
  `RustIsochronicGenerator.generate` and `RustGenerativeEngine.generate` of the
  compiled engine return an owned `array('d')` per channel instead of a Python
  list (a pair of arrays for the binaural generator). The samples are the same
  values. Code that needs a list calls `list(channel)`.
- Measured on one workstation core of a shared host: a call takes 20 to 72 %
  less processor time across 65,536 to 4,194,304 frames; at two million samples
  other Python threads pause for 11 to 13 ms (27 to 64 ms with the lists).

### Added (2026-12-14 — Hypothesis property qualification for DSP, privacy and billing)

- Added deterministic Hypothesis property suites in `tools/qualification/test_dsp_invariants_properties.py`, `tools/qualification/test_privacy_invariants_properties.py` and `tools/qualification/test_billing_invariants_properties.py` covering compiled DSP bounds and spectral/eigendecomposition invariants, minimised consent-proof isolation and retention expiry, offline Ed25519 listening leases, durable grant authority transitions and Standard Webhooks Polar signature verification.
- Wired all three property suites into `.github/workflows/defensive-testing.yml` under `mypy --strict` and `pytest --hypothesis-show-statistics`.

### Security (2026-12-14 — runtime image raises fixable system packages)

- The runtime image installs the fixed Debian revisions of the C library,
  OpenSSL and Zstandard. The base image carried nine fixable high severity
  findings.

### Fixed (2026-12-14 — in-memory stores close their shared connection when dropped)

- An in-memory account, audit, claim, delivery-receipt, evidence-graph,
  closed-loop mirror or shared-counter store closes its shared SQLite
  connection when the store is dropped without `close()`.

### Changed (2026-12-14 — language drafts follow the privacy policy)

- The nine draft language tables (de, sk, fr, it, cs, pl, ru, zh-Hans, ja)
  carry the privacy policy's current retention paragraph, with the sentences on
  the three-year proof of consent decisions, and its current date. Every
  translatable string of the site has a draft in every table again.
- The editions stay unpublished: a language is built for the public site only
  after a reviewer records its approval.

### Fixed (2026-12-14 — mail readiness probe reports connection failures)

- The SMTP and IMAP readiness probes report a refused, reset or timed-out
  connection, and a failed SMTP write, as a readiness finding. They raised
  the socket error itself, which ended the whole readiness run.

### Fixed (2026-12-14 — manual index for language models is current)

- `docs/manual/llms.txt` matches the manual again.

### Changed (2026-12-14 — runtime lock follows the refresh)

- The runtime requirement lock that the container and the deployment scripts
  install, and its SBOM, are regenerated at the refreshed versions. The
  generators move to uv 0.13.15 and cyclonedx-bom 9.0.2.

### Added (2026-12-14 — WebAssembly target build and tests in Rust validation CI)

- Added a `wasm32` mode to `tools/run_rust_validation.sh` that runs the `fluctara-wasm` and `fluctara-worklet-wasm` library unit tests, builds both crates for `wasm32-unknown-unknown --release --locked`, checks their WebAssembly v1 binary headers and writes a verified `wasm32-validation.json` summary.
- Enrolled `wasm32` in the `native-checks` matrix of `.github/workflows/rust-validation.yml` with the pinned Rust 1.100.1 `wasm32-unknown-unknown` target, backed by unit tests in `tests/unit/test_run_rust_validation.py`.

### Added (2026-12-14 — Safety-module mutation testing and ratchet)

- Expanded scheduled mutation testing to cover the Python safety flight-recorder module (`src/fluctara/safety/flight_recorder.py`, 189/207 viable Python mutants caught alongside `embed/contract.py`) and the Rust physiological safety supervisor (`fluctara-closedloop/src/safety_supervisor/mod.rs`, 87/154 viable Rust safety mutants caught).
- Extended `tools/mutation_ratchet.py` and `tools/mutation_baseline.json` to fail closed on `safety_rust` regressions or missing reports, wired the supervisor mutation step into `.github/workflows/defensive-testing.yml`, and added full-coverage unit suites for the ratchet and daemon-free flight-chain verification.

### Fixed (2026-12-14 — single-connection stores close when dropped)

- The billing, mail, inbound-mail, session, outcome, adverse-event, ARSIS
  profile, rights-job, replay and flight-bundle stores close their SQLite
  connection when the store is dropped without `close()`.

### Fixed (2026-12-13 — Adaptive session identifiers)

- Reject empty identifiers, URL dot segments, slashes and ASCII control
  characters before allocating an adaptive session. Clients can still
  use names containing spaces and Unicode by encoding each path segment.

### Fixed (2026-12-13 — Session blueprint ratings)

- Session recommendations and rating summaries rank completed sessions
  before rounding. Incomplete sessions remain in history.
- Plan context and template overrides reject body readings. Record them
  with consent in outcome metrics instead.
- Concurrent plan and template requests respect the account limits.

### Fixed (2026-12-13 — Session analytics)

- Session analytics now order history and group days in UTC. Lifetime
  reports include all retained sessions. Charts and trends honour the
  selected metric and improvement uses paired ratings.
- Biometric comparisons follow observation time even when sessions arrive
  out of order. Invalid intervals and nonnumeric readings are refused
  before storage.

### Fixed (2026-12-13 — ANS session completion)

- ANS sessions retain their first completion time and final readings across
  repeated end and advance requests. Updates after completion or with an
  earlier elapsed time return HTTP 409. Send elapsed seconds as a JSON
  number. Booleans and numeric strings now return HTTP 422.

### Changed (2026-12-13 — Fail-closed app API consumption snapshot check)

- `tools/check_app_api_consumption.py` now fails closed with exit status `1`
  and writes a diagnostic to standard error when the sibling `fluctara-app`
  checkout or its `config/api-consumption.json` snapshot is absent, rather than
  printing a notice and exiting `0`. Both check mode and `--update` fail closed
  without modifying the local copy; callers with the sibling repository at a
  different path pass `--app-root`.
- Updated the API surface ledger manual and Sphinx reference pages alongside
  unit tests to document and enforce the fail-closed contract.

### Fixed (2026-12-13 — Chakra assessment sessions)

- Closing an assessment preserves the first result. Later log entries and
  repeated completion requests return HTTP 409. Withdrawing biometric
  consent still clears readings from completed sessions.
- Invalid frequencies, durations, chakra numbers and malformed layer
  lists now return HTTP 422 before storage. Send biofeedback readings
  as finite JSON numbers.

### Fixed (2026-12-13 — Body atlas catalogue)

- Pass a meridian ID from the catalogue directly to the acupoint filter.
  Both atlas paths accept IDs and abbreviations regardless of case and
  publish the same response schemas in OpenAPI.

### Fixed (2026-12-13 — Personal audio schedule strict contracts and solar week validation)

- Hardened `SchedulePreferences` and `build_week()` in `src/fluctara/scheduling/audio_schedule.py` to enforce strict integer, boolean, string, wall-time, and finite paired coordinate inputs; reject unpaired or out-of-range coordinate overrides and non-boolean `include_brac`; ignore boolean and non-finite (`NaN`/`inf`) tracker readings during daily trend aggregation; and normalise legacy stored rule payloads (including `rules: null` and retired keys) in `AudioScheduleStore.get()`.
- Completed remaining docstrings across `fluctara.scheduling.audio_schedule` and `tests/integration/test_audio_schedule.py`, replaced patched environment variables with standard-library environment management, raised `audio_schedule.py` scoped coverage from 94% to 100% dual-environment statement and branch coverage, and updated `docs/manual/api/audio-schedule.md` and `docs/sphinx/api/audio-schedule.rst` with SPDX headers, heading parity, and Sphinx `automodule` coverage.

### Fixed (2026-12-13 — Audiovisual film timeline finite and boolean validation)

- Hardened `src/fluctara/audiovisual/film_timeline.py` so `CaptionCue`, `FilmProfile`, `four_oscillator_profile()`, `app_trailer_profile()`, `coherence_control()`, `order_parameter()`, `oscillator_frame()`, and `srt_timestamp()` fail closed with `TimelineError` on booleans, non-integer dimensions/frame rates/indices, non-finite (`NaN`/`inf`) floats, zero/negative film durations, non-boolean orientation flags, and non-tuple or non-`CaptionCue` caption collections.
- Completed remaining docstrings across `fluctara.audiovisual.film_timeline`, `tests/unit/test_programme_video_audio.py`, `tests/unit/test_programme_video_manifest.py`, and `tests/unit/test_programme_video_plan_visuals.py` at 100% dual-environment statement and branch coverage, and documented channel film timelines with Sphinx `automodule` coverage in parity across `docs/manual/operations/public-storefront.md` and `docs/sphinx/operations/public-storefront.rst`.

### Fixed (2026-12-13 — BIDS recording identity)

- EEG exports reject conflicting participant IDs and recognise matching
  fields in any letter case. Session zero and an unlabelled session now
  produce separate BIDS runs.

### Fixed (2026-12-13 — BIDS sample timing)

- EEG exports read timestamps without a time zone as UTC, keeping run
  order and sample rates consistent across servers. Conversion refuses
  timing values that cannot be stored in the BrainVision recording.

### Fixed (2026-12-13 — BrainVision labels)

- BrainVision now keeps channel names aligned with their samples even
  when header entries are out of order. Channel names and marker
  descriptions retain commas. Duplicate or missing channel numbers
  stop the import.

### Fixed (2026-12-13 — BrainVision amplitude scaling)

- Imported EEG values now reflect each BrainVision channel's resolution.
  The reader rejects invalid scales and samples that would overflow or
  silently round to zero during conversion.

### Fixed (2026-12-13 — BrainVision recording integrity)

- BrainVision rejects samples that would overflow or round to zero and
  checks marker timing before replacing recording files. The writer
  packs one frame at a time and the reader decodes blocks of frames.

### Fixed (2026-12-13 — CGP enhanced forecast contracts)

- `POST /api/v2/cgp-enhanced/daily-forecast` now enforces strict JSON types,
  rejects unknown fields and non-finite `transits` values with HTTP 422, and
  filters `current_retrogrades` to trimmed, deduplicated retrograde-capable
  planets (`mercury` to `pluto`), excluding non-retrograde luminaries.
- `/api/v2/cgp-enhanced/*` path lookups now trim outer whitespace, return
  detached deep-copied catalogue snapshots, publish strict OpenAPI schemas,
  and are documented in both cosmic-ephemeris API guides.

### Changed (2026-12-13 — ShellCheck in workflow linting and Python full-coverage check)

- Extracted the 160 graduated 100.00% module coverage checks from `.github/workflows/ci-coverage-evidence.yml` into `tools/verify_full_coverage_modules.py`, loading the combined `.coverage` database once and reporting every failing or unmatched group in one pass.
- Re-enabled ShellCheck inside Actionlint in `.github/workflows/ci-static-analysis.yml` and `tools/preflight.py` now that the large inline coverage shell block is no longer embedded in YAML.
- Added `tools/verify_full_coverage_modules.py` to the workflow-governance 100.00% coverage gate in `.github/workflows/ci-static-analysis.yml` and recorded the command parity entries in `tools/ci_command_parity.json`.

### Fixed (2026-12-13 — Cloud protocol visibility)

- Only the owner can rate a private or friends-only cloud protocol. Other
  accounts receive the same 404 as for a missing protocol. Logging out now
  closes access to backups, sharing and rating in one operation.

### Fixed (2026-12-13 — Data collection)

- The bundled Data & GDPR panel now loads consents, exports JSON and
  deletes collection records for the signed-in account. It explains
  which consent proofs remain and clears the form after deletion.
- Send scores as JSON numbers and ratings as integers. Quoted numbers,
  boolean scores or ratings and non-finite readings now return 422.
  The panel rejects fractional ratings instead of truncating them.

### Changed (2026-12-13 — dependency and toolchain refresh)

- Every hash-locked Python profile is regenerated at the newest releases older
  than one day: 33 packages move, among them FastAPI 0.168.0, cryptography
  51.0.1, SQLAlchemy 2.1.10, uvicorn 0.56.0 and the OpenTelemetry 1.46 line.
  The exact pins move to mypy 2.4.1, maturin 1.16.0, ruff 0.17.7, Playwright
  1.66.0, Hypothesis 6.173.2, mutmut 3.10.0, pip 26.3.1 and reuse 6.3.0.
- The Rust lock takes 46 compatible crate updates, and the shipped WebAssembly
  engine and the per-crate SBOMs are rebuilt from it with cargo-cyclonedx
  0.5.10.
- CI installs uv 0.13.15 through setup-uv 10.4.2, and cargo-audit 0.23.0; the
  CodeQL and Rust toolchain actions move to their current revisions.
- The wasm-bindgen family stays at 0.2.129 and the Stripe SDK used for type
  checking at 15.6.1.

### Fixed (2026-12-13 — Discovery request validation)

- Reject invalid scores, elapsed times and non-finite washout inputs
  before calculation or storage. Both washout URL forms use the
  authenticated account and share the same validation.
- Correct the insights URL and the examples in both API references.
  Exercise biometric consent and withdrawal through the privacy API.

### Fixed (2026-12-13 — Encrypted edge runtime store custody)

- Hardened `EdgeRuntimeStore` constructor and query contracts: `runtime_id` now validates against the closed `Identifier` grammar (`1–128` lowercase ASCII characters), `max_pending_events` and `pending_events(..., limit)` reject boolean arguments, `redact_with_deletion_receipt()` validates a 64-character lowercase SHA-256 `receipt_sha256` digest, and constructor validation executes before directory creation or SQLite file initialisation.
- Hardened `EdgeRuntimeStore.verify_integrity()` and record decryption to authenticate every stored package row with its monotonic `1..N` predecessor chain and metadata bindings, enforce contiguous `1..N` event sequence integrity and valid header/state flags, reject unacknowledged deletion tombstones and non-bytes ciphertext envelopes with `EdgeStoreError`, complete docstrings and full statement/branch coverage across `fluctara.edge_runtime.store` and its unit suite, and update the manual and Sphinx edge runtime guides in parity.

### Fixed (2026-12-13 — Device routers defer the device stack again)

- Importing the device HTTP and WebSocket routers no longer loads the device
  catalogue, the orchestrator and the BrainFlow adapter at server start. The
  BrainFlow ExG montage request models moved to `fluctara.contracts.exg_montage`;
  `fluctara.devices.exg_montage` still exports them and keeps the function that
  applies a montage. The two startup tests that guard deferred device imports
  pass again.

### Fixed (2026-12-13 — Expansion inputs)

- Expansion session starts now require a catalogue protocol and finite
  numbers in settings. Score updates require JSON numbers from 0 to 10.
  Send `{"score":4.5}` instead of `{"score":"4.5"}`.
- Parameter previews reject intensities outside the 0 to 1 interval.
  Invalid inputs return HTTP 422 before changing session records.

### Fixed (2026-12-13 — Federated rounds)

- Federated rounds preserve finite weighted means even when intermediate
  products overflow. Submitting a member update no longer loads every
  participant record. Membership and revocation checks remain in force.
- Send nonnegative integer sample counts and a positive participant
  minimum. Numeric strings, booleans in numeric fields, blank labels and
  mixed protocol batches return 422. Unrepresentable private releases
  return 400.

### Fixed (2026-12-13 — GENUS cognitive assessment and scoring contracts)

- Hardened `/api/v1/genus` request and scoring contracts: `CognitiveScoreRequest`, `CognitiveAssessmentRequest`, and `GenusSessionRequest` now enforce `extra="forbid"`, strict integer/number/boolean validation (refusing coerced booleans and non-boolean Shulman flags), non-negative counts and timings, positive `total` and `duration_s`, trail version `A`/`B`, and `n_level` in `1–9`; `POST /api/v1/genus/score/face-name` enforces `correct <= total`, `POST /api/v1/genus/score/n-back` enforces `total > hits + misses`, and `POST /api/v1/genus/score/verbal-fluency` honours explicit `duration_s`.
- Returned detached deep copies from `GET /api/v1/genus/protocol`, replaced truthiness fallbacks with explicit `None` checks across GENUS scorers, completed docstrings and 100% dual-environment statement/branch coverage across `fluctara.api.v1.genus` and `test_genus_routes.py`, and restored manual/Sphinx parity in `docs/manual/api/clinical.md` and `docs/sphinx/api/clinical.rst` with `.. automodule:: fluctara.api.v1.genus`.

### Fixed (2026-12-13 — GENUS session tracking)

- GENUS v5 now records each session result once. Repeated completion
  requests return HTTP 409 and leave the original result intact.
- Qualifying sessions on the same UTC date count as one streak day.
  The next qualifying session after a missed day starts a new streak.

### Fixed (2026-12-13 — Group room completion)

- Repeated and simultaneous requests to end a room keep its first completion
  time, including when the host already left. Retries return the latest
  room snapshot without writing another version.

### Fixed (2026-12-13 — Integration hub contracts)

- Integration hub partner and webhook registration payloads now enforce strict
  JSON string types, reject unknown fields, validate optional `local@domain`
  contact addresses, and require `http` or `https` callback URLs with
  explicit hostnames before mutating stored records.
- Integration hub path identifiers, tier query parameters, webhook event lists,
  and explicit template category filters now reject blank, whitespace, and
  control-character values with HTTP 422, with matching constraints published
  in OpenAPI and both operator guides.

### Fixed (2026-12-13 — Partner webhook rosters)

- Webhook lists now skip entries owned by another partner. The hub
  fetches up to 500 records per query in roster order. Edits to returned
  partner and event lists no longer change stored subscriptions.
- Partner key migration reports count only successful conversions and
  preserve a concurrent operator's replacement key.

### Fixed (2026-12-13 — Immersive sessions)

- Concurrent first requests now share one journey catalogue in each
  server process, so a journey ID remains valid on the next request.
- Immersive sessions reject non-finite numbers in nested spatial and
  noise settings before saving them.

### Fixed (2026-12-13 — Protocol intelligence request contracts)

- Typed `/api/v1/intelligence` optimiser and monitor request models now reject
  unknown optimisation goals, non-numeric or non-finite outcome parameters,
  empty or unpaired biometric state transitions, blank monitoring session IDs
  or sources, and negative monitoring metrics with HTTP 422 instead of 500 or
  silent Q-table skips.
- Updated both `/api/v1/intelligence` API guides so `/monitor/start` documents
  bearer-token identity and the request examples match the validated schemas.

### Fixed (2026-12-13 — Knowledge-base search contracts)

- Protect lazy initialisation of the offline knowledge-base store in `/api/v1/knowledge` with a module lock while preserving deferred engine loading at startup.
- Enforce strict request validation across `GET /api/v1/knowledge/search`, `POST /api/v1/knowledge/search`, and `GET /api/v1/knowledge/{entry_id}`: forbid unknown JSON body keys, enforce strict string types and length bounds, and reject blank categories, blank entry identifiers, and ASCII control characters with `422`.

### Fixed (2026-12-13 — L16 recovery score saturates on overflow)

- A finite alignment difference whose square overflows `f64` scored a flat
  `1.0` in `compute_h_rec`, so a misalignment of `1.35e154` scored about 300
  orders of magnitude below one of `1e150`. Because the refusal engages while
  the score keeps rising, that drop cleared the refusal at the point of largest
  divergence. The overflow now saturates the score to `f64::MAX`; the bounded
  `1.0` penalty remains for non-finite entries only. Finite inputs that do not
  overflow give bit-identical results.

### Fixed (2026-12-13 — Lazarus simulator controls)

- The Lazarus page now loads the server catalogue, starts the selected
  simulation and shows its current and final coherence. Refresh to recover
  after a connection loss. Steps send no biometric data.
- Unknown start fields such as `track_id` return HTTP 422 without replacing
  the current run. Send `target` with an identifier from `GET /api/v1/lazarus/targets`.

### Fixed (2026-12-13 — Lesson progress)

- The V1 education API counts each lesson once. Retrying preserves the
  original completion time and any existing grade unless a new score is
  supplied. The old `intro` ID maps to `intro_brainwaves`.
- Completing a missing lesson returns 404. Non-finite scores and values
  outside the inclusive range from 0 to 1 return 422.
- Python callers receive independent lesson copies and immutable progress
  records. Invalid completions raise `KeyError` for missing lessons or
  `ValueError` for invalid scores before any record changes.

### Fixed (2026-12-13 — Closed-loop calibration)

- The v2 closed loop preserves the current session on invalid starts. Send
  0.1–100 Hz and amplitude and aggressiveness in 0.1–1. Tuning rejects NaN.
- Empty and metadata-only packets no longer advance calibration. Start and
  ingest reject unknown keys and coerced types with HTTP 422. Send JSON
  numbers, use nonnegative readings except for temperature, and keep
  coherence and quality in [0, 1].

### Fixed (2026-12-13 — Membership catalogue)

- Membership catalogue responses now publish their fields, nullable plan
  limits and unknown-tier results in OpenAPI. Both Pro examples match the
  live limits response.
- Supply a decoded absolute path to the membership path comparison.
  Ambiguous paths and full URLs now return 422. Account permissions and
  plan prices stay unchanged.

### Fixed (2026-12-13 — Mobile quick timer)

- Open `/static/mobile/index.html` once online to cache the quick timer
  and its three presets. The worker leaves account and API data uncached.
- Mobile PWA registration now stores devices and tokens in the owner's
  mobile registry. Repeat registration replaces the token and omitting it
  clears it. Use `ios`, `android` or `web`, a device ID of up to 256
  characters and an optional token of up to 4096 characters. Invalid
  requests return 422. The configuration reports push and haptics as
  unavailable.

### Fixed (2026-12-13 — HTTP parity comparisons)

- The parity report distinguishes booleans from numbers and preserves
  large integer differences. Numeric tolerance also applies inside arrays
  and objects. Invalid tolerances and duplicate case names are rejected.
- Standalone requests travel through standard input so large batches
  avoid command line size limits. The import probe reports unavailable
  interpreters and timeouts.

### Fixed (2026-12-13 — Personalization flags)

- The condition screen now recognises all five IDs shown by the catalogue.
  Reported flags remain active when a second spelling is false. The profile
  review and recommendations now include all five saved flags.
- Send JSON booleans for condition flags. Invalid switches and unknown
  screening IDs return 422.

### Fixed (2026-12-13 — Protocol session retries)

- Repeating `next` or `stop` after a v2 protocol session ends now
  returns the original final state. A late request can no longer
  advance a stopped session or replace its end time.

### Fixed (2026-12-13 — Clinical protocol route contracts)

- Hardened `/api/v1/protocols` request and query contracts: `POST /breath/start` now validates cited breathing patterns with HTTP 422 instead of raising HTTP 500 on unknown patterns; `POST /sessions/start` validates built-in `protocol_type` values and finite JSON `config`; `POST /ans/select` enforces non-negative strict numeric HRV inputs; `POST /iaf/estimate`, `POST /iaf/from-eeg`, `POST /theta-gamma/pac`, `/…/generate`, `/templates/{protocol_id}/audio`, and `BreathHRVRequest` reject extra fields and coerced types with HTTP 422; `GET /templates/popular` validates `limit` in 1–50; and `GET /templates/search` refuses blank queries with HTTP 422.
- Served reference metadata cards for all eight built-in protocol types on `GET /api/v1/protocols/info/{protocol_type}` while returning HTTP 404 for unknown types, replaced the `TYPE_CHECKING` import guard with structural `Protocol` interfaces preserving lazy startup imports, replaced the consent override in `test_protocols_routes.py` with isolated rights-store grants, and updated the manual and Sphinx protocol guides in parity.

### Fixed (2026-12-13 — Replay readers)

- Hardened `fluctara.replay.edf.EdfReader` and `fluctara.replay.wfdb.WfdbReader` to validate EDF/WFDB header invariants (`header_bytes`, signal count, record/sample count, finite positive duration/sample rate, positive `samples_per_record`, finite physical ranges and gains), reject multi-file WFDB headers with `NotImplementedError`, reject out-of-range or boolean channel indices and boolean window bounds with `ValueError`, and fail closed with `ValueError` on truncated `.dat` sample payloads.
- Documented all public and private symbols and unit tests across `src/fluctara/replay/{edf,wfdb}.py` and `tests/unit/test_replay_{edf,wfdb}.py`, replaced the NumPy `memmap` global override in `test_replay_edf.py` with direct weakref observation, and updated the acquisition manual and Sphinx API reference in parity.

### Fixed (2026-12-13 — Reporting suite custody and lifecycle contracts)

- Hardened `ReportingSuite` in `src/fluctara/reporting/suite.py`: deep-copied nested report metadata and returned detached snapshots from `generate_report()`, `create_schedule()`, and `create_submission()` so caller mutations cannot corrupt internal state; rejected boolean `limit` values in `list_reports()`; enforced non-blank `tenant_id` on schedules and non-blank `authority` on regulatory submissions; refused resubmission of decided (`approved`/`rejected`) submissions; and kept `submitted_at` and `response_at` timestamps consistent across status transitions.
- Completed docstrings across `fluctara.reporting.suite` and `tests/unit/test_reporting.py` with 100% dual-environment statement/branch coverage, corrected stale `/api/v1/reporting` type/dashboard descriptions in `docs/manual/api/analytics.md` and `docs/sphinx/api/analytics.rst` in parity, and added `.. automodule:: fluctara.reporting.suite`.

### Fixed (2026-12-13 — Repository transaction checks)

- The Python repository rejects invalid insert and update targets before
  committing unrelated changes. A failed lookup during deletion now rolls
  back the transaction so callers can reuse the session.
- `BaseRepository.list_all` accepts integer limits from 1 to 200 and
  nonnegative signed 64-bit offsets. Invalid pages raise `ValueError`.
  The default page still contains up to 100 rows in descending ID order.

### Fixed (2026-12-13 — Research consent)

- Participant and study IDs containing colons now keep separate consent
  records. Granting consent for another pair no longer restores withdrawn
  rows. Python exports also reject an empty participant list.

### Changed (2026-12-13 — Research studies)

- The research API reference now describes all study operations and
  request models, including the saved IRB dates and measurement quality.
- Both guides clarify who can update a study, which status labels it
  accepts and what happens to observations after participant withdrawal.

### Fixed (2026-12-13 — Research export privacy)

- Research ZIP metadata and Python export results now report
  `participant_filter_applied` instead of exposing the selected IDs.
  The filter excludes rows naming anyone outside the selection and
  rejects blank choices. Numeric ID zero now receives a pseudonym.

### Fixed (2026-12-13 — Research archive selection)

- An empty participant filter now returns HTTP 400 instead of exporting
  every supplied record. Place all export options together and keep
  `data` at the top level. Ambiguous requests no longer consume a unit.

### Changed (2026-12-13 — Research core API)

- The research core API reference now explains study ownership, enrolment
  and the export receipt. The manual distinguishes these temporary studies
  from the research management records.
- The one-way ANOVA operation includes example responses distinguishing
  undefined F and p values from an infinite F with a zero p value.

### Fixed (2026-12-13 — SCPN knowledge store)

- `KnowledgeStore.retrieve` now matches mixed-case fact keys case-insensitively
  while preserving display casing, folds blank queries to `None`, and rejects
  non-string, blank, or control-character fact keys and values.
- `KnowledgeStore.load_from_catalogue` now reads UTF-8 JSON explicitly, accepts
  an optional `catalogue_path`, validates catalogue structures, falls back to
  parameter IDs on blank names, omits empty parentheses for value-only entries,
  and is documented across both SCPN API guides.

### Fixed (2026-12-13 — SDK Admin licensing)

- SDK Admin saves the selected tier and contact email. Organisation cards
  display names as text and require confirmation before replacing a licence.
- The V1 SDK rejects unknown registration fields and tiers, incomplete
  contacts, blank required values and non-finite settings with HTTP 422.
  A rejected tier change preserves the current license and key.

### Added (2026-12-13 — Sensorics golden vector parity and drift guard)

- Added `fluctara.devices.golden_parity` to derive the T8 ocular, sEMG,
  Movella DOT, RIP, capnography, local BCG, greenTEG CORE and Cosinuss
  thermal/BLE golden fixtures and refusal checks directly from the backend
  device profiles and parsers.
- Added `tests/unit/test_sensorics_golden_drift.py` to fail backend CI on
  any parser, profile, constant or refusal drift and to verify read-only
  byte parity with sibling `fluctara-app` golden fixtures when present.

### Fixed (2026-12-13 — Session persistence and recording contracts)

- Typed `/api/v1/sessions` request models now enforce strict JSON types and
  reject blank `protocol_id` or `phase_name` strings, unknown `evs_grade`
  values outside `A`, `B`, `C`, `D`, and `F`, out-of-range `0–100` EVS scores,
  negative durations or telemetry readings, out-of-range `0–1` intensity
  values, and empty recording batches with HTTP 422.
- Updated both `/api/v1/sessions` API guides to list all four recording
  endpoints, use the `0–100` EVS scale in `UpdateSessionRequest`, and document
  `RecordingBatchRequest` and the validation contract.

### Fixed (2026-12-13 — Sleep debt tracker arithmetic and bounds)

- Fix double-subtraction in `SleepDebtTracker.log_sleep` so oversleep nights recover `0.7` times the surplus above `target_hours` down to a `0.0` floor rather than subtracting `1.7` times the surplus.
- Reject booleans, non-numeric values, non-finite floats, and out-of-range `target_hours` (`(0, 24]`), `decay_rate` (`[0, 1]`), and `hours` (`[0, 24]`) in `SleepDebtTracker` with `ValueError`, and type `recommended_session_adjustment()` via `SessionAdjustment`.

### Added (2026-12-13 — Software safety chaos harness and replay timing qualification drills)

- Added `tools/hil_metrology/chaos_harness.py` executing six real-surface software fault-injection drills (BrainFlow synthetic disconnect, in-process LSL stall loss, `SharedArrayBuffer` lock-free ring overflow into the AudioWorklet WebAssembly engine, audio output route hot-swap refusal across Bluetooth A2DP and unmeasured sinks, physiological safety supervisor immediate `0 ms` optical cutoff with `3.0 s` grounding ramp and verified SHA-256 flight chain, and replay `TimingQualificationReport` timing all five software stages with observed host monotonic ticks and live fault-detection receipts) and emitting SHA-256-digested `fluctara.safety-chaos-report.v1` evidence bundles.
- Added integration tests in `tests/integration/test_safety_chaos_harness.py`, aligned `docs/manual/api/timing_qualification.md` and `docs/sphinx/api/timing_qualification.rst`, and documented the software chaos boundary alongside physical instrumentation separation.

### Fixed (2026-12-13 — SSGF preview integrity)

- The V3 SSGF preview preserves the last valid state after rejected commands.
  Single steps advance the phase even at the largest unsigned 64-bit seed.
  Clients must send JSON numbers and booleans of the documented types.
  Unknown fields, seeds outside the unsigned 64-bit range and blank decoder
  names or names longer than 64 characters after trimming now return HTTP 422.

### Changed (2026-12-13 — Application startup measurements)

- Measure server import, first application construction and repeated construction separately with the Python startup profiler. Both manuals now explain how to compare wall and CPU time with and without coverage and which limits the startup tests enforce.
- Defer storage imports until application lifespan entry so importing the server leaves the database and mail packages unloaded.

### Fixed (2026-12-13 — Telemetry metrics validation and request tracing spans)

- Hardened `MetricsRegistry` in `src/fluctara/telemetry/metrics.py` to reject boolean and non-integer inputs for `max_routes`, HTTP `status` (`100`–`599`), WebSocket drop counts, Studio export utilisation gauges, and database pool counts; require boolean `alert_opened`; and reject boolean or non-finite (`NaN`/`inf`) durations while clamping negative request durations to `0.0` so histogram totals stay intact.
- Hardened `init_tracing` and `TracingMiddleware` in `src/fluctara/telemetry/tracing.py` to strip whitespace endpoints, treat whitespace-only endpoints as disabled, reject non-HTTP(S) endpoint schemes and blank `service_name` values, and tag spans with the matched route template and HTTP status `500` in a `finally` block when a downstream route raises an unhandled exception.
- Completed remaining telemetry docstrings across `fluctara.telemetry.metrics`, `fluctara.telemetry.tracing`, `tests/unit/test_metrics_endpoint.py`, and `tests/unit/test_metrics_middleware.py`; replaced the simulated OTLP setup and skipped tests with loopback OTLP/HTTP export and standard-library module isolation at 100% dual-environment statement/branch coverage; and updated `docs/manual/operations/service-level-objectives.md` and `docs/sphinx/operations/service-level-objectives.rst` in parity with Sphinx `automodule` references.

### Fixed (2026-12-13 — Typed request interpretation)

- The V2 text interpreter recognises whole words and phrases in English,
  Slovak, German, French and Spanish. Asking for a recommendation no longer
  matches the stop keyword inside the word “recommend”.
- Each account keeps up to 50 conversations with 100 complete turns each.
  Concurrent requests preserve prompt and reply pairs.
- Unsupported languages, blank prompts, invalid conversation identifiers
  and incorrectly typed duration or intensity values now return HTTP 422.

### Fixed (2026-12-13 — VIBRANA session summaries)

- VIBRANA reports the highest coherence reached during each session.
  Invalid updates leave the previous mode and pattern intact, and the
  WebSocket accepts the next request after an invalid message.

### Fixed (2026-12-13 — WebSocket compatibility)

- Legacy sockets reject malformed actions and non-finite numbers without
  closing the connection or saving invalid settings.
- Send coherence and stress index as numbers from 0 to 1. An invalid
  reading leaves the whole sample unchanged, including on reconnect.
- Audio playback no longer converts booleans or fractions to chakra IDs.

### Fixed (2026-12-12 — One-way ANOVA)

- Identical constant samples now return null F and p values with
  `significant` set to false. The research API rejects nonfinite samples
  and rescales measurements before computing the F ratio.

### Added (2026-12-12 — Audio reservation checks)

- Verify that an unchanged audio reservation survives a polling timeout, that a second reader sees its release, and that capacity returns after reconciliation.

### Changed (2026-12-12 — Cosmic observations)

- Ignore invalid seismic magnitudes and oversized numeric inputs. A feed
  without usable magnitudes now leaves the seismic index unavailable.
- The combined context now reports the sky snapshot time, including on
  cache hits. Python callers can reuse one context for multiple settings
  without fetching the feeds again.

### Changed (2026-12-12 — Biometrics processing and session timing)

- Documented which beat intervals the analyser keeps, how it compares
  signals and how session transitions interact with rule cooldowns.

### Changed (2026-12-12 — Session blueprints)

- Rank protocol goals from one read of the account's session reports.
  Completed reports beyond the previous million-row cutoff now count.
- Require positive whole seconds for plans and nonnegative whole seconds
  for elapsed time. Reject invalid template weights with HTTP 422 before
  saving a template or generating a plan from an existing one.

### Fixed (2026-12-12 — Session blueprint timing)

- Generated plans now preserve the requested duration across stages for
  built-in profiles and templates with nonnegative weights and a positive
  total. Previously each stage lost its fractional seconds. A 103-second
  focus plan could finish three seconds early.

### Changed (2026-12-12 — Clinical trial records)

- Documented how the in-memory suite stores local submissions and counts
  enrollments without retaining participant details.
- Added regression checks for the enrollment limit and for changes to event
  snapshots that could otherwise alter trial metrics.
- The in-memory trial manager now assigns event IDs and timestamps itself.
  Edits to report inputs or receipts leave stored events unchanged. A supplied
  `serious` flag must be a boolean.

### Changed (2026-12-12 — Clinical core API)

- Check EEG peak amplitude without copying every sample into a second
  list. Document how study IDs, consent, export receipts and validation
  thresholds work in the clinical core API.

### Fixed (2026-12-12 — Closed-loop commands)

- Release account database connections when their worker exits, including
  after a WebSocket closes. Reuse the connection while the worker runs.
- Verify that malformed acknowledgements preserve the last accepted target,
  that a second socket can stop an adaptation before delivery and that a
  restarted demonstration rejects the earlier session's acknowledgement.

### Fixed (2026-12-12 — Closed-loop command dispatch)

- Cancel a pending frequency change if restoring an earlier revision removes
  the proposal while leaving the session running. Reject its late reply.
- Prevent a nested session transition from waiting on its own account lock.
- Integration tests check that a local stop, a replacement session or a database
  restore cancels a pending frequency change after publication. They also verify
  delivery and acknowledgement when the session stays current.

### Fixed (2026-12-12 — Closed-loop scoring)

- Restarting a closed loop clears the previous headset’s partial EVS window.
  A packet still being processed cannot seed the next headset’s first score.
- Verify the score reported by a closed-loop adaptation with concurrent
  256 Hz and 512 Hz streams, a flat electrode and a late headset. Check
  that invalid rates and unlabelled packets cannot dilute a named stream.

### Fixed (2026-12-12 — Closed-loop history retention)

- Rebinding a used coordinator no longer exposes the previous session’s
  history on an empty account. Editing a returned event leaves the stored
  record intact. Nonpositive Python history limits return no events.
- An integration test checks that the coordinator and a reopened SQLite
  mirror retain the same 200 most recent adaptations in order after
  repeated overflow.

### Fixed (2026-12-12 — Closed-loop recovery)

- A late stop no longer recreates an account’s loop after a database restore
  removes its session. Restarting on the same coordinator rejects replies
  from the lost session.

### Fixed (2026-12-12 — Closed-loop withdrawal)

- Withdrawing biometric consent clears the last acknowledged command and restores the base frequency on retained closed-loop coordinators. A worker restarting a session can no longer restore erased adaptation history.

### Changed (2026-12-12 — Lazarus session continuity)

- Clarified how REST and WebSocket requests share live simulation state
  and how an owner resumes a stored session after restart.
- Added database tests for the next simulation step after restoration,
  per-owner erasure and recovery after an invalid target request.

### Changed (2026-12-12 — Collaboration API)

- OpenAPI now describes all 28 collaboration operations, including who can
  edit, pin and archive, how presence lookups work and which notifications
  callers receive by default.

### Fixed (2026-12-12 — Standalone cymatic stills)

- Render actual PNGs for standalone generation, image downloads and
  presets. Match the requested resolution and share the six study
  palettes across all three routes.
- Reject non-finite frequency lookups before computing mode indices.

### Fixed (2026-12-12 — OpenBCI Cyton and Daisy product link)

- The sensory guide now links to the manufacturer’s 16-channel Cyton and Daisy product page. Hardware qualification remains pending.

### Fixed (2026-12-12 — EEG configuration)

- Both Python EEG constructors now raise `ValueError` for invalid sampling
  rates and FFT window sizes before the engine builds a plan.

### Added (2026-12-12 — Evidence migration)

- An integration test verifies that losing a frame during migration fails the
  cutover, preserves another tenant's data and allows a clean retry.

### Fixed (2026-12-12 — exact paired study results)

- Count tied sign assignments exactly in Experiment Studio. Rescaling measurements without rounding now preserves the paired randomisation result.
- Record the calculation version in new analyses and v2 exports. Preserve SHA-256 verification of archived v1 exports.

### Fixed (2026-12-12 — Expansion sessions)

- Documented how the expansion suite stores settings, filters sessions by
  owner and records separate pain and anxiety scores.
- Added regression tests for concurrent score updates and for reusing a
  configuration across sessions.
- Prevented edits to returned expansion sessions and catalogue entries from
  changing stored settings, score histories or shared references in memory.

### Added (2026-12-12 — Frequency API checks)

- Check theta and gamma frequency limits, state requests after session completion, the crown layer mapping and individual alpha frequency estimates through the API.

### Changed (2026-12-12 — Regional settings)

- Region updates now enforce the same display name length as registration
  (1 to 200 characters). An invalid name returns HTTP 422 and leaves all
  settings unchanged. A null name keeps the current name.

### Changed (2026-12-12 — Immersive scene and session documentation)

- Document the units and limits of spatial cues, how journey copies behave, and how scene sessions retain their owner after completion.

### Changed (2026-12-12 — Accessibility profiles)

- Validate accessibility profile updates before saving them. Invalid
  modes and malformed preferences now return 422 without changing the
  profile. Valid partial updates preserve unrelated preferences.

### Changed (2026-12-12 — Marketplace API)

- OpenAPI describes the marketplace catalogue, developer accounts, reviews
  and collections. The manual explains how to retrieve more than the first
  20 results and how ranking works.

### Changed (2026-12-12 — Notification inbox)

- Count inbox states in the database and mark unread deliveries in one
  update. Preserve earlier read times on migrated messages. Support the
  documented `unread` filter alongside `delivered`.
- Validate alert conditions and metrics before writing a rule or starting
  a cooldown. Use finite JSON numbers for thresholds.
- Correct the account-scoped API paths, status filters and examples.

### Changed (2026-12-12 — Parameter catalogue)

- Document all 17 parameter catalogue operations, including high gamma,
  the scope of the export and how to reconcile parameter counts.
  Band summaries now use the sorted endpoints for their bounds.

### Added (2026-12-12 — Privacy job recovery)

- Withdrawing biometric consent now clears only optimiser profiles that
  used session scores. Account erasure counts unrelated profiles separately.
- Integration tests verify export receipts across replay and profile changes,
  concurrent job ownership, recovery after a worker stops mid-export,
  rejection of late writes, retry after a blocked profile write, audit
  history and account-wide processing restrictions.

### Changed (2026-12-12 — Session blueprint generation)

- Documented template scaling, owner checks and how completed self-reports
  contribute to a goal score. The confidence field reflects sample count.
- Added tests for shared template reuse, plan ownership and score filtering.

### Fixed (2026-12-12 — personal questionnaire responses)

- Saving personal questionnaire answers, reading them and recommending a follow-up questionnaire now require biometric consent. Withdrawal deletes the signed-in account's responses, including answers saved without a session ID. Templates remain available.

### Added (2026-12-12 — Release evidence)

- Bind the Python and Rust inventories to the release checksums. Collect lifecycle records and reviewed advisory pairs alongside API and web inventories.

### Fixed (2026-12-12 — Python release packages)

- Include the engine type declarations in the source archive and a project description in both Python distributions.
- Build application packages from tracked files so local WebAssembly output cannot enter the release.
- Check installed wheels on Linux x86-64 and ARM64, including free-threaded Python 3.14.

### Added (2026-12-12 — release verification)

- Compare two independent builds of every Python distribution before signing a public version tag.
- Normalise native build paths and wheel timestamps while preserving the embedded dependency graph.
- Retain Sigstore signatures, checksums and build provenance with the verified packages.

### Fixed (2026-12-12 — personal state reports)

- Protocol generation and exercise recommendations now check consent before using personal state reports. You can still browse by goal or framework.
- If a session report is refused, you can finish the session without submitting feedback.

### Fixed (2026-12-12 — Research registration fields)

- Keep submitted directory details, study targets, approval expiry dates,
  observation quality and publication identifiers. Study owners can read
  back the latest IRB record. Quality scores outside 0–1 now return HTTP 422.

### Fixed (2026-12-12 — Research result limits)

- Apply research filters before limiting lists, so newer unrelated records
  cannot hide matching studies, participants, measurements, researchers or
  publications. The dashboard counts all owned studies and shows the latest 50.

### Fixed (2026-12-12 — biometric consent for SCPN calibration)

- Require an explicit biometric choice for personal calibration inputs, empirical weights and socket observations. Default simulations remain available.
- Discard compiled programmes on open sockets after withdrawal and prevent a pending compilation from reinstating a discarded programme.

### Fixed (2026-12-12 — session scores)

- Saving an EVS score now requires biometric permission. You can still save progress without a score.
- Withdrawing permission clears the session scores and their linked learning while preserving duration, protocol and personal ratings.

### Fixed (2026-12-12 — sleep history consent)

- The sleep debt calculator checks biometric consent before using any supplied nights. An empty list remains available after sign-in. Each night accepts 0 to 24 hours and a quality multiplier from 0 to 1. The calculator rejects invalid values without echoing the input.

### Fixed (2026-12-12 — service restart)

- The recovery and notification workers close their SQLite connections on shutdown. After the last server stops, restarting in the same process uses the newly configured database directory.

### Changed (2026-12-12 — In-memory tenant records)

- Documented how tenant updates merge branding, what membership and usage
  records deletion removes, and which reads return independent snapshots.
- Added regression tests for users with memberships in multiple tenants and
  for edits to returned branding and audit records.

### Fixed (2026-12-12 — Tenant usage persistence)

- The v1 tenant usage endpoint now saves increments and returns the updated
  totals. Counters and the latest 500 usage events survive restarts.
  Deleting the tenant removes both. Nonfinite totals return HTTP 422.

### Fixed (2026-12-12 — mood journal and questionnaire choices)

- Recording or reading mood and questionnaire results requires biometric consent in both therapy APIs. Without it, the profile and tracker omit diary entries.
- Declining or withdrawing removes those reports while keeping session history and preferences. Crisis resources and the questionnaire catalogue remain available.
- PostgreSQL now confirms a first insert from the returned row, preventing duplicate first entries in journals and assessment histories.
- Therapy session audit events fit PostgreSQL while retaining the full unique part of the session identifier.

### Fixed (2026-12-12 — tracker self-reports)

- Manual tracker entries require permission for biometric processing. Refusal or withdrawal removes these entries, including their notes, while preserving separately imported observations.
- Weekly plans and tracker trends exclude manual reports when processing is restricted.

### Changed (2026-12-12 — Tuning sessions)

- Keep only the latest settings and adjustment count during protocol tuning.
  Discard raw readings after scoring and enforce the 20-session limit across
  concurrent starts for the same account.
- Compute the profile mean from the latest 500 ratings. Reject booleans
  and oversized integers in protocol settings with HTTP 400.

### Fixed (2026-12-12 — digital twin privacy)

- The voice panel checks permission before sending personal levels. Both v1 voice twin paths and v3 digital twin creation and recommendations require an active `PUR-BIOMETRIC` grant. A missing or withdrawn choice returns HTTP 403 with `privacy_choice_required`.
- Withdrawing consent removes the account's stored levels, compatibility profiles and learned recommendations. Granting consent again starts with an empty twin.

### Fixed (2026-12-12 — personal wellness reports)

- Both wellness APIs check the account's biometric consent for ratings, stored history and derived results. Withdrawal removes the account's saved series and in-process compatibility records.
- The standalone panel checks permission before sending personal ratings, clears displayed values on withdrawal and labels neutral score examples.

### Added (2026-12-10 — a reproducible backend development environment)

- Open the backend in a development container with the pinned Python and Rust toolchains and hash-locked Python packages.
- Preview dated changelog fragments in the existing Unreleased section before preparing a release.

### Fixed (2026-12-10 — align Python dependency floors with server startup)

- Require Starlette 1.7.0 for group WebSocket disconnect handling and Uvicorn 0.50.2 for the default SansIO WebSocket backend.
- Document the full API server install and exercise it against the lowest compatible direct dependencies.

### Changed (2026-12-10 — exercise Python runtime contracts and documented examples)

- Treat Python test warnings as errors and run the embed, edge and EDF contracts in randomized order with runtime type checking.
- Document the sequence and NumPy array inputs accepted by the embed and edge stream methods.
- Execute the packaged EDF example and run the quickstart notebook in an isolated development kernel.

### Changed (2026-12-10 — native PCM return buffers)

- The long-sample spatial, stereo effects, true-peak, and grain bindings return native-endian `array('d')` buffers. The audio synthesizer converts these buffers directly to its public NumPy float32 output.

### Added (2026-12-10 — BrainFlow ExG montage)

- Consent-bound local BrainFlow connections can assign the modality of shared physical ExG rows for the life of the connection.

### Changed (2026-12-10 — replay diagnostics)

- The device manual explains when the closed-loop replay refusal counter increments and resets.

### Fixed (2026-12-10 — phase projection of device telemetry)

- Automatic phase projection skips device battery readings, electrode impedance and event markers while preserving the original frame.

### Added (2026-12-10 — runtime container security)

- Public CI builds the runtime container, uploads a CycloneDX SBOM and blocks fixable high and critical vulnerabilities.

### Added (2026-12-10 — public CI runner egress auditing)

- Public workflow events audit outbound connections from the start of each executable job.

### Added (2026-12-10 — public CI security scans)

- CodeQL and dependency review run on public GitHub events. Dependency review checks both pull requests and changes pushed to the default branch.

### Fixed (2026-12-10 — feature reference count)

- The feature reference counts all 12 Wave 1 entries in the manual and Sphinx reference.

### Added (2026-12-10 — Rust dependency policy)

- CI and preflight check the locked default Rust feature set with cargo-deny. The Serde lock entries use version 1.0.230 and the browser binaries carry refreshed build provenance.

### Added (2026-12-09 — the README shows the REUSE status)

- The repository is registered with the REUSE API, which reports it compliant at the current `main`. The README badge links the API's evidence page for `github.com/anulum/fluctara`.

### Changed (2026-12-09 — the README is rewritten for every reader and checked against the code)

- **For every reader.** The README now opens with the accepted one-line identity and links to the website, the web app, the developer, evidence and safety pages, the manual, the system map, the changelog and the roadmap.
  - **New sections:** how a session works, evidence and limitations, privacy and data protection, security and supply chain, a section for partners and investors, releases and versioning, and support and governance.
- **Corrected against the code.**
  - **CLI examples.** The Quick start listed `fluctara evs` and `fluctara health`, which do not exist, and a `generate --protocol` option the CLI does not have. It now shows `generate`, `calibrate` and `--version` as they run.
  - **EVS name.** EVS is expanded as Entrainment Verification Score, the name the manual, the crate and the code use, in place of "Evoked Vibrational State". The manual and Sphinx overviews say the same, and they state that a score is not evidence of an effect.
  - **Closed-loop safety.** The closed loop is described with its comfort and signal supervisor instead of "clinically safe bounds".
  - **CGP.** The Cosmic Geometry Protocol is marked speculative, and its unsupported precision claim is removed.
- **Counts and tables now match the tree.**
  - All 20 Rust crates are listed.
  - The database models and stores carry measured markers (76 and 66).
  - The device table lists all 17 device types with an implemented adapter; it had missed g.tec Unicorn Hybrid Black, the Bluetooth pulse oximeter and thermometer profiles, Polar Verity Sense and Shimmer3 GSR+.
  - The CI table follows the nine reusable workflows.
  - The API and manual tables drop counts nobody measured.
- **Brand.**
  - A new 1920 × 960 header shows the closed loop around the 16 SCPN layers, with the ANULUM mark in its top-left corner (licensed `AGPL-3.0-or-later AND LicenseRef-Owner-Supplied-Emblem`).
  - The logo block carries the PROTOSCIENCE and ANULUM marks from the shared brand kit, which are licensed as owner-supplied marks (`LicenseRef-Owner-Supplied-Emblem`).
  - The Fortis Studio and ANULUM company logos are replaced by the kit's copies, whose metadata names no editing tool, and the YouTube banner loses its editing-tool text chunk; its pixels are unchanged.
- **SECURITY.md** no longer names 0.2.x as the supported version; the deployed release is.

### Fixed (2026-12-09 — two new tests type-check under mypy --strict)

- The spelling-gate test names the type of the releases it collects, and the immersive noise test patches the suite's `noise_layer` by its import path instead of reading an attribute the module does not export. CI's `mypy --strict` over the test tree reported both (2 errors in 2 of 2,646 files) and passes again.

### Fixed (2026-12-09 — the configuration lint lock carries its licence)

- `requirements-ci-lint-py3.12.txt`, added with the YAML, Markdown and TOML lint gate, is listed in `REUSE.toml` like the other generated locks, so the REUSE compliance check passes again.

### Fixed (2026-12-06 — alignment, EDF export and attractor names)

- The L16 controller penalises non-finite inputs and overflowing alignment terms instead of treating them as perfect agreement.
- Rust callers now use `try_write_edf`. It refuses invalid calibration fields instead of silently writing zero and checks numeric headers against the EDFlib grammar.
- Python and Rust now accept the same ASCII case variants of chaos attractor names.

## [0.3.3] — 2026-12-09

A privacy, correctness and repository-hygiene release. A minimised proof of each consent decision now outlives an account erasure for three years, under the rights journal's retention schedule. Immersive noise generates every colour its catalogue lists, refuses unknown colours and makes no health claims. The parameter validator agrees with the generators. The unused in-memory data collector is retired after its consent revocation was fixed for parity. SQLite paths containing URL delimiters work in the operator tools, the statistics snapshot and every test. The combined coverage floor rises to 99.87 %, with a unit-lane floor that the local preflight mirrors, and six more packages are fully documented. The Dockerfile is linted (hadolint), dependencies are scanned (OSV-Scanner), and spelling, YAML, Markdown and TOML are checked in CI and before each commit, as is the Conventional Commits form of new subjects. Repository metadata (codemeta, Security Insights, maintainers) and an `llms.txt` for the manual are added, and rustix moves to 1.1.6.

### Added (2026-12-09 — new commit subjects follow Conventional Commits)

- **The `commit-msg` hook now also checks the subject form.**
  - The form is `type(scope)!: description`, at most 100 characters, with no final full stop.
  - The type comes from a fixed list: bench, build, chore, ci, docs, feat, fix, perf, refactor, revert, style, test.
  - Subjects Git writes (merges, reverts, autosquash markers) pass unchanged.
  - The check runs in the attribution tool's message mode, which the installed hook already calls, so no hook file changes and existing installations take it up at once.
  - The pre-push audit still checks attribution only, so published history keeps its subjects.
- **Tests:** they cover every accepted and refused form, and the hook tools stay at 100 % coverage.

### Added (2026-12-09 — YAML, Markdown and TOML are linted before each commit and in CI)

- **A new `config-lint` CI job** runs three linters, each at the release the pre-commit hook pins:
  - yamllint 1.38.0 over every tracked YAML file;
  - pymarkdownlnt 0.9.42 over every tracked Markdown file;
  - taplo 0.10.0, which checks TOML formatting.
- **How the tools are installed:** the Python linters are hash-locked (`requirements-ci-lint-py3.12.txt`), and the taplo binary is verified against the SHA-256 recorded at its first download, because its release publishes none. A test keeps the hook and CI releases equal.
- **Rules:** `.yamllint.yaml` sets 120 columns, single-document files, true/false values and the `on:` trigger key. `[tool.pymarkdown]` in `pyproject.toml` lists each rule it changes and why. `.taplo.toml` keeps four-space indentation, so the Rust manifests, which feed the reproducible WebAssembly build's fingerprint, keep their bytes.
- **Workflows:** the long command lines wrap at 120 columns without changing a command. A trace of every changed run block shows the same programs with the same arguments, before and after. The two inline Python checks became here-documents with the same code.
- **Documents:** blank lines around headings, lists and code blocks; bold lines that served as headings became headings; heading levels follow the outline; every code block names its language; a bare link and a `<name>` placeholder (which rendered as nothing) are escaped. The contributors file's licence header is a comment, as in every other document.
- **Ecosystem map:** the domain titles are level-4 headings, regenerated from the code. The map also picks up the package summaries written on 2026-12-09.
- **Results:** 7,999 Markdown, 556 YAML and 8 TOML findings before (with Markdown at its default rules), none now.

### Added (2026-12-09 — spelling is checked before each commit and in CI)

- **A spelling gate** runs typos 1.53.0 in the new `spelling` CI job (the release archive verified at its SHA-256) and in the pre-commit hook, at the same frozen release. A test keeps the two pinned to one release.
- **`.typos.toml` defines the scope and the domain vocabulary.**
  - Out of scope: the translations (not English) and the generated SBOMs.
  - The vocabulary lists the standards, science terms, device names and citation names the checker does not know (HED, EHR, HL7 ORU, SwsPlas, Callibri, Winn, *Numer.*, …), each with its meaning. Every entry accepts a word as spelt and never rewrites one.
- **Real misspellings fixed:** a possessive in two test names, a pluralised SQL keyword in a docstring and a hyphenated compound in a comment. Two terse test identifiers were also renamed.
- **Result:** 4,349 findings on the previous tree, 0 now.

### Fixed (2026-12-09 — the parameter validator agrees with the generators)

- **`POST /api/v1/personalization/validate` no longer approves frequencies the generators refuse.** It reported a −5 Hz or 0 Hz beat as `valid: true`, and a negative carrier came back as 200 with warnings. By the owner's decision it now matches the generators:
  - a negative carrier or beat is a 422 (NaN and infinity already were);
  - a beat below 0.1 Hz, the lowest beat the generators render, is reported `valid: false` as a pure carrier with no beat.
  - `research_params.BEAT_MIN` holds that minimum, and a test keeps it equal to the binaural generator's lower bound.
  - `validate_carrier_beat` itself refuses non-finite frequencies for direct callers.
  - The API manual and the Sphinx page say so.

### Removed (2026-12-09 — the unused in-memory data collector)

- **`fluctara.datacollection.collector.DataCollector` is retired, by the owner's decision, together with its unit tests.**
  - It came over in February's module migration and held consents, outcomes and self-reports in process memory only.
  - Since March the data-collection API has used `ORMDataCollectionStore`, which keeps them in the database: consent evidence and erasure must reach stored data. Nothing in the backend imported the old class since.
  - It had already drifted once from the store the API uses (the revocation fix of the same day).
  - `ORMDataCollectionStore` also runs without a database, so it covers the in-memory use as well.
  - Its tests now also check that a revocation leaves other purposes untouched and that a second revocation finds nothing active, the two checks only the retired tests made.

### Fixed (2026-12-09 — immersive noise: every listed colour is generated, unknown colours are refused, and the catalogue makes no health claims)

- **Violet and grey noise are now generated.** `GET /api/v1/immersive/noise/types` lists six colours, but `POST /noise/generate` shaped only white, pink, brown and blue. Violet, grey and any unknown name silently produced white noise, and its statistics were reported under the requested colour. The generator now uses the immersive renderer's own layer for each colour (`immersive_audio.noise_layer`: differenced noise for blue and violet, inverse A-weighting for grey), so the catalogue, the statistics and the rendered audio share one spectrum per colour.
- **An unknown colour is now a 422.** The request model only accepts the six colours, and a test keeps it equal to the renderer's list. A duration shorter than one sample returns silent statistics instead of an error.
- **The catalogue describes spectra, not effects.** Descriptions such as "tinnitus relief", "ADHD focus" and "headache relief" made health claims the product does not make. Each description now states the spectral slope (or the inverse A-weighting for grey).

### Documentation (2026-12-09 — the personalization package is documented)

- **The 29 undocumented public items of `fluctara.personalization` now carry docstrings.** They cover the questionnaire model and manager, the research-parameter helpers, the SCIP recommender, and five constructors. The docstrings state the carrier selection bands, the limits `validate_carrier_beat` checks (with no lower bound on the beat), how contraindication screening stops at the first absolute one, and how SCIP weighs recent sessions.
- The recorded Python documentation ceiling for `src` falls to the measured count.

### Documentation (2026-12-09 — the privacy, data-collection, billing and commerce packages are documented)

- **The 60 undocumented public items of these packages now carry docstrings.** That covers the privacy suite and its ORM store, the in-memory data collector, the billing records and stores, and the constructors of the commerce services. The docstrings name what each validates and refuses, for example the 32-byte token keys and the HTTPS-only download and access bases. They also say where the in-memory model and the ORM store agree.
- The recorded Python documentation ceilings fall to the measured counts, src from 1,279 to 818 and tests from 10,894 to 10,355, under the rule that a ceiling falls and never rises.

### Fixed (2026-12-09 — revoking a twice-granted purpose in the in-memory data collector)

- **A revocation now ends consent granted more than once.** `DataCollector.revoke_consent`, the in-memory collector, revoked only the oldest active grant of a purpose, while `has_consent` reads the newest. After two grants and one revocation the purpose therefore still counted as consented. Every active grant is now revoked, as `ORMDataCollectionStore.revoke_consent_by_purpose` (the store the API uses) already did. The regression test fails before the fix.

### Changed (2026-12-09 — the combined coverage floor rises to 99.87 %)

- The combined coverage gate rises from 99.40 % to 99.87 %, the total the green CI run 48231763832 measured at `3b8b2673` (99.8705 %, floored), under the ratchet rule: raise a floor whenever a run measures more, never lower it. Coverage rounds the total to the two decimals of the floor before comparing, so the 99.8697 % of the four green runs before it also passes. `pyproject.toml`, the coverage-evidence workflow and the documented metric follow.
- The coverage gate also holds the union of the fourteen unit shards to its own floor, 99.73 %, the 99.737 % that run measured for them. These shards are the suite a local `make coverage` runs, so `tools/preflight.py` now carries this unit-lane floor and its test ties it to the workflow. The combined floor also counts the PostgreSQL, Studio and Rust runtime lanes, which a plain local run lacks; at 99.87 % it would refuse every local run. CONTRIBUTING, the Makefile comment, the README job table and the command-parity record follow.

### Fixed (2026-12-09 — the custom PostgreSQL recovery test tools decode their database path)

- **The stand-in tools now decode the path.** The stand-in `pg_dump` and `pg_restore` of the recovery drill tests read their SQLite path by stripping `sqlite:///` from `PGDATABASE`. Since test URLs come from `sqlite_url_for_path`, a `?` or `#` in the path arrives percent-encoded, and the four custom-PostgreSQL drill tests failed under such a `TMPDIR`. They now decode the path with `urllib.parse.unquote` and pass under a delimited and a plain `TMPDIR`.

### Changed (2026-12-09 — every test SQLite URL comes from `sqlite_url_for_path`)

- **One function builds the URLs.** 243 places in 150 test and e2e runtime files formatted a temporary path into `sqlite:///{path}`. Under a `TMPDIR` holding `?` or `#` such a URL cut the path short, so tests wrote databases outside their temporary directory. They now build the URL with `fluctara.db.engine.sqlite_url_for_path`, as the service does.
- **Alembic.** Its ConfigParser interpolates `%`, so the two `sqlalchemy.url` options that receive escaped URLs double the `%`.
- **Verified.** Two consecutive runs of the 135 changed test modules under a delimited `TMPDIR` leave no stray file.

### Fixed (2026-12-09 — the statistics snapshot reads its stores at their real paths)

- **The read-only URI was built by hand.** `fluctara ops user-statistics-snapshot` opened the auth and billing stores through `file:<path>?mode=ro`. A `?` or `#` in the path began the URI's query or fragment, so SQLite opened a truncated path. Because `mode=ro` was then lost, it also created that file.
- **The fix and its test.** The URI is now built with `Path.as_uri()`, which percent-encodes the path. A test with stores in a delimited directory checks the counts and that no stray file appears.

### Fixed (2026-12-09 — a manifest pin in the SDK persistence test)

- `test_the_rights_manifest_names_the_sdk_records` checks the manifest from 2026-11-26.1 onwards instead of exactly that version, which the consent-proof manifest 2026-12-09.1 had broken on main.

### Added (2026-12-09 — a minimised consent proof outlives an erasure for three years)

- **A proof of each consent decision outlives the erasure.** An account erasure, and `DELETE /api/v1/data/user`, still delete the consent records. Before they do, they now keep a minimised proof of each decision for accountability (GDPR Art. 7(1)), as the owner decided.
  - **What the proof holds:** the keyed account hash the rights journal uses for tombstones, the component, the purpose, the notice version or consent-text hash, whether consent was given, and the decision and withdrawal times.
  - **What it never holds:** an e-mail address, IP address, user agent, region or free text. A value that is not a short code is kept only as a digest.
  - **Where it comes from:** the rights coordinator collects the proofs from every component before any component erases: `rights_grants` (`CMP-RIGHTS`), `consent_records` (`CMP-ORM`), the sealed data-collection consents (`CMP-GENERIC`) and `mail_consents` (`CMP-MAIL`).
- **Storage and retention.**
  - Proofs go into the new `rights_consent_proofs` table of the rights journal (schema 4), once per decision, so a retried job keeps nothing twice.
  - The new approved retention profile `RET-CONSENT-PROOF` (retention registry `2026-12-09.1`) deletes each proof three calendar years after the erasure.
  - The deletion runs through the new daily `fluctara ops consent-proof-retention` sweep. Its systemd units come from `deploy/consent_proof_units.sh` and are installed by `setup.sh` and `update.sh`.
- **Visible changes.**
  - Component manifest `2026-12-09.1`: the `CMP-RIGHTS` receipt now reads `rights.choices_erased_consent_proofs_and_request_evidence_retained`.
  - `DELETE /api/v1/data/user` reports `consent_proofs_retained`.
  - The privacy policy states what the proof holds and how long it is kept.

### Added (2026-12-08 — hadolint for the Dockerfile)

- **New `dockerfile-lint` job.** It runs in the static-analysis workflow: it downloads the hadolint 2.16.1 release binary, verifies it against the SHA-256 in the release's checksum file, and fails on every finding down to the informational level. No rule is ignored.
- **Dockerfile fixes for the findings.**
  - The Debian 13 (trixie) packages are installed at pinned versions (DL3008): gcc, g++, libc6-dev, libssl-dev, pkg-config, and FFmpeg 7.1.6. A comment explains how to refresh them after a Debian point release.
  - The health check runs in exec form (DL3025); an unready service still makes Python exit 1.
  - The service user has the fixed numeric identity 999:999, which `USER` names by number (DL3066). Earlier images assigned that identity, so an existing `/data` volume keeps its owner.
- **Tests.** Container tests require every Debian package to be pinned, the exec-form health check, and the numeric user. The workflow policy now counts 31 jobs.

### Fixed (2026-12-08 — operator tools build SQLite URLs from paths the same way)

- **Same fix, four operator paths.** Four places still formatted a database path into `sqlite:///{path}`, which opens a truncated path when the path holds `?` or `#`. They now use `fluctara.db.engine.sqlite_url_for_path`:
  - the recovery drill's restored databases, which the reconciliation checks open;
  - the SQLite safety gate's `FLUCTARA_DB_URL` for the staged app database;
  - the PHI key readiness probe's `FLUCTARA_ORM_DB_PATH`;
  - the load baseline's production environment.
- **Tests.** One test per place runs with a path that carries URL delimiters; the recovery drill test is parametrised over a plain and a delimited drill root. Reverting any of the four to the f-string fails its test. Ordinary paths render as before.

### Fixed (2026-12-08 — the ORM path variable keeps the whole path)

- **`FLUCTARA_ORM_DB_PATH` opens the named file.** The service formatted the path into `sqlite:///{path}`, so a `?` or `#` in it began the URL's query or fragment, and SQLite opened a truncated path, which is a different file. The migrations built the URL the same way. Both now use `fluctara.db.engine.sqlite_url_for_path`, which builds the URL with SQLAlchemy and keeps the full path. An ordinary path still renders as `sqlite:///<path>`.
- **Fallback for older SQLAlchemy.** If a SQLAlchemy release in the declared range renders the path back changed, the function passes it as a SQLite file URI.
- **Tests.**
  - The test session's URL helper delegates to the function.
  - Four pragma tests built their URLs by hand and failed when `TMPDIR` held a `?`. They now run in a directory whose name carries `?`, `#` and an escaped delimiter, and they check the file SQLite actually opened.
  - New tests cover the plain form, a delimited path, a relative delimited path and the fallback.
  - A migration test covers the path variable.
  - The other pragma and migration tests that built file URLs by hand, and so wrote a stray database outside their temporary directory when `TMPDIR` held a `?`, now use the helper too.
  - README and VALIDATION now give the unit-test count as 9,500+ (measured with `tools/repo_metrics.py`).

### Added (2026-12-08 — OSV-Scanner in the security workflow)

- **New `osv-scan` job.** It installs OSV-Scanner 2.7.1 at a pinned commit through the Go checksum database, as for gitleaks and Actionlint. In one pass across ecosystems it scans every Python lock, `fluctara-rs/Cargo.lock` and the committed SBOMs against the OSV database.
- **`osv-scanner.toml`** accepts one finding, RUSTSEC-2026-0374. basic-toml is unmaintained, has no fixed release, and reaches the build only through uniffi 0.33. The acceptance carries its reason and a review date of 2027-03-08; a planted past date fails the scan.
- **`tests/unit/test_osv_scanner_config.py`** requires a reason and a review date at most 183 days ahead for every acceptance. It also requires the workflow to pass the file explicitly, because OSV-Scanner otherwise reads it only beside each lockfile.
- **Workflow policy.** `tools/ci_workflow_policy.json` registers the job, and the pinned inventory count moves from 29 to 30 jobs.
- **`SECURITY-INSIGHTS.yml`** lists OSV-Scanner beside pip-audit, Bandit, cargo-audit and Gitleaks, and its test checks the new tool's integration flags against the workflow.

### Added (2026-12-08 — llms.txt for the manual)

- **`docs/manual/llms.txt`** indexes the manual in the llms.txt form: a title, a one-line summary and one link list per navigation section. Each of the manual's pages appears once, with its first sentence, linked to its Markdown source on the main branch. Per the owner's decision it covers the manual only: fluctara.com keeps its AI-crawler block in `robots.txt` and its TDM reservation.
- **`tools/manual_llms_txt.py`** generates the file from the `mkdocs.yml` navigation. `--check` runs after the strict manual build in CI and in `preflight`.
- **`tests/unit/test_manual_llms_txt.py`** covers the committed file against a fresh generation, every navigation page listed once and nothing outside the manual, the first-sentence extraction, a stale file failing `--check`, and a missing page as an error.
- **REUSE.** The first-sentence test's sample page uses a neutral HTML comment. A literal licence tag inside a test string was read by REUSE as an invalid SPDX expression and failed the licence job.

### Added (2026-12-08 — Repository metadata: codemeta, Security Insights and maintainers)

- **`codemeta.json`** (CodeMeta 2.0) carries the citation's identity: name, description, author ORCID and affiliation, licence, repository, site and keywords. It also records the declared Python and Rust floors (`>=3.11`, `>=1.98`). It claims no DOI, because none exists for this repository yet.
- **`SECURITY-INSIGHTS.yml`** (OpenSSF Security Insights 2.2.0) records the private reporting path from `SECURITY.md` and the hand-made GitHub Releases, with no automated pipeline and no package registry. It lists the four scanners the security job of the main CI workflow runs: pip-audit, Bandit, cargo-audit and Gitleaks.
- **`MAINTAINERS.md`** names the single maintainer and states the bus factor of 1. The agentic engineering group does the day-to-day work, and only the lead authorises merges, releases, deployments and security responses. The file also lists what a successor would find in the repository.
- **Tests.**
  - `tests/unit/test_security_insights.py` holds the record to the closed 2.2.0 schema. Every repository link must name a tracked file, and the licence and links must agree with `pyproject.toml` and `CITATION.cff`. Each tool's integration flags must match the workflows that run it.
  - `tests/unit/test_release_metadata.py` makes `pyproject.toml` the source of the release version. `fluctara.__version__`, the Sphinx release, `CITATION.cff`, `.zenodo.json` and `codemeta.json` must name it; until now only a grep held them together.
  - `tests/unit/test_maintainers.py` checks the bus-factor statement against `GOVERNANCE.md` and `.github/CODEOWNERS`, and every file the maintainers file links.
  - Ten mutations of the three records each fail a test.

### Security (2026-12-08 — rustix 1.1.6 and no yanked pin-project-lite)

- **RUSTSEC-2026-0486 closed.** rustix 1.1.5's xattr functions mark unwritten bytes as initialised for a zero-length buffer. cargo audit reported it only as an allowed warning; osv-scanner reports it as a vulnerability. `Cargo.lock` moves to 1.1.6, the fixed release of 2026-10-27, which reaches the build through tempfile and uniffi in the host core.
- **Yanked dependency removed.** pin-project-lite 0.2.17 is yanked; the lock moves to 0.2.19, the only release that is not.
- **Regenerated artefacts.**
  - The Rust SBOMs are regenerated.
  - The main WebAssembly engine is rebuilt by the recorded recipe, because the provenance check follows every lock entry it can reach. Its bytes change at the same size (580,461 bytes); the worklet is byte-identical, and an independent rebuild reproduces both.
  - cargo audit keeps one allowed warning: basic-toml is unmaintained (RUSTSEC-2026-0374) and uniffi 0.33 still depends on it.

### Fixed (2026-12-08 — fluctara.com deploys again after the language editions)

- **`pages.yml` builds and deploys in two jobs.** `site-build` validates, assembles and uploads the site; `deploy` runs `actions/deploy-pages` with `needs: site-build`, as in GitHub's Pages starter workflow. Since the language editions (a 1.6 MB artifact), deploy-pages in the uploading job found no artifact a second after its upload ("Found 0 artifact(s)") in three runs. The site stayed at its previous deployment.
- **Tests and policy.** `tests/unit/test_pages_workflow_triggers.py` now derives the tools that trigger the workflow from every job's steps. With the split, reading only the deploy job left the trigger check vacuous; the guard test caught it. A new test pins the job order: deploy needs the build and only deploys. `tools/ci_workflow_policy.json` lists both jobs of the standalone site workflow.

### Fixed (2026-12-08 — CI on main after the v0.3.2 push)

- **The pytest shards no longer collect the site's unittest modules.** `tests/website/` arrived with the language editions. It needs the site lock (`beautifulsoup4`) and runs in `pages.yml` with `unittest`, but the shard planner handed its two modules to eight pytest shards, whose collection failed. `tools/ci_test_shards.py` now leaves out `NON_PYTEST_TEST_DIRS` (`tests/website/`), so the plan holds 1,353 modules. `tests/conftest.py` sets `collect_ignore = ["website"]`, so a bare local `pytest` leaves them out as well. A unit test covers the exclusion.
- **The browser-fixture-lifetime gate is back at 100 %.** That job measures `tests/e2e/disposable_runtime.py` from its lifecycle test alone. The shared `isolate_runtime_environment` helper added for Chain C2 was covered only by a unit test. The lifecycle test now covers it: inherited Fluctara and provider variables are removed, overrides win, other variables stay, and custom prefixes apply.

## [0.3.2] — 2026-12-08

A sensors, privacy and verification release. It closes three serde_json advisories (RUSTSEC-2026-0649, RUSTSEC-2026-0650, RUSTSEC-2026-0659) by moving to 1.0.157. Open Bluetooth decoders arrive for core temperature (greenTEG CORE, Cosinuss) and for the Bluetooth SIG pulse oximeter, health thermometer, battery and device information profiles, with more research hardware: Polar Verity Sense PPG and PPI, g.tec Unicorn Hybrid Black and Shimmer3 GSR+ through BrainFlow, research LSL profiles, surface EMG, Movella DOT, baropodometry, electrogastrography and sweat microfluidics. Consent-gated sockets now refuse with the same reasons as REST, the safety-flight export needs the biometric choice, and more stores fall under the privacy rights. Each EEG stream keeps its own sample rate through artefact conditioning. Four end-to-end chains run against disposable real backends, CI and the WebAssembly engine move to Rust 1.100.1, and fluctara.com gains language editions.

- **The coverage-shard completeness test follows the same exclusion.** `tests/unit/test_coverage_shards.py` compared every tracked test-named file with the planner's inventory, so the site modules, now outside the shards on purpose, failed it in the first CI run after the fix. Its module list leaves out `NON_PYTEST_TEST_DIRS`, and a new test pins that the only tracked files outside the shards are under `tests/website/`.

### Security (2026-12-08 — serde_json 1.0.157)

- **Three serde_json advisories closed.** RUSTSEC-2026-0649 (a `RawValue` deserialised from a map skips JSON validation), RUSTSEC-2026-0650 (parsing a `Value` from untrusted input can overflow the stack) and RUSTSEC-2026-0659 (a `bool` map key can give a non-UTF-8 error message), published 2026-12-06, affect 1.0.154. `Cargo.lock` moves to 1.0.157, the first release that fixes all three; `cargo audit` reports no vulnerability.
- **Regenerated SBOMs.** The per-crate Rust SBOMs under `docs/trust/sbom/rust/` are regenerated with the pinned generator (`tools/rust_sbom.py generate`; check: 20 crates, 936 components). This also adds `fluctara-dsp-core` to the signal, protocols, EVS, host-core and Python SBOMs: it has been a dependency of `fluctara-signal` since the FFT consolidation of 2026-12-04, after the SBOMs were last generated on 2026-11-29.
- **WebAssembly engine.** Rebuilt with Rust 1.100.1 and wasm-pack 0.15.1 by the recorded recipe and recorded in `src/fluctara/static/wasm/PROVENANCE.json`. The main engine changes (579,993 to 580,461 bytes); the worklet is byte-identical (112,009 bytes). An independent rebuild reproduces both byte for byte.

### Added (2026-12-05 — The engine's dicts are checked against the stub's TypedDicts at run time)

- `tests/unit/test_engine_typeddict_shapes.py` calls every engine member the stub types with a `TypedDict`, 55 in all, once with valid input. Each result must have exactly the declared keys, recursively, and every value a declared type. `mypy.stubtest` checks names, parameters and defaults, but not these keys, so before this test a binding that added, dropped or renamed a dict key passed CI while the stub was wrong.
- **What the test also requires.**
  - Every member typed with a `TypedDict` has a call.
  - Every `TypedDict` a result can contain is seen with an actual dict. A call that only ever returned `None` or an empty list therefore cannot hide a stale `TypedDict`.
  - The comparison reports a renamed, dropped or retyped key by name.
- **The current stub and engine agree:** all 42 `TypedDict`s that results can contain match. The 43rd, `_LoopbackReportOptions`, types keyword parameters and is not returned.

### Changed (2026-12-08 — Rust 1.100.1 for CI, the container and the WebAssembly engine)

- Every CI Rust toolchain pin (15 in 8 workflows) and the container's `rust:` base image move from 1.98.1 to 1.100.1, the current stable release (2026-11-25). The workspace minimum (`rust-version = "1.98"`) is unchanged.
- **Clippy 1.100 lints.** Its `needless_range_loop` flags five index loops. They now iterate the slice directly:
  - `fluctara-sc` Kuramoto coupling scan;
  - `fluctara-physics` metastability window;
  - two SSGF tests and one benchmark, which fill the protected mask;
  - the vocal WASM test's input staging.
  - The metastability sums keep their summation order, so they stay bit-identical.
- **Both WebAssembly binaries** are rebuilt reproducibly with 1.100.1 and wasm-pack 0.15.1, using the recipe in the closed-loop API guide, and recorded in `src/fluctara/static/wasm/PROVENANCE.json`. `fluctara_wasm_bg.wasm` goes from 581,567 to 579,993 bytes. `fluctara_worklet_wasm_bg.wasm` goes from 113,631 to 112,009 bytes, still inside its 120,000-byte budget. The JavaScript glue and type declarations are byte-identical. The guide's rebuild instructions name the new toolchain.
- **New Cargo 1.100 manifest warnings, left in place for review:**
  - 18 crates do not inherit `[workspace.lints]`, so `unsafe_code = "forbid"` applies to only 2 of 20 crates;
  - three crates declare an unused `fluctara-types`;
  - `fluctara-core` is an unused workspace dependency;
  - `authors` and `repository` in `workspace.package` are unused.
  - These are recorded for a decision, not changed here: some crates need `unsafe` for their foreign-function bindings, and unused dependencies are reviewed before removal.

### Changed (2026-12-08 — Behavioural test contracts)

- Require successful fNIRS metadata lifecycles, explicit validation errors and persisted account preferences instead of accepting unrelated error responses or skipping checks when identifiers are absent.
- Assert observable stored state, released SQLite/EDF resources, actual structured logs and native refusal reasons across the affected test journeys. Device SDK absence is controlled before connection, so catalogue guards run without opening hardware.
- Exercise Redis discard and dispatch guards through real application startup, pub/sub and authenticated ASGI sockets, retaining every received frame through an ordered sentinel. Verify native Redis child ownership, failed startup, graceful shutdown and forced reaping. Observe subscription readiness from zero subscribers through actual registration and delivery of the first frame.
- The BLE transport scan is checked against real SDK device records, including the name filter and a missing name.

### Added (2026-12-08 — Website language editions, share images and release discovery checks)

- The Pages build assembles a separate deploy tree with `tools/public_locale_site.py`. Each source page can carry nine language editions (German, Slovak, French, Italian, Czech, Polish, Russian, Simplified Chinese and Japanese), with same-page language links, `hreflang` alternatives, localised structured data and a localised sitemap. An edition is published only when `operations/locales/publication.json` holds a review receipt that binds the exact source pages and the exact translation table. The receipts are empty, so the deploy stays English-only until each table passes native and specialist review. Programme names, addresses, numbers, dates and machine identifiers must survive translation unchanged.
- `tools/public_share_cards.py` renders a 1200 × 630 share image for every page and edition, with script-appropriate fonts and line breaking. `tools/public_site_links.py` checks every local reference in the assembled tree. The assembler also re-verifies each page's canonical link, alternatives, share image, robots directive, CSP and the sitemap before the tree becomes deployable.
- The programme catalogue gains a session-length filter (`js/catalogue-duration.js`), and the landing title, social titles and structured-data name now say "Binaural Beats and Structured Audio Sessions". The catalogue build refuses a release manifest whose minutes, measured beat or delivered digest disagree with the programme, or whose measurement is not finite.
- The rules for the language selector and for translated pages live in `css/editions.css`, which only assembled pages that carry the selector link. `main.css` therefore stays inside its 40,000-byte budget.

### Changed (2026-12-08 — Draft language tables cover every current page)

- The nine draft tables in `operations/locales/` now cover all 42 current pages and the runtime labels: 1,891 entries each.
  - **New strings:** the 455 strings per language added since 2026-12-01 (the sensory atlas, the explorer, evidence architecture and more) are drafted with the same local Argos models as the first drafts, run on our own machine. Text never goes to a hosted translation service.
  - **Model releases:** recorded by SHA-256. The Russian, Chinese and Japanese models match the ones used for the first drafts.
  - **Truncation:** these models drop a long input's last sentence and stop at an em dash. Each string is therefore translated one sentence and one dash-separated clause at a time.
  - **Masked text:** citations, DOIs and currency codes are masked during translation and restored verbatim afterwards.
  - **Re-drafted entries:** 483 earlier entries that had lost their ending (detected by their length against the source) are re-drafted the same way. Seventy-one keys no longer on the site are removed.
  - **Publication:** every edition is still a draft for native and specialist review. `publication.json` approves none, so the deploy stays English-only.
- Translation checks are now stricter:
  - A DOI must survive verbatim.
  - A three-place decimal with a comma (`0,047`) is no longer read as a thousands group.
  - The set of strings to translate follows the assembly: it leaves out the English publication notice that an edition replaces, and includes the sentence that replaces it.
- A full approved build of all nine editions in a scratch copy (420 pages) passes the assembler's CSP, canonical, alternative-link and sitemap checks and the link check (27,660 references).

### Fixed (2026-12-08 — Statistics page CSP in assembled builds)

- The assembler checked each page's CSP under its URL (`/statistics/`). The gate's per-page exception is keyed by source file, so the statistics page's `connect-src` to the application never matched, and every assembled build failed. The check now uses the source file, which is the same for every edition, and the error names the edition's address.

### Changed (2026-12-08 — Pages job environment)

- The Pages assembly step now runs on Python 3.12.16, like every other CI job, instead of the runner's system Python. Its hash-locked environment moves to `requirements-ci-site-py3.12.txt`, generated from `requirements-ci-site-py3.12.in` against the base CI lock, at Beautiful Soup 4.15.0, Pillow 13.0.0 and soupsieve 4.1.4. The typing job installs the same two libraries, so strict mypy covers the site tools and their tests.

### Fixed (2026-12-08 — One Playwright version across the CI locks)

- The December lock refresh moved the browser job to Playwright 1.65.2, but the typing job kept a hand pin of 1.64.1 in `requirements-ci-typing-py3.12.in`, so mypy checked the end-to-end tests against an API that the browser job does not install. Both jobs now use Playwright 1.65.3, the newest release. The browser lock is regenerated with `--upgrade-package playwright`, so no other pin moves. The typing lock is regenerated with the command in its header. Playwright 1.65.3 no longer depends on `pyee`, so `pyee` leaves the typing lock.
- `tools/check_environment_alignment.py` now also fails when two locks for the same interpreter pin one package at different versions; it compares package names in their normalised form. Locks for different interpreters may still differ. Agreeing overlaps are reported as one count line.

### Added (2026-12-07 — Disposable purchase-to-download backend runtime for Chain C4)

- Added the self-contained Chain C4 disposable real-backend runtime (`tests/e2e/serve_purchase_to_download_runtime.py`) for purchase-to-download browser chains, reusing `isolate_runtime_environment()` from `tests/e2e/disposable_runtime.py` so all inherited `FLUCTARA_*`, `POLAR_*`, `STRIPE_*`, `TERRA_*`, and `EMOTIV_*` provider, telemetry, breach-screening, and shared-store settings are removed before start.
- Serves the built `docs/site` storefront read-only on loopback, intercepts Polar sandbox API calls over loopback (`_LoopbackPolarTransport` + `_PolarSandboxBoundary`), seeds verified buyer, bystander, and operator accounts plus the Instant Calm catalogue offer and paid audio asset with zero pre-seeded commerce rows, and isolates all runtime SQLite stores and paid-custody files inside its temporary root.
- Exposed public `payment_provider` FastAPI dependencies in `src/fluctara/api/v1/order_checkout.py` and `src/fluctara/api/v1/purchase_access.py` (updating route integration tests and the Chain C4 runtime override) so checkout and purchase-access runtimes override the payment provider without private-member access or lint suppression markers.
- Added unit and real-subprocess coverage for environment isolation, storefront and leftover-state preflight refusals, seeding, and `SIGTERM` cleanup in `tests/unit/test_serve_purchase_to_download_runtime.py`.

### Added (2026-12-07 — Disposable listening-session backend runtime for Chain C2 and shared runtime environment isolation)

- Added `isolate_runtime_environment()` in `tests/e2e/disposable_runtime.py` to strip all inherited `FLUCTARA_*`, `POLAR_*`, `STRIPE_*`, `TERRA_*`, and `EMOTIV_*` provider, telemetry, breach-screening, and shared-store environment variables before applying a disposable runtime's explicit isolated store settings, and adopted it in Chain C1 (`tests/e2e/serve_account_lifecycle_runtime.py`) and Chain C2 (`tests/e2e/serve_listening_session_runtime.py`).
- Added the self-contained Chain C2 disposable real-backend runtime (`tests/e2e/serve_listening_session_runtime.py`) for real listening-session browser chains, verifying native PyO3 `fluctara_engine` availability at startup, refusing leftover state files fail-closed, seeding real verified listener and bystander accounts plus an `instant_calm` compiled audio candidate with zero pre-seeded history or XP, and isolating SQLite stores and stream cache inside its temporary root.
- Added unit and real-subprocess coverage for environment isolation, preflight refusals, seeding, and `SIGTERM` cleanup in `tests/unit/test_serve_account_lifecycle_runtime.py` and `tests/unit/test_serve_listening_session_runtime.py`.

### Added (2026-12-07 — Disposable backend runtime for the C3 biometric-consent end-to-end chain)

- **`tests/e2e/serve_biometric_consent_runtime.py` serves isolated real auth, rights, shared-counter and closed-loop state stores on fixed loopback port `8820` for the C3 browser chain.** The chain reads the files directly: consent records in `rights.db`, sealed safety-flight exports in `shared.db` (`FLUCTARA_SHARED_COUNTERS_DB_PATH`), and the cross-worker loop mirror in `closedloop-state.db` (`FLUCTARA_CLOSEDLOOP_STATE_DB_PATH`).
  - **Accounts.** It seeds a subject with no biometric choice, which the chain makes in the browser, and a bystander who has made it.
  - **The bystander's export.** A sealed export lives one 60 s flight window, so it is not stored at start-up. The state file carries a verified two-entry bundle, which the chain stores with the bystander's token just before the subject withdraws.
  - **Start-up refusals.** Like C1's runtime, it builds on `tests/e2e/disposable_runtime.py`, binds the socket before start-up, and refuses a leftover state file or a non-localhost origin with exit code `2`.
  - **`--drop-forgetter` (negative control only).** It leaves one `BIOMETRIC_FORGETTERS` entry out of the process, so the chain can show it notices a withdrawal that keeps data. The state file names the dropped entry; a name that is not an entry is refused with exit code `2`.
- **`tests/unit/test_serve_biometric_consent_runtime.py`.** It verifies the reserved ports, the bundle against the server's own verifier, the leftover-state and origin refusals, and the seeded stores and accounts. A real withdrawal takes the bystander's stored export from 1 to 0, while the runtime with the safety-flight forgetter dropped keeps it at 1. A bad `--drop-forgetter` is refused. Each runtime is removed cleanly on `SIGTERM`.
- **Counts.** The documented Python unit-test figure in `README.md` and `VALIDATION.md` moves from 9,300+ to 9,400+ (`tools/repo_metrics.py --write`).

### Fixed (2026-12-07 — Truthful WebSocket privacy-choice refusal reasons across biometric and device sockets)

- **Truthful socket refusal reasons matching REST (`src/fluctara/api/v1/privacy.py`, `src/fluctara/ws/auth.py`):** Added `biometric_choice_refusal_reason` and `device_choice_refusal_reason` backed by `ProcessingGate.check`, plus fresh-dictionary frame constructors `biometric_choice_required_frame` and `device_choice_required_frame` (`BIOMETRIC_CHOICE_REQUIRED` and `DEVICE_CHOICE_REQUIRED` remain as default `missing_grant` reference payloads). WebSocket privacy refusals now carry the gate's coded denial reason (`missing_grant`, `withdrawn`, `expired`, `restricted`, or `objected`) instead of unconditionally emitting `missing_grant`, so clients can distinguish a cross-device withdrawal from an ungranted choice.
- **All consent-gated WebSocket endpoints updated (`src/fluctara/ws/breath_pacer.py`, `closedloop.py`, `compat.py`, `devices.py`, `evs.py`, `group_session.py`, `lazarus.py`, `notifications.py`, `orchestrator.py`):** Wired every `PUR-BIOMETRIC` and `PUR-DEVICE` socket refusal across all nine consent-gated WebSocket routers to evaluate the gate once and return its coded reason.
- **Tests and documentation (`tests/unit/test_ws_auth.py`, `tests/unit/test_ws_devices_handler.py`, WebSocket integration consent suites, `docs/manual/api/`, `docs/sphinx/api/`, `README.md`, `VALIDATION.md`):** Added unit and real-socket withdrawal/expiry/restriction refusal assertions across all nine WebSocket routers, updated manual and Sphinx WebSocket references to document the coded `ProcessingGate` reason field, and refreshed the documented Python unit-test count to `9,400+`.

### Fixed (2026-12-07 — Follow per-stream EEG sample rate in ClosedLoopCoordinator artefact pipelines)

- **PyO3 `RustArtifactPipeline` rate introspection and sibling construction (`fluctara-rs/crates/fluctara-python/src/bindings/signal.rs`, `fluctara-rs/crates/fluctara-python/fluctara_engine.pyi`):** Exposed read-only `sample_rate` and `sibling(sample_rate_hz)` on `RustArtifactPipeline`, cloning all configured channel, IMU, mains, and threshold options for the target stream rate while failing closed with `ValueError` when an 8+-channel Online ASR calibration is loaded (an ASR baseline covariance belongs strictly to the stream and rate it was calibrated on).
- **Per-stream and per-rate artefact conditioning (`src/fluctara/closedloop/coordinator.py`):** Updated `ClosedLoopCoordinator.attach_artifact_pipeline()` and `clean_eeg_packet()` to resolve an isolated pipeline per `(stream, sample_rate)` using `sibling(sample_rate_hz)` or an attached `(sample_rate_hz) -> pipeline` factory inside a bounded LRU cache (`MAX_EEG_RING_STREAMS`, cleared on `start()`, `unplug_sensor_stream()`, and biometric erasure). Unusable rates, rates outside `100–4,000 Hz`, fixed-rate pipelines without `sibling()`, and rate or stream mismatches against an ASR-calibrated pipeline fail closed as `error_veto` (`block_vetoed = True`) while preserving cardiac RR intervals.
- **Tests and docs (`tests/unit/test_artifact_pipeline.py`, `docs/manual/api/closedloop.md`, `docs/sphinx/api/closedloop.rst`, `README.md`, `VALIDATION.md`):** Added real-engine tests at `200 Hz`, `250 Hz`, and `500 Hz` (canonical `SignalFrame`, dict, and `SessionOrchestrator` paths, concurrent multi-rate streams, mid-session rate changes, LRU eviction, factory callables, and fail-closed refusals), documented the per-stream sample-rate behaviour, and refreshed the tracked unit-test metric band to `9,400+`.

### Fixed (2026-12-07 — Isolate shadow-qualification tests from inherited test-runner Gen-2 heap and reap spawned integration workers)

- **Test-runner Generation-2 heap isolation for shadow qualification (`tests/unit/test_closedloop_shadow_qualification.py`):** Added `_isolate_inherited_cyclic_gc_heap()` and an autouse pytest fixture that collects and freezes pre-existing test-runner objects (`gc.freeze()`) before each shadow-qualification test and unfreezes on teardown. Production `validate_closed_loop()` and `qualify_shadow_run()` remain completely unchanged and run with cyclic garbage collection enabled, so step latency and jitter continue to measure live GC behaviour over everything the control path allocates while unrelated prior-module application graphs can no longer stall a step mid-test. Added explicit `latency_within_budget` and `jitter_within_budget` assertions plus a heap-pressure regression test confirming cyclic GC stays enabled during every timed step.
- **Deterministic teardown for spawned multi-process test workers (`tests/integration/test_multiprocess_concurrency.py`):** Added `_reap_spawned_processes()` and wrapped all nine `ctx.Process` start blocks in `try ... finally` cleanup so timed-out or failing multi-process concurrency tests terminate and join child workers instead of leaving live background workers running into subsequent tests, with a regression test verifying mid-test reaping.

### Fixed (2026-12-07 — Deterministic kernel RLIMIT_CPU enforcement in Studio export bounds tests)

- **Codec-speed-independent `RLIMIT_CPU` verification (`tests/integration/test_studio_export_parallel_and_bounds.py`):** Replaced the 1200 s FLAC render duration heuristic in `test_per_job_cpu_and_memory_rlimits_are_enforced_by_kernel` with a test-scoped child `sitecustomize` hook that executes the real 0.2 s render unchanged and then burns deterministic per-process CPU via `time.process_time()` (6.0 CPU-seconds under a 2 s soft / 3 s hard `RLIMIT_CPU` bound), asserting actual reaped child CPU usage from `resource.getrusage(resource.RUSAGE_CHILDREN)` while exercising real compressed FLAC rendering under generous bounds in step 1.
- **Direct bootstrap `-SIGXCPU` and baseline CPU measurement (`tests/integration/test_studio_export_parallel_and_bounds.py`):** Added `test_bootstrap_cli_enforces_rlimit_cpu_with_direct_sigxcpu_and_measured_margin` measuring a real unthrottled 0.2 s FLAC bootstrap run and asserting direct `-signal.SIGXCPU` termination near a 1 s `RLIMIT_CPU` limit under a 4.0 CPU-second burner with clean terminal failure recovery.

### Fixed (2026-12-07 — First-day uptime quota tracking and eviction bounds)

- **First-day host-uptime quota tracking and key eviction (`src/fluctara/middleware/quota_manager.py`).** `QuotaManagerMiddleware._maybe_reset` now records the initial window timestamp when a subject key is first seen instead of comparing against an implicit `0` fallback, and `_last_sweep` initialises from `time.monotonic()`. Previously, while `time.monotonic() <= 86400` during the first 24 hours after a host reboot, `_reset_times` remained empty so `MAX_TRACKED_KEYS` eviction never ran and budgets spent before `86400 s` uptime reset prematurely when `time.monotonic()` crossed `86400 s`.
- **Middleware contract tests (`tests/unit/test_quota_manager.py`, `tests/unit/test_rate_limiter.py`, `tests/unit/test_response_cache.py`, `tests/unit/test_alerts_and_recovery.py`, `tests/integration/test_auth_and_transport_security_hardening.py`).** Added deterministic monotonic-clock quota eviction, 24-hour window retention, inline sweep, shared SQLite counter, and listening-admission slice edge tests, inline HTTP rate-limiter sweep and `excluded_paths` tests, `Content-Disposition: inline` caching and `Transfer-Encoding: chunked` streaming-bypass tests, multi-trial half-open `CircuitBreaker` recovery tests, and mid-lookup WebSocket token-expiry `4401` closure tests.

### Fixed (2026-12-07 — Resonance Card route engine refusal safety and rasteriser coverage)

- **Resonance Card route exception-text boundary (`src/fluctara/api/v1/cymatics_cards.py`, `src/fluctara/cymatics/card_models.py`, `src/fluctara/cymatics/cards.py`):** Added `ResonanceCardParameterRefusal(ValueError)` for authored card parameter refusals (`card_id`, width, height) so `POST /api/v1/cymatics/cards` passes through caller-safe text only for `PrivateDataLeakError` and `ResonanceCardParameterRefusal`; any other caught `ValueError` now logs a warning and returns the fixed HTTP 422 detail `CARD_RENDER_REFUSED`.
- **TrueType rasteriser dead-branch cleanup and card codec contract tests (`src/fluctara/cymatics/ttf_raster.py`, `tests/unit/test_resonance_cards.py`):** Removed unreachable empty-polyline and missing-on-curve fallback branches in `ttf_raster.py`, and added deterministic Reed-Solomon miscorrection/framing, synthetic SFNT TrueType font (`cmap` formats 4/12, short `loca`, compound transforms, cycle depth guard), bounded footer layout/clipping, narrow-stripe QR rejection, and Resonance Card route refusal tests.

### Fixed (2026-12-07 — Billing grant lifecycle privacy rights, schema v5 retirement attribution, and auth-backed email holding windows)

- **Billing grant lifecycle rights coverage with cross-subject reuse isolation (`src/fluctara/privacy/adapters.py`):** Extended `SQLiteBillingRightsAdapter` to cover `grant_bindings`, `grant_revocations`, `grant_retirements`, and `grant_actions` (alongside foreign-owner-guarded `grants`) in GDPR access and portability exports and in billing erasure retention counts (`ComponentStatus.RETAINED` / `billing.owner_decision_required`), isolating reused addresses by `user_id`/`target_user_id` on v5 records and fail-closed foreign-owner checks on legacy pre-v5 records.
- **Auth-backed email holding windows and fail-closed lower bounds (`src/fluctara/privacy/adapters.py`, `src/fluctara/privacy/rights.py`):** Added `read_auth_db_holding_windows` (combining `users.created_at` with completed `email_change_requests.consumed_at` transitions, wired via `build_default_adapters` and durably sealed across erasures in `rights_erasure_context.billing_windows_sealed` with open upper bounds capped at erasure preparation time) so every held address — including the initial and current addresses — carries a concrete `[arrival, departure]` window for webhook correlation. When no identity-store holding windows are supplied and a retired address lacks an arrival retirement timestamp in `billing.db`, webhook correlation for that retired address fails closed (while still exporting the `grant_retirements` row) so an earlier holder's provider events cannot be disclosed.
- **Billing SQLite schema v5 retirement attribution (`src/fluctara/billing/sqlite_store.py`, `src/fluctara/billing/subscriptions.py`, `src/fluctara/api/v1/auth_email_change.py`):** Added nullable `grant_retirements.user_id` (`BILLING_SCHEMA_VERSION = 5`) via additive `ALTER TABLE` migration and threaded `user_id` from `approve_product_grant` through `approve_access_grant_transition` and `transfer_grant`.

### Added (2026-12-07 — Research LSL Hardware Profiles, Bounded XML Auto-Mapping, and Fail-Closed Electrode Location Units)

- **Research LSL hardware profile catalogue and bounded XML auto-mapping (`src/fluctara/devices/neuro/lsl_profiles.py`, `src/fluctara/api/v1/experiment_studio_lsl_profiles.py`):** Added fifteen unqualified research Lab Streaming Layer (LSL) hardware profiles across EEG caps, ear-EEG, and multimodal ExG systems, exposed via authenticated `GET /api/v1/self-tracking-studies/lsl-profiles` and `POST /api/v1/self-tracking-studies/lsl-profiles/auto-map` with lazy handler-level device imports, strict DTD/ENTITY and payload/depth bounds, case-sensitive UCUM physical unit resolution (`ms` vs `mS`, refusing miscased symbols such as `MV`), channel-type physical dimension checking, and fail-closed 3D electrode `<location><unit>` scaling to millimetres (empty/`mm` ×1, `cm` ×10, `m` ×1000, spelled-out metric names case-insensitive, refusing miscased or unknown location units such as `M` or `in` with HTTP 422).
- **Local-only `pylsl` window acquisition and documentation (`docs/manual/api/self_tracking_studies.md`, `docs/sphinx/api/self_tracking_studies.rst`):** Added `acquire_lsl_profile_window` with local-hardware guard enforcement and `inlet.time_correction()`, accompanied by unit, live in-process `pylsl`, cold-import laziness, and route regression tests (`tests/unit/test_lsl_research_profiles.py`, `tests/integration/test_lsl_research_profiles_live_and_routes.py`).

### Fixed (2026-12-07 — EEG 10–20 montage and cranial labels stay at or above 12 px down to 360 px viewports)

- Added a narrow-phone `@media (max-width: 420px)` layout rule in `docs/site/css/sensory.css` that widens `#anatomy-reference.guide-band` symmetrically within the `14 px` page gutter, trims `.eeg-svg` frame padding from `6 px` to `2 px`, and tightens `.eeg-lbl-active` / `.eeg-lbl-ref` tracking (`-0.04em`) so every rendered EEG 10–20 montage overlay and cranial mode (`eeg_10_20`, `fnirs_optodes`, `in_ear_eeg`) stays at or above `12.0 px` rendered label height and strictly inside its electrode disc and card border at `360 px` and `375 px` viewports (including under `DejaVu Sans Mono` hinting) with zero horizontal overflow down to `320 px`.
- Extended `tests/e2e/test_public_sensory_page.py` (executed by the CI browser-smoke job) across `320 px`, `360 px`, `375 px`, `390 px`, and `1440 px` in dark and light themes to verify rendered label size, horizontal and vertical node-box containment, card-border containment, pairwise non-overlap on all EEG 10–20 montages and `in_ear_eeg`, and a route-intercepted negative control proving `360 px` and `375 px` drop below `12.0 px` without the narrow-viewport rule.

### Fixed (2026-12-06 — Passkey recovery handoff privacy rights coverage and atomic email-verification token consumption)

- **Passkey recovery handoff rights coverage (`src/fluctara/privacy/adapters.py`):** Added `passkey_recovery_handoffs` to `SQLiteAuthRightsAdapter._USER_TABLES` so GDPR access and portability exports include passkey recovery handoff records and account erasure deletes them from `auth.db`.
- **Atomic email-verification token consumption and constant-time hash comparison (`src/fluctara/platform/email_verification_store.py`):** Wrapped `EmailVerificationStore.consume()` in a `BEGIN IMMEDIATE` transaction with `timeout=5.0` / `PRAGMA busy_timeout = 5000`, verified `UPDATE` `rowcount == 1` with clean rollback on early exits and exceptions, and replaced `!=` on context `token_hash` with `hmac.compare_digest` in both `is_valid()` and `consume()`.

### Added (2026-12-06 — Myography sEMG MDF/MNF & Advisory Jaw-Clench Flag, Movella DOT IMU, and Baropodometry)

- Added surface electromyography (`fluctara.devices.myography.semg_processor`) computing 500–4000 Hz RMS envelopes, median frequency (`MDF`) and mean frequency (`MNF`), whose downward shift indicates muscle fatigue (Merletti & Lo Conte, 1997), and a standalone advisory masseter/temporalis jaw-clench contamination flag that callers may use to discard concurrent cranial EEG epochs (not wired into the closed-loop EEG controller; thresholds cited to Goncharova et al., 2003 and Muthukumaraswamy, 2013).
- Added Movella DOT 9-DoF BLE Complete Quaternion + Free Acceleration packet parser (`fluctara.devices.myography.movella_dot`, citing `xsens/xsens_dot_server` `364d521a`, marked `ADAPTER_IMPLEMENTED_UNQUALIFIED`) and plantar baropodometry Centre-of-Pressure sway path, mean velocity, and exact `χ²(2, 0.95)` 95 % confidence ellipse analysis (`fluctara.devices.myography.baropodometry`, citing Prieto et al., 1996); analysis-only sEMG and baropodometry profiles are marked `NOT_INTEGRATED`.
- Mounted `PUR-BIOMETRIC`-gated routes under `/api/v1/protocol-packages/myography` with lazy handler-level device imports (`fluctara.api.v1.protocol_packages_myography`), registered in `fluctara.privacy.biometric_routes.GATED`, with manual/Sphinx docs and 100 % line and branch test coverage.

### Fixed (2026-12-07 — The safety-flight export needs the biometric choice, and free-form bodies are inventoried)

- **`POST /api/v1/closedloop/safety-flight` checks `PUR-BIOMETRIC` first (`src/fluctara/api/v1/closedloop.py`).** The sealed flight export is biometric data under `RET-BIOMETRIC`, and the app uploads it when its session tears down, which can follow a withdrawal. Without the choice, or after it is withdrawn, the route answers 403 `privacy_choice_required` (reason `missing_grant` or `withdrawn`) and stores nothing. The route is listed in `GATED` and in `SEEN_BY_HAND`, since its body is a free-form mapping.
- **The biometric route inventory covers free-form bodies (`src/fluctara/privacy/biometric_routes.py`, `tests/integration/test_biometric_route_inventory.py`).** Readings can arrive under caller-chosen names where the name scan cannot see them: inside a `dict`, `Mapping` or `Any` body, inside such a field at any depth of a body model, or in a body model that keeps unknown keys (`extra="allow"`). The scan now finds every writing operation with such a body: 182 on this base, of which 35 were already gated and 1 already explained, and the other 146 are classified here. Each must be gated (and in `SEEN_BY_HAND` when the field scan does not already see it), pending, in `NOT_READINGS`, or in the new `FREE_FORM_NOT_READINGS` with the reason; a new route with a free-form body fails the inventory until it is classified.
  - **Pending.** 26 operations may receive readings without checking the choice. They wait on the owner's and DPO's decision, each with its reason:
    - the session EVS fields;
    - the personalization profile (`iaf_hz`, five health-condition flags and any other key);
    - the v1 wellness batch (any metric name);
    - the adaptive profile import (`individual_alpha_freq`);
    - stateless calculators and transformations, among them the federated aggregate of `evs_score`;
    - backups and offline sync payloads;
    - clinician patient data and research participant data;
    - the voice digital twin.
  - **Free-form, no readings.** 120 operations are in `FREE_FORM_NOT_READINGS`. A test drops each entry in turn and checks that the inventory then fails, and another requires that every entry still has a free-form body.
- **Tests (`tests/integration/test_closedloop_routes.py`).** The export is refused before a grant and after a withdrawal, and stored with the grant. Through the real withdrawal route, the stored export goes to zero, and a later teardown upload is refused and leaves zero.
- **Docs.** `docs/manual/api/closedloop.md` (the route's choice) and the free-form rule in `docs/manual/api/user-sovereignty.md` and `docs/sphinx/api/user-sovereignty.rst`.

### Added (2026-12-05 — g.tec Unicorn Hybrid Black and Shimmer3 GSR+ through BrainFlow)

- **Two new catalogued devices**, both `adapter_implemented_unqualified` on a local BrainFlow installation.
  - **g.tec Unicorn Hybrid Black** (BrainFlow board 8, 250 Hz). It streams 8-channel EEG (Fz, C3, Cz, C4, Pz, PO7, Oz, PO8), accelerometer, gyroscope and battery, and opens the first paired headset.
  - **Shimmer3 GSR+** (BrainFlow board 68). It streams EDA in µS through the unit's Bluetooth serial port. Only the original Shimmer3 (hardware version 3) works: BrainFlow 5.24.0 refuses the current Shimmer3R (`shimmer/shimmer3.cpp:450-465`).
- **Audited units.**
  - The Unicorn's EEG, accelerometer, gyroscope and battery units are g.tec's statement. Its channel list (https://github.com/unicorn-bi/Unicorn-Recorder-Hybrid-Black/blob/476f06b1bc4e15488962169e4d1863bfee9f1faa/README.md, commit `476f06b1`, retrieved 2026-12-05) gives "EEG channel 1 in microvolts", "Accelerometer X in g", "Gyroscope X in deg/s" and "Battery Level in percent", and BrainFlow copies the values unscaled.
  - The Shimmer3's EDA is BrainFlow's own conversion to µS. Its accelerometer, gyroscope, temperature and ECG rows are raw ADC counts and are refused as `raw_counts_uncalibrated`; its battery row is refused as `unit_not_cited`.
- **0 µS is not a reading.** Shimmer3 writes 0 µS where its GSR range is invalid or its conversion is not positive. Those samples are marked `not_reported`; a positive conductance is not.
- **Sourced impedance and battery rows** (`SOURCED_ROW_UNITS`, formerly private) now record their kind of source and, for a vendor statement, its claim.
- **Sensory body map.** The Unicorn is on the scalp-EEG interface with its montage, which adds PO7 and PO8 to the 10–20 overlay. The Shimmer3 GSR+ is on the wrist EDA interface. g.tec and Shimmer move to `works_today` for these two products only, with physical qualification pending.

### Added (2026-12-06 — Open BLE core temperature GATT decoders, 4-minute 0.05 Hz EGG analysis, and sweat microfluidics)

- **greenTEG CORE Spec V2.2 BLE GATT decoder (`src/fluctara/devices/thermal/core_temp.py`).** Implemented the exact conditional field order and Flags bit definitions of greenTEG CoreTemp BLE Service Specification V2.2 (Tables 2–4 and Table 5 worked example: optional skin temperature, core reserved, Quality & State bitfields with reserved-bit refusal, °F-to-°C unit conversion, heart rate, Heat Strain Index in `0.1 a.u.`, and `0x7FFF` 'Data not available' sentinel handling), with ISO 9886:2004 (`38.5 °C`) and Brown et al. 2012 (`35.0 °C`) thermal alert references.
- **Cosinuss standard Bluetooth SIG GATT decoders (`src/fluctara/devices/thermal/cosinuss.py`).** Implemented standard Bluetooth SIG Health Thermometer (`0x1809`/`0x2A1C` IEEE-11073 32-bit `FLOAT`), Heart Rate (`0x180D`/`0x2A37`), and 16-bit IEEE-11073 `SFLOAT` SpO2 and perfusion decoders matching the Cosinuss BLE developer wiki, marked `ADAPTER_IMPLEMENTED_UNQUALIFIED`.
- **Epigastric 4-minute 0.05 Hz EGG slow-wave analyser and sweat microfluidics (`src/fluctara/devices/biochemical/egg.py`, `src/fluctara/devices/biochemical/sweat.py`).** Enforced the 240 s (4-minute) standard EGG running-spectrum duration (Yin & Chen 2013; Parkman et al. 2003) for accurate bradygastria/normogastria/tachygastria band-power fractions near the 2.0 and 4.0 cpm edges, cited sweat sodium/fluid thresholds (Baker 2017; Sawka et al. 2007), and honestly marked both analysis-only profiles `NOT_INTEGRATED`.
- **Lazy-importing REST routes (`src/fluctara/api/v1/measure_qualification_thermal_biochem.py`, `src/fluctara/privacy/biometric_routes.py`).** Mounted `GET /profiles` and `PUR-BIOMETRIC`-gated `POST /egg` and `POST /sweat` under `/api/v1/measure-qualifications/thermal-biochem` with handler-level lazy device imports so importing the router never triggers `fluctara.devices`, `scipy`, `brainflow`, or `pylsl`.

### Fixed (2026-12-06 — The server's copy of the app's consumption snapshot follows the sensor-bus split)

- `src/fluctara/api/v1/app_api_consumption.json` is copied again from the app's `config/api-consumption.json` at app commit `b57e68e0e8df8dc6d6bc93efd55c638ce86b177d`, which `surface_ledger.APP_CONSUMPTION_SOURCE_COMMIT` records. The app moved its `/ws/devices` URL helper from `src/lib/sensor-bus.ts` to `src/lib/sensor-bus-plugins.ts`, so one source path changed; the set of routes the app uses did not.

### Fixed (2026-12-06 — Defer heavy device and SciPy imports inside sensor API route handlers)

- **Lazy handler-level device imports across sensor API routers (`src/fluctara/api/v1/ans_cardiorespiratory.py`, `src/fluctara/api/v1/closedloop_ocular.py`, `src/fluctara/api/v1/optical.py`).** Moved module-top `fluctara.devices.*` and `fluctara.research.bids_nirs` imports inside route handlers and helpers while keeping Pydantic request schemas pure Python (with defaults pinned to canonical device constants by unit tests). Cold import of `fluctara.api.v1.ans` drops from `1,577` modules (pulling `scipy`, `brainflow`, and `pylsl`) back to `875` modules, cold import of `fluctara.api.v1.closedloop` drops `scipy` and `fluctara.devices.ocular`, and cold import of `fluctara.api.v1.optical` drops `fluctara.devices`, `brainflow`, and `pylsl`.
- **Subprocess import-budget regression tests (`tests/unit/test_sensor_router_lazy_imports.py`).** Added fresh-interpreter tests enforcing `len(sys.modules) <= 950` on `fluctara.api.v1.ans`, verifying zero eager `fluctara.devices`, `scipy`, `brainflow`, or `pylsl` imports on direct sensor router import, verifying first-use loading when handlers execute, and asserting schema-default parity against device module constants.

### Fixed (2026-12-06 — Canonical blink HED sidecar mapping, duplicate-tag prevention, and early 1.9.0 eye-tracking refusal test)

- **Canonical `blink` HED v8.3.0 sidecar resolution and duplicate-tag prevention.** Added `"blink": "Action, Blink"` to `FLUCTARA_TRIAL_TYPE_HED`, introduced `resolve_trial_type_hed` and `deduplicate_row_hed` in `fluctara.research.bids_hed` (wired into `bids_export._write_recording` and `bids_eyetrack._merge_task_events`), and extended `validate_events_hed_files` to catch both `SIDECAR_KEY_MISSING` and `TAG_EXPRESSION_REPEATED` offline. Co-recorded multimodal eye-tracking blink events now populate `trial_type.HED["blink"]` cleanly without repeating tags in the row `HED` column, eliminating the official Deno `bids-validator` `HED_WARNING / SIDECAR_KEY_MISSING` warning (0 errors, 0 HED warnings).
- **Early refusal test for eye tracking under `BIDSVersion` 1.9.0.** Added `extract_official_validator_hed_warnings` in `fluctara.research.bids_multimodal_validation` and dedicated unit tests in `tests/unit/test_bids_multimodal_physio_and_eyetrack.py` pinning the pre-staging `ValueError` refusal (`"predates BIDS eye-tracking support"`) on both `export_bids_multimodal_dataset` and `export_bids_eeg_dataset` before `_write_dataset_header` is reached.

### Added (2026-12-06 — Polar Verity Sense PMD optical PPG/PPI/52 Hz ACC and Polar H10 4 Hz EDR surrogate parity)

- Added `polar_pmd.py` and `polar_pmd_frames.py` under `src/fluctara/devices/wearables/` (re-exported from `polar.py`) implementing byte-exact Python parity with the browser Polar PMD driver: Polar H10 `130 Hz` ECG, causal `4 Hz` uniformly resampled single-lead ECG-derived respiration surrogate (`PolarEdrExtractor`, Moody et al. 1985 amplitude-based method, unvalidated against a respiration reference, `respiration.edr` in `uV`), `25/50/52/100/200 Hz` 3-axis ACC, Polar Verity Sense `55/135 Hz` 4-channel optical PPG (`0x00` uncompressed and `0x80` delta-compressed), and 6-byte optical PPI (`cardiac.ppi_ibi` in `ms` with fail-closed `QualitySeverity.INVALID` annotations on firmware blocker, lost skin contact, or intervals outside conventional `[250, 2,000] ms` physiological artefact bounds).
- Updated `DeviceType.POLAR_VERITY` in the device catalogue to `ADAPTER_IMPLEMENTED_UNQUALIFIED` (`sample_rate=55`, Chromium Web Bluetooth optical PPG/PPI and `52 Hz` ACC; never claiming ECG or hardware qualification) and updated `DeviceType.POLAR_H10` to record the causal `4 Hz` EDR surrogate alongside `130 Hz` ECG, RR, and `25/50/100/200 Hz` ACC.
- Regenerated `/sensory/` and `/explore/` public catalogue data and updated device user guides and bench path counts (`21 -> 22`).

### Added (2026-12-06 — Bluetooth SIG standard GATT profiles: PLX SpO2 0x1822, Health Thermometer 0x1809, Battery 0x180F, and Device Information 0x180A)

- **Bluetooth SIG GATT binary decoders and canonical frame builders.** Added `fluctara.devices.wearables.ble_sig_profiles` and `fluctara.devices.wearables.ble_sig_frames` implementing primary-source standard GATT profiles without vendor lock-in:
  - Strict IEEE-11073-20601 16-bit SFLOAT and 32-bit FLOAT decoders (Bluetooth SIG GATT Specification Supplement 2026-09-09, Table 2.1) that fail closed on all five special sentinels (`+INFINITY`, `NaN`, `NRes`, `RFU`, `−INFINITY`) and float64 overflows.
  - Pulse Oximeter Service (`0x1822`, Pulse Oximeter Service Specification v1.0.1): PLX Continuous (`0x2A5F`) and Spot-Check (`0x2A5E`) decoders with optional fast/slow SpO2 & PR, 7-byte GATT Date Time, measurement/sensor status bitfields, and Pulse Amplitude Index (`PAI`), emitting canonical `fluctara.frame.v1` frames (`oximetry.spo2` in `%`, `cardiac.hr` in `{beats}/min`, optional `oximetry.pai` in `%`) with explicit warning annotations for non-zero sensor status flags.
  - Health Thermometer Service (`0x1809`, GATT Specification Supplement 2026-09-09, §3.239 and §3.242): Temperature Measurement (`0x2A1C`) and Intermediate Temperature (`0x2A1E`) decoders converting Fahrenheit to Celsius via `Cel = (F − 32) * 5 / 9`, validating 7-byte timestamps and body site codes (`1..9`), and emitting `thermal.body_temp` in `Cel` with out-of-band physiological warnings outside `[30, 45] Cel`.
  - Battery Service (`0x180F` / `0x2A19`) percentage (`0..100 %`, low-battery warning at `<= 15 %`) and Device Information Service (`0x180A` / `0x2A24..0x2A29`) UTF-8 metadata sanitisation with SHA-256 serial-number hashing (`hardware_id_hash`) so raw hardware serials never enter `SourceIdentity`.
- **Device catalogue and public sensory map.** Registered `generic_ble_plx` and `generic_ble_thermometer` in the device catalogue as open-protocol `web_bluetooth` `adapter_implemented_unqualified` non-product protocol entries, updated `operations/catalogue/sensory_ecosystem.json`, repository metrics markers (`37` catalogued, `14` unqualified), encoded the inline static `#body-sil` fallback path using exact integer relative cubic deltas (`tools/public_sensory_figure.py`) for 1,286 bytes of `/sensory/` HTML headroom with identical control points, and regenerated `docs/site/sensory/` and `docs/site/explore/`.
- **Tests.** Added `tests/unit/test_ble_sig_profiles.py` achieving 100 % line and branch coverage on both new modules, shared cross-runtime golden vectors, IEEE-11073 sentinel refusals, and real `ReferenceSensorProjector` ingestion checks.

### Added (2026-12-06 — Disposable backend runtime for the C1 account-lifecycle end-to-end chain)

- **`tests/e2e/serve_account_lifecycle_runtime.py` serves isolated real auth, passkey, profile, mail and privacy stores on fixed loopback port `8818` for the C1 browser chain.** Uses `tests/e2e/disposable_runtime.py` with `FLUCTARA_WEBAUTHN_RP_ID=localhost`, `FLUCTARA_MAIL_TRANSPORT=sink`, pre-bound socket startup, seeded distinct operator and bystander accounts across `auth.db`, `runtime.db`, `mail.db` and `rights.db`, and fail-closed refusal (exit code `2` with a clear stderr message, leaving existing bytes untouched) when a leftover state file from a crashed run is present.
- **`tests/unit/test_serve_account_lifecycle_runtime.py` verifies origin validation, leftover-state refusal, real multi-store seeding, `/health` readiness and clean `SIGTERM` removal of the exclusive state file and temporary stores.**

### Changed (2026-12-06 — Align Python 3.11.18/3.12.16/3.13.18 and Node.js 26 across backend CI and Dockerfile)

- Raised CI Python versions across `.github/workflows/ci-*.yml` from `3.11`/`3.12`/`3.13` to exact patch versions `3.11.18`, `3.12.16` and `3.13.18`, aligned `Dockerfile` to `python:3.12.16-slim`, updated the five backend `actions/setup-node` steps to Node.js `26` on `actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce` (`v7.2.0`), advanced all fifteen `dtolnay/rust-toolchain` pins to `39008827e6b4319a349e9a42dfc90579dd25f1ca` (`# stable`, keeping `toolchain: 1.98.1`), and updated `tests/unit/test_container_image.py` and `tests/unit/test_environment_alignment.py` to enforce the exact runtime pins.

### Fixed (2026-12-06 — Long audio and voice inputs no longer stop other Python threads while they cross into the engine)

- Nine engine calls that take whole audio or voice buffers no longer hold the GIL while they copy their input in:
  - the two voice analysers;
  - `py_cross_correlate`;
  - the grain renderer;
  - `RustSpatialProcessor.spatialize`;
  - `process_stereo` of the spatial AM, virtual-bass and DC-blocker processors;
  - the true-peak limiter.

  Each used to copy its whole input in one hold. Other Python threads, such as a server's event loop, stopped for the whole copy: at 1M samples, 74 ms for a float32 voice upload and 46 ms for the limiter's two lists.
- **How it works.** Inputs are read in steps. Once a hold has lasted a quarter more than the interpreter's switch interval (`sys.getswitchinterval()`, 5 ms by default), the GIL is handed to the waiting thread; by then that thread has asked for it, so CPython passes it over directly. The releasing thread waits 100 µs on its own core rather than sleeping, so the core does not go idle at each hand-over. One timer covers a whole call, so reading two channels never chains two holds.
  - **Inputs.** A float64 or float32 NumPy array or `array` in the host's byte order is copied through memory-view slices. A byte-swapped array is read item by item, like any other sequence, so it gives its true values: PyO3 0.30 accepts a big-endian float format on a little-endian host and would copy its bytes unswapped. Lists and other sequences are read item by item, as before. Strings, mappings and non-numeric samples are refused exactly as before, with the same message and the same "while processing" note.
  - **Results are returned as before.** A result list is built in one hold, as PyO3 built it, so a call that returns a long list still holds the GIL while it builds that list. Building results in steps, with every slot valid at each hand-over, made list-returning calls up to 4.6 % slower on the reference host without unsafe code, so it is not done.
  - **Concurrent writes.** A buffer cannot be resized while it is read. A write another thread makes into it during the read is seen by the later steps only.
- **The cycle detector.** It now uses the same shared reader, so its holds also follow the switch interval instead of a fixed 65,536 items. Its refusals carry PyO3's "while processing 'data'" note again.
- **`fluctara.audio.synthesizer`** passes its float32 arrays straight to these calls instead of through `tolist()`. Its rendered buffers are bit-identical.
- **The binding crate opts into the workspace lints**, so `unsafe_code = "forbid"` now applies to it too. It contains no unsafe code.
- **Types.** The stub types the converted parameters as taking a float64 or float32 NumPy array too. Its header now notes that stubtest checks the installed stub.
- **Tests.** `tests/unit/test_native_gil_release.py` bounds the longest main-thread pause at four switch intervals while each case reads 4,194,304 samples, as a list, a float32 array or a float64 array, and returns a short result. Calls that return a long list are outside that bound and the test says so. `tests/unit/test_engine_sample_byte_order.py` checks byte-swapped and reversed float64 and float32 arrays against the plain list of the same values. `tests/unit/test_detect_cycles_input.py` describes the reader as it is.
- **Throughput** (pre-registered base / final / base2 benchmark, three rounds at 1M and 8M samples on the two-socket reference host): of 20 array cases, 18 are 7–66 % faster and 2 are within noise. Of 18 list cases, 17 are within noise and 1 is 3 % faster; their deltas run from −10 % to +7 %. No case is slower beyond its noise band. The noise bands were 1–29 %.

## [0.3.1] — 2026-12-06

A safety and multi-device release. The closed-loop runtime gains a physiological safety supervisor with latched faults, a manual stop that really stops, and flight records that can be exported, verified and erased. Several EEG headsets can run at once: each stream keeps its own sample rate, sliding window and EVS scorer, and concurrent headsets give one combined estimate per adaptation tick. The REST EEG and EVS routes and `/ws/evs` take explicit sample rates and refuse unusable rates and short signals. Physical units are qualified on the bench; BrainFlow, LSL and Movesense inputs carry cited units and richer metadata; research exports follow BIDS v1.11.1 with physiological, eye-tracking and HED data; error tracking moves to `sentry-sdk` 3 with zero-PII data collection.

### Fixed (2026-12-06 — Per-stream EVS sibling without a target is tested)

- **`EVSScorer.sibling` on a scorer with no target is now tested.** The per-stream scorer added for concurrent EEG streams copies its parent's target only when one is set; the case without a target was never exercised, so the full-suite coverage gate read `src/fluctara/evs/scorer.py` at 99.30 % (branch 134->136) on main. A test now builds a sibling before any target is chosen and checks that it has none, and that a later target on the parent does not reach it.

### Added (2026-12-06 — Optical CW/TD-fNIRS, HD-DOT, SNIRF v1.1, and BIDS-NIRS v1.9.0)

- **Modified Beer–Lambert Law and short-separation scalp regression (`src/fluctara/devices/optical/prahl_hemoglobin_1999.py`, `src/fluctara/devices/optical/mbll.py`).** Added Prahl's (1999) exact 151-row 2 nm (`650–950 nm`) OMLC base-10 haemoglobin molar extinction tabulation with linear interpolation strictly between adjacent tabulated rows, Scholkmann & Wolf (2013) age/wavelength Differential Pathlength Factor calculation, exact multi-wavelength MBLL inversion (`Δ[HbO2]`, `Δ[HbR]`, `Δ[HbT]` in `µmol/L`), and OLS short-separation (`<= 15 mm`) superficial haemodynamic regression.
- **Lazy-`h5py` SNIRF v1.1 HDF5 codec (`src/fluctara/devices/optical/snirf_reader.py`).** Added deterministic HDF5 writer, fail-closed reader, and metadata tag extractor loading optional `h5py` lazily (raising `SnirfHdf5UnavailableError` when absent so server startup never depends on `h5py`), enforcing all six mandatory SNIRF v1.1 `/nirs/metaDataTags` (`SubjectID`, `MeasurementDate`, `MeasurementTime`, `LengthUnit`, `TimeUnit`, `FrequencyUnit`), ISO date/time syntax, and case-sensitive SI/UCUM units.
- **Optical LSL profiles and intake (`src/fluctara/devices/optical/fnirs_lsl.py`).** Added six non-invasive optical device profiles (Artinis Brite/Portalite/OctaMon, NIRx NIRSport2, Cortivision Photon Cap, Gowerlabs LUMO, Kernel Flow2, Optohive — marked `ADAPTER_IMPLEMENTED_UNQUALIFIED`), hosted-production local-hardware refusal, and clock-corrected `pylsl` chunk capture bridging into CW MBLL.
- **BIDS-NIRS v1.9.0 export and `/api/v1/optical` routes (`src/fluctara/research/bids_nirs.py`, `src/fluctara/research/bids_nirs_validation.py`, `src/fluctara/api/v1/optical.py`, `src/fluctara/privacy/biometric_routes.py`).** Added standalone consent-gated BIDS-NIRS v1.9.0 export and validation emitting probe-scoped `*_optodes.tsv` and `*_coordsystem.json` (`sub`/`ses`/`acq` only, without `task-` or `run-`), enforcing SNIRF-to-BIDS coordinate unit agreement, scanning text and SNIRF HDF5 metadata for personal data, registering both `POST /api/v1/optical/mbll` and `POST /api/v1/optical/bids-nirs-export` in `GATED` (`PUR-BIOMETRIC`), and returning HTTP `503` (releasing the export unit) when `h5py` is absent.

### Added (2026-12-06 — Electrode sites for fixed-montage BrainFlow boards and regional EEG telemetry)

- **Electrode sites.** BrainFlow frames of the boards whose EEG montage the hardware fixes carry each channel's electrode site as `body_site` (`placement: device_fixed_montage`). The boards are Muse 2 and Muse S (also over BLED), Crown and Unicorn.
  - **Source.** The sites are cited from BrainFlow 5.24.0's board descriptions (`FIXED_MONTAGE_EEG_SITES`) and pinned by a test to the audited release.
  - **Mismatches.** A descriptor with another EEG row count gets no sites.
  - **User-wired boards.** Cyton and Cyton Daisy, whose electrodes the user places, carry none. `SignalChannel` gains an optional `body_site`.
- **Regional telemetry.** The closed loop's tick provenance (`eeg_combination`) now carries `regions`: frontal, central, temporal, parietal and occipital, by 10-10 label prefix (Oostenveld & Praamstra 2001).
  - **Contents.** Each region gives its channel count, streams and pooled relative profile, and is reported only with a usable channel. Unknown sites are counted, and contributors list their `sites`.
  - **Telemetry only.** No rule reads the regions, and the combined estimate and focus are unchanged.
  - **On real EEG** (PhysioNet EEGMMIDB S001), the occipital alpha share is 0.11 with eyes open and 0.60 with eyes closed.

### Fixed (2026-12-06 — Deterministic leak check in the malformed pool-size health test)

- **`test_malformed_pool_size_starts_and_degrades_health` no longer fails at random.** It set `FLUCTARA_DB_POOL_SIZE=abc` and asserted that `abc` is absent from the captured log, but the log also carries random hexadecimal request and trace ids, which contain `abc` by chance (main CI, coverage shard 7: request id `5eabc695…`). The malformed value is now `pool-size-not-an-integer`, which no hexadecimal id or timestamp can contain; the leak assertion itself is unchanged.

### Fixed (2026-12-06 — Compiled-runtime coverage of the REST EEG refusal paths)

- **The compiled-runtime coverage step now runs the REST EEG sample-rate and short-signal route tests.** The step enforces 100 % coverage of `src/fluctara/api/v1/biometrics.py`, but its test list did not include `tests/integration/test_biometrics_eeg_sample_rate.py` and `tests/integration/test_biometrics_eeg_short_input.py`, so the HTTP 422 refusals of `/eeg/band_powers` and `/eeg/peak_frequency` counted as missed and the step failed on main. Both modules are now in the list; no threshold changed.

### Changed (2026-12-06 — Concurrent EEG headsets give one combined estimate per adaptation tick)

- **Behaviour change, also for one headset.**
  - **The tick.** The closed-loop rules now run once per adaptation tick (1.0 s of session time), not on every packet.
  - **The focus estimate.** Focus is alpha / (theta + 0.01) on *relative* band powers (0.5–30 Hz), pooled over every usable channel of every contributing headset. Before, it was alpha / (theta + 0.1) on the absolute powers of the first full channel.
  - **Why.** The old focus depended on gain: a 0.5 µV window with an alpha/theta ratio of 0.93 read 0.19 and fired `focus_low_smr`; it now reads 0.91. At 2 µV it is 0.74 (0.61 before). Theta- and alpha-dominant windows are unchanged.
  - **The 0.4 threshold was re-validated** on real EEG (PhysioNet EEGMMIDB S001 baselines): eyes open, 12% of windows below 0.4 (a posterior first channel: 11% before); eyes closed, 0%.
- **Session clock.** A stream's clock is its sample count over its rate, anchored so that its first packet ends at the session clock. Two headsets at 10 packets a second for 10 s give 10 evaluations, not 200. Without EEG, every packet is still evaluated.
- **Live wall guard.** A live session also needs 0.9 s of wall time between evaluated ticks, so a buffered burst is evaluated once (`eeg_ticks_coalesced`). A replay keeps every data-time tick.
- **The combination.** `fluctara.closedloop.combination` (`pooled_channel_relative_v1`) has a 0.5–30 Hz denominator that every accepted rate observes, so rates and gains are comparable. Usable channels are full, finite and not flat (amplitude artefacts are left to an attached artefact pipeline, because real EEG exceeds the analyser's 150 µV heuristic). Gamma is pooled only when every contributor is at 200 Hz or above.
- **Who contributes.** A headset that is `stale`, `unaligned`, `clock_uncertain` or without usable channels is excluded and rejoins after two good ticks. A lagging one is `realigned`. A lone headset defines the clock. With no usable headset, focus is unavailable and only the cardiac rules can fire.
- **Provenance.** Events carry `eeg_combination`, with contributors, channels, weights, windows, profiles and exclusions. `ClosedLoopCoordinator.eeg_combination()` returns it. The status adds `eeg_session_s`, `eeg_streams` and `eeg_membership_log`. `evs_score` is the contributors' channel-weighted latest EVS. A replay beside live headsets is listed as `replay_not_commandable`.
- **For tests.** `ClosedLoopCoordinator(monotonic=...)` accepts the wall clock. `tests/closedloop_clock_support.PacedClock` stands for real-time delivery in tests that send live data faster than real time. Tests that pinned per-packet evaluation or first-channel focus now pin the tick and the pooled relative focus.

### Fixed (2026-12-06 — Concurrent EEG streams never share one EVS window)

- The closed-loop coordinator fed channel 0 of every EEG packet into its one EVS scorer, so two headsets filled one EVS window with two devices' samples, possibly at two rates. Now the first EEG stream of a session is scored by the scorer the coordinator was given, exactly as one headset always was, and every other stream by its own scorer: same window, interval, artefact threshold and target, at its own rate, without the first stream's baseline, in a least-recently-used table of at most 16 streams. A first stream that changes rate or is unplugged moves on to its own scorer instead of continuing the attached scorer's window. `EVSScorer.sibling(rate)` builds the per-stream scorers, `ClosedLoopCoordinator.evs_streams()` lists them, the status reports `evs_streams` and `evs_primary_retired`, and `eeg_stream_key` is now public.
- A session's EVS scorer is locked to the first reading's EEG stream as well as its rate. Readings from another stream are not scored and are counted in `evs_stream_mismatch` (status and telemetry). Readings that name no stream are scored as before.

### Added (2026-12-06 — Ocular sensorics: infrared pupillometry, Gazepoint Open Gaze v2.0 TCP, and periocular EOG)

- **Infrared pupillometry & declared-schema LSL gaze intake (`fluctara.devices.ocular.pupil_lsl`):** Conditions numerical gaze angles (degrees) and pupil diameter (`0.8–10.0 mm`) with bounded short-blink linear interpolation (`<= 250 ms`), excludes longer and boundary occlusions without extrapolation, computes the bounded logistic `tonic_pupil_dilation_index` in `(0, 1)` (documenting luminance confounding via the pupillary light reflex), maps LSL streams strictly by declared `<desc><channels>` labels and case-sensitive SI/UCUM units (ingesting Pupil Core `App-PupilLabs` 22-channel streams and refusing unlabelled or pixel-only relays such as Neon `[x, y]` with `OcularLslSchemaError`), enforces `local_hardware_transports_enabled()`, and reports honest integration status (`ADAPTER_IMPLEMENTED_UNQUALIFIED` only where a reader exists; `NOT_INTEGRATED` for readerless vendor SDK devices) with zero eye/scene video persistence.
- **Gazepoint Open Gaze API v2.0 local TCP adapter (`fluctara.devices.ocular.gazepoint_tcp`):** Enables `TIME`, `POG_FIX`, `PUPIL_LEFT`, `PUPIL_RIGHT`, `EYE_LEFT`, `EYE_RIGHT`, and `DATA` per Open Gaze API v2.0, parses `<REC ... />` lines via bounded single-tag attribute extraction (zero XML entity expansion), gates SI-metre `LPUPILD`/`RPUPILD` on `LPUPILV`/`RPUPILV` (respecting optional `LPV`/`RPV`), supports exact `atan2` visual angle from physical display dimensions and viewing distance alongside an explicit approximate screen-fraction FOV fallback, and restricts TCP connections to loopback or RFC 1918 private LAN hosts with a 256 KiB read cap.
- **Periocular EOG extractor (`fluctara.devices.ocular.eog_extractor`):** Detects vertical EOG blinks, applies a configurable `±200 ms` default blink mask before scoring saccadic velocity bursts on horizontal or vertical EOG, and computes 1-second `saccade_active_bin_fraction` (un-staged EOG activity, without sleep-stage REM density claims).
- **Closed-loop ocular routes (`/api/v1/closedloop/ocular/*`) & biometric inventory visibility:** Exposes `GET /profiles` plus `PUR-BIOMETRIC`-gated `POST /pupillometry` and `POST /eog` mounted from `fluctara.api.v1.closedloop`, registers both routes in `fluctara.privacy.biometric_routes.GATED`, and extends `BIOMETRIC_FIELD` to match EOG, pupil, and cardiorespiratory request fields directly in the route inventory test.

### Added (2026-12-06 — Cardiorespiratory sensorics: dual-band RIP, advisory capnography guard, SCG R–AO / PAT / true vascular PTT, and local-LAN JSON BCG)

- **Dual-band RIP Konno–Mead analysis (`fluctara.devices.cardiorespiratory.dual_rip`):** Computes analytic Hilbert thoracoabdominal phase angle (`0°–180°`), asynchrony index, paradoxical slope ratio, demeaned `weighted_rip_sum` in caller input units (uncalibrated with default `0.5 / 0.5` weights; physical volume only after QDC or isovolume calibration against spirometry; Konno & Mead, 1967; Sackner et al., 1989), and dominant respiratory frequency; marks all four RIP hardware reference profiles `NOT_INTEGRATED` until transport readers exist.
- **Nasal capnography and advisory hypocapnia cadence guard (`fluctara.devices.cardiorespiratory.capnography`):** Extracts end-tidal CO2 (`EtCO2`, `mmHg`) and breath rate from capnogram waveforms and computes a deterministic advisory target-cadence ceiling (`effective_bpm <= requested_bpm`) whenever `EtCO2` falls below the configured threshold (`30.0 mmHg` default; resting normocapnia `35–45 mmHg`; Lumb, 2016; Ito et al., 2003; Meuret et al., 2008); marks all three capnograph hardware profiles `NOT_INTEGRATED`.
- **Sternal SCG `R–AO` interval, PPG `PAT`, and true vascular `PTT` (`fluctara.devices.cardiorespiratory.scg_ptt`):** Distinguishes the ECG R-peak to sternal SCG aortic-opening `R–AO` interval (`30–220 ms`, PEP surrogate shorter than Q-onset PEP by the Q–R duration; Sherwood et al., 1990), ECG R-peak to distal PPG intersecting-tangent foot Pulse Arrival Time (`PAT = PEP + PTT`, `50–500 ms`; Mukkamala et al., 2015), and beat-by-beat true vascular Pulse Transit Time (`PTT = t_PPG_foot − t_AO`, `20–450 ms`) when both SCG and PPG are supplied simultaneously.
- **Local-LAN JSON BCG bridge (`fluctara.devices.cardiorespiratory.local_bcg`):** Validates generic local-LAN JSON BCG frames (`local_lan_json_bcg`, `ADAPTER_IMPLEMENTED_UNQUALIFIED`) and polls loopback or RFC 1918 private LAN HTTP/HTTPS endpoints directly without redirect following under `local_hardware_transports_enabled()` and a 1 MiB ceiling; marks `emfit_qs_bcg` (`cloud_oauth`) `NOT_INTEGRATED`.
- **ANS cardiorespiratory routes (`/api/v1/ans/cardiorespiratory/*`) and biometric inventory coverage:** Exposes `GET /profiles` plus `PUR-BIOMETRIC`-gated `POST /rip`, `POST /capnography-guard`, and `POST /scg-ptt` registered in `fluctara.privacy.biometric_routes.GATED`, and extends `BIOMETRIC_FIELD` so cardiorespiratory and ocular request fields are scanned directly by `test_biometric_route_inventory.py`.

### Changed (2026-12-05 — No `cast(Any, ...)` hides a type from mypy any more)

All 49 `cast(Any, ...)` sites are gone: 48 single-line and one split over three lines. Each now has a real type:

- **`jsonschema` validators.** Twelve casts in eight contract tests loaded `jsonschema` through `importlib` and cast it to `Any`. They now import `Draft202012Validator`, its `ValidationError`, and `referencing`'s `Registry` and `Resource` directly, typed by the `types-jsonschema` stubs the CI typing lock already installs.
- **Deliberately invalid inputs.** A test that passes an unknown enum value, a wrong literal, or a list where a mapping belongs now calls the function through an explicitly untyped view (`Callable[..., T]`), with a comment saying why. That covers the email-change authorities, the carrier-balance policy, the WAV bit depth, the Kuramoto compiler's refusals, the render-failure detail, and an unknown SCPN bridge. The device-rights test plants wrong-typed stand-ins through the service's instance dictionary, with the same comment.
- **Values that were never invalid.**
  - Booleans and finite or non-finite floats already satisfy `float`.
  - The sensor frame's encoding is now the model's own `Literal`.
  - Lifecycle targets use `ProgrammeLifecycle` members.
  - A valid estimator loop is typed `EstimatorLiteral`.
  - The cosmic coordinate's position is passed as typed keywords.
  - A database session that the code under test never uses is a real, unbound `Session()`.
- **Test doubles.**
  - The failing billing adapter now satisfies `RightsAdapter`.
  - The SCPN engine doubles are narrowed with `isinstance(..., MagicMock)`.
  - The warmed route is narrowed to FastAPI's `_IncludedRouter`.
  - The login audit test calls `record_login_success` with typed keywords.
  - Middleware identity is compared as plain objects.
  - The WebSocket auth fake is called through an untyped view.
- **`fluctara.ws.group_session`.** The mailbox's socket is typed `_TextSender | _JsonSender`, two runtime-checkable protocols. It picks text frames or JSON objects once, at construction, instead of looking up `send_text` and casting on every frame. A socket with neither now raises `TypeError` at its first send, where it raised `AttributeError` before. A test builds a mailbox on such a socket and checks the `TypeError` and that the writer marks the connection dead.

`mypy --strict` over the CI scope, run with the CI and typing locks exactly as CI installs them, reports no issues before or after.

### Added (2026-12-06 — Optional `sample_rate` on REST EEG spectral routes and fail-closed short-signal refusal)

- **`POST /api/v1/biometrics/eeg/band_powers` and `POST /api/v1/biometrics/eeg/peak_frequency` accept an optional `sample_rate` (64–4 096 Hz) and fail closed with HTTP 422 on short signals.** Both routes now use `EEGSpectralRequest` (backward-compatible default `None`, preserving 256 Hz when omitted), forward `sample_rate` to `BiometricsAnalyzer.eeg_band_powers` and `BiometricsAnalyzer.eeg_peak_frequency`, and map `ValueError` refusals from the analyser directly to HTTP 422 with the analyser's message instead of returning HTTP 500.
- **`BiometricsAnalyzer.eeg_band_powers` and `BiometricsAnalyzer.eeg_peak_frequency` share per-rate validation and fail closed with `ValueError` on short input.** `eeg_peak_frequency` now accepts an optional `sample_rate` (64–4 096 Hz) matching `eeg_band_powers`, and both methods validate the rate and signal length against the selected processor's window (configured `eeg_window` for the default rate, or `band_power_window(sample_rate)` for an explicit override) before dispatching to the compiled FFT engine or allocating/evicting cached rate processors, raising a `ValueError` instead of PyO3's `PanicException`.

### Fixed (2026-12-06 — `fluctara calibrate` matches the per-rate FFT window)

- **`fluctara calibrate` sizes the analyser and chunks with `band_power_window(sample_rate)` and drops trailing partial chunks.** Previously the command constructed `BiometricsAnalyzer(eeg_sample_rate=sample_rate)` with the fixed 256-sample default window and fed chunks of `int(sample_rate)` samples, crashing with a Rust `PanicException` below 256 Hz (such as 250 Hz) or on non-integer durations, and losing spectral resolution (including zero SMR bins at 1 000 Hz) above 256 Hz. The command now validates finite `--sample-rate` (`64–4 096 Hz`) and positive `--duration`, sizes both the analyser and chunks to `band_power_window(sample_rate)`, skips any trailing partial window, and exits non-zero with a clear message when fewer than one full window fits in `--duration`.

### Added (2026-12-06 — Optional `sample_rate` with lock-until-reset on REST EVS routes)

- **`POST /api/v1/evs/sample`, `/api/v1/evs/samples`, and `/api/v1/evs/baseline/sample` accept an optional `sample_rate` (64–4 096 Hz).** Omitted or `null` rates continue to default to 256 Hz for full backward compatibility. The first sample request retunes the account's empty `EVSScorer` to the declared rate (preserving target frequency and active baseline collection) and locks that rate until `POST /api/v1/evs/reset`; later requests declaring a different rate (or omitting `sample_rate` after locking a non-256 Hz rate) fail closed with HTTP 409 without mutating the scorer or baseline.

### Changed (2026-12-06 — `/ws/evs` requires an explicit `sample_rate`)

- **`/ws/evs` refuses missing or invalid `sample_rate` instead of silently defaulting to 256 Hz.** `configure` now requires a finite `sample_rate` within `64–4 096 Hz` and echoes `sample_rate` in its `configured` reply; omitting `sample_rate`—or sending `baseline_start` or `start` before `configure`—returns `{"type": "error", "code": "sample_rate_required", ...}` without creating a scorer, and out-of-range, boolean, or non-numeric values return `{"type": "error", "code": "invalid_sample_rate", ...}`. The built-in EVS panel (`static/js/panels/evs.js`) now sends `sample_rate: 256.0` explicitly in `configure`.

### Added (2026-12-06 — Public `/statistics/` aggregate account count page)

- Added a subtle `Statistics` footer link under `Help and legal` across the public site and a generated `/statistics/` page (`docs/site/statistics/index.html`, registered in `/explore/`, `sitemap.xml`, and `operations/search/registry.toml`) with a fixed-geometry zero-CLS card reading `GET https://app.fluctara.com/api/v1/public/statistics` via a deferred, cookie-free client script (`docs/site/js/statistics.js`, `credentials: "omit"`, `referrerPolicy: "no-referrer"`, 5 s abort timeout, failing closed to `Statistics unavailable`).
- Widened Content Security Policy `connect-src` from `'none'` to `https://app.fluctara.com` solely on `/statistics/` while keeping `connect-src 'none'` on every other public page (`tools/public_site_shell.py`, `tools/public_site_gate.py`), and updated `/data-and-privacy/`, `/about/`, and `/faq/` copy (`tools/public_topic_content.py`) to describe the implemented cookie-free aggregate request and per-page `connect-src` boundary accurately without overbroad claims.

### Fixed (2026-12-06 — Biometric route inventory sees declared quantities, units and unlabelled series)

- The route inventory scan now also counts a request field as a reading when it holds numbers and its name declares a body quantity (`ecg`, `veog`, `thoracic`, `etco2`, `pupil`, …) or a unit only body readings carry (`uv`, `mmhg`, …, or `µV`, `mmHg` and similar in its description). A series of numbers that declares neither counts as a reading until its operation is classified, so a new signal field fails closed. Before, EOG, inductance-band, capnography, seismocardiography and photoplethysmography fields such as `veog_uv`, `thoracic`, `etco2_mmhg`, `scg_z_g` and `ppg_signal` were invisible, and a sensor route could leave the gated list unnoticed.
- Every gated operation is now either seen by the scan or listed in `SEEN_BY_HAND` with the reason it cannot be seen (free-form dictionaries, string documents, session starts), and a test drops each gated operation in turn and requires the inventory to fail.
- The sixteen operations the series rule surfaced are classified: eight carry no reading (audio and pacing frequencies, solver phases, pattern indices, a federated model update, questionnaire answers), and eight are pending the owner's and DPO's decision (stateless statistics over caller numbers, research analyses, and a patient session record's synchrony values). Run-time name checks (`is_biometric_name`) are unchanged.

### Changed (2026-12-06 — Optional HDF5 and Parquet test extras across every planned suite lane)

- **Hash-locked optional-extra locks for every supported Python.** Added hash-locked `--no-deps` CI locks for the optional `hdf5` (`h5py==3.16.0`) and `parquet` (`pyarrow==26.0.1`) extras across Python 3.11, 3.12 and 3.13 (`requirements-ci-hdf5-py3.{11,12,13}.txt`, `requirements-ci-parquet-py3.{11,12,13}.txt`), declared the `parquet` extra in `pyproject.toml`, and documented their regeneration in `docs/trust/sbom/README.md`. The production runtime lock stays free of both optional libraries so application code continues to import them lazily.
- **Installed in every planned test lane.** Every CI lane that runs the shard-planned suite (`python` on 3.11 and 3.13, `coverage` on 3.12, `python-with-rust` and `python-with-rust-suite` on 3.12) and the local replica helper (`tools/ci_suite.py`) now install both optional-extra locks with `--require-hashes --no-deps`. All six locks are discovered by `git ls-files` and audited unconditionally by `pip-audit`.
- **Unconditional telemetry and research-export round-trips plus guard test.** Removed the conditional `has_pyarrow`/`has_h5py` guards and the conditional-skip branches from `tests/unit/test_bids_telemetry.py`, `tests/unit/test_bids_validation.py` and `tests/unit/test_research_export.py` while keeping deterministic blocked-import refusal and fallback coverage intact. Added `tests/unit/test_ci_optional_extras.py` to assert runtime importability, lock completeness, workflow wiring, lazy startup without either extra, and absence of disguised skips.

### Changed (2026-12-06 — Migrated error tracking to `sentry-sdk` 3 with explicit zero-PII `data_collection`)

- **Lifted `sentry-sdk` from `2.77.0` (`<3`) to `3.0.2` (`>=3.0.2,<4`) across `pyproject.toml`, all affected hash locks, and the CycloneDX 1.6 runtime SBOM.** `init_error_tracking` now replaces the removed `send_default_pii` and `include_local_variables` options with Sentry 3's explicit zero-PII `RESTRICTED_DATA_COLLECTION` profile (all twelve categories disabled, including user info, cookies, headers, HTTP bodies, URL query params, GraphQL, GenAI, MCP, database queries, queues, stack frame variables, and source context lines), sets `attach_stacktrace=False`, `max_request_body_size="never"`, `max_breadcrumbs=0`, `default_integrations=False`, `auto_enabling_integrations=False`, `auto_session_tracking=False`, and `send_client_reports=False`, enables only the explicit Starlette and FastAPI integrations, keeps the 7-key allowlisted error envelope, and discards Sentry log, metric, span, and check-in signals while preserving OpenTelemetry tracer provider and propagator identity in both initialisation orders.

### Added (2026-12-06 — LSL rich XML metadata, irregular Markers inlet, and LSL bench replay)

- **LSL ``<desc>`` XML metadata parser and modality normalisation.** Added `fluctara.devices.neuro.lsl_xml` safely parsing bounded LSL `StreamInfo.as_xml()` descriptors (rejecting DTD/ENTITY declarations and oversize payloads fail closed), mapping EEG, EMG, ECG, EOG, PPG, EDA, temperature, IMU, respiration, fNIRS, gaze, pupil, and marker channels to canonical `measure_id` / UCUM units with exact power-of-10 unit scaling (`V`/`mV`/`nV` to `uV`, `S`/`mS`/`nS` to `uS`, `m`/`cm`/`um` to `mm`), attaching explicit `lsl_unit_not_declared` warnings when a non-marker channel omits `<unit>`, retaining unrecognised declared `<unit>` values unscaled as raw UCUM `1` with `lsl_unit_unrecognised` warnings rather than relabelling them as physical units, and degrading cleanly with `lsl_xml_metadata_fallback` warnings on malformed XML.
- **Irregular LSL `Markers` inlet.** Added `fluctara.devices.neuro.lsl_markers.LslMarkersAdapter` for irregular-rate (`nominal_srate == 0`) string and numeric LSL marker streams on user-local runtimes, emitting canonical `fluctara.frame.v1` `EventFrame` records with host-monotonic clock-corrected timestamps without false stall detection during quiet inter-event intervals.
- **Polyglot LSL bench capture and deterministic replay.** Added `LslStreamCapture`, `LslCapturedChannel` (including optional `unit_warning_code` preserved identically across live and replay frames), and `LslUnitWarningCode` across Python (`fluctara.contracts.device_bench`), Rust (`fluctara-types::device_bench`), and `schemas/fluctara.device-bench.v1.schema.json` while keeping existing v1 capture digests unchanged; extracted shared `build_lsl_chunk_frame` in `fluctara.devices.neuro.lsl_frames`; defined the 48-byte `lsl_chunk_f64le` packet layout (`fluctara.devices.bench.lsl_codec`) preserving per-chunk clock-correction anchors; and wired `record_lsl_session`, `replay_lsl_capture`, and `fluctara device-bench` CLI dispatch (`fluctara.devices.bench.cli_parser`).
- **WebAssembly engine provenance record.** Reproducibly rebuilt both shipped WebAssembly crates (`fluctara-wasm` and `fluctara-worklet-wasm`) with the recorded toolchain (`rustc 1.98.1`, `wasm-pack 0.15.1`), confirmed all five shipped artefacts remain byte-identical, and updated `src/fluctara/static/wasm/PROVENANCE.json` for the new `fluctara-types` input fingerprint.

### Added (2026-12-06 — Multimodal BIDS v1.11.1 physiological, eye-tracking, and HED v8.3.0 export)

- **Continuous physiological BIDS export (`*_physio.tsv.gz`).** Added `BIDS_ENTITY_ORDER`, `build_bids_entity_stem`, `BidsPhysioChannelSpec`, `BidsPhysioRecording`, `write_bids_physio`, and `read_bids_physio` in `src/fluctara/research/bids_multimodal.py` and `src/fluctara/research/bids_multimodal_io.py` with canonical BIDS v1.11.1 entity ordering (`run` before `recording`), `PhysioType: "generic"`, deterministic `mtime=0` headerless gzipped physiological tables (`eeg` or `beh` subdirectories), and strict bounded decompression (`64 MiB` ceiling).
- **Merged BIDS v1.11.1 eye-tracking export (`PhysioType: "eyetrack"`).** Added `RecordedEye` (`left`, `right`, `cyclopean`), `SampleCoordinateSystem`, `BidsStimulusPresentation`, `BidsEyetrackColumnSpec`, `BidsEyetrackRecording`, `write_bids_eyetrack`, and `read_bids_eyetrack` in `src/fluctara/research/bids_eyetrack.py` emitting `*_recording-<label>_physio.tsv.gz` + `*_physio.json` inside `beh/` or `eeg/` with required initial columns `timestamp`, `x_coordinate`, and `y_coordinate` (plus optional `pupil_size`), `StimulusPresentation` metadata for `gaze-on-screen` recordings, blink-occluded `"n/a"` cells, and zero raw ocular video persistence.
- **Hierarchical Event Descriptors (HED v8.3.0).** Added `src/fluctara/research/bids_hed.py` (`DEFAULT_HED_VERSION`, `FLUCTARA_TRIAL_TYPE_HED` verified against `HED8.3.0.xml`, `validate_hed_string`, `build_events_sidecar`, `validate_events_hed_files`) and extended `BidsEventRecord`, `BidsEegRecording`, and `BidsExportPolicy` to emit and validate row-level `HED` columns, sidecar categorical `trial_type` HED maps, and `HEDVersion` in `dataset_description.json`.
- **Multimodal exporter, validator, and HTTP endpoint.** Added `export_bids_multimodal_dataset`, `validate_bids_multimodal_dataset`, `src/fluctara/research/bids_multimodal_validation.py` (canonical entity ordering, `PhysioType` checks, legacy v1 and Deno v2/v3 `bids-validator --json` error parsing), compressed `.tsv.gz` personal-data scanning in `bids_validation.py`, and the authenticated, export-unit-accounted `POST /api/v1/research/bids-export` endpoint (`src/fluctara/api/v1/research_bids.py`, mounted under `/api/v1/research`) delivering deterministic BIDS v1.11.1 ZIP archives with ephemeral staging and caller-safe refusals.

### Fixed (2026-12-06 — Safety supervisor clippy argument boundaries, formatting and provenance)

- Refactored `SafetyFlightRing::record` to take a typed `SafetyFlightSample` struct and moved `closedloop_worklet_evaluate_safety` inputs onto the worklet's existing linear-memory staging buffer so workspace-wide `cargo clippy --all-targets -- -D warnings` passes without any lint allowance, formatted the safety Rust and Python test files cleanly, and refreshed the bundled WebAssembly provenance.

### Fixed (2026-12-05 — A refused safety confirmation is distinct from an early one)

- `closedloop_worklet_confirm_safety_resume` returns 2 when the clock or the handle is refused. An accepted confirmation that does not resume still returns 0. The worklet treats 2 as a fault and does not keep the previous scales.

### Fixed (2026-12-04 — Server-macro dose stays inactive, and optics rise after resume)

- A `server_macro` run has no worklet supervisor, so its safety dose is inactive and the optical scale stays 1. After a confirmed resume, optical output rises on the same 3-second half-cosine as the first positive decision and is 0 at the start of that rise.
- Safety-flight erasure tests pass a real SQLAlchemy session. They do not pass `None`.

### Fixed (2026-12-04 — Safety dose tri-state and shared flight bundles)

- A compiled route with no closed-loop supervisor run stays at optical scale 1. A running supervisor with no decision yet holds scale 0 and shows "waiting for sensor signal". The first finite decision ramps in on the 3-second supervisor cosine and does not jump. A null flight-record field returns HTTP 400. Sealed flight exports live in the shared cross-worker counter store, bounded to eight copies of the 60-second window (`RET-BIOMETRIC` has no numeric period), and erasure deletes them there.

### Fixed (2026-12-04 — Physiological safety supervisor clock, erasure, and haptics)

- The worklet stamps every safety decision on the audio-frame clock, and a render that refuses that clock writes silence. A stop with no later sensor ticks ramps audio and haptic output to 0 in 3 seconds. Erasing the flight ring keeps the actuator scales. Breath cues, DualSense and Joy-Con scale down with the haptic scale and do not add a vibration on a stop. A steady-state flight window may open on a non-zero predecessor, and `POST /api/v1/closedloop/safety-flight` stores that verified export. Every safety input missing for 3 seconds trips. Production observations carry RMSSD, its baseline and signal quality when the frame has them.

### Added (2026-12-04 — Physiological safety supervisor on the closed-loop runtime)

- The closed-loop engine cuts optical output on the trip frame and grounds audio and haptic over 3 seconds. Confirmation before that ramp finishes does not resume. A present non-finite sample trips. One missing sample does not. Every safety input missing for 3 seconds does. The native flight ring keeps 60 seconds at a 40 ms cadence and chains each entry with the same SHA-256 layout the worklet ring and the sealed export use. Account erasure deletes that export. The person erases the live worklet ring from the session that recorded it. The actuator scales stay.

### Changed (2026-12-06 — The cymatics spectrum socket is in the app)

- `fluctara.ws.cymatics` is recorded `in_app` in the surface ledger: AudioFollow now asks `/ws/cymatics` for the live spectrum peak and falls back to `POST /api/v1/cymatics/spectrum` when the socket does not answer. The app API consumption snapshot lists `WS /ws/cymatics` and stays byte-identical to the app's `config/api-consumption.json`.

### Fixed (2026-12-06 — Federated native API availability probe)

- The federated aggregation adapter checks the native calibration export directly instead of importing an unused version sentinel under a lint allowance. Native eligibility and the Python aggregation fallback retain the same feature-presence condition; aggregation algorithms and public contracts are unchanged.

### Fixed (2026-12-06 — Analytics alias registration)

- The analytics compatibility package explicitly loads its alias module to register the existing routes on the shared router, replacing the unused import and its lint allowance. Core routes, alias handlers, exported state and account checks remain unchanged.

### Fixed (2026-12-06 — BLE transport lint allowance)

- Removed the stale unused-import allowance from the BLE transport. Its imported client and scanner are both used, so retaining the allowance could hide a future unused import on that line. Executable transport behavior is unchanged.

### Fixed (2026-12-06 — Seznam ownership file validation)

- The public-site validator retains the token from each successful filename match instead of matching again behind a lint-suppressed assertion. It keeps the existing refusals for malformed, missing or ambiguous ownership files and mismatched file contents. Its real self-test also checks missing ownership files and multiple well-formed ownership files.

### Fixed (2026-12-06 — Research export optional-runtime probe)

- Research export format discovery now probes the real optional HDF5 import without an unused import binding or lint suppression. Installed HDF5 support and the labelled JSON fallback retain their existing behaviour.

### Fixed (2026-12-05 — Socket compatibility tests reuse one application per test)

- The caller-session count and malformed-payload tests now create one real application per test and reuse its client for all five socket exchanges. Every request, refusal and expected response stays the same.

### Fixed (2026-12-06 — Closed-loop coordinator keeps per-stream EEG sliding windows)

- **Concurrent EEG streams keep isolated, bounded sliding windows.** `ClosedLoopCoordinator` previously stored one shared channel-ring list and rate across all arriving packets, so two EEG streams at different rates repeatedly cleared each other's rings (producing no band powers) and two streams at the same rate interleaved samples into one corrupted window. Rings are now keyed per stream (`frame.stream_id`, `stream_id`, or `device_id`, with a single fallback bucket for unlabelled legacy packets) in a bounded LRU map (`MAX_EEG_RING_STREAMS = 16`), so rate changes, unusable-rate packets, and `unplug_sensor_stream` clear only the affected stream while concurrent streams continue uninterrupted.

### Added (2026-12-06 — Movesense HR2 and Flash open BLE GATT SensorData Protocol support)

- **Movesense GSP binary codec and canonical frame builders.** Added `fluctara.devices.wearables.movesense_gsp` and `fluctara.devices.wearables.movesense_frames` implementing the open Movesense GATT SensorData Protocol (`34802252-7185-4d5d-b431-630e7050e8f0`, write `34800001-...`, notify `34800002-...`):
  - Client command builders (`HELLO`, `SUBSCRIBE`, `UNSUBSCRIBE`) and command-response decoding.
  - Stateful multi-packet `DATA` (`0x02`) + `DATA_PART2` (`0x03`) BLE MTU reassembly that refuses orphan continuation fragments and oversized buffers fail closed.
  - Little-endian binary parsers for `/Meas/ECG/{125|128|200|250|256|500}` (raw signed 32-bit MAX30003 ADC ticks scaled by `0.3814697265625 uV/LSB`) and `/Meas/ECG/{rate}/mV`, `/Meas/HR` (`float32` average BPM plus `uint16` beat-to-beat RR intervals in `ms`), `/Meas/IMU9/{13|26|52|104|208}` (`m/s2`, `deg/s`, `uT` in Whiteboard array order), and `/Meas/Temp` (kelvin converted via `Cel = K − 273.15`).
  - Canonical `fluctara.frame.v1` `SignalFrame` emitters (`cardiac.ecg`, `cardiac.rr` auto-routing to `interval_beat_to_phase`, 9-channel `motion.*`, and `thermal.skin_temp`) with `PrivacyClass.HEALTH` and honest timing provenance.
- **Device catalogue and public sensory map.** Registered `movesense_hr2` and `movesense_flash` in the device catalogue (`DEVICE_CATALOG`) as `adapter_implemented_unqualified` over `web_bluetooth` (hardware bench qualification open; Movesense MD medical firmware explicitly not integrated), updated `operations/catalogue/sensory_ecosystem.json`, manufacturer allow-lists, repository metrics markers (`35` catalogued device types, `12` with unqualified adapters), and regenerated `docs/site/sensory/` and `docs/site/explore/`.
- **Tests.** Added `tests/unit/test_movesense_gsp.py` exercising 100 % line and branch coverage of both new modules, multi-packet reassembly, fail-closed refusals, shared cross-runtime golden vectors, and real `ReferenceSensorProjector` routing.

### Changed (2026-12-05 — The catalogued BrainFlow boards stream only audited units)

- **Every streamed row is cited.** Each row a catalogued BrainFlow board streams (Cyton, Cyton Daisy, Ganglion, Muse 2, Muse S, Neurosity Crown, EmotiBit) now has a citation that proves its unit. The citations are in `CATALOGUED_ROW_CITATIONS` in the BrainFlow adapter.
  - Each citation is either **library code** (a commit and file lines in BrainFlow 5.24.0 or the EmotiBit firmware) or a **vendor statement** (a URL and the quoted claim).
  - Only the Crown's EEG rests on a vendor statement: Neurosity's developer guide (https://neurosity.co/guides/best-developer-use-cases-neurosity-sdk, retrieved 2026-12-05) lists its raw EEG stream as "Microvolt readings from 8 channels".
- **An uncited row is refused.** A catalogued board's row with no citation is refused as `raw_counts_uncalibrated` and listed in the adapter's `refused_rows`.
  - No current stream changes. The layouts of all 67 BrainFlow boards, every preset, are identical before and after.
- **Version gate.** `AUDITED_BRAINFLOW_VERSION` pins the audit to BrainFlow 5.24.0.
  - The `devices` extra now pins `brainflow==5.24.0` (it allowed `>=5.12.0`).
  - At runtime, any other installed release refuses every catalogued board with `BrainFlowVersionUnauditedError` (reason `brainflow_version_unaudited`), which names both releases. The check runs before the catalogue's EEG fallback, which would otherwise stream.
  - A test fails if the installed BrainFlow, or any lock that pins it, differs. The locks are found by content: the three CI locks, the browser and Sphinx CI locks, and the runtime SBOM lock.
- **Tests.** `tests/integration/test_brainflow_catalogued_unit_audit.py` checks the table against BrainFlow's real descriptors and replays every preset of every catalogued board through the playback board. It also shows that a withdrawn citation keeps its rows out of a real replay.

### Changed (2026-12-05 — Refuse unknown fields on `MixRequest`)

- **`MixRequest` now forbids unknown top-level fields** (`extra="forbid"`), matching `BinauralMixCarrier`, `IsochronicMixCarrier` and `EnvironmentalMixRequest`. Misspelt or unrecognised top-level keys (such as `normalization_mode`) now return HTTP `422` (`extra_forbidden`) on `/api/v1/audio/mix` and `/api/v1/audio/multichannel` instead of being silently ignored.
- **API and tutorial documentation** (`docs/manual/api/audio.md`, `docs/sphinx/api/audio.rst`, `docs/manual/tutorials/binaural-session.md`, `docs/sphinx/tutorials/binaural-session.rst`) updated to document strict top-level rejection and replace the stale `/api/v1/audio/mix` tutorial example with a valid `MixRequest` body, required `Authorization` and `Idempotency-Key` headers, and `200` WAV versus `202` queued operation-receipt recovery.

### Fixed (2026-12-05 — The seven public facade methods the typed stub changed are documented)

- The native documentation gate failed on main after the stub typed these methods' returns. `BiometricsAnalyzer.analyze_hrv` and `eeg_band_powers`, `ClosedLoopController.evaluate_rules`, `ProtocolRunner.current_target` and `snapshot`, and the module functions `list_protocols` and `brainwave_bands` now carry docstrings. Each states its `None` cases and input requirements as the Rust implementation documents them. No code changed.

### Changed (2026-12-05 — The compiled engine's stub types every member, with no catch-all)

- **The stub is complete.** `fluctara-rs/crates/fluctara-python/fluctara_engine.pyi` now declares all 56 classes and 115 functions the engine exports, with their real parameter names, defaults and types. The interim module `__getattr__`, which typed every undeclared member as `Any`, is gone.
- **CI checks every member.** The compiled-path CI job runs `mypy.stubtest` without `--ignore-missing-stub`. Its allowlist (`stubtest-allowlist.txt`) admits only the compiled submodule that the package re-exports.
- **Dict returns.** A value the bindings build as a dict is a `TypedDict` keyed exactly as their `set_item` calls are; examples are HRV metrics, EVS snapshots, Kuramoto snapshots and loopback analyses. Its value types were recorded over the engine's 197 backend test files and checked against the binding source.
  - Fields the bindings store as an `Option` include `None`.
  - The Tonnetz pitch classes are `bytes`, as PyO3 returns a `[u8; 3]`.
- **Parameters.** Callbacks, the studio streams' validated numbers, and the loopback report's keyword options are typed from the binding bodies. `py_detect_cycles` takes a sequence of numbers or a float64 or float32 NumPy array, as its binding reads them.
- **What the complete stub surfaced in the backend:**
  - three redundant `cast`s, now removed;
  - two import fallbacks that rebound engine names to `None`, now typed as optional;
  - a list assigned where an array was declared;
  - two variables reused for different types, now renamed;
  - the coach's engine attribute, now a small `Protocol`, so its test double satisfies it;
  - the band-power and EVS wrappers, now typed with the engine's exact dicts.
- **Tests.**
  - Three tests call the bindings with deliberately invalid arguments. They now do so through an explicitly untyped view of the callable, and a comment says why.
  - `tests/unit/test_engine_stub.py` also checks that the stub has no catch-all.
  - `mypy --strict` on the CI scope reports nothing it did not report before.

### Fixed (2026-12-05 — TCBO current_kappa stays the fixed baseline)

- `TCBOController::step` and `RustTCBOController.step` take `current_kappa` as the fixed baseline on every call. The result is `baseline + kp * e + ki * integral`, clamped. The tests no longer pass the previous output back in, which integrated the integral term a second time. There is no production caller.

### Fixed (2026-12-05 — The closed loop and a session's EVS read each EEG stream at its own sample rate)

- **The defect.** The closed loop computed every EEG window's band powers as if the stream ran at 256 Hz, whatever its rate.
  - A 200 Hz Ganglion's frequencies came out 1.28 times too high: a 7 Hz theta wave read as alpha.
  - A 500 Hz board's came out 0.51 times too low: a 9.5 Hz alpha wave read as theta.
  - So the focus rule fired, or stayed silent, on the wrong band.
- **The fix.** The coordinator passes each packet's `sample_rate` to the analyser, which reads the window at that rate, and a change of rate starts new windows.
  - Each window is about one second long, the next power of two at or above the rate (`band_power_window`), so every band keeps a bin up to 4,096 Hz.
  - A packet with an unusable rate also starts new windows.
  - A reading without a rate keeps 256 Hz.
  - A declared rate outside 64–4,096 Hz yields no band powers. Numpy integers count as integers.
  - The analyser keeps at most 8 processors for other rates.
- **A session's EVS scorer** had the same defect: it was built at 256 Hz before any device rate was known, so a 200 Hz Ganglion's 7 Hz baseline was recorded as alpha.
  - The session now locks EVS to the first EEG reading's rate. It rebuilds the still-empty scorer at that rate, keeping its target and baseline collection.
  - A later reading at another rate is not scored. It is counted as `evs_rate_mismatch` in the session status and telemetry, which also show `evs_sample_rate`. The baseline is never silently reset.
  - `EVSScorer.retune` refuses once the scorer holds a sample.
- **Tests** use the real engines at the rates BrainFlow declares for real boards (Ganglion 200, Cyton 250, Muse 2 256, BioListener 500 Hz). 7 Hz is theta and 9.5 Hz is alpha at every rate, and only theta fires the focus rule. A session's 7 Hz baseline is theta at 200, 250 and 500 Hz.

### Fixed (2026-12-05 — Configuring logging keeps the root handlers it did not install)

- `configure_logging`, which `create_app` calls, emptied the root logger's handler list before adding its own. That also removed any handler other code had put there, such as pytest's log capture or an exporter. So `test_stripe_only_configuration_refuses_new_checkout_but_keeps_signed_webhook` saw an empty `caplog` whenever it was the first test in its module to build the app, including when run alone. It passed in CI only because an earlier test built the cached app first.
- It now names its handler and replaces only that one on a later call, so repeated configuration still writes each line once. Production starts uvicorn with `--factory` and installs no other root handler, so its output is unchanged.
- `tests/unit/test_logging.py` checks that a handler installed before configuration still receives records after two configurations, and that exactly one of the app's handlers remains.

### Fixed (2026-12-05 — A split or rewritten test module takes its new duration at once in the shard timings)

- The 14 coverage shards of CI run 47462536784 (`b00cdf3d`) took 349 s to 1,096 s of test time against a mean of 754 s. Two causes:
  - **New modules at the median.** The six modules the figure sweep was split into were new to the timing record, so the planner weighed them at the median.
  - **The stale entry.** The record still gave `tests/unit/test_figure_sweep.py`, left at 24 s by the split, its old 759 s. The planner therefore filled the rest of that shard with almost nothing.
- **Why the stale entry stayed.** The run then recorded every new module at its measured time. But `tools/ci_test_shards.py record` averages each measurement with the previous value, so the stale entry only halved to 391 s, and then would have halved again on every run.
- **The fix.** A measurement that differs from the previous value by a factor of two or more, and by at least 30 s, now replaces it unsmoothed. Smaller moves are still averaged as runner jitter. `VALIDATION.md` says so.
- **Measured effect.** On the next run, CI 47481916007 (`ccc3b891`), the plan from the record kept so far gave coverage shards a spread of 627 s. The plan this rule records, judged on that same run's measured module times, cuts the spread to 252 s. For Python 3.11 it falls from 508 s to 149 s, and for Python 3.13 from 457 s to 170 s. The spread that remains is runner speed: on that run two shards ran most of their modules 1.5 to 1.8 times slower on the same code. No plan removes that.
- **The test.** `tests/unit/test_ci_test_shards.py` pins the rule with a split module, a grown module, jitter under a factor of two and a small move under 30 s. Dropping the rule, or either of its two conditions, fails it.

### Fixed (2026-12-05 — The sensory Loops-pill test reads the page after the scroll ends)

- `test_animated_closed_loop_choreography_display_font_and_mobile_ergonomics` clicks the `/sensory/` Loops pill and checks that `#loop-list` clears the sticky jump bar. It waited for a position check that already holds before the smooth scroll starts: the list rests below the bar on load. So it read the bar and the list in two separate calls while the scroll was running, and any stall between them failed it. That was the single failure seen at load 30, "top 219.9 vs jump bar 291.9".
- The test now waits for the end of the scroll the click starts, and reads both positions in one snapshot. Only a `scrollend` that leaves the page somewhere other than where it was when the wait began counts. Before the repeat click, the test's own instant `scrollTo` dispatches a late `scrollend` of its own, which must not release the wait. No timeout is raised and nothing is retried.
- With 120 ms added between its two reads, the previous test fails, reading "top 208.9 vs jump bar 294.9". The same pause before the new snapshot passes.
- A new test sends a `scrollend` to a page that has not moved, and requires the wait to hold until a real scroll ends. A one-shot listener without the position check fails it. With a stale `scrollend` forced between arming and the repeat click, such a listener reproduces the CI failure ("repeat click top -1786.1 vs jump bar 100.0"), and the new wait passes.

### Changed (2026-12-05 — The combined coverage floor rises to 99.40 %)

- The combined coverage gate rises from 99.29 % to 99.40 %, the total the green CI run 47462536784 measured at `b00cdf3d` (99.407 %), floored to two decimals. It changes in `pyproject.toml`, the `coverage-gate` step of `ci-coverage-evidence.yml`, `tools/preflight.py`, the command-parity record, `CONTRIBUTING.md` and the generated figures. No gate is lowered and nothing is excluded.

### Added (2026-12-05 — Tests for the webhook and statistics branches left without one)

- A Terra delivery that arrives while the same signed delivery is still being processed is answered 503 with `Retry-After: 2`. The test sends it from inside the first delivery's processing, through a second app that shares the replay store; only the first event is kept.
- A Terra signature whose `t` is not a whole number of seconds is refused, and the same body signed with whole seconds is accepted.
- In a Stripe signature header, a part without `=`, another scheme, an empty `v1` and a second `t` are skipped, so the real `v1` after them still verifies and the same parts alone do not.
- Alembic's offline SQL for PostgreSQL (`alembic upgrade --sql`) creates the user statistics table and its checks without the SQLite-only append-only triggers.
- Each test fails when its branch is broken: the route's in-progress answer removed, the service's in-progress branch removed, fractional timestamps accepted, parts without `=` not skipped, triggers on every dialect.

### Changed (2026-12-05 — `/sensory/` gains 1,164 bytes of headroom under its unchanged 45,000-byte budget, with no visible change)

- `docs/site/sensory/index.html` was 44,976 bytes against its 45,000-byte budget. It is now 43,836. The budget is unchanged.
- **Device rows.** The generated device rows of the interface table no longer carry `class="tbl-dev"`, which saves 784 bytes. `sensory.css` styles them as `.dl > :where(span)`, with the same specificity as `.tbl-dev`. The rows that `sensory-map.js` builds keep the class, and the script is unchanged.
- **Indentation.** The generator drops the leading spaces the shared page shell indents its lines with, which saves 356 bytes. A newline already separates those lines, so the spaces rendered nothing. The generator refuses to strip a page that holds preformatted text.
- **Proof.** Base and candidate render pixel-identical full pages, with identical accessibility snapshots of the body map, the interface table and `<main>`. That holds at 20 widths on both sides of every layout breakpoint, from 360 to 1,600 px, with JavaScript on and off, under both reduced-motion preferences. A base-against-base control is identical in all 80 cases. With the new markup but the old stylesheet, every no-JavaScript case differs.

### Added (2026-12-04 — Daily aggregate user statistics and a public registered-user figure)

- `fluctara ops user-statistics-snapshot` records one append-only row of aggregate account counts per UTC day in the new `user_statistics_snapshots` table (Alembic `c3d4e5f6a7b9`; SQLite triggers refuse `UPDATE` and `DELETE`). It reads the auth and billing stores read-only, counts inside SQLite so no address reaches the application, treats accounts holding a `permanent_` team grant as internal, and exits with status 2 without writing when a store is missing.
- `GET /api/v1/public/statistics` publishes the newest day's external account count with its date, without an account, cacheable for an hour; both values are `null` before the first snapshot.
- `deploy/user_statistics_units.sh` defines `fluctara-user-statistics.service` and a daily 00:15 UTC timer; `setup.sh` and `update.sh` both install and enable them, and the release sandbox test proves a release writes both units and enables the timer. Documented in the API reference (MkDocs and Sphinx), the CLI reference and `deploy/README.md`.
- The route is recorded in the surface ledger as server-only, read by the website. The snapshot table is classified as non-personal for data-subject rights: it holds counts only, so it has nothing to export or erase.

### Removed (2026-12-05 — The device orchestrator's unwired biometrics dispatch)

- `DeviceOrchestrator.set_biometrics_engine` and its EEG band-power and RR-interval calls are removed:
  - nothing in production attached a biometrics engine;
  - the band powers were discarded;
  - they were computed only when a single packet held 256 samples per channel, which live adapters never deliver (about 25 per poll).

  EEG band powers and RR intervals are analysed where they are consumed: the closed-loop coordinator accumulates each channel into a full 256-sample window before it computes band powers for its rules.
- `tests/integration/test_closedloop_small_packet_band_powers.py` drives that real chain. An account gives the biometric choice through the privacy API, starts its loop over `/ws/closedloop` and ingests 25-sample packets:
  - on theta, ten packets drive nothing, and the eleventh completes a window and fires the low-focus rule;
  - on alpha, nothing fires.

  Five tests that only asserted the removed calls against mocks are gone.

### Fixed (2026-12-05 — The cycle detector no longer holds the GIL while it reads its samples)

- `py_detect_cycles` used to convert its whole input into Rust while holding the GIL, so other Python threads stopped for as long as the read took. That is an O(n) pause, about 15 % of the call, and it grew as the computation got faster. The samples are now read in chunks of 65,536, and the GIL is left free for 100 µs between chunks so a waiting thread can take it.
  - **Why the free interval:** releasing and at once retaking the lock does not let a waiter in.
  - **Pause at 2,097,152 samples:** list 38 → 2.5 ms, tuple 37 → 2.4 ms, `array('d')` 51 → 3.4 ms.
  - **Speed without contention:** unchanged within noise.
  - **Reading semantics:** a list is read through its own iterator, and any other sequence through Python's iterator, so a change another thread makes between chunks is seen as a Python loop would see it.
  - **Unchanged:** NumPy arrays, which are not Python sequences, and the refusal of strings, mappings and non-numeric samples.
- `tests/unit/test_native_gil_release.py` gains a stricter pause bound for the cycle detector: 8 % of the call, for list and `array` inputs. `tests/unit/test_detect_cycles_input.py` pins that every container of the same samples gives the same cycles.

### Changed (2026-12-05 — The backend type-checks without a single `type: ignore`, and the compiled engine ships its type stub)

- The compiled engine wheel now carries a type stub with its `py.typed` marker: `fluctara-rs/crates/fluctara-python/fluctara_engine.pyi`, packaged by maturin. It types, from their PyO3 signatures, every engine class and function that the Python wrappers in `biometrics/processing.py`, `entrainment/runner.py` and `intelligence/correlation.py` import. The dictionaries the engine builds are typed from the keys and values its bindings set. Every class is `@final`, because PyO3 classes cannot be subclassed. mypy reads the stub from the binding crate, so the wrappers type-check also where the wheel is not installed. The `ignore_missing_imports` override for `fluctara_engine` is gone.
- Interim: engine members the wrappers do not use still resolve through a documented module `__getattr__` that returns an untyped value, as the whole module did before. A tracked follow-up types them and removes the fallback.
- The compiled-path CI job runs `mypy.stubtest` on the installed engine, so a Rust signature that changes without its stub fails the build. A renamed parameter, an added parameter and a changed default each fail it. `tests/unit/test_engine_stub.py` checks, without the engine, that the stub declares every name the wrappers import and marks every class `@final`.
- The 25 engine `no-any-return` suppressions in those wrappers are gone.
- The HRV replay and the band-power replay check validation read analyser values through `fluctara.replay._numbers.number_at`. It refuses a value that is not a number, including a boolean, by name, instead of passing it to `float()` under a suppression. A missing reading still raises `KeyError`. Six suppressions are gone, and the new tests pin both refusals.
- The 27 suppressions in 20 test modules are replaced by real types: `TypedDict` override types with `Unpack`, `Literal` event types, `isinstance` narrowing, typed fixtures, `monkeypatch.setattr` instead of assigning to module attributes, and typed helper signatures. The invalid passkey cases are now typed, so the `cast` that passed them is gone too. All 58 `type: ignore` markers in the backend are gone; `mypy --strict` on the CI scope reports no new finding.

### Fixed (2026-12-05 — Landing marker pairs are checked marker by marker, and reversed markers fail as a publication error)

- `tools/public_catalogue_site.py` replaces the landing catalogue shelf and the landing action group through one helper. It refuses the template unless each marker occurs exactly once with the start before the end.
- Reversed markers now raise `PublicationError` ("the … end marker precedes its start marker") instead of a bare `ValueError` from `str.index`.
- New tests cover both regions for a missing or doubled start or end marker, and for reversed markers. Dropping the end-marker count check now fails four of them. The previous tests let that change through.

### Added (2026-12-05 — The atlas's reduced-motion fallback is tested on its own)

- The `/sensory/` layers script stops its organ animation either when the page sets `data-motion="reduced"` or, when nothing has set that attribute, when the operating system asks for reduced motion. With `sensory-map.js` loaded, the map always sets the attribute first, so no test reached the second path.
- `test_atlas_motion_follows_the_os_preference_without_the_sensory_map` blocks `sensory-map.js` and checks that nothing sets `data-motion`. The layers script must then stay still under a reduced-motion preference, with the diaphragm at rest, and animate without one. There must be no page error.
- With the media-query fallback removed from `sensory-layers.js`, the reduced-motion case fails, while the existing atlas test still passes.

### Fixed (2026-12-05 — A replayed device session never drives closed-loop commands)

- A recording replayed through `BrainFlowPlayback` (source kind `brainflow.playback.*`) may be viewed, recorded and qualified, but never commanded. Commands must reflect measured state.
  - The closed loop admits and projects such frames, but they never reach the adaptation rules.
  - Each frame's outcome names the refusal `replay_not_commandable`, and `status()` counts refusals per session as `replay_command_refusals`.
- The rule reads the source kind, not the simulated flag:
  - Offline shadow qualification still drives its own coordinator with replayed EDF frames (`replay.edf`) to see what they would command.
  - The demonstration loop feeds plain readings, not frames, and is unaffected.

### Fixed (2026-12-05 — EMG, ECG and EOG rows can no longer reach EEG consumers)

- `signal_frame_to_device_data` read every microvolt or "potential" channel as EEG. An EMG, ECG or EOG row in a frame would therefore have joined `eeg_channels`, the EVS samples and the closed loop's band powers. Such rows now project to `emg_channels`, `ecg_channels` and `eog_channels`; impedance and battery rows project to `impedance_channels` and `battery_channels`.
- No adapter produced these rows before the BrainFlow change below, so no recorded data was affected.
- A test feeds the same 6 Hz theta packets to the real closed loop on one row of each kind. Only the EEG row fires the focus rule; with the old predicate, every row fires it.

### Added (2026-12-05 — BrainFlow ExG, impedance and battery rows with cited units, and recording replay)

- **ExG rows.** The BrainFlow adapter streams EMG, ECG and EOG rows, in microvolts as BrainFlow documents.
  - BrainFlow lists one physical row under several ExG keys when the electrode's use depends on placement (Cyton, Explore, FreeEEG, the synthetic board). Such a row is EEG.
  - A row only one key lists keeps that key's modality (Galea's EMG and EOG rows, Callibri's ECG rows).
- **Impedance and battery rows** stream only where the board's driver or firmware states the unit:
  - Ganglion impedance (dongle, native and WiFi) in kΩ.
  - EmotiBit battery in percent.
  - Muse S Athena battery in percent.
  - Every other such row is refused and listed on the layout. This includes the synthetic board's generated values and ANT Neuro's impedance.
  - Each unit names its source file and lines in the adapter.
- **Unmeasured values.** The driver writes 0 before the device first reports. Those samples now carry a `not_reported` quality mark naming the channel and the count, so an unmeasured electrode is never read as perfect contact.
  - The mark is added where every frame is built (`BrainFlowAdapter.build_frame`), so the live stream, the bench recorder and a replayed bench capture all carry it.
  - The mark is a `warning`. The acquisition monitor reads any `invalid` mark as making the whole frame untrusted, and these rows share a frame with measured channels. An `invalid` mark would have held a live Ganglion's EEG whenever no impedance check runs and latched the closed loop off; tests prove the EEG and EmotiBit's EDA stay admitted.
- **Boards with nothing to stream.** A board that declares no streamable row is refused at connect (`DeviceHasNoStreamError`, a `DeviceNotIntegratedError`). It is never opened as an empty stream.
- **Recording replay.** `BrainFlowPlayback` replays a recording of a catalogued board through BrainFlow's playback board, in-process only; `DeviceOrchestrator.connect(..., brainflow_playback=...)` uses it.
  - A replay is subject to the same production-profile refusal as hardware, and needs the `PUR-BIOMETRIC` choice.
  - Every frame of a replay is simulated: its source flag, its clock and its source kind (`brainflow.playback.*`). The connection reports `qualification: simulated` and `simulated: true`.
  - The closed loop's trust receipts now record each frame's `source_kind` and `source_simulated`, so a replay is never recorded as live device data.
- **Changed expectation.** EmotiBit's ancillary preset now carries its battery row, so its modalities include `battery`.

### Changed (2026-12-04 — Shorter CI critical path: fourteen coverage shards and a parallel figure-sweep gate)

- The coverage leg now runs in fourteen duration-balanced shards instead of eight; the Python 3.11 and 3.13 legs keep eight. On eight the planner projected 23.6 min for the longest coverage shard against its 15 min target, and one shard took 36 min; fourteen meets the target with room for the suite to grow. `coverage-gate` now expects seventeen data files.
- The 180-point figure safe-region sweep is split by figure family into six modules (`tests/unit/test_figure_sweep_*.py`, shared helpers in `tests/unit/_figure_sweep_support.py`), so the planner can spread a 12.5 min module over shards. A guard test proves the groups hold every family exactly once and all 180 points. The exact figure-coverage step of `python-gates` runs the seven modules in parallel traced processes, at most one per CPU, and combines their data, instead of one 21.5 min serial run. No test or threshold is removed or relaxed.

### Fixed (2026-12-05 — EEG 10–20 montage labels read at 12 px or more on desktop and on a 390 px phone)

- The electrode and orientation labels of the `/sensory/` EEG 10–20 montage rendered at 9.03 px everywhere: 9.5-unit text in a 280-unit figure capped at 280 px. The figure now grows to 372 px and its labels to 10.25 units, which still fit inside the existing discs, so they read at 13.1 px from 430 px wide upward and at 12.2 px on a 390 px phone. No electrode moved and no label overlaps another, in any montage or cranial mode.
- On a phone the figure uses up to 16 px of the section padding on each side and stays centred when there is room; below 1,400 px the montage notes sit under the figure instead of beside it, so the notes column is never squeezed. Nothing overflows at 390 px.
- `tests/e2e/test_public_sensory_page.py` checks every montage at 1440 px and at 390 px: labels at 12 px or more, inside their discs, never overlapping, and the figure inside the viewport. The previous styles fail it at 9.03 px.

### Changed (2026-12-05 — The opt-in mixer field is spelt `normalisation_mode`)

- The opt-in carrier gain mode added on 2026-12-04 is now `normalisation_mode` on `POST /api/v1/audio/mix`, `MultiCarrierMixer`, `AudioSynthesizer`, the generator streams and the LUT mixer. In Rust it is `MixerConfig::normalisation_mode` with `MixNormalisationMode`, and in the PyO3 engine the keyword is `normalisation_mode`. This matches the project's British spelling, which the same mixer already uses for `loudness_normalise`. The American spelling was never released, so no alias is kept. A request that still sends it is not refused yet: the field is ignored, like any unknown `MixRequest` field, and the request runs in the default `rms` mode.
- The WebAssembly artefacts rebuilt from the renamed sources are byte-identical to the shipped ones. Only the input fingerprint in `src/fluctara/static/wasm/PROVENANCE.json` changes.

### Added (2026-12-04 — Device bench qualification: record, replay, evaluate and rank physical units)

- `fluctara device-bench` records a session from a physical unit through the production BrainFlow adapter, replays it, evaluates it against a versioned procedure whose every limit cites a primary document, and derives each device path's qualification rung from committed evidence. The subcommands are `procedures`, `inventory`, `capture`, `replay`, `evaluate`, `verify` and `ladder`. Every artefact is written to a new file and never overwrites one; a raw capture is written readable by its owner only and is never committed.
- Three sealed records, `fluctara.device-session-capture.v1`, `fluctara.device-bench-record.v1` and `fluctara.device-unit-inventory.v1`, live in `fluctara.contracts.device_bench`, the Rust `fluctara-types::device_bench` module and `schemas/fluctara.device-bench.v1.schema.json`. Both runtimes reproduce the same digests from shared fixtures and re-derive every check outcome and verdict, so a hand-set verdict is refused and a synthetic capture never passes. Unit serials are recorded only as digests.
- Acceptance policy `fluctara.bench.acceptance` v1 defines two procedures that can pass: the OpenBCI Cyton and Cyton+Daisy ADS1299 internal test signal over BrainFlow, with the declared rate, the ±2.5 % sample-rate and test-signal frequency limits and the flat-channel check. Every other implemented path stays `incomplete` until a source supplies its reference. Loss, jitter and test-signal amplitude are measured but cannot pass yet, and Lab Streaming Layer and browser captures stay `incomplete` until their replay exists.
- The ladder (`adapter_implemented`, `unit_received`, `record_published`, `signal_path_qualified`) is a pure function of the inventory entries and records in `operations/evidence/device_bench/`. `on_body_qualified` is reserved until the owner decides custody of on-body raw captures. A bench record becomes verification evidence for a qualification claim through `fluctara.devices.bench.registry_bridge`; no catalogue integration status changes.
- `BrainFlowAdapter.start_stream` gains an optional `on_chunk` recorder hook, and `build_frame` and `replay_streams` are public so that a capture replays through the same frame builder; live streaming behaviour is unchanged.

### Added (2026-12-04 — A measured list of the files that do not yet meet the quality requirements)

- `tools/non_compliant_files.py` writes, from measurements, the list of files that do not yet meet the repository's requirements. Each file appears with its numbers under every heading it falls short on:
  - statements or branches that the combined coverage run does not reach;
  - source modules that no end-to-end run exercises: the body of at least one of their functions must run, or, for a module without functions, the import; an explicit "not measured" when no end-to-end report is given;
  - undocumented public items, counted per file by ruff's `D1` rules;
  - coverage-exclusion, type-check, lint, security-scan, skip and expected-failure markers in Python (pytest and unittest), `allow` and `expect` attributes in Rust, and lint, type and coverage suppressions in JavaScript and TypeScript.
- Each heading names the tracking row that will fix it. The rows are passed in, because tracking identifiers are private. The report names the commit it measured and the SHA-256 digest of each coverage report it read.
- `coverage-gate` now keeps the combined coverage report as the `coverage-combined-json` artifact for 30 days, so every publication builds the list from CI's own measurement. It is written with `--fail-under=0`, so a total under the floor still reaches the per-module reports, and the report that follows enforces the floor.
- `python-gates` holds the tool to 100 % line and branch coverage. Its 19 tests run real git, coverage.py and ruff; eleven negative controls each fail them.

### Fixed (2026-12-04 — The site workflow runs when a module its validators load changes)

- The site deploys only after its validators pass, but `pages.yml` was not triggered by six `tools` modules those validators import: `export_offer_skus`, `public_explore_site`, `public_offer_skus`, `public_purchase_controls`, `public_site_shell` and `public_topic_content`. A change to one of them could land without the site being validated or redeployed. They are now in the push path filter.
- `tests/unit/test_pages_workflow_triggers.py` derives, from the workflow itself, the tools its deploy steps run and every `tools` module they import, directly or not, and requires each in the filter. Against the old filter it lists exactly the six. The sensory page generators need no entry: the validators do not load them, and their output under `docs/site/**` already triggers the workflow.

### Fixed (2026-12-04 — Native GIL-release and thread-CPU tests stay meaningful)

- The GIL-release test of the Lomb-Scargle cycle detector may now grow its input to 8,388,608 samples (was 2,097,152). The single-pass detector became fast enough that hosted runners finished the largest input in under the 0.15 s the test needs to observe other Python threads running.
- `tests/thread_custody_support.thread_cpu_seconds` reports no CPU time for a thread that is no longer alive, as its contract states. The kernel task of a joined thread can stay readable in `/proc` for a moment, which made the thread-custody test fail intermittently. A regression test reproduces that window deterministically.

### Fixed (2026-12-04 — A processed Terra delivery stays accepted through the inclusive window)

- A verified Terra delivery that was already processed returns HTTP 200 `already processed`, the same answer Polar gives, so the provider does not treat the replay as a failed delivery. An invalid signature stays HTTP 400. The processed marker lasts until one second after the signed timestamp plus the five-minute tolerance, because that instant is still inside the window and the store drops a row when `expires_at <= now`.

### Fixed (2026-12-04 — Webhook markers follow the provider retry horizon)

- A processed Polar `webhook-id` is kept for the documented automatic retry span: 10 attempts with at most 20 minutes between them. An in-flight claim lasts 30 seconds and carries a fencing token. Finishing after that lease still records the processed marker, so a retry at 35 seconds does not run the handler again. Release deletes the claim only when the token matches.
- A Terra delivery is keyed by its signed timestamp and raw body, so a later healthcheck or a repeated deauth with a fresh `t` is a new delivery. The processed marker lasts one second past the inclusive five-minute window, because an older `t` is refused before the claim. A replay of the same signed delivery returns HTTP 200 `already processed`.

### Fixed (2026-12-04 — A failed Polar webhook can be retried)

- The Polar `webhook-id` is claimed before processing and released if processing fails, so a Standard Webhooks retry with the same id is processed. A redelivery of an event that already finished returns HTTP 200 with `already processed`. A second delivery while the first is still processing returns HTTP 503 with `Retry-After`. Terra releases its claim the same way when processing fails.

### Fixed (2026-12-04 — Webhook replay uses the signed window and the shared store)

- A Terra delivery stays refused until its signed timestamp plus five minutes, including when the sender clock is ahead, and every worker sees that refusal through the shared counter store. Signature comparison is on bytes, so a non-ASCII `v1` is HTTP 400. Stripe compares each `v1` the same way. A Polar `webhook-id` is claimed in that same store until its timestamp plus the library's five-minute tolerance.

### Fixed (2026-12-04 — Terra webhook replay and constant-time signatures)

- `POST /api/v2/terra/webhook` verifies Terra's `t=<unix>,v1=<hex>` header. The signed string is the timestamp, a dot, and the raw body, as documented at `https://docs.tryterra.co/destinations/webhooks.md`. A timestamp more than five minutes from now is refused, a repeated delivery inside that window is refused, and every `v1` value is compared without stopping at the first match. Stripe's billing webhook compares every `v1` the same way. Polar stays on the Standard Webhooks library, which already checks the timestamp.

### Fixed (2026-12-04 — Logging, telemetry, and sessions-envelope tests stand alone)

- `configure_logging` clears the handlers on `uvicorn`, `uvicorn.error`, and `uvicorn.access` and turns propagation back on, after uvicorn has installed its own stderr handler. Those error lines are JSON and carry the request trace id. `uvicorn.error` and `uvicorn.access` stay at WARNING. Module loggers are created at import and bind their processor chain on the first log, which is after this configuration.
- The route-error test opens its own database and auth store, collects a leftover thread-bound connection on the calling thread before the recorder starts, and restores the process engine, the auth stores, and the Sentry client. That leftover no longer becomes the captured exception.
- The retired sessions-envelope test asserts that the envelope reaches no local subscriber and that the reader still delivers the next user envelope.

### Added (2026-12-04 — The HRV analysis names the scale of its band powers)

- The native HRV analysis (`RustHRVAnalyzer.analyze`, `GET /api/v1/biometrics/hrv/analyze` and the `hrv` object of `POST /api/v1/biometrics/demo/step`) now returns `psd_scale`, currently `parseval_one_sided_hann_v2`. It names the one-sided, Hann-energy-normalised scale of `lf_power` and `hf_power` introduced on 2026-12-04, so clients that store band powers can tell them from earlier values, which are about 5.3 times lower and carry no `psd_scale`. Documented in `docs/manual/api/biometrics.md` and `docs/sphinx/api/biometrics.rst`.

### Fixed (2026-12-04 — Passkey ceremonies use the trusted-proxy client)

- Authentication options resolve the client network with the same trusted-proxy rule as the rate limiter. Behind a trusted proxy the rightmost untrusted `X-Forwarded-For` hop is the client. A direct connection ignores a forged `X-Forwarded-For` header.

### Fixed (2026-12-04 — Passkey options cannot deny every network)

- Authentication options keep 60 requests per client network over 300 seconds and have no process-wide cap. One network may hold 8 live authentication challenges; a later options call from that network drops its own oldest challenge. When the shared table reaches 1024 live authentication challenges, the oldest challenge of the network holding the most is dropped, and another network's ceremony can still be consumed. Login and `.../authentication/verify` stay on the sign-in budget.

### Fixed (2026-12-04 — Passkey options no longer spend the sign-in budget)

- `POST /api/v1/auth/passkeys/authentication/options` is no longer on the sign-in budget. Login, password verification, and `.../authentication/verify` stay on the 10-per-300-second budget. Development mode still defaults sign-in to 1000 and gives the options budget the same 1000 per client network.

### Changed (2026-12-04 — Align remaining Rust workspace crates on edition 2024)

- Aligned `fluctara-llm` and `fluctara-sc` on Rust edition 2024 so every crate in `fluctara-rs` builds under the same edition with zero behavioural change.

### Changed (2026-12-04 — Streaming LUFS/true-peak metering, single-pass Lomb-Scargle, and reusable voice analysis scratch buffers)

- Eliminated redundant buffer cloning and second-pass work in EBU R128 loudness and true-peak metering (`fluctara-audio/src/ebu.rs` and `functional.rs`), replaced trig-heavy inner loops in Lomb-Scargle HRV coherence (`fluctara-protocols/src/breath.rs`) with a single-pass trigonometric recurrence, and reused scratch buffers across frames in `fluctara-signal/src/voice_analysis.rs`.
- Rebuilt the reproducible main-thread WebAssembly binary and updated `src/fluctara/static/wasm/PROVENANCE.json`.

### Changed (2026-12-04 — Overlap-save FFT FIR acceleration for ultrasonic soundscape bed guard)

- Accelerated the ultrasonic low-pass soundscape bed guard (`fluctara-audio/src/soundscape.rs`) using overlap-save FFT FIR convolution for kernels longer than 64 taps; it matches the direct FIR within 1e-6 per sample across the tested sample rates and lengths, and shorter kernels keep the direct loop.

### Changed (2026-12-04 — Shared precomputed FFT planner across workspace DSP crates)

- Consolidated FFT paths across `fluctara-dsp-core`, `fluctara-audio`, `fluctara-signal`, `fluctara-protocols`, and `fluctara-analytics` onto one shared precomputed planner in `fluctara-dsp-core/src/fft.rs`, updating both reproducible WebAssembly binaries and `src/fluctara/static/wasm/PROVENANCE.json`.

### Changed (2026-12-04 — Faster Vietoris-Rips H1 persistence via cohomology and apparent-pair clearing)

- Accelerated 1-dimensional Vietoris-Rips persistent homology (`fluctara-consciousness/src/vietoris_rips.rs`) using persistent cohomology with apparent-pair clearing while preserving identical topological persistence diagrams.

### Added (2026-12-04 — Opt-in peak-safe mixer normalisation and sample-rate-invariant isochronic edge duration)

- Added opt-in `normalisation_mode="peak_safe"` on `POST /api/v1/audio/mix` (`MixRequest`), `MultiCarrierMixer`, `AudioSynthesizer`, and generator streams. Under `peak_safe`, multi-carrier output scales by `master_amplitude / max(sum(|amplitude_i| * gain_i), 1.0)` so coherent multi-carrier sums stay within `±master_amplitude`; omitting `normalisation_mode` preserves the default `"rms"` (`1/√n`) output byte-for-byte.
- Added opt-in `edge_ms` (`0–100 ms`, finite) on `POST /api/v1/audio/isochronic`, `POST /api/v1/audio/isochronic/chaos`, isochronic carriers in `POST /api/v1/audio/mix`, and `IsochronicGenerator`, converting milliseconds to sample frames with half-up rounding (`floor(edge_ms * 1e-3 * sample_rate + 0.5)`) so raised-cosine edge duration stays constant across `44.1–192 kHz` while omitting `edge_ms` preserves the default 220-sample edges.
- Updated `docs/manual/api/audio.md`, `docs/sphinx/api/audio.rst`, `docs/manual/architecture/audio-contracts.md`, and `docs/sphinx/architecture/audio-contracts.rst`, and rebuilt the reproducible WebAssembly binary and provenance manifest.

### Fixed (2026-12-04 — Full-precision PAC metrics, independent stochastic streams, Lomb-Scargle denominator floor, and UPDE time-step guard)

- Theta-gamma phase-amplitude coupling (`fluctara-protocols/src/pac.rs` and `src/fluctara/protocols/theta_gamma.py`) now returns `theta_power`, `gamma_power`, and `raw_mvl` at full floating-point precision instead of rounding to 2 or 4 decimal places, and both implementations band-pass with raised-cosine band edges instead of a hard cut, which suppresses Gibbs ringing.
- Stochastic Kuramoto noise streams (`fluctara-sc/src/kuramoto.rs`) now seed independent `SplitMix64` bitstreams per stream instead of sharing correlated pseudorandom state.
- Lomb-Scargle HRV coherence estimation (`fluctara-protocols/src/breath.rs` and `src/fluctara/protocols/breath_pacer.py`) guards the trigonometric denominator against near-zero cancellation.
- `fluctara-physics/src/upde.rs` enforces a finite positive `dt` guard, documented in `docs/manual/architecture/physics-contracts.md` and `docs/sphinx/architecture/physics-contracts.rst`.

### Fixed (2026-12-04 — HRV Parseval power normalisation, Welch/FFT precision, filtfilt padding, EEG windows, and parabolic peak refinement)

- **HRV spectral power scale change (`lf_power`, `hf_power` in `ms²`):** `HRVAnalyzer` (`fluctara-signal/src/hrv.rs`) now applies Hann-window energy compensation and one-sided PSD normalisation (`c_k * |X[k]|² / (sum(Hann²) * N_fft)`, with `c_k = 2` for interior bins and `1` for DC/Nyquist) so total spectral power conserves tachogram variance independently of zero-padding, and partitions LF (`[0.04, 0.15)` Hz) and HF (`[0.15, 0.40]` Hz) disjointly so a bin at `0.15 Hz` is counted once (in HF). **Absolute LF and HF power values rise by about `16/3` (~`5.33×`), so values recorded before this change are about `5.3×` lower; `lf_hf_ratio`, `rmssd_ms`, `sdnn_ms`, stress/recovery indices, and HRV state classification are unaffected.** Documented in `docs/manual/api/biometrics.md`, `docs/sphinx/api/biometrics.rst`, `docs/manual/architecture/signal-contracts.md`, and `docs/sphinx/architecture/signal-contracts.rst`.
- `welch_psd` and `py_welch_psd` now require a power-of-two `segment_len >= 4` and a finite positive `sample_rate` (raising `ValueError` cleanly instead of producing `NaN`/`Inf` from degenerate two-sample all-zero Hann windows), and standalone `fft_in_place` uses exact root-of-unity twiddles to eliminate cumulative phase drift at large transform sizes.
- `ButterworthBandpass::filtfilt` scales reflection padding to two cycles of the low-frequency cutoff (minimum 15 samples, capped at 2048 and `N - 1`) to suppress start/end transients.
- `classify_artifact` routes non-power-of-two EEG epochs of length `>= 32` through zero-padded spectral estimation instead of bypassing spectral blink and muscle checks.
- `voice_analysis::parabolic_extremum` and `fluctara.voiceai.acoustics._parabolic_extremum` enforce expected curvature sign (convex for YIN minima, concave for HNR and cycle peaks) and evaluate the fitted quadratic directly at clamped offsets in `[-0.5, 0.5]`.

### Fixed (2026-12-04 — Closed-loop Kuramoto step backlog and SSPE elapsed time)

- The closed-loop AudioWorklet engine (`fluctara-closedloop/src/worklet_engine.rs`) caps Kuramoto integration at 256 steps per render quantum and then drops the excess backlog, keeping only the sub-step remainder, so the model can no longer fall ever further behind audio time; a non-finite or non-positive step size no longer accumulates. SSPE elapsed time now advances on every configured slot, not only the active one, so a mode switch forecasts from the true age of that slot's last estimate.
- Rebuilt the reproducible main-thread and worklet WebAssembly binaries and updated `src/fluctara/static/wasm/PROVENANCE.json`.

### Fixed (2026-12-04 — Closed outcome tracker, pure-ASGI local budget, and health schema probe)

- A process-wide `OutcomeTracker` that another caller had closed stayed in the intelligence singleton, so a later `PATCH /api/v1/sessions` raised `sqlite3.ProgrammingError: Cannot operate on a closed database`. The clinical route tests no longer leave one shared tracker installed after they return. `close` still marks a store closed, and the getters still open a new store instead of reusing it. A closed store with no `outcomes.db` still counts as absent for erasure.
- Process-local observations on the pure-ASGI `RateLimiterMiddleware` are cleared between tests. The session-scoped app was sharing the audio policy's 30-request window, so a Nyquist refusal later in the same process came back as 429. Limits and windows are unchanged. Shared counter-store rows are not cleared.
- App startup opens the process database before serving. `/health` no longer pays for `create_all` on its first probe. A failure, including `FLUCTARA_DB_POOL_SIZE=abc`, is logged by exception class only. The process still starts, and `/health` reports the database degraded.

### Fixed (2026-12-04 — A refilled group room keeps its channel)

- A dead last socket still drops the empty room, and the channel unsubscribe waits until that task runs. If someone rejoins first, the task sees the room and does not unsubscribe. The task is kept until it finishes.

### Fixed (2026-12-04 — Drop an empty group room when its last socket dies)

- `/ws/group` now drops the room entry and unsubscribes its channel when a dead mailbox was the last member. An explicit disconnect already did this. A room that still has another member keeps its subscription.

### Fixed (2026-12-04 — Stream signature shape and HKDF known answer)

- **A stream signature that is not 64 lowercase hex characters is refused.** `GET /api/v1/stream/audio` answers 401 with `Invalid or expired stream token` instead of failing inside the comparison. The HKDF salt and info are pinned by a known-answer test.

### Fixed (2026-12-04 — Restore 100.00% standalone public sensory page CI coverage)

- Covered the `layers` and `insets` snapshot wrapper refusal paths in `tests/unit/test_public_sensory_site.py` so the standalone `ci-unit-quality.yml` coverage gate over `tools/public_sensory_site.py` and `tools/public_sensory_content.py` passes at `100.00%` statement and branch coverage.

### Changed (2026-12-04 — Single-responsibility `tools/public_sensory/` package structure)

- Refactored `tools/public_sensory_{lab,layers,insets,ecosystem}.py` into the single-responsibility `tools/public_sensory/` package (`__init__`, `lab_catalog`, `lab_views`, `lab_dossiers_rigs`, `lab`, `layers_specs`, `layers_neural_cutaneous`, `layers_cardiovascular`, `layers_musculoskeletal`, `layers`, `insets_sites`, `insets_plates`, `insets`, `ecosystem_dataset`, `ecosystem`) with zero behavioural change and byte-identical `/sensory/` site output.

### Fixed (2026-12-04 — The pragma restore check compares against the engine its module started with)

- `tests/unit/test_db_engine_pragmas.py` captured the process engine at import time, which pytest reaches during collection, before any test runs. In a CI shard where an earlier module had bound an engine, the final restore check compared against `None` and failed. A module-scoped fixture now records the engine and session factory when the module's first test starts.

### Added (2026-12-04 — Universal 154-manufacturer and 44-modality descriptive ecosystem explorer on `/sensory/`)

- Added the curated universal sensorics and global hardware ecosystem reference dataset (`operations/catalogue/sensory_ecosystem.json`), Draft 2020-12 schema (`schemas/fluctara.sensory-ecosystem.v1.schema.json`), and fail-closed loader/validator (`tools/public_sensory_ecosystem.py`, schema `fluctara.sensory-ecosystem.v1`) documenting 34 biophysical sensing modalities, 10 sensory and excluded-boundary actuation modalities, and 154 manufacturers across 10 hardware segments with qualification-honest status tiers (`works_today`, `open_bridge`, `planned_sdk_oauth`, and `excluded_boundary`) while refusing unverified qualification claims, consumer promotion of excluded neuromodulation or surgical/intracranial hardware, or internal code leaks.
- Added the strict-CSP zero-inline-style interactive hardware ecosystem and modality explorer (`docs/site/js/sensory-ecosystem.js`) mounted on `/sensory/` within the 45,000-byte HTML ceiling, linked directly to the 32-site whole-body and regional zoom atlas.

### Fixed (2026-12-04 — Session subsystem init and glucose tick boundary)

- **Session subsystem initialisation is no longer silent.** EVS, biometrics and the closed-loop coordinator refuse to start a session when they cannot be built, and the start route answers 503 while the orchestrator stays idle. Optional session components log a structured warning and their names appear in `unavailable_subsystems` on the session status.
- **A tick refuses a glucose reading that is not a finite value from 20 to 600 mg/dL.** `POST /api/v1/orchestrator/tick` answers 422 and `/ws/orchestrator` sends an error frame. The tick does not score that sample.

### Changed (2026-12-04 — Shared log processors, W3C traceparent, and the Sentry envelope)

- **stdlib and uvicorn records use the same structlog processors.** A request's `trace_id` is on those lines.
- **Every HTTP response emits a W3C `traceparent`.** A valid incoming header keeps its trace id. Anything else starts a new trace.
- **A Sentry event is the allowlisted error item from the 2026-12-01 decision.** The description is fixed, stack locals and request bodies stay off, and Sentry does not propagate its own trace. An email address or token in the original event does not leave. A route error wrapped in `ExceptionGroup` is grouped as the exception the route raised. The `sentry-sdk` pin stays on 2.x, as that decision requires.

### Fixed (2026-12-04 — Biquad denormal/pole/NaN hardening, 48 kHz-anchored ITU-R BS.1770-5 K-weighting, and subtraction-free EBU metering)

- Added `1e-25` subnormal delay-state flushing and non-finite input/state recovery across `fluctara-dsp-core::Biquad`, `fluctara-audio::virtual_bass::BiquadState`, and `fluctara-signal::BiquadFilter`, alongside validated `try_bandpass_biquad` and `BiquadFilter::try_new` / `ButterworthBandpass::try_new` pole guards (`0 < f < 0.495 * fs`, `q > 0`, wired to `PyValueError` in `RustBiquadFilter`).
- Enforced `sample_rate_hz >= 8000` in ITU-R BS.1770-5 K-weighting (`k_weighting_biquads`, `conformance.py`, `functional_carriers.py`) and anchored the Stage-2 RLB high-pass numerator across rates by `hp_denominator(48000) / hp_denominator(fs)` so `48 kHz` stays bit-exact (`[1.0, -2.0, 1.0]`, 0 ULP) while eliminating rate-dependent passband drift (`8..192 kHz` Stage-2 passband drift reduced from `0.2148 dB` to `< 1e-14 dB`; `44.1..192 kHz` 1 kHz `-20 dBFS` spread reduced from `0.0298 LU` to `0.0065 LU`).
- Replaced the 4th-order Direct Form II filter in `fluctara-audio::ebu` and `fluctara.audio.conformance` with cascaded second-order `KWeightingFilter` / SOS sections, computed `weighted_power` once per `measure_ebu_mode` call, and replaced cumulative prefix-sum window subtraction with subtraction-free `O(window)` chunked Kahan suffix+prefix sliding sums.
- Updated `quality_kernel_v2_fixture.native_integrated_lufs` in `tests/fixtures/audio_quality_contract_v1.json` from `-19.981895653855165` to `-19.98189565385222` (`+2.945e-12 LUFS`, preserving the `abs=1e-12` regression pin) because switching from 4th-order Direct Form II to cascaded second-order K-weighting eliminated `3.187e-12` of DF2-4 pole-cancellation rounding error at `48 kHz` (`2.212e-14` vs 80-bit `longdouble` reference, 144× more accurate; and `9.854e-10` down to `2.014e-13` at `192 kHz`, 4,893× more accurate).

### Fixed (2026-12-04 — Circular delay embedding, signed PI anti-ratchet and bounded ring buffers in TCBO)

- Aligned `fluctara-consciousness::tcbo::TCBOObserver::compute()` with `topology_summary()` by mapping multichannel phase vectors onto the unit torus `(cos θ, sin θ)` before delay-coordinate embedding, removing `2π` branch-cut discontinuities and restoring phase-shift invariance.
- Replaced double-integrated deficit-only updates in `TCBOController::step()` with absolute proportional-integral control (`kappa_base + kp * e + ki * integral`) driven by signed `tau_h1 - p_h1` error with anti-windup clamping and non-finite guards so sustained `p_h1 > tau_h1` unwinds coupling instead of ratcheting irreversibly to `kappa_max`.
- Added fail-closed validation (`TCBOObserver::try_new`, `TCBOController::try_new`, exposed through `RustTCBOObserver` and `RustTCBOController`) preventing `embed_dim == 0` underflow and inverted clamp bounds, and replaced per-step deep history clones with O(1) slot-recycling `VecDeque` rings.

### Fixed (2026-12-04 — Slow-ring Heun sub-step interpolation and sign continuity in CompiledKuramotoV2)

- Passed `sub_phase` (including the Heun corrector `step_offset = 1.0`) directly into `CompiledKuramotoV2::sample_slow_with_current` and corrected the sub-decimation interpolation weight from `(sub + steps_behind_head) / sub` to `(-steps_behind_head / sub_phase).clamp(0.0, 1.0)`, restoring exact linear interpolation between `slow_head` and `cur`, `C0` continuity across `slow_head` boundaries, and accurate Heun corrector evaluation on decimation boundaries.
- Rebuilt `src/fluctara/static/wasm/fluctara_wasm_bg.wasm` reproducibly with `rustc 1.98.1` and `wasm-pack 0.15.1` (`fluctara_worklet_wasm_bg.wasm` unchanged) and recorded updated provenance in `src/fluctara/static/wasm/PROVENANCE.json`.

### Fixed (2026-12-04 — Chaos attractor basin defaults, stability ceilings and non-finite guards)

- Replaced the shared `(1, 1, 1)` default initial state in `fluctara-audio::chaos::ChaosEngine` and `fluctara.audio.chaos.ChaosTrajectory` with per-attractor symmetry-breaking in-basin defaults (`sprott`: `(0.63, 0.47, -0.54)`, `chua`: `(0.7, 0.0, 0.0)`, `halvorsen`: `(-1.48, -1.51, 2.04)`, `thomas`: `(1.1, 1.1, -0.01)`, `aizawa`: `(0.1, 0.0, 0.0)`, retaining `(1, 1, 1)` for `lorenz`, `rossler`, and `chen`) so default trajectories no longer decay to silence (`halvorsen`), freeze at a fixed point (`thomas`), or explode outside the double-scroll basin (`chua`).
- Added documented per-attractor RK4 integration step stability ceilings (`AttractorType::max_stable_dt`, mirrored via `RustChaosEngine.max_stable_dt` and `fluctara.audio.chaos.max_stable_dt`), fail-closed `ChaosEngine::try_new` / `try_step` / `try_raw_modulation` and `ChaosDivergence` refusal on over-ceiling or diverging trajectories, a `1e6` runtime finite/bound backstop, and a non-finite guard in `generate_modulation` / `chaos_modulation`.
- Updated the chaos contract sections of `docs/manual/architecture/audio-contracts.md` and `docs/sphinx/architecture/audio-contracts.rst`.

### Added (2026-12-04 — Local vocal toning and Bhramari WebAssembly biofeedback)

- **Local vocal toning and Bhramari humming WebAssembly biofeedback tracker (`fluctara-signal`, `fluctara-wasm`, `fluctara-python`).**
  - Added single-responsibility `fluctara-signal/src/vocal_toning.rs` (`VocalToningTracker`, `analyze_vocal_toning_frame`) built on single-pass `55–600 Hz` YIN fundamental detection, Boersma autocorrelation HNR, and cycle-locked local jitter/shimmer to compute pitch lock, harmonic-overtone stability, exhalation humming continuity, and bounded resonance coherence.
  - Added `fluctara-wasm/src/vocal.rs` exposing both typed main-thread exports (`WasmVocalToningTracker`, `wasm_analyze_vocal_toning_frame`) and zero-glue numeric AudioWorklet ABI bindings (`vocal_worklet_*`) inside `fluctara_wasm_bg.wasm` while keeping `fluctara_worklet_wasm_bg.wasm` untouched at `107,885 B` (`0` JS imports).
  - Exposed `RustVocalToningTracker` and `py_analyze_vocal_toning_frame` in `fluctara-python` and verified `< 1e-12` parity (0-ULP between main and worklet WASM) across `65–440 Hz` harmonic and vibrato fixtures.

### Fixed (2026-12-03 — Real-time audio-thread and FFI boundary hardening)

- **Real-time audio-thread and FFI boundary hardening (`fluctara-audio`, `fluctara-physics`, `fluctara-dsp-core`, `fluctara-signal`, `fluctara-evs`, `fluctara-wasm`, `fluctara-python`).**
  - Staggered forward and inverse FFTs across all three Gardner tail stages in `PartitionedConvolver` (`convolution_ir.rs`) using an O(1) three-buffer input rotation (`fft_q = 0 / 3 / 15`, `ifft_q = 2 / 11 / 63`) so no two tail transforms ever collide across the 64-quantum cycle, eliminating the `q ≡ 63 (mod 64)` periodic forward-FFT deadline spike while keeping output bit-exact.
  - Replaced `CompiledKuramotoV1::reset()`'s cloning/reallocation path with a strictly zero-allocation, zero-panic in-place reset restoring plastic edge couplings, rings, and PRNG bit-identically.
  - Added 12 ms `LinearParameterRamp` smoothing to `TonnetzHarmonyEngine::configure_dynamics` (preserving oscillator phases and triad progression across live updates), `StereoPartitionedConvolver::set_wet_mix`, and `VirtualBassProcessor::set_enabled` (preserving bit-exact bypass when settled off).
  - Replaced panicking `assert!(sample_rate > 0)` and integer division-by-zero traps across `NoiseCore`, `NoiseGenerator`, `BinauralGenerator`, `IsochronicGenerator`, `SpatialProcessor`, `StatefulAudioSynthesizer`, `SomaticEngine`, `HRVAnalyzer`, and `EVSScorer` with validated `try_*` constructors surfaced cleanly as `JsValue` errors in WebAssembly and `PyValueError` in PyO3, and removed all unguarded `.unwrap()` calls from `PySomaticEngine::map_to_nodes`.
  - Replaced the global `Mutex` around `WORKLET_SLOTS` in `fluctara-wasm/src/closedloop.rs` with thread-local `RefCell` storage matching `fluctara-worklet-wasm`, and rebuilt WebAssembly artefacts and provenance bit-for-bit.

### Added (2026-12-03 — Granular environmental audio engine, crest publication, ratio balance, and 2.0.0 catalogue)

- **Granular environmental mixer path, source crest publication, bed-to-carrier ratio balance contract, and `2.0.0` granular catalogue entries (`fluctara-audio`, `fluctara-python`, `fluctara.audio`).**
  - Added `mix_environmental_soundscape_with_material` (`fluctara-granular-environment-v1`) and `AudioSynthesizer.granular_environmental_mix` to mix verified in-memory `GrainLibrary` beds through the fail-closed carrier-preserving mixer with ultrasonic bed guard, equal-power crossfades, and canonical receipt verification, plus checked frame-index overflow guards and live PyO3 bit-exact parity (`py_render_grains`) for `render_grains`.
  - Published deterministic manifest and measured payload crest profiles on `GrainLibrary` (Rust and Python) and rendered-stem `source_crest` observations (`observe_source_crest` / `EnvironmentalMixReceipt.source_crest`), explicitly distinguishing statistical crest figures from session peak bounds.
  - Added optional `bed_to_carrier_ratio_db` balance mode on `EnvironmentalMixConfig` (preserving byte-identical v1 behaviour when unset) alongside matching Rust and Python `solve_bed_carrier_balance` / `solve_carrier_plan_balance` helpers supporting both carrier-scaling and fixed-carrier balance policies while leaving `BED_SAMPLE_PEAK_BOUND` unchanged.
  - Added seven `2.0.0` granular catalogue records (`granular-gentle-*`, `granular_recorded`, overlap `16`, `1.2 s` / `1.5 s` schedules) in fail-closed `pending_material` lifecycle alongside `bind_granular_catalogue_source`, leaving procedural `0.9.0`, `1.0.0`, and `1.1.0` records untouched.

### Added (2026-12-04 — Three regional anatomical zoom plates and 32-site sensing/actuation atlas on `/sensory/`)

- Added the deterministic regional anatomical zoom generator (`tools/public_sensory_insets.py`, schema `fluctara.sensory-insets.v1`) defining three high-magnification clinical zoom plates (Head, Ear, Jaw & Cervical Vagus; Thorax, Precordium, Diaphragm & Epigastrium; and Palmar Hand, Distal Wrist, Plantar Foot & Contactless Room) and expanding the mapped atlas from 19 whole-body anchor interfaces to 32 total anatomical and ambient interfaces (+13 specialized regional and contactless modalities honestly projected as `planned` with primary literature citations).
- Added the strict-CSP zero-inline-style regional zoom workbench (`docs/site/js/sensory-insets.js`), dashed whole-body magnifier reticles, keyboard `Escape` focus restoration, deep-link routing (`#<site-id>` and `#plate-<plate-id>`), and extended schematic waveform synthesis (`pupil`, `semg`, `capno`, `scg`, `egg`, `cop`, `bcg`) in `docs/site/js/sensory-map.js` within the existing 45,000-byte HTML ceiling (`44,915` bytes).

### Added (2026-12-04 — Multi-layer physiological body atlas, posterior silhouette, volumetric relief, and organ dynamics on `/sensory/`)

- Added a distinct posterior anatomical silhouette (`silhouette_back_path`) and always-on anterior/posterior volumetric contour relief (`relief_front`, `relief_back`) across all three clinical body figure variants (`neutral`, `female`, `male`) in `tools/public_sensory_figure.py` and `tools/public_sensory_anatomy.py`.
- Added the deterministic five-system physiological layer generator (`tools/public_sensory_layers.py`, schema `fluctara.sensory-layers.v1`) projecting primary-source-cited cutaneous receptor density, central and autonomic nervous system (including cranial nerve X / vagus and auricular vagus), cardiopulmonary and arterial Pulse Transit Time conduit, surface myography (`sEMG`) and craniofacial artefact map, and skeletal/craniometric landmarks into `docs/site/js/sensory-data.js`.
- Added the strict-CSP zero-inline-style client layer switcher and SVG-attribute physiological dynamics controller (`docs/site/js/sensory-layers.js`), providing seven anatomical layer modes (`composite`, five individual systems, and `all`), diaphragm respiratory excursion synced to the closed-loop simulator breath cadence, traveling arterial Pulse Transit Time wave indicators, and immediate reduced-motion and hidden-tab halts.
- Clamped arrival-ripple elapsed fractions to non-negative values in `docs/site/js/sensory-map.js` so out-of-order vsync timestamps never emit negative SVG `<circle r>` attributes.

### Changed (2026-12-04 — One pure-ASGI rate limiter)

- **Auth, purchase, audio and review-vote budgets share one pure-ASGI limiter.** Five `BaseHTTPMiddleware` rate-limit layers no longer each wrap the body. `error_recovery` stays a library, and `causal`, `active_sensing`, `edge_runtime` and `embed` stay host libraries rather than server routes.

### Fixed (2026-12-04 — Terra webhook signing and quota exemption)

- **Terra webhooks reach signature verification and skip the daily quota.** `POST /api/v2/terra/webhook` is a signed provider webhook, so auth no longer answers 401 before the HMAC check. A missing signing secret still refuses the delivery. An exhausted anonymous budget does not refuse a signed delivery.

### Changed (2026-12-04 — Stream-token HKDF, required SQLAlchemy, pinned ONNX Runtime)

- **Stream tokens sign with an HKDF-SHA256 key.** The info string is `fluctara-stream-token-hmac-v1` and the salt is `fluctara-stream-token-hkdf-salt-v1`. The configured secret is input key material. A token signed with that secret raw is refused, and the client is told to request a new stream token. There is no rotation id that would keep the old tokens valid.
- **SQLAlchemy is a required dependency.** Request-path modules import it. It is no longer declared only in the `all` extra. The CI lock already pins `sqlalchemy==2.1.9`.
- **The `ort` crate stays at `2.0.0-rc.15`.** No `2.0` stable release is published. The `1.16` line is a different API, and this tree uses the rc.15 process-wide environment. The rationale is recorded on the llm crate manifest, outside the wasm provenance closure. The workspace manifest is unchanged.

### Fixed (2026-12-04 — Align landing on-sale purchase test with single authoritative prebuilt CTA block)

- Updated `tests/unit/test_landing_purchase.py` to expect the single authoritative `"Browse direct downloads"` call to action inside `#prebuilt-programmes` before the featured shelf, matching the streamlined landing page (`6b3bc75b`) and `tools/public_catalogue_site.py:replace_landing_ctas`, and added fail-closed negative controls verifying zero or duplicate `catalogue-cta` marker pairs raise `PublicationError`.

### Fixed (2026-12-04 — The application schema survives a disposed in-memory test engine)

- **The application database gains `generic_store` even when another test bound the engine first.** A coverage shard can leave the process engine pointing at a SQLite file created before that table was registered. The next session creates the registered schema instead of failing the presentation-lens route with `no such table`. Readiness follows the engine object, and concurrent first sessions take one lock. The SQLite pragma tests put that process engine back, including after the checks that dispose an in-memory replacement.

### Removed

- **`/ws/sessions` is retired.** No frontend or backend caller used it. It kept every authenticated socket in one list, so a later broadcast would have reached every tenant. The route, its tests, and the sessions backplane fan-out are gone.

### Fixed (2026-12-03 — Public-site factual content review and sensory preference storage disclosure)

- Disclosed the local `fluctara-sensory-figure` browser storage preference in `docs/site/privacy-policy.html` (§10) alongside existing first-party display and accessibility preferences, and pinned the disclosure in `tests/unit/test_public_topic_content.py`.
- Completed the factual content review across the public landing, legal, accessibility, catalogue, evidence, reliability, and topic pages (`operations/search/registry.toml`, `docs/site/accessibility.html`), clearing overdue editorial-review alerts while replacing the hardcoded future decay-test cutoff date in `tests/integration/test_public_search_operations.py` with the computed editorial review horizon.

### Fixed (2026-12-03 — One account counts once in a protocol's downloads)

- `downloads` on a shared community protocol now counts accounts, like `likes` and ratings. Before, every call added one, so a single account could raise the count that orders the default marketplace browse by repeating the download. A repeated download by the same account still returns the protocol. The ORM store keeps one download record per account and protocol; the v3 compatibility routes and the in-memory suite count the first library entry. Counts stored before stay as the baseline. Erasing an account in the v3 compatibility state takes its downloads off the counts.

### Added (2026-12-03 — Interactive `/sensory/` laboratory: loop simulator, cranial modalities, qualification dossiers, rig builder, and somatic safety layer)

- Added the modular interactive sensory laboratory generator (`tools/public_sensory_lab.py`) and strict-CSP zero-inline-style client module (`docs/site/js/sensory-lab.js`) mounted progressively on `/sensory/` within the existing 45,000-byte HTML budget.
- Added an in-browser synthetic closed-loop simulator inside the `/sensory/` loop stepper with breath cadence, signal quality, artefact noise, and Bluetooth A2DP route controls driving live waveform modulation, packet cadence, and fail-closed `ControlTrustGate` safe-zero refusal previews.
- Expanded the cranial explorer with prefrontal fNIRS source–detector optode geometry (with short-separation scalp regression), bilateral auricular / in-ear EEG geometry, and an interactive 10–20 electrode impedance preview (`< 5 kΩ`, `5–20 kΩ`, `> 20 kΩ` lead-off), all backed by primary literature citations and honest planned/implemented status badges.
- Added data-driven expandable hardware qualification dossiers synced with `QUALIFICATION_RECORDS` and `fluctara.measure-qualification.v1` (V3 stages, prespecified latency/jitter/packet-loss acceptance gates, and SHA-256 evidence slots without fabricating unverified bench numbers).
- Added the interactive multi-sensor rig configurator ("Build my sensor rig") with starter presets, simultaneous multi-site body-map highlighting, transport/conflict and closed-loop unlock evaluation, and a copyable BIDS v1.9.0 / LSL session manifest preview.
- Added primary-source cited cutaneous mechanoreceptor frequency bands (0.05–0.20 Hz, 0.4–10 Hz, 10–60 Hz, 60–300 Hz) and a six-card fail-closed physiological and regulatory safety supervisor panel documenting audio, tactile, visual brightness (`0.85`), trust-gate, GDPR Article 9, and EU MDR Annex XVI non-invasive boundaries.

### Added (2026-12-03 — Animated closed-loop choreography, site-wide display typography, and mobile/landing polish)

- Added deterministic PCB-style closed-loop route and illustrative rhythm generation (`tools/public_sensory_loops.py`) across all 18 figure, proportion, and anterior/posterior view states on `/sensory/`, with live Web Animation / `requestAnimationFrame` comet packets, decision-node flashes, arrival ripples, over-vertex bilateral audio routing, and strict reduced-motion hard stops.
- Added self-hosted `Audiowide` (SIL OFL 1.1, `docs/site/fonts/audiowide-latin-ext.woff2` + `LICENSES/OFL-1.1.txt`) display typography, site-wide type-scale and border-radius CSS custom properties (`--fs-2xs`–`--fs-2xl`, `--r-ctl`, `--r-card`, `--r-pill`), and strict-CSP zero-inline-style Web Animations API heading effects (`docs/site/js/fx.js`) on the landing page and `/sensory/` hero.
- Improved `/sensory/` mobile ergonomics with a sticky section jump bar, progressive `<details>` folding for reference and catalogue sections, six-card mobile pagination, and return-to-map links while preserving desktop layout and deep-link opening.
- Streamlined the landing page by merging capability cards with deep links, tightening the system directory into a compact ten-card grid with an onward directory link, condensing the tier summary into one line, and keeping one authoritative catalogue CTA pair.
- Added the annotated `/explore/` system directory hub (`tools/public_explore_site.py`, `docs/site/explore/index.html`) grouped into five categories with build-time generated counts, a five-chip category jump row, direct links to all legal and statutory routes, and a freshness gate wired into public site validation.

### Added (2026-12-03 — `/sensory/` device guide, compatibility matrix, qualification ladder, and research role)

- Added the modular Addendum 4A device guide (`tools/public_sensory_guide.py`, `docs/site/js/sensory-guide.js`) generated directly from `fluctara.devices.catalog` so `/sensory/` scales cleanly from 33 devices to hundreds with zero hand edits.
- Added the transport and browser compatibility matrix (Web Bluetooth, Web Serial, WebUSB, WebHID, local BrainFlow, and local LSL across Chromium desktop, Chrome Android, Safari/iOS, and Firefox) ahead of every recommendation, plus the goal selector ("Which device do I need?") recommending works-today devices only while keeping planned entries separate.
- Added search and seven faceted filters (modality, body site, manufacturer, transport, platform, status, and price class), pagination, per-device four-rung qualification ladders (adapter implemented → unit received → qualification record published → hardware qualified, data-driven via `QUALIFICATION_RECORDS`), Device → Loop chips with latency/gate requirements, static `#<device-type>` and `#loop-<id>` deep links, the "For researchers & manufacturers" section (BIDS-EEG v1.9.0, LSL in/out, qualification records), and the confirmed `"Missing your device?"` `mailto:protoscience@anulum.li` call to action.

### Fixed (2026-12-03 — Site-wide footer WCAG AA contrast)

- Removed the dimming `opacity: 0.6` rule on `.footer-bottom` in `docs/site/css/main.css` so shared footer text meets WCAG 2.1 AA contrast (`>= 4.5:1`) in both dark and light themes across all 39 public pages (pre-deploy audit finding F1).

### Added

- **Dedicated slim `fluctara-worklet-wasm` WebAssembly crate (`116,925 B`, zero JS imports).** Split the real-time `AudioWorklet` `closedloop_worklet_*` numeric ABI out of the monolithic `fluctara-wasm` binary into a minimal `fluctara-worklet-wasm` crate compiled with `-Oz` / `panic = "abort"` and tracked alongside `fluctara-wasm` by `tools/wasm_provenance.py` (enforcing a `120,000`-byte ceiling and byte-identical reproducible rebuilds). Added a fixed-slot `RealtimeSensorBank` in `fluctara-signal` and a zero-`serde_json`, 0-ULP IEEE-754 RFC 8259 parser in `fluctara-physics` so every native and WebAssembly target parses `CompiledKuramotoProgramV1` identically without pulling formatting or `BTreeMap` bloat into the audio-thread binary.

### Changed

- **Single-precision half-spectrum partitioned-FFT convolver (`fluctara-audio`).** Replaced full-spectrum `Complex<f64>` frequency-domain delay lines and impulse-response partitions in `PartitionedConvolver` and `StereoPartitionedConvolver` with packed length-`N/2` `f32` real-FFT half-spectra (`fft_size / 2 + 1` bins) and shared `Arc` FFT plans across stereo channels, cutting an 8 s stereo convolver's memory footprint from ~48 MB to 13.2 MB (12.62 MiB) and 128-frame 48 kHz quantum latency by ~74% (186.3 µs to 48.8 µs), while exposing `estimated_memory_bytes` across Rust, PyO3, and WebAssembly and sanitising non-finite real-time samples before the delay line.
- **Size-optimised main-thread WebAssembly bundle (`fluctara-wasm`).** Upgraded `fluctara-wasm` to Rust 2024 edition with `-Oz` / `wasm-opt -Oz`, removed unused crate dependencies (`ndarray` from `fluctara-audio`, `fluctara-types` from `fluctara-wasm`, `fluctara-audio` from `fluctara-closedloop`), and reduced `fluctara_wasm_bg.wasm` from `884,054 B` to `540,845 B`.

### Fixed

- **Recoverable browser WASM loader and host-aligned sample rate (`src/fluctara/static/js/wasm-loader.js`).** Cleared the cached initialisation promise when loading fails so transient fetch or instantiation errors recover on retry, and replaced the hardcoded `44100` Hz rate with `AudioContext`-queried / configurable `setSampleRate` resolution (defaulting to `48000` Hz when no `AudioContext` is available).

## [0.3.0] — 2026-12-03

A consolidation release. Production refuses to start without its PHI key, readiness is separate from liveness, mutations stay correct across processes, and service health is measured. Research exports are validated BIDS-EEG v1.9.0 datasets. The device catalogue lists the browser Web Bluetooth and serial adapters, and the app's Discovery consumers are recorded. fluctara.com gains the sensory body map and listening previews.

### Added (2026-12-01 to 2026-12-02 — Changes that landed without an entry, recorded for the release)

- **Listening previews on fluctara.com.** Visitors get an audible starting point and reachable playback controls. All fifteen original programmes are described on their catalogue cards, detail pages and social descriptions. When the featured edition is absent, the page links to the session overview.
- **A Studio export capacity benchmark**. Saved revisions are driven through real worker settlement and authenticated downloads, with receipt digests verified.
- **Load runs generate their own disposable PHI key**.

### Fixed (2026-12-01 to 2026-12-02 — Changes that landed without an entry, recorded for the release)

- **Token refresh no longer fails with "database is locked".** Rotation reads the account epoch before it takes its write lock and compares it inside the transaction, so an epoch change in between cannot extend a session; refresh and access tokens are both checked against the current epoch.
- **Readiness is separate from liveness**. The process liveness probe no longer depends on the database or Redis. A failing database, configured Redis or lifespan worker now reports readiness 503. Container and release gates use readiness, and the legacy health route remains.
- **Production refuses to start without a PHI key**. A missing or blank PHI key is rejected before the server listens; development keeps it optional.
- **First-host setup provisions a protected PHI encryption key**. The root-only environment file is written atomically, an existing operator file is preserved, and key custody for recovery is documented.
- **Hardened self-hosted container defaults**. The image and build context carry only what the application needs. The non-root service runs from read-only installed source, production mode and loopback publication are on by default, forwarded headers are accepted only from trusted proxies, and the opt-in developer store is isolated.
- **Metrics scrapes are loopback-only**. Non-loopback callers are refused and the scrape is `no-store`. The paired proxy policy is in the frontend release.
- **The release script requires scratch space on a separate work volume**.
- **A faster cold start**. Logging middleware imports are deferred to app creation, which cuts the cold import count from 490 to 375 modules.

### Changed (2026-12-01 — Changes that landed without an entry, recorded for the release)

- **The test client uses the HTTPX2 transport** in the development and parity extras. Production keeps the HTTPX client. This is listed as the release plan requires, because it changes the development dependency locks.

### Added (2026-12-03 — Public `/sensory/` anatomical body map, manufacturer links, and site navigation)

- Added the strict-CSP `/sensory/` anatomical body map (`tools/public_sensory_site.py`, `tools/public_sensory_content.py`, `docs/site/sensory/index.html`, `docs/site/js/sensory-data.js`, `docs/site/js/sensory-map.js`, `docs/site/css/sensory.css`), projecting all 33 `fluctara.devices.catalog` entries and 19 sensory/actuation interfaces across anterior and posterior views, five closed-loop pathways, and a Live Session Preview.
- Every named device displays its own verbatim catalogue status chip (`Works today`, `Simulated`, or `Planned`) with plain customer-facing copy and expandable technical identifiers; mixed body sites never roll planned or simulated entries under a bare `Works today` label.
- Added live-checked HTTPS manufacturer product links for all 29 real-product devices (excluding synthetic signals and generic protocols) with an explicit non-affiliation disclaimer, an honest Muse S (Gen 2) / untested Muse S Athena note, international/EU locale URLs, and a page-scoped `SENSORY_MANUFACTURER_HOSTS` allowlist in `tools/public_site_gate.py`.
- Linked `/sensory/` from the primary navigation bar, footer, and landing page (`docs/site/index.html`) while keeping strict CSP (`connect-src 'none'`), zero inline scripts or styles, zero off-origin requests, and exact 100 % statement and branch coverage on the sensory generator modules.

### Changed (2026-12-03 — The app consumes Discovery)

- `src/fluctara/api/v1/app_api_consumption.json` is synchronised with the web app's snapshot: 342 operations. The new ones are the six `/api/v1/discovery/*` operations of the app's Discovery Intelligence panel.
- The surface ledger records `fluctara.api.v1.discovery` as `in_app` now that the app calls it. `fluctara.ws.group_session` was already `in_app`. `fluctara.ws.cymatics` stays `finish_then_port` until the app streams over it.

### Added (2026-12-03 — Research exports as validated BIDS-EEG v1.9.0 datasets)

- `POST /api/v2/research-export/export` with `format="bids"` writes BrainVision 1.0 recordings (`.vhdr`, `.vmrk`, little-endian `IEEE_FLOAT_32` `.eeg`) with their sidecars, channel and event tables, and a typed telemetry companion under `derivatives/fluctara-telemetry/`. Before anything is published, the dataset is validated against the BIDS rules, scanned for personal data, and passed through the official `bids-validator` when it is installed or required.
- EEG rows become one recording per participant and session, after withdrawn participants are removed. Everything written comes from the de-identified rows, so a field that `full` de-identification drops never reaches the dataset. The sampling rate is declared or derived from the sample interval. Incomplete or irregular samples, rows naming no participant, and a missing rate refuse the export instead of being filled in.
- Pseudonymised exports label subjects with HMAC-SHA256 pseudonyms. An identified export (`deidentification_level="none"`) is classified `personal_data_identified`, and is refused when two participants would share one label.
- The code lives in `fluctara.research.bids_model`, `brainvision`, `bids_telemetry`, `bids_validation` and `bids_export`, and in `fluctara.clinicalvalidation.research_export_bids`.

### Added (2026-12-02 — The device catalogue lists the browser Web Bluetooth adapters)

- `fluctara.devices.catalog` marks the browser Web Bluetooth paths as `adapter_implemented_unqualified` for Chromium on desktop and Android: the Muse 2/S (EEG, PPG and motion), the Polar H10 (PMD ECG and acceleration, with R-R intervals timed by the host) and generic Bluetooth heart-rate straps (0x180D). The Polar Verity Sense entry points to the generic heart-rate path until its optical PMD route exists. The server still refuses to connect these devices itself, before discovery.

### Added (2026-12-02 — Cross-process shared counters, closed-loop state mirror & SQLite WAL concurrency)

- Added optional cross-process SQLite (`BEGIN IMMEDIATE`) and atomic Redis Lua sliding-window counters (`fluctara.middleware.shared_counters`) backing `RateLimiterMiddleware` and `QuotaManagerMiddleware` off the asyncio event loop.
- Added AES-GCM-sealed cross-worker closed-loop state mirroring (`fluctara.closedloop.state_mirror`), two-phase `command_generation` / `command_id` acknowledgement correlation on `/ws/closedloop`, and optimistic-concurrency `version` locking on generic persistent stores.

### Added (2026-12-02 — ECOSYSTEM.md, a maintained map of the whole system)

- `ECOSYSTEM.md` describes the whole system: repositories and runtimes, the path of a request, a real-time stream and a listening session, every backend domain, persistence, identity, privacy and telemetry, the native engine and its Python, WebAssembly and C-ABI bindings, the web app, devices and biosignals, the quality gates, and release and deployment. Ten diagrams show the structure.
- Its tables of backend domains, Rust crates, WebSocket routers and CI workflows are generated by `tools/ecosystem_inventory.py --write`, and its counts by `tools/repo_metrics.py`. Both `--check` modes run in the unit suite. A new top-level backend package fails the check until it is placed in a domain and described.
- `tools/repo_metrics.py` no longer counts the files a Cargo build writes under `fluctara-rs/target/`, so the Rust crate, module and test figures no longer depend on whether the checkout has been built.

### Added (2026-12-02 — Service health metrics and objectives)

- **Service health metrics and objectives on `/metrics`** (loopback only, when `FLUCTARA_METRICS_ENABLED=1`):
  - HTTP requests are counted and timed by route template and method. Methods outside `GET`, `HEAD`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`, `TRACE` and `CONNECT` share the `OTHER` label, so client method tokens cannot add series.
  - Open WebSocket connections are counted from the accepted handshake under the matched endpoint template; a refused handshake or an unmatched path adds no series.
  - Frames that `/ws/group` drops under send-queue backpressure are counted as they happen.
  - Studio export queue depth, running jobs and the bound worker's slot count (`FLUCTARA_STUDIO_EXPORT_WORKERS`, `0` while no worker is bound) are reported, with ORM pool checked-out, overflow and acquisition-wait figures.
  - The operations manual documents the measured service-level objectives these metrics serve.

### Security (2026-12-02 — Passkey ceremonies fail closed when tenant attestation policy cannot be read)

- Passkey registration and passkey recovery read each account's tenant profiles from the ORM tenant store to decide whether FIDO2 MDS3 attestation is required. When that lookup failed, the error was swallowed and the ceremony continued on the account and default profiles alone, so a tenant that requires MDS3 through its ORM configuration could register a passkey without attestation. While `FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS` names tenants, a failed lookup now refuses the ceremony with `503 Passkey tenant attestation policy is unavailable` and stores nothing. With no named tenant, or with `*`, the lookup cannot change whether MDS3 applies, and ceremonies proceed as before.

### Fixed (2026-12-02 — A failed refresh-token write no longer leaves the auth database locked)

- When a refresh-token write failed in SQLite (issuing, revoking one session, revoking every session of an account, or purging expired rows), the store left its connection inside the transaction the driver had opened. That transaction kept the auth database's write lock, so other writers got `database is locked` until the same thread wrote again. Each of these writes now rolls back on failure, and the store keeps working without being reopened. A passkey recovery handoff whose refresh revocation fails is retried by the next drain pass as intended.

### Fixed (2026-12-02 — A cold server import no longer loads the passkey attestation libraries)

- A cold `import fluctara.server` loaded the FIDO2 MDS3 policy and the WebAuthn, X.509 and CBOR libraries through the passkey stores, 535 modules against the 500-module start-up budget. The authenticator AAGUID identity (`ZERO_AAGUID`, `normalise_aaguid`, `PasskeyAttestationPolicyError`) now lives in the dependency-free `fluctara.platform.passkey_aaguid`, which the stores and the MDS3 policy both import. `import fluctara.server` now loads 397 modules and none of those libraries; they load when the passkey routes module `fluctara.api.v1.auth_passkeys` is imported, which `create_app()` does when it registers the API routes. A start-up test refuses the MDS3 policy and the WebAuthn, X.509, OpenSSL, CBOR and ASN.1 libraries after a cold server import.

### Added (2026-11-27 — Passkey-first sign-in, conditional mediation, recovery, native RP origins & offline FIDO2 MDS3 attestation)

- Added passwordless passkey-only account signup (`POST /api/v1/auth/passkeys/signup/options` and `/verify`), storing a non-usable password sentinel (`PASSKEY_ONLY_PASSWORD_SENTINEL`) so password login fails closed while exposing `has_password` on account profiles and preserving password-only accounts unchanged.
- Enabled discoverable-credential and browser conditional-mediation passkey sign-in (`POST /api/v1/auth/passkeys/authentication/options` with an empty body), mandatory `userHandle` ownership verification for discoverable assertions (preserving optional handles for pre-identified accounts), and per-account `LoginGuard` lockouts plus auth IP/global rate limits across signup, sign-in, re-authentication, and recovery routes.
- Added two recovery paths: backup passkey enrolment via fresh passkey re-authentication (`POST /api/v1/auth/passkeys/reauthentication/options`) with an atomic last-passkey deletion guard (`409` on passwordless accounts), and single-transaction verified-email passkey recovery (`POST /api/v1/auth/passkeys/recovery/request`, `/options`, `/verify`) that atomically consumes the recovery token, stores the replacement credential, rotates session and passkey epochs, and persists a durable handoff for idempotent refresh revocation and mandatory security alerts.
- Extended relying-party origin verification with `FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS` (supporting HTTPS subdomains and native Android `android:apk-key-hash:<base64url-sha256>` hosts) and added authenticated offline FIDO2 MDS3 authenticator metadata (`fluctara.platform.passkey_mds3`) with SHA-256/HMAC/asymmetric envelope verification, sequence anti-rollback (`no`), expiry (`nextUpdate`), chronological `statusReports` evaluation, server-authoritative tenant profile resolution (`users.tenant_profile` and `ORMTenantStore`, decoupled from user preferences), and per-AAGUID X.509 root chain validation rejecting `packed` self-attestation.
- Hardened `PasskeyStore.add_credential` with explicit transaction rollback on SQLite `IntegrityError` so failed inserts never hold write locks across sibling auth stores.

### Added (2026-12-02 — OpenBCI Cyton/Daisy/Ganglion browser transport catalogue descriptors)

- Added `DeviceTransport.WEB_USB` and default 10-20 `channel_map` descriptors in `fluctara.devices.catalog` (exposed on `GET /api/v1/devices/catalog`), and marked Chromium browser OpenBCI Cyton/Daisy (`web_serial`, `web_usb`) and OpenBCI Ganglion (`web_bluetooth`) transport paths as `adapter_implemented_unqualified` pending live hardware qualification.

### Changed (2026-12-02 — Sharded room backplane, bounded WebSocket send queues & fail-closed group DB offload)

- Sharded Redis WebSocket backplane room broadcasts (`fluctara.ws.backplane`) onto per-room channels (`fluctara:ws:room:<room_id>`) subscribed/unsubscribed as local sockets join and leave rooms, and added bounded exponential-backoff reconnect (`DEFAULT_RECONNECT_INITIAL_S = 0.25`, `DEFAULT_RECONNECT_MAX_S = 10.0`) re-subscribing all active channels after a Redis restart.
- Added bounded per-connection `deque` send queues (`_ClientMailbox`, `DEFAULT_SEND_QUEUE_MAXSIZE = 64`) with drop-oldest backpressure, `asyncio.timeout` write deadlines, pre-encoded room broadcasts, O(1) leave eviction, and a dropped-frame counter (`dropped_messages_total()`) to `/ws/group` so a slow or stalled client never stalls fan-out to other room members.
- Moved all synchronous SQLAlchemy `GroupRoomManager` work and `biometric_choice_given` lookups in `fluctara.ws.group_session` off the asyncio event loop onto a dedicated dialect-sized `ThreadPoolExecutor` (1 worker on SQLite to avoid multi-thread write-lock contention and connection-pool file-descriptor growth, 4 workers on client-server databases), folded redundant create/join/start/refresh/end database round-trips in `fluctara.sessions.group`, kept `ping` heartbeats session-free, and enforced authoritative fail-closed off-loop DB room-membership checks on both protected sends and local/remote deliveries even across Redis pub/sub interruptions.

### Fixed

- **Explicit server language preference semantics**: `AccessibilityProfile.language`
  now defaults to `None` when unset instead of synthesising `"en"`, preserving a
  user's local browser language choice on sign-in until a language is explicitly saved
  on the server.

### Added (2026-12-01 — Phase-continuous sleep audio synthesis and 24-hour Targeted Memory Reactivation)

- Added phase-continuous bounded sleep WAV streaming (`POST /api/v1/sleep/audio/render`) supporting sessions up to 8 hours (`sleep_induction`, `rem_enhancement`, `wbtb`, `power_nap`, `core_sleep`, `reality_check` with `interval_minutes >= 0.5` and O(slice) cue scheduling, plus safety-capped `tmr_cue`) with exact post-render listening-admission metering (`X-Fluctara-Sleep-Slice-Seconds`) and non-clamping session-global scaling across all slice geometries.
- Added sealed-at-rest 24-hour TMR plan CRUD, stateful causal N2/N3 sleep-gate evaluation (`PUR-BIOMETRIC` gated, `BIOMETRIC_FORGETTERS` registered), and morning recall logging (`/api/v1/sleep/tmr/plans*`) enforcing `-12 dB` relative, `-24 dBFS` absolute, and `>= 500 ms` onset/offset cosine-ramp limits.

### Fixed (2026-12-02 — Pure-ASGI ResponseCacheMiddleware with immediate streaming passthrough)

- Replaced `BaseHTTPMiddleware` buffering in `fluctara.middleware.response_cache.ResponseCacheMiddleware` with a pure-ASGI wrapper wired into `create_app()` (`/api/v1/`), bypassing immediately on streaming media types, unknown/oversized `Content-Length`, `Cache-Control: no-store`, pre-existing `ETag`, and any multi-chunk response (`more_body=True`, even with an accurate small `Content-Length`), while preserving SHA-256 `ETag` and `If-None-Match` `304 Not Modified` handling for eligible single-body GET responses.

### Fixed (2026-12-02 — SCPN routes no longer return engine exception text)

- **The defect.** Seven SCPN route sites turned any `ValueError` into a 422 whose detail was the exception's text: init on the native and Python engines, step on the compiled, SCPN and stochastic bridges, and SEC on the compiled and SCPN bridges. Besides the parameter sentences written for callers, that let through text from the native engine, the external UPDE solver or a numeric library, which can name internals.
- **The fix.** The authored parameter checks in `fluctara.scpn.bridge` and `fluctara.scpn.solver_adapter` now raise `SCPNParameterRefusal`, a `ValueError` subclass in the new `fluctara.scpn.refusals`. The routes keep that sentence. Any other `ValueError` is logged and answers the fixed "The SCPN engine refused this request." with the same 422.
- **Test.** `tests/integration/test_scpn_route_engine_text.py` drives all seven sites through the real app, with an engine error and with an authored refusal.

### Fixed (2026-12-02 — Long native computations no longer stop other Python threads)

- **The defect.** The Python bindings of the Rust engine held the interpreter lock for the whole of their work. While one thread ran a long native call, such as a topological barcode, an SSGF or compiled Kuramoto run, a whole-buffer audio render, a convolution, an EEG spectrum or a loopback analysis, every other Python thread stopped. That includes the server's event loop when the call runs in a worker thread.
- **The fix.** 70 bindings whose work grows with their input or step count now release the lock while Rust computes. They convert inputs before the release and build Python results after it. Errors cross back as text and are raised as before, and the Python signatures are unchanged.
- **Kept on the lock.** Per-sample, setter, getter and small fixed-size calls keep the lock, because releasing and reacquiring it would cost more than the work. The 16-layer healing-Kuramoto step and its phi are among them.
- **Concurrency.** A detached call keeps its engine borrowed, so a shared engine needs a Python lock. The per-account SCPN slots, the SSGF bridge and the closed-loop coordinator already have one, and each WebSocket owns its bridge. `EVSScorer`, which one account's request threads share, now serialises its calls with its own lock.
- **Test.** `tests/unit/test_native_gil_release.py` runs a barcode, a YIN voice analysis, a periodogram, a UPDE run and an SSGF run in a worker thread. Each input is doubled until the fastest of three calls lasts at least 0.15 s. The main thread's longest pause must stay within a quarter of the call. Two more cases share one healing simulator and one EVS scorer across four threads and require no borrow error.

### Fixed (2026-12-02 — Voice analysis YIN 55–600 Hz, Boersma HNR, cycle-locked jitter/shimmer, and dispersion parity)

- Upgraded Rust (`fluctara-signal::voice_analysis`) and Python (`fluctara.voiceai.acoustics`) voice acoustic extraction to framed YIN (55–600 Hz on 80 ms frames), Boersma Hann-corrected HNR, and contiguous voiced-stretch cycle-locked jitter/shimmer with cross-target parity.
- Exposed `py_analyze_voice_with_dispersion` for single-pass compiled extraction in `VoiceAI.analyze_voice`, falling back cleanly to the matching single-pass Python `acoustics.analyze` floor when an older compiled wheel lacks `py_analyze_voice_with_dispersion` so voiced pitch dispersion remains genuinely measured.

### Added (2026-11-27 — Colour-vision isoluminant palettes & interface language persistence)

- Added Protanopia, Deuteranopia, and Tritanopia isoluminant palettes, 256-entry sRGB LUTs, and Viénot (1999) / Brettel (1997) perceptual contrast screening in `fluctara.visualization.isoluminant` verifying static palette relative-luminance (`Y = 0.18`) and red-share (`<= 0.72`) bounds aligned with ITU-R BT.1702-3 static chromaticity guidance (temporal flash-rate and spatial-pattern checks remain separate).
- Persisted validated interface `language` on `AccessibilityProfile` in `fluctara.i18n.suite`.

### Fixed (2026-12-02 — Non-blocking DB health probe, ORM pool sizing, and event-loop-safe DB routes)

- Updated `fluctara.ops.service_health.database_state` to probe `QueuePool`-backed engines via a dedicated single-use `NullPool` connection with a 1.0 s timeout (`HEALTH_DB_PROBE_TIMEOUT_S`) so an exhausted application pool cannot stall `/health` or `/ready` checks.
- Sized pooled engines in `src/fluctara/db/engine.py` to `pool_size=20`, `max_overflow=25` (45 total `>= 40` anyio worker threads), and `pool_timeout=10.0` s with validated `FLUCTARA_DB_POOL_SIZE`, `FLUCTARA_DB_MAX_OVERFLOW`, and `FLUCTARA_DB_POOL_TIMEOUT_S` overrides, while classifying SQLite URI memory URLs strictly when `uri=true` is enabled (preserving `QueuePool` and `WAL` for file-backed `file:...` paths when `uri` is absent or false).
- Converted pure-synchronous `Depends(get_db)` routes (`braincoach`, `federated`, `personalization`, `privacy`, `sessions`, `webxr`, and non-announcing `groupsessions` routes) to `def`, offloaded synchronous ORM calls via `run_in_threadpool` in the remaining `async def` routes (`groupsessions` WebSocket announcers, `order_checkout.polar_webhook`, `purchase_access.create_public_purchase_redirect`), and moved `/ws/group` `ping` handling ahead of session factory allocation.

### Added (2026-12-02 — Parallel Studio export workers, kernel bounds, and live-downsize accounting)

- Added configurable parallel Studio export worker slots (`FLUCTARA_STUDIO_EXPORT_WORKERS`, 1–8, default 1) against the file-backed SQLite ledger (`BEGIN IMMEDIATE`) with per-slot exclusive kernel guard files, optional kernel `RLIMIT_CPU` and `RLIMIT_AS` bounds in the child bootstrap, and bounded crash re-leasing (`FLUCTARA_STUDIO_EXPORT_MAX_RELEASES`, 0–3, default 1) into fresh per-attempt workspaces.
- Downsizing the worker slot count recovers abandoned higher-slot leases under their original guards and counts still-live inherited higher-slot children against the reduced slot limit so active render processes never exceed `FLUCTARA_STUDIO_EXPORT_WORKERS`.

### Fixed (2026-12-01 — Audio renders stay audible and below Nyquist)

- **The defect.** `/api/v1/audio` took `carrier_hz` up to 20,000 Hz and `beat_hz` up to 100 Hz, so a binaural or monaural right-ear tone could reach 20,100 Hz, which is ultrasonic. `sample_rate` could be as low as 8,000 Hz, so a 20 kHz carrier aliased.
- **The ceilings.** A request's highest oscillator tone must now be at most 20,000 Hz and strictly below 0.45 × `sample_rate`; otherwise the request is a 422 before admission.
  - The highest oscillator tone is `carrier_hz + beat_hz` for binaural, monaural, binaural-chaos and generative requests, and `carrier_hz` for isochronic ones.
  - These bound the requested oscillators, not every rendered component. Isochronic pulse sidebands and generative model output are outside them.
  - Mix carriers had a Nyquist check only and now get both ceilings.
- **Chaos starts.** A chaos `initial_state` is three finite numbers between −100 and 100.

### Fixed (2026-12-01 — No visual palette carries a saturated red; sacred-geometry rates stay under 3 Hz)

- Five palette colours were saturated red in the ITU-R BT.1702-3 sense, a linear red ratio `R / (R + G + B)` of at least 0.80 or close to it: the A/V sync and entrainment gamma colours (`#e74c3c`, `#ff6b6b`) and the sacred-geometry FOCUS and THEURGIC reds (`#FF4500`, `#FF6347`, `#FF6B35`). Three cymatics stops were too (golden, thermal, chakra). Each was moved to the repository's conservative ceiling (`MAX_SAFE_RED_RATIO`, 0.72) at its own luminance with the existing isoluminant projection, so hue and brightness stay close. A new test gates every colour of these palettes and checks that the former values would fail.
- The sacred-geometry visualiser defaulted to a 6 Hz pulse and a 10 Hz sync rate, and `configure()` set the sync rate to the mode's base frequency (up to 528 Hz) unfolded. Defaults and configured rates are now folded by octaves to the 3 Hz general flash ceiling, as `sync_with_entrainment` already did.

### Fixed (2026-12-01 — A revoked paid tier loses its larger quota within a minute)

- Once an account reached the free daily budget, the quota middleware resolved its paid tier from billing and kept a paid answer until the account's daily reset. A refunded, cancelled or revoked subscription or grant therefore kept the paid budget for up to 24 hours.
- A paid answer is now asked again after 60 seconds. A free answer is still rechecked after 300 seconds, so an upgrade is seen within five minutes.

### Fixed (2026-12-01 — Only operators write the v3 notification templates and escalation policies)

- **The defect.** Templates and escalation policies under `/api/v3/notifications` are tenant-global: every signed-in account reads them. Even so, any signed-in account could create them, the stores had no count bound, and subject, body, variables and steps were unbounded.
- **The fix.** `POST /templates` and `POST /escalation` now require the operator role; any other account gets a 403.
  - At most 500 templates and 200 policies are kept; one more gets a 409.
  - Bounds on templates: subject 1,000 characters, body 20,000, at most 50 variables of 100 characters, and at most 10 channels.
  - Bounds on policies: at most 20 steps.
  - Reads stay open to signed-in accounts. The app does not use these routes, and the per-user `/api/v1/notifications` routes are unchanged.

### Fixed (2026-12-01 — Temporal channels belong to the account that fills them)

- **The defect.** `/api/v1/temporal` kept one channel namespace for every signed-in account. Any account could ingest into a channel and read another account's data back through every analysis: cycles, trend, prediction, correlation, template match, patterns, rhythms, optimal timing and forecast.
- **The fix.** Each account now has its own analyser, its own write-behind stream and its own stored rows. The rows are owned through the GenericStore owner column, and their ids are qualified by the account. Two accounts using the same channel name therefore see nothing of each other, including after a restart.
- **Old rows.** Rows stored before this change have no owner. They are left in place and never read.
- **Unknown names.** A name the caller never used reads as an empty channel and creates no state.
- **Bounds.** An account keeps at most 16 channels. A new one beyond that is a 409, and a batch that would bring one is refused whole before any value is taken. A batch holds at most 1000 values, which was unbounded before. A channel name holds at most 128 characters. `/events/near` takes `window_days` from 0 to 366.
- **Erasure.** Account erasure removes the stored rows through the GenericStore rights component. The new process-memory eraser runs before that purge: it fences the account, so later requests get a 410, retires the account's stream, and returns only after every flush already writing has committed.
- **Concurrent batches.** A batch's channels are admitted under one lock, so a concurrent request cannot take its room.
- **Body readings.** Channels named like a body reading are still refused, now because this surface is not covered by the biometric choice.

### Changed (2026-12-01 — The ledger's app consumption copy is the app's current one again)

- The API surface ledger's copy of the app consumption snapshot is the app's current one (`3a12f1b6`, 322 requests). The copy had fallen 22 requests behind, so the ledger saw these routes as unused:
  - the collective listening rooms, which are 12 group-session requests and the `/ws/group` socket;
  - resonance-card minting and its key set;
  - friends, streak settings and rest days;
  - account preferences and MFA recovery-code regeneration;
  - the SCPN topology view.
- `/ws/group` is now recorded as used by the app. It has been since 2026-11-23.
- The Cymatics registry test pins the two card operations that its registration mounts.
- The recorded source commit follows.

### Fixed (2026-12-01 — Live EVS scoring rejects non-finite samples and bounds its history)

- A NaN sample in the live EVS stream passed the artifact check, because `has_artifact_above` took the peak-to-peak range with `f64::min`/`f64::max`, which skip NaN. The window was scored from NaN band powers instead of being rejected: in a test, a steady 10 Hz tone scored 12–21 while one NaN sample was in the window, against 90 without it, and those scores entered the rolling consistency term. A NaN or infinite sample is now always an artifact, as it already was for the baseline.
- The rolling-score and signal-quality variances are computed in two passes, so a large DC offset no longer cancels the variance.
- The scorer keeps at least the most recent 7,200 snapshots for `history` instead of every snapshot of the session. The session summary and the snapshot count are kept as running totals and give the same values a full history would.

### Fixed (2026-12-01 — Jacobi eigenvectors of a repeated eigenvalue keep their basis)

- The SSGF spectral step's Jacobi eigensolver rotated pairs whose off-diagonal entry was already exactly zero once its threshold reached zero (fifth sweep on). With equal diagonal entries that rotation is 45°, so the eigenvectors of a repeated eigenvalue turned by a multiple of 45° for every extra sweep the other pairs needed, which moved the Fiedler vector the gauge alignment follows. Exactly-zero entries are now skipped in every sweep, and from the fifth sweep an entry too small to change either diagonal entry is set to zero instead of rotated (the Numerical Recipes test). Eigenvalues are unchanged; a new test keeps a degenerate block's basis exact while a dense block beside it converges.

### Fixed (2026-12-01 — Account erasure clears remaining process-memory stores)

- Account erasure clears current Advanced AI, coaching, lesson, entrainment, immersive, visualiser, GENUS, optimiser, and breath-pacer account state in the serving worker. It resets the visualiser object held by any open socket and clears the process-wide Advanced AI suite alongside the API route's suite.

### Fixed (2026-12-01 — Account erasure clears the in-memory notification centres)

- Account erasure deleted a user's notification rows but left every ordinary notification that the REST route or the notification socket had rendered in its in-memory centre, along with the user's alert rules and preferences kept there. Two new erasers, run by the compatibility-memory rights component, now clear them after the biometric forgetters have removed the biometric ones. Other accounts' notifications and the shared escalation policies stay, and withdrawing the biometric choice still keeps ordinary notifications.

### Fixed (2026-12-01 — Socket notifications forget biometric context on withdrawal)

- The notification socket keeps every notification it renders in process memory, with the `send` context or the `evaluate_rules` metrics as metadata. Withdrawing `PUR-BIOMETRIC` or erasing an account deleted only the database copies, so a notification fired from a body reading (heart rate, HRV, pulse at any depth) stayed in memory. A new biometric forgetter, `forget_socket_biometric_notifications`, now clears those in-memory copies too; non-biometric notifications stay.

### Security (2026-11-27 — GDPR schema completeness, post-email-change erasure, at-rest PHI sealing, and biometric consent)

- **Post-email-change GDPR export and erasure.** `SQLiteAuthRightsAdapter` now exports and erases `email_change_approvals`, `email_change_reservations`, and `email_change_requests` ahead of `DELETE FROM users`, preventing foreign-key constraint failures when erasing an account after a verified email change.
- **Complete owner-scoped ORM privacy coverage and pre-erasure email snapshot.** `SQLAlchemyRightsAdapter` now covers all owner-scoped ORM tables (session history, Studio projects and revisions, Experimental Lab explorations and tombstones, self-tracking studies/periods/events, constraint candidates, evidence frames and findings, measure qualification, qualification claims, operational records, and programmes) while retaining hash-chained audit logs (`AuditEntry`, `QualificationAuditRecord`, `ProgrammeAuditRecord`) under the existing audit-retention boundary. `build_default_adapters` captures the subject's authoritative email from `auth.db` (falling back to ORM `User`) before any adapter deletes user rows so `SQLiteBillingRightsAdapter` retains email-keyed grants accurately.
- **At-rest AES-256-GCM sealing for clinical, coaching, personalisation, and self-tracking data.** Enabled `_seal_at_rest = True` across all 27 previously plaintext clinical, coaching, personalisation, biometric, accessibility, and research `PersistentEngineMixin` stores and sealed `SelfTrackingPeriodRecord.observation_json` and `SelfTrackingEventRecord.event_json` at rest (unsealing transparently on authorised reads and GDPR export), enforced by schema-completeness and engine-classification test gates.
- **Biometric consent and WebSocket input validation.** `POST /api/v3/ai-voice/analyze-voice` and `/ws/lazarus/{session_id}` now enforce `require_biometric_choice`, `/ws/lazarus/{session_id}` bounds finite `0 < dt <= 60` and `0 <= biometric_coherence <= 1`, and `fluctara.coherencehealing.persistence:forget_coherence_healing_biometrics` is registered in `BIOMETRIC_FORGETTERS` to clear both persisted and live in-memory healing state.

### Added (2026-12-01 — Per-module thread CPU report from the CI suite shards)

- Each CI suite shard writes `threads-<shard>.jsonl` into its shard report artifact. For every test module it records the wall time, the main thread's CPU time, and the CPU time of every other live thread while the module ran, so a CPU-busy thread of any origin can be traced to the module that started it. The report never fails a test.

### Fixed (2026-12-01 — Dropped session orchestrators stop their devices)

- A session orchestrator that the per-account registry drops now ends its session first: idle for 30 minutes, beyond the account cap, discarded, or reset. Its synthetic generator or hardware adapter stops instead of streaming into an orchestrator no request can reach, as happened when a tab closed mid-session. Dropped sessions are still not recorded. `AccountState` gains an `on_evict` callback that receives every instance it drops without handing it back to a caller; the callback runs outside its lock.
- The test suite now fails a module that leaves a thread running project code. Two route test modules left three synthetic device threads running for the rest of the process; they now stop them.

### Changed (2026-12-01 — Monthly Python dependency lock refresh)

- Every hash-locked Python lock is regenerated with the newest versions the declared ranges allow: 52 version changes in each CI interpreter lock and 34 in the runtime lock, among them FastAPI 0.165, Starlette 1.10, httpx 0.29, Pydantic 2.14, SQLAlchemy 2.1.9, NumPy 2.5.5, pytest 9.2 and ruff 0.17.6. All eleven locks audit clean, and the runtime SBOM is regenerated.
- `sentry-sdk` is held below 3. Sentry 3 rejects the `send_default_pii` option the error tracker passes, so the app would stop at start as soon as a DSN is configured, and its replacement option collects more personal data by default. A new test checks the options the tracker passes against the installed SDK.
- The ruff floor and the pre-commit hook advance to 0.17.6 together with the locks; one nested condition in a test helper is merged to satisfy the new release.

### Changed (2026-12-01 — CI suite shards balanced by recorded test durations)

- The eight suite shards of each CI lane (Python 3.11, 3.13, the 3.12 coverage run and the Rust path) are now planned from the module durations that the shards' JUnit reports recorded on the last push to main, longest first, instead of an alphabetical split; one coverage shard had taken 44 minutes while the others took 18 to 33.
- A module with no record counts at the median, a lane with no record falls back to an even round-robin split, and the plan warns with the shard count that would fit once the slowest shard passes 15 minutes, so new tests and modules keep the shards balanced.

### Fixed (2026-11-30 — Coverage gate gaps in rewards, refresh tokens, privacy and devices)

- The combined coverage gate failed on main for four file groups. Tests now show that a multi-day streak running into the 48-hour claim window keeps its earlier days when the account time zone moves west, that time recorded after the server clock stepped back is never booked on a day after today, that a stored rewards zone or a saved schedule zone outside the portable IANA set falls back to the account zone or to UTC, that closing a file-backed refresh-token store twice is harmless, that a caller-supplied privacy key shorter than 32 bytes is refused in production, and that withdrawing biometric consent clears the owner's cached frames while a stream loss after a deliberate disconnect records nothing.
- Two guards no caller reaches are removed and the active-run splitter closes its last segment with the day after the run; reward, streak and rest-day results are unchanged.

### Added (2026-11-28 — Local-timezone practice streaks and non-punitive rest days)

- Aligned reward daily caps and streak day boundaries to the account's shared IANA time zone (`time_zone` preference), with an explicit per-rewards override (`PUT /api/v1/gamification/streak/settings`, or `{"time_zone": null}` to follow the account clock), schedule fallback, and `UTC` default.
- Added deterministic time-zone transition reconciliation (`reconcile_time_zone`) so switching time zones re-buckets retained 48-hour listening intervals, updates recent daily cap buckets, excises future active days or out-of-window rest markers, and preserves earned XP, coins, session counts, and pre-window historical streaks.
- Added non-punitive weekly rest/grace days (`POST /api/v1/gamification/streak/rest-day`) supporting yesterday (grace), today, and tomorrow (planned) up to 2 per ISO calendar week without adding XP, coins, or active-day counts, and updated both API manuals (`docs/manual/api/gamification.md` and `docs/sphinx/api/gamification.rst`).

### Added (2026-11-28 — Signed cymatic resonance cards with visible PNG footer and unified UTF-8 limits)

- Added Ed25519-signed Cymatic Resonance Card minting (`POST /api/v1/cymatics/cards`) and unauthenticated public key-set publishing (`GET /api/v1/cymatics/cards/keys`), rendering a visible 5×7 bitmap typography footer (title, duration, evidence tier, study kind, card/key ID, verifier URL, and full case-exact verification code) alongside a pure-Python QR tile inside every exported PNG.
- Unified canonical UTF-8 payload byte budgets (`80` bytes title, `100` bytes note) across schema validation, compact UTF-8 JSON encoding (`ensure_ascii=False`), and QR Version 20 ECC-M capacity so localised scripts round-trip cleanly without escaping overflow.

### Added (2026-11-28 — Solar-day timing, 90-minute BRAC ultradian schedule & ARSIS EVS/sensitivity ranking)

- Added Meeus/NOAA apparent solar-day timing (`fluctara.cosmic.solar_day`: apparent sunrise, solar noon, sunset at `90.833°` zenith, daylight minutes, and polar regimes) and Kleitman 90-minute BRAC ultradian focus/recovery/wind-down scheduling integrated into `GET /api/v1/schedule/week` (supporting optional `include_brac`, paired `latitude`/`longitude` query overrides, and unified nonexistent DST wall-time skipping alongside exact autumn-fold elapsed durations).
- Updated ARSIS recommendations (`src/fluctara/intelligence/arsis.py`) to blend `ScoreSource.SESSION_EVS` (`0.7` weight) with `ScoreSource.USER_RATING` (`1.0` weight) while keeping legacy unverified scores excluded, applying bounded `[-0.25, 0.0]` sensitivity adjustments (`max_frequency_hz`, `high_frequency_sensitivity`, `gamma_sensitivity`) with explicit provenance (`history_provenance`, `sensitivity_adjustment`), and made `GET /api/v1/arsis-closedloop/status` strictly read-only without lazy bridge allocation.

### Added (2026-11-28 — Shared seven-class evidence contract, live claim disclosures & presentation lens)

- Added canonical seven-class epistemic contract (`fluctara.claims.policy.EvidenceClass`, `EVIDENCE_CLASSES`, `EVIDENCE_LABELS`, `CLAIM_STAGE_TO_EVIDENCE_CLASS`, `evidence_class_for_claim`, `disclosure_for_claim`, and `evidence_contract_table`) backed by committed `schemas/evidence-contract.json`.
- Added authenticated `GET /api/v1/claims/disclosures` (`ClaimEvidenceDisclosurePage`) projecting live verified claim heads through `evidence_class_for_claim()` with exact claim revision, expiry, active-disclosure state, source binding, and evidence-graph links.
- Added cross-repository contract verifier `tools/check_evidence_contract.py` (checking live policy, `schemas/evidence-contract.json`, and sibling `fluctara-app` contract and `EvidencePill` binding) and enrolled it in `tools/preflight.py` and `.github/workflows/ci-static-analysis.yml`.
- Extended `AccessibilityProfile` and `/api/v1/i18n/profiles` with account-persisted `presentation_lens` (`contemplative` default or `instrumentation`, strict validation, backward-compatible defaulting on legacy profiles).

### Security (2026-11-27 — Authentication step-up, epoch rotation, WebSocket expiry, and transport validation hardening)

- **MFA enrollment and passkey deletion step-up.** `POST /api/v1/auth/mfa/enroll` now refuses active-MFA overwrite with `409 Conflict` (guarded both in the route and inside atomic SQLite `BEGIN IMMEDIATE` transactions) and requires fresh password reauthentication protected by `LoginGuard`; `DELETE /api/v1/auth/passkeys/{credential_id}` likewise requires fresh password reauthentication, advances the account security epoch, and queues a mandatory `security.passkey_removed` email notice. Both `/mfa/enable` and `/mfa/disable` advance `security_epoch`, return rotated session credentials, and queue their security notices strictly post-commit while keeping fail-closed audit logging.
- **Immediate global session revocation and WebSocket token expiry.** `POST /api/v1/auth/logout-all` now advances `users.security_epoch` in addition to revoking refresh tokens, immediately rejecting previously issued access tokens and closing open WebSockets (`1008`). `WebSocketEpochGuard` now enforces JWT `exp` on every WebSocket frame (closing expired connections with `4401`) and offloads SQLite epoch lookups through `anyio.to_thread.run_sync`.
- **Recovery-code entropy, single-use MFA challenge replay defence, and constant-work login verification.** Recovery codes now use 80-bit Crockford Base32 (`XXXX-XXXX-XXXX-XXXX`) stored as keyed HMAC-SHA256 digests (`v2:`) with atomic `BEGIN IMMEDIATE` single-use consumption (retaining backward verification for legacy rows). `fl_mfa` challenge cookies embed a unique `jti` recorded in `mfa_used_challenges` (covered by GDPR export and erasure) on TOTP, recovery, or passkey completion. `UserStore.verify_password` now runs a cached dummy PBKDF2 hash on unknown emails to eliminate timing-based account enumeration.
- **Rate-limiting, transport body capping, and SQLite WAL resilience.** Tight authentication rate limits now cover `/api/v1/auth/mfa`, `/api/v1/auth/refresh`, and `/api/v1/auth/email/verify`, and `LoginGuard` protects password reauthentication on passkey registration, passkey deletion, MFA enrollment, and email-change requests. `InputValidatorMiddleware` now normalises `Content-Type` case-insensitively and enforces `max_body_bytes` across all non-streamed media types (including chunked requests). `MFAStore` and `RefreshStore` now configure SQLite WAL mode, `busy_timeout=5000`, `foreign_keys=ON`, and explicit `close()`.

### Fixed (2026-11-27 — Public static site defects, preview safety & gate hardening)

- Fixed the homepage coherence demo audio toggle (`docs/site/js/main.js`) so each retiring Web Audio graph owns its fade-out and teardown independently (preventing leaked `AudioContext` instances on rapid Start/Stop re-entry or `pagehide`), added smooth click-free attack/release ramps, aligned the navigation scroll observer to `#welcome`, and replaced retired purple/navy waveform strokes with the active obsidian/cyan design tokens.
- Fixed raw unrendered `**...**` Markdown in `tools/public_catalogue_site.py` (`_render_inline_emphasis` emitting escaped `<strong>` tags) and removed the duplicate `</main>` tag emitted on all 15 ready-made programme pages.
- Hardened `docs/site/terms.html` and `docs/site/privacy-policy.html` with strict `Content-Security-Policy` (`connect-src 'none'`, `style-src 'self'`), `<main id="main-content">` landmarks, `js/boot.js`, and externalised token-based `docs/site/css/legal.css`; aligned `docs/site/404.html` to the shared primary navigation and theme toggle; refreshed `docs/site/assets/favicon.svg` to `#05090b`/`#54dcee`/`#78aeb6`.
- Fixed desktop `.footer-grid-expanded` column layout (`1.6fr repeat(4, minmax(0, 1fr))` across 5 footer columns), defined `--radius-lg` and `--border-light` in `docs/site/css/main.css`, and constrained `.preview-trigger` to `max-width: 100%; white-space: normal` so 320px viewports stay free of horizontal overflow.
- Hardened `docs/site/js/preview.js` and `src/fluctara/visualization/vocabulary.py`: capped scalar-field rendering onto a `<= 320x200` offscreen canvas with single-owner animation-frame and `visibilitychange` lifecycle, live `prefers-reduced-motion` disarm, ITU-R BT.1702-3 linear red-ratio projection (`<= 0.72`), sub-3 Hz octave folding, and bounded `< 25%` aperture across every enabled entrainment profile (including dynamic spectrum profiles), plus an explicit unavailable state on media failure without silent synthetic audio substitution; added canonical SPDX headers to `js/boot.js`, `js/main.js`, and `js/preview.js`.
- Extended `tools/public_site_gate.py` with stack-checked `<main>` landmark structure validation, W3C CSP3 first-directive-wins parsing that requires a single direct `<head>` CSP declaration preceding protected resources and rejects duplicate or shadowed directives, raw `**` Markdown detection in visible HTML text, and strict CSP and inline-style enforcement on standalone legal and error documents.

### Fixed (2026-11-26 — The GENUS assessment scores the test it was asked for)

- **The defect.** `POST /api/v1/genus/assess/pre` and `/assess/post` ignored `test_type` and recorded a forward digit
  span of 7 for every assessment, whatever the caller sent.
- **The fix.** They now dispatch on `test_type` to that test's cognitive-battery scorer, with the inputs the caller
  measured.
  - An unknown type, a missing input or an out-of-range value is a 422, and nothing is recorded.
  - The answer names the type it scored.
- **Storage.** Results stay in process memory; persistence waits for the Article 9 decision.

### Added (2026-11-26 — A measured load baseline)

- **`tools/load_baseline.py`** starts the API the way production runs it, then drives `route_mix`, `ws_fanout` and
  `group_session` at doubling concurrency until each fails.
  - Each scenario runs against a fresh uvicorn process with its own `server_<scenario>.log`, the production environment and SQLite stores in a fresh directory so one scenario's failure level cannot contaminate the next.
  - For every level it records throughput, p50/p95/p99 latency, errors by reason, 429s, and the server's CPU and memory
    from `/proc`.
  - It reports each scenario's knee in `load_baseline.json` and `load_baseline.md`, with the commit and configuration.
- **Tests:** unit tests, and a smoke run against the real API.
- **Docs:** the Load Baseline page in the manual and in Sphinx.
- **Known gap:** `deploy/setup.sh` does not write `FLUCTARA_WEBAUTHN_RP_ID` or `FLUCTARA_WEBAUTHN_ORIGIN`, which
  production mode requires.

### Fixed (2026-11-26 — ARSIS uses the account's local time, and chronotype averages on the clock circle)

- **ARSIS.** ARSIS chose time-of-day goals and buckets from the UTC hour, so a user in California at 14:00 got a
  night recommendation.
  - It now uses the account's IANA time zone: the `time_zone` account preference, validated by
    `PATCH /api/v1/auth/preferences` (422 for a non-IANA name). The app sets it at first use and can change it.
  - It falls back to UTC.
  - The response names the `time_zone` and the `local_time` used.
  - The closed-loop bridge uses its owner's zone.
- **Chronotype.** `fluctara.protocols.chronotype.profile_from_sleep_logs` averaged mid-sleep clock hours linearly, so
  23:30 and 00:30 averaged to 12:00. A mid-sleep before midnight also counted 20 hours late.
  - It now uses the circular mean (`circular_mean_hour`) and the short way round the clock from the neutral 04:00.
  - A non-finite hour is refused. Before, a NaN bedtime silently gave a definite morning type.

### Added

- Guided 3-second complementary Golay (`L = 2048`) and 11-stage MLS (`L = 2047`) acoustic round-trip loopback qualification in `fluctara-signal`, `fluctara-python`, and `fluctara-wasm` (`<= -20 dBFS` stimulus, sub-0.5 ms parabolic peak detection, `>= 18 dB` PSLR and `<= 5 ms` jitter gates, `< 40 ms` conservative upper-bound admission), canonical `EvidencePhase.LOOPBACK` `TimingQualificationReport` builder (`build_loopback_upper_bound_report`), and `AudioLoopbackComponent` (`provenance = "user_attested_loopback"`) in `CalibrationPassport`.

### Added (2026-11-26 — Online ASR (`>= 8 ch`), 4-channel micro-veto fallback, constant-trace IMU-RLS/NLMS & adaptive 50/60 Hz notch)

- Added `fluctara_signal::artifact` (`ArtifactPipeline`, `ArtifactPipelineConfig`, `ArtifactBlockReport`, `ArtifactBlockScratch`, `ArtifactCleaningMode`, `ImuCancellerMode`, `MainsLineMode`, `symmetric_jacobi_eigen`) implementing: (1) high-selectivity `Q = 35` DF2T adaptive `50/60 Hz` (+ sub-Nyquist harmonics) notch bank (`< 0.05 rad` worst-case `1–35 Hz` clean-band phase skew: `0.037 rad` at `35 Hz` for `50 Hz` + `100 Hz`, `0.019 rad` for `60 Hz` at `256 Hz`) with an accumulating `>= 0.5 s` ring buffer and symmetric `45/55 Hz` / `55/65 Hz` `+6 dB` Goertzel line-frequency locking across `25`-sample LSL packets and larger blocks; (2) causally DC-blocked (`0.05 Hz`, documented phase-lead impact for sub-Hz sleep detection) gravity- and AC-RMS-normalised 1–6-axis IMU-referenced constant-trace RLS (`DEFAULT_RLS_FORGETTING = 0.999`, `DEFAULT_RLS_DELTA = 15.0`, Lozano-Leal & Goodwin 1985 ceiling + dimensionless `ac_var_ema <= 6.4e-5` stillness noise-floor dead-zone achieving `>= 10 dB` cancellation on `0.02 g` and `>= 19 dB` on `0.05–0.50 g` (`0.3–1.5 Hz`) head nods in both `g` and `m/s²` while keeping uncorrelated 20-degree tilts bounded) and NLMS adaptive motion cancellation; (3) bounded-memory Online Artifact Subspace Reconstruction (Mullen et al. 2015 / Chang et al. 2020, default `k = 20.0` SD, mains-notched calibration preprocessing, cyclic symmetric Jacobi eigendecomposition verified within `1e-12` of LAPACK `DSYEVD`, strictly `0` steady-state heap allocations via `process_block_into`) enabled strictly for `n_channels >= 8` after clean baseline calibration, while `< 8`-channel consumer montages (e.g. 4-channel headbands) fail closed on ASR calibration and run deterministic `channel_micro_veto_fallback` mode; and (4) per-channel peak-to-peak amplitude, excess-kurtosis, and `32–44 Hz / 2–24 Hz` EMG Goertzel power-ratio micro-veto.
- Bridged real-time cleaning and `RealtimeQualityFlag` propagation into `fluctara_closedloop::ClosedLoopArtifactGate`, PyO3 (`RustArtifactPipeline`, `py_symmetric_jacobi_eigen`), `ClosedLoopCoordinator` (`attach_artifact_pipeline`, `clean_eeg_packet`, `last_artifact_report`, preserving RR intervals on EEG veto and catching `ValueError` fail-closed), `SessionOrchestrator` (honouring attached pipelines before EVS/rule ingestion), and WebAssembly (`WasmArtifactPipeline`, resetting telemetry fail-closed on errors), verified in `< 1e-12` parity across `x86_64` / PyO3 / `wasm32` (rebuilt reproducible `rustc 1.98.1` WebAssembly artefacts).
- Hardened `ImuMotionCanceller` against head re-orientation gravity transients and post-motion stillness leakage: weights operate strictly in dimensionless AC-RMS-normalised coordinates (`y_hat = w · u_s`, eliminating rising-ramp `inv_ac` gain amplification across `1–6` IMU axes in `g`, `m/s²`, or gyro units while preserving `>= 19 dB` cancellation on slow `0.3–0.8 Hz`, `0.20–0.50 g` motions), and the stillness dead-zone (`ac_var_ema <= 6.4e-5`) zeroes `y_hat` so accelerometer floor noise is never injected after motion stops.

### Added (2026-11-26 — Unified causal N2/N3 sleep authenticity gate & ONNX SHA-256 weight verification)

- Added `fluctara_closedloop::SleepCueGate` (pure-`libm`, zero heap allocation per sample) wired into `ClosedLoopActuationMode::SwsPlas` (`RouteRefusalCode::SleepGateVetoed = 6`) and exported across PyO3 (`RustSleepCueGate`), lean numeric-ABI WebAssembly (`WasmSleepCueGate`, `closedloop_worklet_configure_sleep_gate_from_staging`, `closedloop_worklet_disable_sleep_gate`, `closedloop_worklet_observe_sleep_imu`), and Python (`fluctara.sleep.sleep_gate.UnifiedSleepCueGate`). Enforces `60 s` sustained delta-ratio + slow-wave RMS N2/N3 entry hysteresis and an immediate `30 s` cooldown veto on `8–13 Hz` alpha bursts, `18–30 Hz` high-beta arousals, IMU movement, or non-finite inputs while passing physiological `15 Hz` N2 spindles.
- Hardened `fluctara-onnx` with fail-closed bounded-read SHA-256 verification (`verify_model_sha256`, TOCTOU-free `load_verified_session`, and `resolve_biosignal_backend`, exposed to Python via `py_verify_onnx_model_sha256` and `py_resolve_biosignal_backend`), refusing any single-byte weight tamper or unpinned model path while cleanly selecting `RuleBasedFallback` when no ONNX weights are configured.

### Fixed (2026-11-26 — Sacred-geometry modes always use audible carriers)

- **The defect.** `SacredGeometryVisualizer.generate_audio` played the focus mode as 14 Hz and 18 Hz "carriers",
  which are inaudible tones. The other sub-20 Hz modes and `POST /api/v1/vibrana/audio` used a carrier twenty times
  the base, a rule nothing cites; meditation got 80 Hz.
- **One rule for every mode.** `fluctara.sacredgeometry.visualizer.mode_signal` now serves both paths.
  - A sub-20 Hz base stays the binaural beat, on a carrier that is the base raised by whole octaves into 100–1000 Hz,
    the cosmic-octave band of `fluctara.cosmic.cgp.planetary_frequency_hz`.
  - The resulting carriers are theurgic 125.28 Hz, meditation 128 Hz, focus 112 Hz and creativity 160 Hz.
  - Tone modes keep their in-band tones.
  - Every carrier is checked against the audible 20–20 000 Hz range.
- **Parity.** Focus now also renders identically through the route and the compiled engine.

### Fixed (2026-11-26 — The CGP space-weather feed never invents readings)

- **The defect.** When NOAA failed, `fluctara.cosmic.realtime.SpaceWeatherCollector` substituted fixed values: Kp 2,
  ap 10, F10.7 100, sunspot 50, solar wind 400 km/s at 5 cm⁻³, and Bz 0.
  - It also modelled a Schumann frequency and amplitude from Kp and the time of day, and reported constant Dst,
    particle and X-ray fluxes.
  - It read solar-wind rows without the active-spacecraft filter.
  - The Babylon world state added a seismic index of 0.1 when USGS failed.
  - All of these reached `/api/v1/cgp/modulation`, `/cosmic-context`, `/ccw-modulation` and `/alignments`.
- **Kp and the solar wind** now come from the shared NOAA observation: operational spacecraft only, and refused when
  older than 2 h. The space-weather routes read the same one through
  `fluctara.spaceweather.provider.shared_provider`.
- **F10.7 and the sunspot number** are read only when the live feed is enabled.
- **Without a measurement** the quantity is `null`, with a reason and the time and age of the last measurement.
  Its influence and alignment are absent, the multiplier is neutral, and a warning says so.
- **Not measured.** The Schumann resonance, Bz, Dst, ap and the particle and X-ray fluxes are reported as not
  measured.

### Fixed (2026-11-26 — The white-label SDK suite persists through its ORM store)

- **The defect.** `/api/v1/sdk` served a process-memory `SDKSuite` singleton with a side map of organisation owners.
  Registered organisations, licence keys, clinicians and patients vanished on restart, and each worker held its own
  copy, so a key issued by one worker did not validate on another.
- **The fix.** The routes now use `fluctara.sdk.orm_store.ORMSDKSuiteStore`, a sealed, owner-scoped `GenericStore`
  engine (`sdk_suite`) on the request's database session.
  - Every record is owned by the account that registered its organisation. Another account's records still answer
    an indistinguishable 404.
  - Rows are sealed at rest when `FLUCTARA_PHI_ENCRYPTION_KEY` is set. Organisation, licence, clinician and patient
    writes leave metadata-only audit entries.
  - Licence caps are taken atomically through a per-organisation seat counter, so concurrent adds cannot exceed
    them.
  - A replaced licence stops validating at once: only an organisation's current, active licence key is valid,
    resolved through a SHA-256 key index.
  - The wire shapes are unchanged. `fluctara.sdk.suite.SDKSuite` remains as the in-memory reference implementation;
    no route serves it.
- **Rights.** Account export and erasure cover the SDK records through `CMP-GENERIC` (component manifest
  `2026-11-26.1`, family `sdk_white_label_suite_records`). Exports now leave out every `api_key` field, like the
  other credential fields.

### Security (2026-11-26 — Marketplace verification and revenue share are granted, not requested)

- **The defect.** A publisher registering a marketplace developer account set its own tier.
  - The in-memory `PluginMarketplace` then marked the account `verified` and gave it the 80 % or 85 % share.
  - The persistent store kept whatever tier string was sent.
- **The fix.** A requested tier is now recorded as `requested_tier`.
  - The account starts unverified at the `free` tier and the 70 % share.
  - Only an operator grants a tier, through `POST /api/v1/marketplace/developers/{developer_id}/tier`.
  - The compat `/api/v3/marketplace` registration records the request the same way and offers no grant route,
    because its route contract stays locked.
  - Each grant appends an audit entry with the operator id, the time, the previous tier and the new terms to
    `tier_grants`. That field is redacted from public profiles.
  - Unknown tiers are refused.
- **Existing accounts** keep their tier; nothing is downgraded silently. Accounts awaiting a decision are listed for
  operators by `GET /api/v1/marketplace/developers/review`.
- **Code.** The rule lives in `fluctara.marketplace.developer_terms`.

### Added (2026-11-26 — Non-uniform Gardner partitioned-FFT IR convolver, $H_\infty$-bounded synthetic modal rooms, and microtonal tuning lattices)

- Added `fluctara_audio::convolution_ir` (`PartitionedConvolver`, `StereoPartitionedConvolver`, `convolve_stereo_loudness_compensated`, `SyntheticRoomPreset`, `generate_synthetic_room_ir`) and `fluctara_audio::tuning_lattice` (`TuningLatticeKind`), synchronised across PyO3 (`RustPartitionedConvolver`, `RustStereoPartitionedConvolver`, `py_convolve_stereo_loudness_compensated`, `py_generate_synthetic_room_ir`, `py_tuning_lattice_cents`, `py_tuning_lattice_frequency_hz`), lean numeric-ABI WebAssembly (`WasmPartitionedConvolver`, `WasmStereoPartitionedConvolver`, `wasm_tuning_lattice_frequency_hz`), and Python (`fluctara.audio.archaeoacoustics`).
- Provides a zero-allocation, zero-latency `128`-frame (`AudioWorklet`-safe) non-uniform Gardner (`128 / 512 / 2048 / 8192`) overlap-save pure-`libm` radix-2 FFT convolver with precomputed twiddle tables (`<= 8.0 s` / `384,000` samples, exact `x86_64/PyO3 == wasm32` impulse parity `<= 1e-5`), $H_\infty$ peak-spectral-magnitude wet normalisation with a linear-convex wet/dry blend (`(1 - wet) * dry + wet * wet_norm`, guaranteeing `<= 0 dB` resonant modal gain in real-time `process_stereo_block_128`), EBU R128 loudness-compensated offline mixing (`±0.5 LUFS`, `<= -1.0 dBTP`), four deterministic synthetic modal room presets (`field_recording=False`, never fabricating archival field-recording provenance), and nine cultural tuning lattices (exact rational sets `five_limit_just`, `pythagorean`, `shruti_22`, `bohlen_pierce` plus standard reference-cent models `maqam_rast`, `maqam_hijaz`, `maqam_bayati`, `pelog`, `slendro`) with explicit `cultural_tradition` / `mathematics` provenance.

### Security (2026-11-26 — Partner API keys are hashed at rest and rotatable)

- The integration hub stored every partner's API key in plaintext on the partner row (`asdict(partner)`), and `GET /api/v1/hub/partners` returned it. Only the lookup index was a digest.
- A key is now `fluc_<key id>_<secret>`, drawn from `secrets` and shown once, in the response that issues or rotates it. The store keeps the public key id and an HMAC-SHA256 digest of the secret keyed from `FLUCTARA_AUTH_SECRET` (domain-separated); validation compares it in constant time. No partner read or listing carries a key.
- Operators rotate a key with `POST /api/v1/hub/partners/{partner_id}/api-key/rotate` (the old key stops working at once) and revoke it with `DELETE /api/v1/hub/partners/{partner_id}/api-key`.
- Keys issued before this change keep working. `fluctara ops partner-keys-migrate` (dry run by default, bounded batches with `--apply`, counts-only receipt) replaces each stored plaintext key with a keyed digest; until a row is converted its key is checked against the row in constant time.
- During an auth-secret rotation, a digest made under a secret listed in `FLUCTARA_AUTH_SECRET_PREVIOUS` is accepted and re-keyed under the current secret.

### Added (2026-11-26 — Virtual bass, native monaural/Spatial-AM, lookahead true-peak limiter, and symmetric 10 Hz DC blocker)

- Added `fluctara_audio::virtual_bass` (`VirtualBassProcessor`, `VirtualBassConfig`, `LookaheadTruePeakLimiter`, `limit_stereo_true_peak`, `SymmetricDcBlocker`) and `fluctara_audio::monaural` (`MonauralBeatGenerator`, `SpatialAmProcessor`) with synchronised PyO3 bindings (`RustVirtualBassProcessor`, `RustLookaheadTruePeakLimiter`, `RustSymmetricDcBlocker`, `RustMonauralBeatGenerator`, `RustSpatialAmProcessor`, `py_limit_stereo_true_peak`), lean numeric-ABI WebAssembly exports, and `AudioSynthesizer` facade methods (`monaural_native`, `spatial_am`, `virtual_bass`, `limit_true_peak`, `block_dc`).
- `VirtualBassProcessor` is opt-in (`enabled=false` bit-for-bit bypass for calibrated headphones/subwoofers), tracks the exact sub-bass peak amplitude over a sliding 40 ms window, synthesises exact band-limited `2f/3f/4f` Chebyshev missing-fundamental harmonics (`T_2, T_3, T_4`) through a 4th-order Linkwitz–Riley `80–140 Hz` crossover (`100 Hz` default) and `<= 360 Hz` bandpass with zero upper-band aliasing, and blends with measured RMS energy compensation; `LookaheadTruePeakLimiter` extends `fluctara_audio::ebu` ITU-R BS.1770 rate-dependent oversampling (`4x` at `<= 48 kHz`, `2x` at `<= 96 kHz`, sample peak `1x` above `96 kHz`) with `5 ms` stereo-linked lookahead holding `<= -1.0 dBTP` under the ITU-R BS.1770 estimator on `+12 dBFS` step impulses across `44.1–192 kHz`; and `SymmetricDcBlocker` applies one identical `10 Hz` 2nd-order Butterworth high-pass filter to both ears (`< -80 dBFS` DC offset and `< 1e-6 rad` interaural phase skew at `20–40 Hz`).

### Added (2026-11-26 — Neo-Riemannian 5-limit just-intonation Tonnetz harmony engine with bounded tonic lattice)

- Added `fluctara_audio::tonnetz_harmony` (`TonnetzHarmonyEngine`, `TonnetzConfig`, `TriadState`, `TriadMode`, `TonnetzTransform`, `TonnetzEntrainmentMode`, `CANONICAL_5LIMIT_RATIOS`), PyO3 `fluctara_engine.RustTonnetzHarmonyEngine`, numeric-ABI WebAssembly `WasmTonnetzHarmonyEngine`, and Python `fluctara.audio.functional_carriers.generate_tonnetz_harmony_bed` (`TONNETZ_HARMONY_GOVERNANCE`, `CANONICAL_5LIMIT_RATIOS`). Implements exact Neo-Riemannian `P`, `L`, `R`, `N`, and `S` involutions with root-anchored 5-limit Ptolemaic lattice roots (`1/1, 16/15, 9/8, 6/5, 5/4, 4/3, 45/32, 3/2, 8/5, 5/3, 9/5, 15/8`) and pure root-relative thirds (`5/4` major, `6/5` minor) and fifths (`3/2`), guaranteeing `0.00 c` internal interval error across all 24 triads and `0.00 c` cumulative tonic drift (derived directly from voiced root pitch) over 30-minute progressions (versus `> 100 c` unanchored `81/80` drift on `(N -> P)^4 -> L -> P`), with parsimonious minimum-cent voice leading, phase-continuous raised-cosine glides, fallible zero-allocation `process_block`, `binaural`/`am`/`hybrid` entrainment modes, linear `-16 LUFS` / `-1 dBTP` mastering, deterministic `Pcg64Mcg` + pure-`libm` cross-target `x86_64/PyO3 == wasm32` parity, and an `exploratory_wellbeing` claim firewall.

### Added (2026-11-26 — Complex Stuart-Landau four-organ coupled-oscillator engine `CompiledKuramotoV2`)

- Added `CompiledKuramotoV2` (`fluctara-physics::kuramoto_v2`, PyO3 `RustCompiledKuramotoV2`, WASM `WasmCompiledKuramotoV2`, and `fluctara.scpn.kuramoto_v2_compiler.KuramotoV2Compiler`): a complex Stuart-Landau multi-organ coupled-oscillator kernel integrating a 20-node four-organ (brain-heart-breath-gut-pupil) connectome with exact Lawson integrating-factor phase rotation (`libm::sincos`), Hopf limit-cycle radii $\sqrt{\mu_i}$, amplitude-normalised $n:m$ harmonic phase coupling (preserving exact $n:m$ phase locking on limit cycles with a proven deterministic global invariant ball $R_{\text{inv}} = \sqrt{\mu_{\max,\text{eff}} + G_{\max}} \le 8.0 < 16.0$ for all $(n, m) \in [1, 8]^2$), RSA phase-to-frequency modulation, PAC phase-to-amplitude modulation, dual-timescale delay rings (fast `<= 1.0 s`, decimated slow `<= 20.0 s` statically bounded to `<= 2*pi*0.05 rad/slow_step` including RSA and incoming phase-harmonic pull), observable `radius_clamp_counts` / `nonfinite_reset_counts` telemetry, bit-exact `x86_64`/PyO3/`wasm32` determinism (`libm` + `Pcg64Mcg`), and reproducible `rustc 1.98.1` WebAssembly provenance.

### Fixed (2026-11-26 — EEG artefact classification no longer calls clean rhythms movement)

- `fluctara_signal::classify_artifact` labelled a window `Movement` when its largest sample-to-sample slope exceeded a fixed 500 µV/s. A clean 10 Hz alpha wave of amplitude A peaks at 2π·10·A µV/s, so every alpha of 8 µV or more was a "movement".
- Movement now needs the largest adjacent-sample step to be an outlier among the window's own steps: its robust z-score must exceed `MOVEMENT_STEP_ROBUST_Z` = 8. The score is the deviation from the median step over 1.4826 × the median absolute deviation (new `max_step_robust_z`). It has no units and does not use the sample rate.
- The detector follows FieldTrip's derivative z-scoring for jump artefacts (Oostenveld et al. 2011) with a median-absolute-deviation spread (Leys et al. 2013).
- Edge cases are handled explicitly:
  - when more than half the steps are identical (rounding, `f32` input, ADC plateaus), the median absolute deviation is zero (Rousseeuw & Croux 1993), so the spread falls back to √(π/2) × the mean absolute deviation;
  - steps within floating-point rounding of the window's magnitude are ignored, so linear drift is not a movement;
  - a non-finite sample makes the window a movement.
- Known edge: a window that sits mostly on one ADC code still scores high, for example a 0.5 Hz wave of 3–5 µV at 0.488 µV per step.
- Operating point on synthetic 256 Hz windows of 256 and 2048 samples: clean alpha (5–100 µV), beta, 1/f EEG and white EMG-like noise reach at most 5.0; 300 µV steps and spikes on 15 µV RMS EEG reach at least 16.5; 100 µV steps (median 9.5) are caught in most windows.
- **Who sees the change:** `py_classify_artifact` and `fluctara.biometrics.processing.BiometricsAnalyzer.classify_artifact`. A clean rhythm that was `Movement` is now `Clean`, or `Blink`/`Muscle` if those rules fire. No route, session or closed-loop path calls the classifier; the `/eeg/artifact_check` route uses `eeg_has_artifact`, which is unchanged.

### Added (2026-11-26 — Allocation-free `#![no_std]` real-time DSP core `fluctara-dsp-core`)

- Extracted pure real-time audio DSP primitives (oscillators, `PhaseAccumulator32`/`PhaseAccumulator64`, `StudioTonalCore`, `BinauralCore`, `IsochronicCore`, Direct Form II Transposed `Biquad`, analytical ITU-R BS.1770-5 `KWeightingFilter`/`KWeightingStereo`, Paul Kellet 3-tap coloured noise `NoiseCore`/`StudioNoiseCore`, Kasdin 1995 / Välimäki et al. 2013 `VelvetPinkCore`, `LinearParameterRamp`, `DeclickSlew`, and unified `StereoBlockProcessor::process_block`) into a new `#![no_std]`, `#![forbid(unsafe_code)]`, `#![deny(missing_docs)]` workspace crate `fluctara-dsp-core` using pure-Rust `libm` transcendentals and no `alloc` dependency (compile-time guarantee of zero heap allocation in `src`).
- Re-exported all extracted types from `fluctara-audio` with 100% existing Rust/PyO3/WASM API compatibility, routed `fluctara-closedloop` and `fluctara-wasm` directly onto `fluctara-dsp-core`, added a thread-local global-allocator counting integration test (`crates/fluctara-dsp-core/tests/zero_alloc.rs`, safe under default parallel `cargo test`), rebuilt reproducible `rustc 1.98.1` WebAssembly artefacts with provenance tracking `fluctara-dsp-core`, and refreshed per-crate Rust CycloneDX SBOMs (`tools/rust_sbom.py`, 18 workspace crates).

### Fixed (2026-11-26 — Access exports verify every delivery receipt)

- `DeliveryReceiptStore.export_owner`, which access and portability requests use through `CMP-INTEGRITY`, returned receipts as stored. Evidence graphs and claim lifecycles already replayed their HMAC chains and refused a tampered one. Each receipt's header MAC, event chain and signed head checkpoint is now replayed in the same read, and a receipt that no longer verifies raises the new `DeliveryIntegrityError` (exported from `fluctara.evidence`). The export fails instead of exporting or dropping the receipt, and the rights job records the component as `failed` with `adapter.exception`.
- `verify_integrity` and the export share one replay (`_replay`), so both apply the same checks.

### Added (2026-11-26 — Causal SSPE Kalman phase forecaster, Burg AR(p), and unit-independent phase-variance trust hold)

- Added `fluctara_signal::phase_forecaster` (`SspePhaseForecaster`, `SspeConfig`, `SspeScaleMode`, `BurgArPredictor`) implementing the Matsuda & Komaki (2017) / Wodeyar et al. (*eLife* 10:e68803, 2021) complex harmonic-oscillator Kalman filter with Joseph-stabilised covariance updates, closed-form forward lookahead prediction, projected-normal circular phase variance (exact for isotropic Gaussian covariance $P = \sigma^2 I_2$; tangential-projection approximation for anisotropic posteriors), and companion causal Burg maximum-entropy AR(p) predictor ($1 \le p \le 24$, $|k_m| < 1$), synchronised across PyO3 (`RustSspeForecaster`, `RustBurgArPredictor`) and WebAssembly (`WasmSspeForecaster`, `WasmBurgArPredictor`).
- Default narrowband SSPE uses causal 2-second running-RMS normalisation (`SspeScaleMode::AdaptiveRms`, dimensionless `process_noise_var = 1e-3`, `observation_noise_var = 2.0`) so the `ClosedLoopTrustGate` / `ControlTrustGate` `Hold` gate is strictly unit-independent across volt (`1e-5 V`) and microvolt (`50 µV`) streams while preserving opt-in `SspeScaleMode::FixedUnits` for EM-fitted physical variances. Exposed `sspe_last_variance_rad2` and zero-glue staged WASM configuration (`closedloop_worklet_configure_sspe_from_staging`) without clippy suppression attributes, and pinned Node 24 in Python CI jobs running the ESM WASM parity check.

### Fixed (2026-11-26 — Procedure codes apply only where their descriptor names the service)

- `fluctara.clinical.terminology` no longer keeps a second CPT table. It had invented `rate_usd` values (45, 75, 95, 55, 25, 40), the deleted code 97532 and two health-behaviour codes, and `applicable_cpt_codes` assigned codes by session length alone (90901 from 15 minutes, 90875 and 96158 from 30, 90876 from 45). `CPT_CODES` and `applicable_cpt_codes` are removed, also from `fluctara.clinical.__all__`.
- `fluctara.clinical.reports.ReportGenerator` now gives a report with sessions 90901 only, whatever their length: a Fluctara session is biofeedback training and the record shows nothing else. No sessions, no code.
- The reference list (`fluctara.clinicalcert.reference.PROCEDURE_CODES`) now says that 90875 and 90876 are psychophysiological therapy incorporating biofeedback *with psychotherapy*, and each code carries `also_requires` (`""` or `"psychotherapy"`). The paraphrases were checked on 2026-11-26 against the descriptors reproduced in a published payer policy (Anthem Clinical UM Guideline, <https://www.anthem.com/medpolicies/abcbs/active/gl_pw_e003054.html>); no coverage is stated.
- New `procedure_codes_naming` (lookup: the codes whose descriptor names a service) and `procedure_codes_for_record` (a record carries a code only when it also shows what the descriptor needs). `InsuranceCodeLibrary.get_applicable_codes` uses the lookup.
- `/api/v3/clinical-cert/insurance/codes` drops its own table (`biofeedback` → 90901 and 90875, `neurofeedback` → 90876), which had no source. It applies the same lookup as `/api/v1`: `biofeedback` gives 90901, 90875 and 90876, and `neurofeedback` gives none.

### Fixed (2026-11-26 — Phase-amplitude coupling uses scale-invariant Tort et al. (2010) Modulation Index and sideband-safe default gamma band)

- Replaced the amplitude-dependent Canolty MVL clamp (`min(raw_mvl * 10, 1.0)`, which saturated to `1.0` even on uncoupled `50 µV` EEG white noise) in `fluctara_protocols::pac::measure_pac`, `fluctara_engine.py_measure_pac`, `fluctara.protocols.theta_gamma.measure_pac`, and `POST /api/v1/protocols/theta-gamma/{pac,demo/pac}` with the strictly scale-invariant 18-bin Kullback–Leibler Modulation Index of Tort et al. (*J. Neurophysiol.* 104(2):1195–1210, 2010) in `[0, 1]` rounded to 6 decimals for `modulation_index` and `coupling_strength`, while retaining Canolty et al. (2006) unnormalised Mean Vector Length under `raw_mvl`. Rust and NumPy fallback match exact analytic 18-bin Tort MI ground truth across `50e-6 V`, unit, and `50 µV` scales, report `0.0` when gamma power is numerical dust or phase bins are incomplete, and keep `50 µV` white noise (`n = 2048`) well below `0.002`.
- Added optional `gamma_bandwidth` (amplitude half-width, defaulting to `theta_hz + 4.0` Hz so `gamma_hz ± theta_hz` modulation sidebands are preserved while keeping theta at `theta_hz ± bandwidth`) to `PACRequest` on `POST /api/v1/protocols/theta-gamma/pac`, refusing with HTTP 422 any explicit `gamma_bandwidth <= theta_hz`.

### Fixed (2026-11-26 — Stochastic-computing coupling refuses zero seeds, non-finite state, and silent clamping)

- Hardened `fluctara-sc` (`Bitstream`, `StochasticSCPN`, `StochasticError`), `RustStochasticSCPN`, and `StochasticSCPNBridge` against silent failure modes: xorshift64 generators now guarantee non-zero state (`NONZERO_DEFAULT_SEED` fallback in unseeded draws and explicit `StochasticError::ZeroSeed` / `ValueError` refusal in `Bitstream::from_f64_seeded`, `Bitstream::add_scaled_seeded`, `StochasticSCPN::new_seeded`, and `StochasticSCPNBridge(..., seed=...)`); `StochasticSCPN::new_seeded` and `try_step` validate `dt` (`InvalidTimeStep` on non-finite or non-positive `dt`), `phases`, `omegas` (`NonFiniteState`), off-diagonal couplings (`NonFiniteCoupling`), and dimensions (`DimensionMismatch`) before mutating state; and `try_step` / `step` explicitly rescale off-diagonal couplings with `|K_ij| > 1.0` by `coupling_scale = max_{i != j} |K_ij|` into the closed bipolar interval `[-1.0, 1.0]` and restore `coupling_scale` on decode (exposing `last_coupling_scale` and documenting that decoded coupling noise scales proportionally with `coupling_scale`). Added `Bitstream::try_from_f64` refusing values outside `[-1.0, 1.0]` and `# Panics` documentation on `StochasticSCPN::step`.

### Fixed (2026-11-25 — EVS baseline rejects artefactual windows and reports refusals)

- `EVSScorer::finalize_baseline` (`fluctara-evs/src/scorer.rs`) previously averaged every baseline window without screening, allowing a single blink or movement burst to skew the resting baseline for the entire session. Baseline windows (both half-overlapping full windows and short `>= 1 s` windows) are now screened against non-finite samples, the configured peak-to-peak amplitude threshold (`artifact_threshold_uv`, default `150 µV` via `EEGProcessor::has_artifact_above`), and an absolute single-channel excess-kurtosis gate (`> 5.0` via new `fluctara_signal::excess_kurtosis` / `EEGProcessor::has_kurtosis_artifact`, motivated by kurtosis-based EEG artefact rejection in Delorme, Sejnowski & Makeig, *NeuroImage* 34(4):1443–1449, 2007, which thresholds z-scored kurtosis across trials/components; calibrated for 8 s single-channel windows with `0/400` false rejections on synthetic 1/f + alpha resting EEG and `80–100%` detection of `80–120 µV` 250 ms blinks, while small blinks `<= 60 µV` mostly pass).
- Baselines with fewer than half clean windows (`accepted == 0` or `accepted / evaluated < 0.50`) or under one second of samples are refused, returning `None` and preserving any earlier baseline. Every finalisation records a `BaselineReport` (`evaluated_windows`, `accepted_windows`, `rejected_windows`, `accepted`, caller-safe `refusal_reason`), exposed consistently across Rust (`EVSScorer::last_baseline_report`), PyO3 (`RustEVSScorer.last_baseline_report`), Python (`EVSScorer.last_baseline_report` plus optional `artifact_threshold_uv`), REST (`POST /api/v1/evs/baseline/finalize` and `POST /api/v1/evs/baseline/stop`), and WebSocket (`/ws/evs` `baseline_finalize` and `configure`).

### Fixed (2026-11-25 — Correlation-aware crossfades and per-sample parameter smoothing)

- Added correlation-aware boundary crossfade selection (`boundary_curve`, `scenes_are_correlated`, `CORRELATED_CARRIER_TOLERANCE_HZ = 0.5`) across `fluctara.audio.ambient_headroom`, `fluctara.studio.export_timeline`, and the frontend player/headroom modules (`src/lib/crossfade.ts`, `src/lib/ambient/headroom.ts`, `src/lib/session-player.ts`). Authored `raised-cosine` boundaries retain equal-power `sin`/`cos` weights for uncorrelated scenes and switch to the C1-smooth `equal-gain` Hann pair (`0.5 * (1 ∓ cos(π·p))`, unity sum) whenever adjacent phase-continuous tonal scenes share a carrier within `0.5 Hz`, eliminating the `+2.4–3.0 dB` coherent midpoint level bump while keeping all 12 existing uncorrelated parity vectors bit-identical and adding 2 correlated parity vectors to `tests/fixtures/ambient_carrier_headroom.json`.
- Added deterministic 12 ms per-sample linear parameter smoothing (`LinearParameterRamp`, `STUDIO_PARAMETER_RAMP_SECONDS = 0.012`, `studio_parameter_ramp_frames`) across `fluctara-audio` (`StudioTonalStream`, `StudioNoiseStream`, `BinauralGenerator::generate_into_stateful_smoothed`, `IsochronicGenerator::generate_into_stateful_smoothed`), `fluctara-closedloop`, `fluctara-python` (`RustStudioTonalStream.set_frequencies_and_amplitude`, `RustStudioNoiseStream.set_amplitude`), `fluctara.studio.export_streams`, `fluctara-wasm` (`WasmAudioSynthesizer`), and shipped browser worklets (`public/tonal-worklet.js`, `public/noise-worklet.js`), eliminating step clicks and zipper noise on live retuning while preserving 0-ULP bit-exactness for constant-parameter renders.

### Fixed (2026-11-25 — The shipped WebAssembly engine is tied to the sources it compiles)

- The checked-in browser engine had gone stale once already: a change to `fluctara-audio`, which `fluctara-wasm` compiles, landed without a rebuild, so until the next rebuild the shipped `fluctara_wasm_bg.wasm` (`f901e9c5…`) no longer matched the Rust sources (the documented recipe built `38b15db3…`). Added `tools/wasm_provenance.py` and `src/fluctara/static/wasm/PROVENANCE.json`, which record the artefact digests, the toolchain that built them (rustc 1.98.1 for the engine now shipped) and a fingerprint of every Rust input of `fluctara-wasm`. `check`, run by `tests/unit/test_wasm_provenance.py`, fails when an artefact or an input changes without a rebuild or when the record is incomplete; `rebuild` runs the documented recipe in a fresh target directory and compares the bytes.

### Changed (2026-11-25 — Default SSGF analytic gradient includes spectral C7/C8 partials)

- `fluctara_ssgf::SSGFEngine::compute_gradient` now includes the exact first-order spectral partials of `C7` (Rayleigh–Schrödinger eigenvector perturbation) and `C8` (Hellmann–Feynman eigenvalue perturbation) through the normalised Laplacian for every analytic-gradient run rather than holding the spectrum frozen. Default seeded sessions (`apply_l16_weights: false`) therefore follow a new, lower-cost trajectory that descends the true gradient of the reported objective rather than replaying the earlier frozen-spectrum path.

### Added (2026-11-25 — Bounded L16 weight closure and live Vietoris-Rips topological observability)

- Added opt-in bounded L16 weight closure (`apply_l16_weights: bool`, default `false`, keeping base objective weights fixed while still using the corrected spectral analytic gradient) to `fluctara_ssgf::SSGFEngine`, `RustSSGFEngine`, `SSGFBridge`, `POST /api/v1/ssgf/init`, and `/ws/ssgf`. When enabled, L16 PI outputs `(lambda7, lambda8, lambda10)` adapt active `c7/c8/c10` weights within `[0.01, 10.0]` using first-order slewing (`0.25`) and refusal damping (`0.5` relaxation toward base weights whenever `H_rec` rises), observable via `GET /api/v1/ssgf/weights` and `/ws/ssgf` `{"action": "weights"}`. Step logs now emit `u_total_base_weights` alongside `u_total` so fixed-base objective reductions are separable from adaptive weight scaling.
- Added time-budgeted (`<= 5.0 ms` default, `subsample_max = 24` uniform strided subsampling) exact Vietoris-Rips $H_0/H_1$ persistence barcode summaries and scale-invariant persistent-entropy loop-dominance proxy `phi_e` sharing a single Z/2 persistence core in `fluctara_consciousness::vietoris_rips_summary_budgeted`, `TCBOObserver::topology_summary` (using circular `(cos θ, sin θ)` delay embedding to eliminate `2π` wrap cuts), `fluctara_engine.compute_topological_summary`, `SCPNBridge`/`CompiledKuramotoBridge`, `GET /api/v1/scpn/topology`, and `/ws/scpn` (`{"action": "topology"}` and opt-in `include_topology: true` on `step`). Truncated runs withhold H1-derived metrics as `None`/`null` instead of emitting partial zeroes, canonicalise `-0.0` to `+0.0`, and tag payloads `evidence_tier: "mathematics"` and `research_status: "contested_research"` (mathematical topological summary, not consciousness detection).

### Fixed (2026-11-25 — Closed-loop rhythms bind to named oscillator roles and artefact-gated RR baseline)

- `CompiledKuramotoProgramV1` (`fluctara-physics`), `KuramotoProtocolCompiler`, and `ReferenceCompiledKuramotoV1` now support unique per-oscillator `node_roles` metadata (`slow_oscillation`, `theta`, `gamma`, `respiratory`), emitted automatically on the 16-node neuro-autonomic connectome (`hippocampal_theta` as `theta`, `respiratory_pacer` as `respiratory`, `auditory_belt_assoc` as `gamma`) and validated across Rust and Python. Adding `node_roles` updates compiled program SHA-256 digests; programmes compiled before this change load with an empty role list and fail closed on `ThetaGammaPac` and `RsaBaroreflex` while still admitting `SwsPlas`.
- `ClosedLoopAudioEngine` (`fluctara-closedloop`) and `fluctara-wasm` now resolve `ThetaGammaPac` and `RsaBaroreflex` oscillator indices from `node_roles` rather than fixed `.get(1)` / `.get(3)` array offsets, preserving exact default 4-node behaviour while binding 16-node connectomes to their declared theta and respiratory oscillators. Switching to or rendering a mode whose required role is absent is refused with a caller-safe message (`ClosedLoopEngineError::MissingOscillatorRole` and `RouteRefusalCode::MissingOscillatorRole = 5`), slewing output smoothly to silence.
- Cardiac IBI coupling in `RsaBaroreflex` now computes deviations against a per-slot artefact-gated RR interval baseline (5-beat median warm-up, ±25% successive beat-to-beat ectopic/missed-peak gating against the preceding normal RR interval per Malik et al. 1996 / Clifford 2002 / Lipponen & Tarvainen 2019 with 5-beat sustained-shift re-seeding, keeping the 60-beat moving mean strictly as the deviation reference) instead of subtracting a hardcoded `1000 ms` constant, keeping non-60 bpm streams and large-amplitude (±35%) 0.1 Hz RSA symmetrically centred without clamp pinning while rejecting isolated and interleaved missed-peak artefacts. Rebuilt the reproducible WebAssembly binary (`fluctara_wasm_bg.wasm`) from the combined tree.

### Fixed (2026-11-25 — Photosensitivity spatial-pattern gate scans the whole frame)

- `fluctara.visualization.photosensitivity.screen` previously inspected only the single centre horizontal row (`frame[frame.shape[0] // 2, :]`), allowing vertical gratings, radial spoke/pinwheel figures, diagonal stripes, and off-centre provocative patches to pass unchecked. Added whole-frame screening (`screen_frame` and `screen_rgb_frame_spatial`, used by `screen` and `screen_cycle`) scanning every horizontal row and column together with sixteen centred diametric traverses and three centred concentric azimuthal rings (3-tap transverse median and 5-tap longitudinal binomial anti-aliasing, with nematic coherence and radial-spoke alignment preventing closed-ring double counting of parallel gratings while catching radial pinwheels). Contrast is measured absolutely per traverse (`>= 0.10` bar difference with darker bar `< 0.80`, matching 20 cd/m² below 160 cd/m² on a 200 cd/m² SDR white per ITU-R BT.1702-3 Annex 1, Guideline 1 and informative Attachment 1) so bright captions or corner markers cannot mask a grating, and `lit_fraction` reports the contrast-binarised lit-bar pixel fraction rather than mean luminance (isoluminant fields with `delta Y < 0.10` carry zero spatial luminance stripe pairs). Pending an explicit owner policy decision between single-cycle whole-frame spatial-frequency enforcement (which fails every delivered cymatic figure at some viewing distance) and a sustained-grating rule, `MINIMUM_PROVOCATIVE_CYCLES` is set to five contiguous in-band cycles (matching the `> 5`-pair broadcast trigger rather than acting as a stricter independent axis below six pairs). Pinned cross-language parity with the browser spatial-pattern guard on a shared JSON fixture (`tests/fixtures/photosensitivity_spatial_vectors.json`).

### Fixed (2026-11-25 — Every adverse-event surface takes the reported severity as given)

- Six more adverse-event routes defaulted an omitted severity to `mild` or stored any text: `/api/v1/clinicalcert/trials/{id}/adverse-event`, `/api/v1/research/participants/{id}/adverse-event`, `/api/v3/scip/adverse-events/record`, `/api/v3/clinical/adverse-events/report`, `/api/v3/clinical-cert/trials/{id}/adverse-event` and `/api/v3/research/participants/{id}/adverse-event`. All of them now take the product's reported-severity labels (`mild`, `moderate`, `severe`, `urgent_help_suggested`) with no default and answer an unknown or omitted value with 422 listing them. The stores and suites behind them (`ResearchSuite`, `ORMResearchStore`, `ORMCertificationStore`, `ClinicalTrialManager`, `ORMScipCompatStore`) refuse any other label, so nothing is recorded as a milder severity than reported.

### Fixed (2026-11-25 — The membership cache gives way to every invalidation)

- Three edges of the Polar membership cache. A cancellation for which Polar names no subscription now drops the cached answer too, instead of leaving a premium answer for up to 60 seconds. When Polar fails a read that a webhook or cancellation invalidated while it was in flight, the read no longer serves the entry it saw before the call. `SubscriptionBilling(subscription_cache_ttl_s=True)` is refused like any other invalid TTL instead of passing as one second.

### Added (2026-11-25 — Local-runtime LSL clock synchronisation, orchestrator wiring and outbound research outlets)

- `LslAdapter` (`src/fluctara/devices/neuro/lsl_adapter.py`) now polls locally at `10 ms`, periodically samples `inlet.time_correction()` (default every `5 s`, bounded by `min(0.1, stall_timeout / 4)` s), converts remote LSL timestamps into host-monotonic nanoseconds (`TimeRole.EXPERIMENT_CORRECTED`, `TimeOrigin.CORRECTED_ESTIMATE`), records `lsl_time_correction_s` and residual `lsl_clock_uncertainty_ns` in canonical `fluctara.frame.v1` frame provenance, and enforces `local_hardware_transports_enabled()` so hosted production profiles refuse local LSL streams.
- Registered `DeviceType.LSL_STREAM` (`DeviceTransport.LSL_LOCAL`, `adapter_implemented_unqualified`) in `DEVICE_CATALOG`, wired `LslAdapter` into `DeviceOrchestrator.connect()` and `POST /api/v1/devices/connect` (`lsl_stream_type`, `lsl_stream_name`) with `PUR-BIOMETRIC` gating across every LSL stream type (including `EEG`, `ExG`, `PPG`, `EDA`, `NIRS`, `Gaze` and `MoCap`), stream-loss unplugging and withdrawal cleanup, and added opt-in local-LAN `LslStimulusOutlet` publishing synchronised `FluctaraStimulus` and `FluctaraMetrics` streams (omitting raw identity fields and enforcing `PUR-BIOMETRIC` when configured with an account `owner` and consent checker).

### Added (2026-11-25 — Local-runtime multi-modal BrainFlow ingestion, adaptive polling and hardware timestamps)

- `BrainFlowAdapter` (`src/fluctara/devices/neuro/brainflow_adapter.py`) now queries BrainFlow board descriptors dynamically across default, auxiliary and ancillary presets (`eeg`, `ppg`, `eda`, `temperature`, `accel`, `gyro`, `marker` and `timestamp_channel`) for OpenBCI Cyton, Cyton+Daisy, Ganglion, Muse 2/S, Neurosity Crown, EmotiBit and `SYNTHETIC_BOARD`, adapts its poll interval (`6 ms` default inside `4–8 ms` when `sampling_rate >= 250 Hz`; configurable in `4–250 ms`), and records BrainFlow hardware `source_timestamp_ns` and measured `clock_drift_ns` extensions alongside host-monotonic receipt ticks on canonical `fluctara.frame.v1` `SignalFrame` records.
- Added `OPENBCI_CYTON_DAISY` and `OPENBCI_GANGLION` and enabled `EMOTIBIT`'s local multi-modal BrainFlow path (`adapter_implemented_unqualified`) in `DEVICE_CATALOG`; projected auxiliary modality arrays and timestamp provenance in `signal_frame_to_device_data`; enforced `PUR-BIOMETRIC` admission on every sensor frame arriving over a physical connection in `DeviceOrchestrator` (evaluated outside the orchestrator lock, regardless of channel naming or client-supplied `frame.source.simulated`), logged BrainFlow preset-query failures and counted dropped short frames (`short_frame_drops`), registered `forget_device_biometrics` and `forget_ws_device_biometrics` in `BIOMETRIC_FORGETTERS`, and added `local_hardware_transports_enabled()` so hosted production profiles (`FLUCTARA_PRODUCTION=true`) refuse local hardware adapter opens with HTTP `409` / WebSocket error.

### Added (2026-11-25 — High-sample-rate EBU loudness, per-channel/mid-side quality spectra, ultrasonic bed guard & lossless subcarrier validation)

- Extended `fluctara_audio::measure_ebu_mode`, `fluctara_audio::normalise_lufs_dbtp`, `fluctara.audio.conformance` (`true_peak_linear`, `measure_ebu_mode`), and `fluctara.audio.functional_carriers.normalise_lufs_dbtp` to all declared `audio_rate_profile` clocks (`44.1`, `48`, `88.2`, `96`, and `192 kHz`) with bilinear ITU-R BS.1770 K-weighting (`< 0.05 dB` vs analytic prototype) and rate-matched true-peak oversampling (`4x`, `2x` symmetric 12-tap half-sample FIR, and `1x` at `192 kHz`); native Rust `44.1 / 48 kHz` output is unchanged while the Python fallback now matches it.
- Upgraded `fluctara.audio.quality._spectral_observation` and Rust `fluctara_audio::quality` (`SpectralObservation`, single-FFT stereo complex-packing decomposition) to emit per-channel (`channels`), mid/side (`mid_side`), and `max_channel_high_band_fraction` spectral metrics on multi-channel PCM so out-of-phase high-frequency signals never disappear in a mono downmix, while preserving mono `fluctara.audio-quality-report.v2` soundscape passport digests and the closed `fluctara.track-analysis-report.v1` schema.
- Added an opt-in linear-phase Kaiser-windowed sinc ultrasonic low-pass guard (`apply_ultrasonic_bed_guard`, `generate_soundscape_guarded`, `mix_environmental_soundscape_guarded`, whole-render semantics) in `fluctara-audio::soundscape` keeping audible bed leakage below `-60 dB` above `17.5 kHz` across `44.1–192 kHz`, plus lossless-only (`wav`/`flac` at `48` or `96 kHz`) container validation in `fluctara.contracts.studio_export` and `fluctara.studio.export_codec` for tracks declaring control subcarriers (including audible `carrier_hz`) at or above `17.5 kHz` (refusing lossy `mp3` and `44.1 kHz` export for those projects).

### Fixed (2026-11-25 — Python loudness fallback BS.1770 high-pass numerator parity)

- Corrected the stage-2 high-pass numerator in the Python fallback of `fluctara.audio.functional_carriers.normalise_lufs_dbtp` (`use_native=False`) from normalised `[1/a0, -2/a0, 1/a0]` to ITU-R BS.1770 Table 1 `[1, -2, 1]`, matching Rust `fluctara_audio::ebu` and `fluctara.audio.conformance.measure_ebu_mode` and eliminating a `~0.04–0.05 LU` loudness offset at `44.1 / 48 kHz`.

### Fixed (2026-11-25 — Device WebSocket enforces PUR-DEVICE, PUR-BIOMETRIC, and withdrawal)

- `/ws/devices` previously permitted physical-device `connect` actions without checking `PUR-DEVICE`, left physical connections on `fluctara.ws.devices._manager` open when `POST /api/v1/privacy/consent/withdraw/PUR-DEVICE` ran, and forwarded client `SignalFrame` payloads from `ingest_frame` into the account's own closed-loop coordinator without checking `PUR-BIOMETRIC`. Physical `connect` now requires `PUR-DEVICE` (answering `privacy_choice_required` for `PUR-DEVICE` otherwise), withdrawing `PUR-DEVICE` disconnects physical connections on both the REST and WebSocket device managers (running the socket disconnect even if the REST disconnect raises), and every `ingest_frame` payload requires `PUR-BIOMETRIC` regardless of client-supplied `frame.source.simulated` (answering `privacy_choice_required` for `PUR-BIOMETRIC` without touching the coordinator, matching `/ws/closedloop`, while server-generated synthetic devices stay outside `PUR-DEVICE`).

### Fixed (2026-11-24 — Access requests reach the evidence stores; erasure states what it keeps)

- Delivery receipts (`delivery.db`), evidence graphs (`evidence-graph.db`) and claim lifecycles (`claim-lifecycle.db`) hold `owner_id` rows that no rights component exported or answered for on erasure. Their revisions are HMAC-chained per owner, so deleting one breaks the verification of the rest.
- New component `CMP-INTEGRITY` (component manifest `2026-11-24.4`): access and portability export the subject's receipts with events, pseudonymous graph exports and full claim histories, oldest first; account erasure keeps them and reports `retained` with `integrity.retained_under_ret-integrity`. The new retention profile `RET-INTEGRITY` (retention registry `2026-11-24.1`) awaits the owner's confirmation of its basis text and period, so the review date stays `owner_decision_required`. A store that was never created is not created by a rights job.

### Fixed (2026-11-25 — A Polar outage no longer stops a paying account's playback)

- Every admission, tier and listening check called Polar for the account's customer state, with a 10-second timeout, so an outage answered 503 for paying accounts on every request. `SubscriptionBilling` now reuses a Polar answer that names the account's subscription for 60 seconds (`SUBSCRIPTION_CACHE_TTL_S`); an answer that names none is not cached, so a new or renewed subscription counts at once, and it forgets an older cached one. When Polar cannot be reached after the 60 seconds, a cached subscription whose current period has not ended is still served; one whose period has ended, or whose end is missing, unreadable or without a timezone, is not, and an account without a cached subscription stays unavailable, so an outage grants nothing new. A verified Polar webhook naming the account, or a cancellation made through Fluctara (even one Polar refuses), drops the cached answer at once, and an answer that was in flight when the webhook arrived is not kept.

### Fixed (2026-11-25 — Closed-loop audio route gate refuses unmeasured latency and worklet honours ring overflow)

- `AudioRouteLatencyProfile` (`fluctara-closedloop`) now carries `latency_measured` (defaulting fail-closed to `false`) and refuses Tier-1 cortical phase-locking modes (`SwsPlas`, `ThetaGammaPac`) with `RouteRefusalCode::RouteLatencyUnmeasured` (`4`) whenever audio output latency is not positively measured and no calibrated `< 40 ms` loopback receipt is supplied; `0.1 Hz` RSA baroreflex pacing remains admissible.
- `ClosedLoopTrustGate`, `ClosedLoopAudioEngine`, `fluctara-wasm` (`closedloop_worklet_report_ring_overflow` and `WasmClosedLoopEngine::report_ring_overflow`), and Python `ControlTrustGate.report_ring_overflow` now latch `Off` on any positive SPSC ring overflow delta until an explicit operator reset, and delegate zero-delta reports to silence staleness checks at the current monotonic timestamp (never admitting on their own). Shared cross-language parity vectors (`tests/fixtures/closedloop_trust_vectors.json`) lock both Rust (`x86_64`/`wasm32`) and Python twins to the same state machine; static `fluctara_wasm` artefacts are rebuilt reproducibly with `--remap-path-prefix` (zero local host paths).

### Fixed (2026-11-25 — A partial refund is recorded instead of dead-lettered)

- `order.refunded` events whose refunded amount was smaller than the order total were refused as a conflict ("provider refund is not the immutable order total"), retried and, after five attempts, dead-lettered, so a partial refund was lost from the commerce record. Such a refund is now recorded and processed: `CommerceStore.record_partial_refund` appends `payment.partial_refund` to the order's audit chain under the provider's event ID (replays return the same view), the journal row keeps the amount, and the order, payment attempt and entitlement stay as they are, because whether a partial refund ends access has not been decided. A refund equal to the total still refunds the order and ends access; a refund of zero or above the total, or one for an order never captured, is still refused and retried.

### Fixed (2026-11-25 — Adverse-event severity is never downgraded)

- `fluctara.clinical.outcomes.AdverseEventTracker.record` recorded any unknown severity as `mild`, and its severity defaulted to `mild`. `POST /api/v1/clinicalvalidation/adverse-events/report` stored `mild` when the reporter left severity out, and the store behind it accepted any text. All three now take the product's reported-severity labels (`mild`, `moderate`, `severe`, `urgent_help_suggested`) with no default: the route answers an unknown or omitted value with 422 listing the accepted values, and the tracker and the store refuse it, so nothing is stored as a milder label. Accepted labels are stored verbatim. Stopping a participant's sessions after a severe report awaits the owner's lockout decision.

### Fixed (2026-11-25 — Clinical trial records never invent registry identifiers)

- `fluctara.clinicalcert.ClinicalTrialManager.create_trial` wrote `NCT` and eight random digits into every trial, which read as a ClinicalTrials.gov registration. It now stores a number only when the caller gives one in the registry's published format (`NCT` and eight digits), marks it unverified because nothing checks it against the registry, and refuses a malformed one.
- The suite's procedure-code table carried invented rates and payer coverage fractions, the deleted CPT code 96152, 90912 described as a 30-minute biofeedback session, and HCPCS S9470 (nutritional counselling) described as neurofeedback. The table is gone: the suite serves the reference codes without rates, and applies a code to a service only where the code's descriptor names it. Its 510(k) checklist, CE requirements and gap answer now come from the reference content with sources; the gap answer names what the caller has not reported and no longer scores readiness. An unused roadmap table with invented phase costs is removed. The reference descriptor of 90875 now reads 30 minutes, as the current code does.

### Fixed (2026-11-25 — Pseudonymisation never falls back to a fixed key in production)

- The privacy suite and the research export fell back to fixed, published keys whenever `FLUCTARA_PRIVACY_HMAC_KEY` was unset. Server start-up already refused a production process without the key, but a script or worker that built either service without loading the configuration pseudonymised with the fixed key. Both now take the key from one read site (`fluctara.config.require_privacy_hmac_key`), which in production refuses a missing key, or one shorter than 32 bytes, with an operator message naming what stopped. The fixed keys remain for development only and are named so.
- `/api/v1/privacy/anonymize` treated only names, email, birth data and IP addresses as identifiers. It now also pseudonymises or redacts device and biometric identifiers (HIPAA safe harbour (M) and (P)): `device_id`, `device_serial`, `serial_number`, `mac_address`, `biometric_id` and `audio_samples`, a raw voice recording from which a voice print can be made. The API page now lists the fields and describes the two levels as the code applies them; it used to promise a mapping table and the removal of all quasi-identifiers, which the route never did.

### Fixed (2026-11-25 — Tinnitus audio no longer plays sound aimed at the tinnitus pitch)

- The compatibility tinnitus route (`/api/v3/clinical-protocols/tinnitus`) rendered `neuromodulation` as tones at the matched tinnitus pitch and at half of it under 8 Hz amplitude modulation, and the native route (`/api/v1/protocols/tinnitus/generate`) rendered brown noise under the same name, documented as frequency-specific neuromodulation of auditory-cortex plasticity. No cited protocol stood behind either. Both routes now refuse the mode with 422 and its reason before anything is queued or charged, the renderers no longer know it, and the tinnitus catalogue (`/api/v1/protocols/info/tinnitus`) lists notched sound, residual inhibition and masking only. Sound aimed at or around the tinnitus pitch waits for an approved, cited protocol.
- The float64 time-base test that rendered those tones twelve minutes long now renders the gamma carrier and its sidebands instead, with the same bound on power between the lines.

### Fixed (2026-11-25 — Every breathing pattern the API serves has a source)

- `GET /api/v1/ans/breath-patterns` listed four patterns of its own: `standard` and `coherence` (both 5 s in, 5 s out), and `relaxing` (4.5 s in, 6.5 s out) and `vagal` (6 s in, 7 s out), which no source supported. It now lists the cited catalogue the breath pacers serve, each pattern with its ordered `phases`, `citation`, `timing_source` and `source_protocol`; `inhalation_seconds` counts both inhales of cyclic sighing.
- The guided-session scripts of `/api/v5/ai-content` spoke uncited timings (relaxation 4-4-6-2, energy 3-3, sleep 4-7-8 with a 4 s pause, stress relief 4-4-8-2). A script now breathes the cited pattern its intent is paired with, as the breath pacer recommends: relaxation coherence, focus box breathing, sleep 4-7-8, stress relief cyclic sighing. Focus used to speak 4-7-8, which is cited, but the pacer recommends box breathing for focus and 4-7-8 for sleep, so focus now follows the pacer. The segment says the phases in order ("Breathe in for 1.5 s, breathe in again for 1.5 s, breathe out for 6 s."), and the segment and the breathing guide carry the pattern's phases, citation and timing source. Energy has no cited pattern, so its scripts have no breathing segment.
- A catalogue pattern's phases must last a positive, finite time: an infinite or undefined (NaN) length is refused like a zero one.

### Fixed (2026-11-25 — A dead sensor stream stops the loop instead of freezing it)

- A BrainFlow board whose transport failed while streaming ended its polling thread with an exception and stayed `is_connected`, so the device kept its connection and its last sample, and a closed loop could keep running on stale data. The adapter now catches the transport error, marks itself disconnected, records the reason and reports the loss once. `DeviceOrchestrator` then drops the connection and its latest sample, unplugs the stream from the closed-loop coordinator (the existing hot-unplug, which zeroes bound Kuramoto slots), releases the adapter and records the loss for the owner (`lost_devices`). This holds from the stream's first poll: the connection is registered before its stream starts, so a loss reported at once still finds it. A board whose stream fails to start is released, its connection dropped, and the connect raises. Reconnecting is an explicit connect.
- The LSL adapter opens its inlet without automatic recovery, so a vanished source raises instead of leaving a silently empty inlet; that error, or a stream silent past its stall bound (2 s by default), ends the stream the same way. A stream without a positive, finite nominal sample rate is refused at connect: canonical frames need a rate, and such a stream used to end the polling thread at its first chunk. The adapter has no route yet.

### Fixed (2026-11-25 — Breathing patterns breathe out where they say they do)

- The native breath pacer (`/api/v1/protocols/breath/*`, `/ws/breath-pacer`) timed the physiological sigh as inhale 1.5 s, exhale 1.5 s and a 6 s hold on empty lungs. Cyclic sighing (Balban et al. 2023, *Cell Reports Medicine*) is a slow inhale, a second inhale that fills the lungs, then a slow, full exhale. Both pacers now serve one catalogue (`fluctara.protocols.breath_patterns`) in which a pattern is an ordered list of phases, so the sigh is inhale 1.5 s, a topping-up inhale 1.5 s and a 6 s exhale, and a pattern whose exhale should be longest cannot be built otherwise.
- Every pattern now names its source and says whether that source gives the seconds: coherence (Lehrer & Gevirtz 2014; Lin, Tai & Fan 2014), box breathing (Balban et al. 2023), 4-7-8 (Vierra, Boonla & Prasertsri 2022) and cyclic sighing. Balban et al. give cyclic sighing no seconds, so its timing is marked as the app's default pace. The `energizing` and `vagal_toning` patterns had no source for their timing and are no longer served; the compatibility recommender answers those goals with the default `coherence` pattern and says it is the default.
- The native listing, sessions and the socket's `started` message carry ordered `phases` instead of the four-value `timings`. The `/api/v2/breath-pacer` patterns keep their keys and add `phases`, `citation`, `timing_source` and `source_protocol`; the sigh is listed as Cyclic Sighing, the name its source uses, and rates are given to four decimals. The app's breathing page paces the second inhale and shows each pattern's source.

### Fixed (2026-11-24 — Notification WebSocket requires the biometric choice for body-reading keys)

- `/ws/notifications` actions `send` (`context`) and `evaluate_rules` (`metrics`) previously stored and broadcast body-reading-named metadata without checking `PUR-BIOMETRIC`, bypassing the consent gate enforced on REST `POST /api/v1/notifications/send` and `POST /api/v1/notifications/rules/evaluate`.
- Both actions now inspect keys at any depth via `nested_keys` and `is_biometric_name`, answering the shared `privacy_choice_required` (`PUR-BIOMETRIC`) error frame without storing or firing notifications when the choice is absent while keeping the socket open.
- `/ws/notifications` `evaluate_rules` also ignores JSON booleans and non-finite floats when extracting numeric metrics.

### Fixed (2026-11-25 — The evidence-store coverage gate no longer depends on threads colliding)

- The branch where an evidence frame's insert loses a race to an identical frame, and the store returns the stored frame, was reached only when the threaded idempotency test's threads happened to collide. One CI run measured 99.40% against the 99.80% gate for that reason. A new test drives the same interleaving every time through two real sessions: the second looks the key up, the first commits from the second's `before_commit` event, and the second's insert then fails on the unique key. The threaded test and the 99.80% threshold are unchanged.

### Fixed (2026-11-25 — The socket withdrawal test stays well inside the per-test time limit)

- `tests/integration/test_ws_compat_routes.py::test_biometric_actions_need_the_choice_and_withdrawal_drops_them` built a new application for each of its nine socket exchanges and for the consent withdrawal, and once exceeded the 30-second per-test limit on a CI runner. It now uses one application for all of them, with every assertion kept. On the same host, the median of six alternating runs fell from 69.1 s to 21.4 s.

### Fixed (2026-11-25 — A test run that hangs shows where it is stuck)

- A CI test job could stall without a word. The per-test limit works by an alarm signal, and when that signal cannot reach the main thread the test neither fails nor reports; one 3.13 job printed nothing for 64 minutes until its 90-minute step limit. `faulthandler_timeout = 360` now writes the stack of every thread for any test still running after 360 s. That is above every per-test limit used in CI or the preflight gates (at most 300 s) and below every job and step limit (at least 15 minutes).

### Fixed (2026-11-25 — Ops commands refuse an existing evidence artefact before they work)

- `fluctara ops phi-reseal --apply --receipt FILE` sealed the stored rows first and only then refused a receipt path that already existed, so it exited with an error, rows sealed and no receipt. The same order held for `recovery-drill`, `audio-routing-inventory`, `audio-routing-probe`, `evidence-migrate`, `evidence-rollback` and `evidence-export`. Each now refuses an existing artefact path, or a temporary file left beside it, before it does any work. The refusal at write time stays as well.
- `reseal_plaintext_rows` reports each engine once when a caller names one twice.

### Fixed (2026-11-25 — Marketplace reviews no longer hang on a shared lock stripe)

- `POST /api/v1/marketplace/plugins/{plugin_id}/reviews` held the stripe lock of the plugin and account pair while it took the stripe of the pair's review claim and then of the review. The 64 stripe locks are shared by every key and are not reentrant, so when two of those keys hashed to the same stripe, about one pair in 32, the request blocked for ever and kept the stripe, stalling every other write that hashed to it. A review now takes one stripe at a time: the claim decides the pair's review id, and one atomic write on that id creates or revises the review. A legacy duplicate of the pair that lists before the claimed review no longer gets the claimed review deleted and recreated without its helpful votes while the duplicate stays counted.
- A thread that holds a stripe lock and asks for another one now gets `NestedStripeLockError` at once, whichever stripes the two keys use, so a nested acquisition fails on its first call in tests rather than as a rare hang in production. A scan of every lock region and mutation callback in `src/fluctara` found the review route as the only nesting.

### Fixed (2026-11-25 — Therapy conversations and fNIRS records are sealed at rest)

- `TherapySuite` stored whole therapy sessions, every message included, as plaintext in `generic_store.data_json`, while the outcome rows of the same `therapy` engine were sealed; `FNIRSSuite` likewise stored devices and recording sessions in plaintext beside the sealed neurofeedback trainings of the `fnirs` engine. Both now seal with AES-GCM under `FLUCTARA_PHI_ENCRYPTION_KEY`, and in production refuse to write unsealed.
- New `fluctara ops phi-reseal` seals rows stored before a store sealed, or while no key was set: a dry run by default, `--apply` to seal, a compare-and-set per row so rows the service rewrites meanwhile keep their new value, and a value-free receipt. Every class sharing an engine name must declare the same sealing policy; a mixed engine is refused.
- The database architecture page no longer gives a fixed engine count or a UUID type for `generic_store.id` (it is an auto-incremented integer), and lists the table's actual indexes.

### Fixed (2026-11-24 — Account erasure and export reach the outcome and ARSIS side databases)

- Two SQLite files beside the main database were outside every rights component: `outcomes.db` (session outcomes recorded through `/api/v1/clinical` and read by `/api/v1/intelligence`) and `arsis_profiles.db` (the profile `/api/v1/arsis` keeps per account). On account erasure `CMP-BIOMETRIC` only reset an outcome's readings, so the row with its protocol, duration and time stayed, and the ARSIS profile stayed whole; neither appeared in the access or portability export.
- `CMP-AUXILIARY` now exports both (`clinical_session_outcome` and `arsis_profile` entries) and erases both on account erasure, with the legacy-ARSIS annotations of the subject's outcomes and the in-process ARSIS cache (component manifest `2026-11-24.3`, families `clinical_session_outcomes` and `arsis_profiles`). A store that was never created is not created by a rights job.

### Fixed (2026-11-24 — Process-memory erasers fully covered)

- The coverage gate (100% per file group) failed on main for two lines of the process-memory erasers added with `CMP-COMPAT-MEMORY`: no test erased a stored coach profile (`fluctara.api.v1.coachcompat.state.erase_user_data`), and `AIVoiceCompatService.erase_user` counted an engine twin kept under the bare account id, which no code path creates (every twin in the service's private engine is created with its profile, and the profile loop already deletes it).
- A route test now stores a coach profile, two sessions and a rating, erases them (count 4) and shows another account's profile stays; the unreachable branch is removed. What erasure removes and counts is unchanged.

### Fixed (2026-11-24 — Deep-body tests and docs state the JSON decoder's depth limit)

- The deep-payload tests expected a `422` for a depth-5000 body on every interpreter, so the Python 3.11 CI job failed: CPython 3.11's `json` decoder counts each nesting level against the recursion limit and refuses beyond about 990 levels, and FastAPI's body parser then answers a fixed `400` (`There was an error parsing the body`) before validation. Python 3.12 and later, which production runs, decode about 10000 levels. No interpreter answered `500`.
- The tests now take their depths from `tests/json_depth_support.py`: depth 100 everywhere and 5000 from 3.12 check the bounded `422` echo on every route body shape, and depths beyond the decoder (5000 on 3.11, 20000 everywhere) check the fixed `400`. A further test pins the decoder premise per interpreter. The middleware and profile-io pages state the limit.

### Fixed (2026-11-24 — Protocols IAF/PAC Rust panic and EEG input bounds)

- `POST /api/v1/protocols/iaf/from-eeg` accepted unbounded `signal` arrays and unbounded `sample_rate` values: a huge `sample_rate` (e.g. `1e20` or `1e308`) overflowed `next_power_of_two()` to `0` in `fluctara-protocols/src/iaf.rs` and panicked Rust (`PanicException: FFT size must be power of 2`, HTTP 500), while `sample_rate <= 0` crashed the NumPy fallback (`iaf._detect_iaf_python`) and `theta_gamma.measure_pac` with `ZeroDivisionError`.
- Fixed both Rust (`fluctara-protocols/src/iaf.rs` and `pac.rs`) and the NumPy fallbacks (`fluctara.protocols.iaf` and `fluctara.protocols.theta_gamma`) to guard non-positive/non-finite `sample_rate`, non-finite samples/band edges, short signals (`< 4` IAF, `< 8` PAC), and Welch segment overflow without panicking or dividing by zero, keeping exact Rust/Python parity.
- Bounded `IAFFromEEGRequest` (`signal` 1–65 536 finite strict numbers, `sample_rate` `(0, 100 000]` Hz) and `PACRequest` (`signal` 1–65 536, `sample_rate` `(0, 100 000]` Hz, `theta_hz`/`gamma_hz`/`bandwidth` `(0, 50 000]` Hz, strict numbers rejecting JSON booleans) with HTTP 422.

### Fixed (2026-11-24 — Temporal and knowledge-search numbers are strict; the match threshold is bounded)

- `POST /api/v1/temporal/predict` (`n_points`, `horizon_s`), `POST /api/v1/temporal/correlate` (`max_lag`) and `POST /api/v1/knowledge/search` (`limit`) read a JSON `true` as 1 and a numeric string as its number; they now take only JSON numbers (an integer horizon in seconds is still a number) and answer 422 otherwise.
- `GET /api/v1/temporal/templates/match/{channel}` took any `threshold`, `nan` included, and silently matched nothing; it now takes a finite threshold from 0 to 1 and answers 422 otherwise.

### Fixed (2026-11-24 — Orchestrator and notification sockets refuse bad frames instead of closing)

- `/ws/orchestrator` `telemetry` read `n` unchecked and `/ws/notifications` `list` passed `int(limit)` and any `status` to the store. A string, `null` or a non-string status raised inside the socket loop, which catches only a disconnect, so the socket closed; `n: 0` returned every kept event, and `limit: -1` read every row. Both now take an integer from 1 to 200 (the REST list bound; defaults unchanged) and a string status, and answer an error frame otherwise, keeping the socket open.
- Both sockets now answer a frame that is not a JSON object with `{"type": "error", "msg": "message must be an object"}`, as the closed-loop, devices, entrainment and SCPN sockets already did, instead of closing on `msg.get`.
- `/ws/orchestrator` `tick` with a `data` that is not an object (a list, `null`, text) failed inside the state handlers and closed the socket; it now answers `tick.data must be an object`.

### Fixed (2026-11-24 — Account erasure clears process-memory compatibility and sync stores)

- Account erasure (`DELETE /api/v1/privacy/data`, `POST /api/v1/privacy/rights/jobs`) previously cleared persistent stores and biometric forgetters but left non-biometric personal records behind in process-memory compatibility modules and `/api/v1/sync` (favourites, playlists, play history, ratings, community profiles and social links, cloud backups, collaboration messages and presence, AI chat and birth dates, push tokens, preferences, and owned compat records) until worker restart.
- Added rights component `CMP-COMPAT-MEMORY` (`CompatMemoryRightsAdapter`, component manifest `2026-11-24.2`) backed by `fluctara.privacy.compat_memory_erasure.COMPAT_MEMORY_ERASERS` covering all 42 stateful process-memory compatibility and sync stores, running immediately after `CMP-BIOMETRIC` with zero double-counting and without importing dormant modules.
- Each eraser runs under the module's lock, removes only the erased account's data (erasing rooms, channels, and sessions hosted by the erased account whole while stripping references on other accounts' items and recomputing derived counts and rating averages), and isolates failures so a failing store cannot block erasure of later loaded stores.

### Fixed (2026-11-24 — List routes bound their item count)

- 24 list routes took `limit` (or `n`) as a bare integer and handed it to their engine, which slices with it or passes it to SQL. `0` returned every item where the engine keeps the newest (`items[-0:]`), a negative value dropped items from the wrong end, and on a database-backed store `-1` read every row (SQLite reads `LIMIT -1` as no limit). They now share one bound, `fluctara.api.v1.deps.ListLimit` (1–200; the defaults are unchanged), and answer 422 naming the parameter outside it: `/api/v1/sessions`, analytics `/history`, `/insights` and `/insights/{id}`, clinical `/outcomes`, closed-loop `/history` (`n`), `/api/v2/closedloop/history/adaptations` and `/signatures`, content `/items`, `/history` and `/recommendations`, data `/outcomes` and `/reports`, expansion and immersive `/sessions`, intelligence `/recommend`, knowledge `/search` (query, and `limit` in the `POST` body), notifications, orchestrator `/telemetry` (`n`), protocolgen `/blueprints` and `/outcomes`, protocols `/sessions`, researchcollab `/activity` and voiceai `/voice/history`. The app's calls (insights 8 or 10, sessions 50) are inside the bound.

### Fixed (2026-11-24 — Cloud-sync browse keeps anonymous shares anonymous)

- `GET /api/v1/sync/browse` returned each shared protocol whole, so a protocol shared as `anonymous` (the default) named its author's account to every caller. An anonymous share is now listed with `author_id` `null`; a public share still names its author, and the share reply still gives the author their own record.
- `POST /api/v1/sync/share` answered 500 for an unknown `privacy`; it is now 422 naming the allowed values (`private`, `anonymous`, `public`).
- `limit` on `GET /api/v1/sync/browse` (1–100, default 20) and `GET /api/v1/sync/backups` (1–200, default 50) is bounded; a negative value used to drop the last item instead of being refused.
- `CloudSynchronizer.forget_account` and `fluctara.api.v1.sync.erase_user_data` drop one account's backups, shared protocols and ratings held in the process, and recompute the means its ratings were part of, for the account-erasure step that clears in-memory data.
- The cloud synchroniser's backups, shared protocols and ratings are now read and changed under one lock. Listing backups or browsing could fail with `RuntimeError: dictionary changed size during iteration` while another request added or erased records.

### Fixed (2026-11-24 — Cloud-sync protocol ratings count one per account)

- `POST /api/v1/sync/rate` (`CloudSynchronizer.rate_protocol`) blended every call into an exponential moving average with no rater, so one account could move a shared protocol's rating (and the best-rated browse order) by repeating, and any account could rate a private protocol by id. Each account now has one rating per protocol (a repeat replaces it), the protocol's `rating` is the mean of its accounts' ratings, and a private protocol is rated only by its author (404 for anyone else). A JSON boolean rating is refused with 422. `cloudcompat` already kept one rating per account.

### Fixed (2026-11-24 — Temporal analysis inputs are bounded)

- `POST /api/v1/temporal/predict` took any `n_points` and `GET /api/v1/temporal/forecast` any `days` (four points a day), and each sized the arrays and the answer, so one signed-in request could ask for billions of points and exhaust the server's memory; a negative value was a 500. `n_points` is now 1–1000, `horizon_s` at most 30 days (a horizon of `1e308` returned `null` values), and `days` 1–30.
- `POST /api/v1/temporal/correlate` answered 500 for a negative `max_lag` and paired any number of channels, each hydrated from the database. It now takes at most 16 channels and `max_lag` 0–5000 samples.
- `GET /api/v1/temporal/cycles/{channel}` took `nan` and infinite frequency bounds (`nan` ignored the bound); they are now finite, `min_freq` ≥ 0 and `max_freq` > 0.
- Outside these bounds each route answers 422.

### Fixed (2026-11-24 — Global-expansion documents take a known document type)

- `POST /api/v1/globalexp/documents` stored any `doc_type` text, and the list's `doc_type` filter matched any text, although `fluctara.globalexp.suite.DocumentType` names the categories (`dpa`, `consent`, `baa`, `privacy_notice`, `terms`). Both now take only those values; anything else, the empty string included, is 400 `Invalid document type`, as an unknown region already is. Documents stored before 2026-11-24 with another type are still listed without a filter. The v3 `/api/v3/global/documents` routes keep their own vocabulary.

### Added (2026-11-24 — Profile export and import API documentation)

- Added API reference pages for `/api/v1/profile` and `/api/v1/profiles` in `docs/manual/api/profile-io.md` and `docs/sphinx/api/profile-io.rst` (wired into `mkdocs.yml`, `docs/sphinx/index.rst`, and the `remaining-endpoints` cross-reference), documenting export/import formats, depth and decompression limits, merge/replace semantics, `PUR-PERSONALISE` / `PUR-BIOMETRIC` gates, biometric withdrawal forgetting, and account erasure.

### Fixed (2026-11-24 — The biometric erasure component rolls its shared session back on failure)

- `BiometricForgetterRightsAdapter` (`CMP-BIOMETRIC`) now rolls the job's shared database session back when a forgetter raises, before the coordinator records the retryable failure, as the ORM and generic adapters do; the later components of the erasure job then still get a working session. The `fluctara.privacy.biometric_retention` docstring now says that erasure runs the forgetters too.

### Fixed (2026-11-24 — Collaboration channel list, presence and typing read the whole workspace)

- `ORMCollabWorkspace` read only the newest 200 channels in `list_channels` (`GET /api/v1/collab/channels`) and in the shared-channel check behind `GET /api/v1/collab/presence?user_id=…`, 200 channels and 200 presences in the presence list, and 200 typing marks across all channels in `GET /api/v1/collab/channels/{id}/typing`. In a busy workspace a member's older channel vanished from their list, a peer in an older shared channel showed as offline, and typing in a quiet channel went unseen. All four now read every channel, presence or typing mark.

### Fixed (2026-11-24 — Account erasure forgets biometric readings held in process memory)

- Account erasure (`DELETE /api/v1/privacy/data`) ran the rights adapters, and none of them called the biometric forgetters of `fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`. Those ran only on `PUR-BIOMETRIC` withdrawal, so readings kept in process memory (compatibility sessions, streaming buffers, socket scorers) outlived the erased account until the process restarted. A new first component, `CMP-BIOMETRIC` (`BiometricForgetterRightsAdapter`, component manifest `2026-11-24.1`), runs every forgetter on erasure and reports how much they removed; for other operations it is not applicable.
- A rights job whose only non-failed components were ones the operation does not apply to was finalised as `partial`. It is now `failed`; `partial` needs a component that did its part.
- `docs/manual/api/privacy.md`, `docs/sphinx/api/privacy.rst` and both user-sovereignty pages describe the component and the status rule.

### Fixed (2026-11-24 — Content library compat per-account ratings and bounded play history)

- `POST /api/v3/content/play` (`fluctara.api.v1.contentcompat`) previously folded every `rating` call into the shared catalogue item's running average without tracking raters, allowing one account to shift an item's rating and recommendation order arbitrarily, and appended to `_play_history[user_id]` without bound while `GET /api/v3/content/recommendations/{user_id}` walked the entire history under `_LOCK`.
- Each account now holds one rating per catalogue item (repeats replace the account's earlier rating and recompute the mean with `math.fsum` over the immutable seed baseline), `_play_history[user_id]` retains at most `MAX_PLAY_HISTORY_PER_USER` (`200`) recent entries in a bounded `deque`, and `_played_ids[user_id]` serves recommendations in O(1) per catalogue item without forgetting earlier played items.

### Fixed (2026-11-24 — WebXR rooms are joined and left only with the caller's own session)

- `POST /api/v1/webxr/rooms/{room_id}/join` and `…/leave` took any `session_id`, while `GET …/rooms/{room_id}/state` lists the participants' session ids. Any account could therefore put another account's session in a room or take it out. Both routes now require a session the caller owns: another account's session id, like an unknown one, is the same 404 `Session not found` the session routes give, and a missing room stays 404 `Room not found`. Rooms stay shared: any account may create, list, read, join and leave them with its own session.

### Fixed (2026-11-24 — Multi-protocol biofeedback needs the biometric choice and keeps bounded sources)

- `POST /api/v2/phase14/biofeedback` received a body reading (a bare number under a caller-named source such as `hrv` or `eeg`) without the `PUR-BIOMETRIC` choice; the field scan of `fluctara.privacy.biometric_routes` could not see it. It now needs the choice (403 `privacy_choice_required` otherwise) and is listed as gated. Withdrawing the choice forgets the session's readings and the scores derived from them (`forget_session_biofeedback` in `BIOMETRIC_FORGETTERS`); the running protocol stays.
- `source` is an identifier of at most 32 characters (lower-case letter first, then lower-case letters, digits or `_`), and a session keeps at most 16 distinct sources (`MAX_BIOFEEDBACK_SOURCES`; a new one beyond that is 422). Before, any number of free-text sources were kept, and every update walked them all under the module-wide lock.
- The withdrawal list in `docs/manual/api/user-sovereignty.md` and `docs/sphinx/api/user-sovereignty.rst` now names these readings and also the `biometric_baseline` section of the stored portable profile, which `f4ba0509` added to the forgetters without listing it there.

### Fixed (2026-11-24 — Bounded iterative 422 validation error echo sanitisation)

- `fluctara.middleware.validation_errors.validation_error_response` and `json_safe` previously ran FastAPI's recursive `jsonable_encoder` and a recursive `json_safe` over echoed validation error inputs, turning any `422` carrying a deeply nested JSON value (depth 1000+, such as a ~30 KB depth-5000 object) into HTTP `500` (`RecursionError`) and crashing with `UnicodeDecodeError` (`500`) on non-UTF-8 raw byte bodies sent to JSON routes.
- Both helpers now encode error details iteratively with an explicit stack under `MAX_ECHO_DEPTH` (`16`, replacing deeper containers with `MAX_DEPTH_MARKER`), `MAX_ECHO_NODES` (`512`, replacing oversized echoed fields with `MAX_NODES_MARKER` while keeping `loc` intact), cycle detection (`CYCLE_MARKER`, preserving shared non-cyclic siblings), UTF-8 replacement decoding for raw byte buffers, and safe fallbacks for non-JSON leaf objects. Updated `docs/manual/architecture/middleware.md` and `docs/sphinx/architecture/middleware.rst`.

### Fixed (2026-11-24 — Community protocol likes and ratings count one per account)

- `POST /api/v1/community/marketplace/{id}/rate` (`ORMCommunityStore.rate_protocol`) folded every call into a persisted running average, and `…/like` added one like per call, so one account could set a shared protocol's rating or like count, and with them the `rating` and `likes` browse order. Each account now has one rating (a repeat replaces it) and one like (a repeat changes nothing), kept as owner-scoped `protocol_rating` and `protocol_like` records and folded in under the protocol's key lock. Counts stored before this change stay as the baseline. Both store methods now require the voting account.
- The v3 counterpart `POST /api/v3/community/marketplace/protocol/{id}/rate` also folded every call in; it now keeps one rating per account (likes were already one per account) and refuses a JSON boolean rating with 422.
- The like and rate rows of `docs/manual/api/community.md` and `docs/sphinx/api/community.rst`, and the v3 Community section of both remaining-endpoints pages, say so.

### Changed (2026-11-24 — Profile import stores into the caller's portable profile and returns it)

- `POST /api/v1/profile/import` and its plural alias `/api/v1/profiles/import` used to merge into a client-supplied `existing` profile (an empty one never), store nothing and return only the result. They now merge into the caller's stored portable profile (`fluctara.platform.profile_io_store`, engine `profile_io`), an empty one included, store it, and answer with the result and `profile`. The import needs an active `PUR-PERSONALISE` choice, and a document carrying `biometric_baseline` also needs `PUR-BIOMETRIC` (both import routes are listed as gated in `fluctara.privacy.biometric_routes`). `PUR-BIOMETRIC` withdrawal drops the stored baseline section (`forget_biometric_baseline` in `BIOMETRIC_FORGETTERS`), and erasure through the rights adapter removes the whole profile.
- The request now refuses `existing`, an unknown `format` and an unknown `mode` with 422 (an unknown format or mode was a 500). A document holding `NaN`, `Infinity` or a number beyond the float range, one nesting objects or arrays deeper than 32 levels (`MAX_PROFILE_DEPTH`; deeper ones passed `json.loads` and then failed the copy with a 500), or a plain document beyond 1 MiB, is refused with `success: false` and stores nothing. A merge of a document with no known section writes nothing. A non-object value imported over a dictionary section replaces it instead of failing with a 500. `POST …/export` refuses a document nested too deep or holding a non-finite number with a fixed 422 detail.
- `GET …/export` exports the caller's stored profile (it answered a fixed `{"preferences": {}}` envelope), and new `DELETE /api/v1/profile` and `DELETE /api/v1/profiles` remove it. Exporting and deleting one's own profile need no choice. `POST …/export` still exports a client-supplied document and stores nothing.
- `fluctara.platform.profile_io` gains `parse_profile_document` and `merge_profile` (a new dict, inputs unchanged). `import_profile` now merges into a given `existing` profile when it is empty too.

### Changed (2026-11-24 — Community badges are awarded and removed by an operator only)

- `POST /api/v1/community/profiles/badge` used to award any string to the caller's own profile and append it again on every call, so badges on public profiles were self-claimed and could repeat. It is now operator-only (`FLUCTARA_OPERATOR_USERS`; any other account gets 403) and takes `{"user_id", "badge"}`. `badge` is an identifier of 1–64 letters, digits, `_` or `-`, and extra fields are refused with 422. Awarding a badge the profile already holds changes nothing.
- New `DELETE /api/v1/community/profiles/badge?user_id=…&badge=…` (operator-only) removes every stored copy of a badge, matched as stored, so badges saved before this change (any text, the empty string included, possibly repeated) can be removed. Removing a badge the profile does not hold changes nothing. Badges stored before 2026-11-24 stay until an operator removes them.
- `ORMCommunityStore.award_badge` is idempotent, and `ORMCommunityStore.remove_badge` is new. The Profiles sections of `docs/manual/api/community.md` and `docs/sphinx/api/community.rst` now describe the caller-scoped routes as they are (they showed `/profiles/{user_id}` paths and a `follower_id` that the routes never took).

### Fixed (2026-11-23 — WebXR suite validation, state isolation, API schema guards and docs)

- Hardened `WebXRSuite` (`src/fluctara/webxr/suite.py`) and `/api/v1/webxr/*` (`src/fluctara/api/v1/webxr.py`): validated mutable spatial-audio fields in `update_audio_source` via `WebXRValidationError` (refusing `source_id` overwrites, unknown keys, booleans, non-finite numbers and invalid axes), returned `[]` for `list_sessions(limit<=0)`, preserved the initial `ended_at` timestamp on idempotent `end_session` calls, detached returned/stored session, room, tracking, audio and environment structures, rejected booleans and non-finite `XRMappingRequest.radius` plus blank identifiers on `SessionCreate`/`RoomCreate`/`RoomAction`, and documented all 43 previously undocumented public symbols.

### Fixed (2026-11-23 — Content library compat lock safety, filter validation, and API docs)

- Hardened `/api/v3/content/*` (`fluctara.api.v1.contentcompat`): guarded all catalogue/playlist reads and snapshots under `_LOCK` across `content_status`, `get_recommendations`, `get_content_item`, and `record_play`; rejected empty enum query filters (`?category=`, `?difficulty=`, `?format=`), non-finite `min_rating` (`nan`/`inf`), and JSON booleans on `PlayRecordRequest`; replaced caller-echoing 400 error details with fixed sentences; and added native docstrings to all 18 previously undocumented public symbols.

### Fixed (2026-11-23 — Multi-protocol entrainment score overflow, harmonics bounds, and fixed error text)

- Hardened `/api/v2/phase14/*` (`fluctara.api.v1.multiprotocolentrainmentcompat`): biofeedback score aggregation now uses overflow-safe `math.fsum` clamped to `[0.0, 1.0]`, `GET /sync/harmonics` bounds `base_freq` to finite `(0, 20000]` Hz instead of raising HTTP 500 on `nan`/`inf`/`1e308`, numeric request bodies reject JSON booleans and non-finite floats, template responses detach copied phase lists, 404/400 error details no longer echo caller input, and all 23 public API symbols carry native docstrings.

### Fixed (2026-11-23 — Objective-effectiveness session deduplication, overflow and boolean guards, locks and API docstrings)

- `POST /api/v2/effectiveness/calculate` previously appended duplicate `session_id` entries to a user's session list on re-calculation, inflating `session_count` and skewing trends in `GET /api/v2/effectiveness/statistics/{user_id}`; duplicate session IDs now update the stored score in place without duplicating history entries, and `get_user_statistics(..., limit<=0)` returns zero sessions instead of slicing `[-0:]`.
- `_mean`, `duration_minutes * 60.0` and `change_percent` in `src/fluctara/api/v1/effectiveness_compat.py` previously overflowed into non-finite `inf` / HTTP 500 on extreme finite floats; `_mean` now divides before summing with `math.fsum`, non-finite minute-to-second products return HTTP 400, non-finite `change_percent` degrades honestly to `None`, negative durations/pauses, empty-string `duration_s`/`target_duration_s`, and JSON booleans are refused (`400`/`422`), `GET /api/v2/effectiveness/session/{session_id}` returns a fixed caller-safe `"Session score not found"` 404 without echoing caller input, all state reads and singleton creation hold locks, and all 23 previously undocumented public symbols across `effectiveness_compat.py` and `effectiveness.py` now carry NumPy-style docstrings.

### Fixed (2026-11-23 — Global expansion input validation, endpoint hardening, idempotent audit timestamps and API docstrings)

- `GlobalExpansionSuite` and `/api/v1/globalexp/*` previously accepted arbitrary `region`, `tier`, `allowed_transfer_regions` and `endpoint` values (allowing host injection in generated `https://{region}.fluctara.io` URLs and non-HTTPS/whitespace endpoints) and returned HTTP 200 `[]` for unknown regions on `GET /regions/{region}/frameworks`. They now validate regions against `Region` (including empty `?region=` query filters, which now return HTTP 400 `Invalid region`), residency tiers against `ResidencyTier`, deduplicate validated `allowed_transfer_regions`, require explicit deployment endpoints to be valid `https://` URLs with a non-empty hostname, valid port, no userinfo, and no whitespace or control characters (including DEL), raise an explicit `GlobalExpansionValidationError` refusal mapped to fixed caller-safe HTTP 400 details, and return HTTP 404 on unknown regions in `GET /regions/{region}/frameworks`.
- `certify_partner` and `activate_deployment` now preserve existing `certification_date` and `deployed_at` audit timestamps on idempotent retries instead of overwriting them, defensive list copies protect `COMPLIANCE_INFO` and caller inputs, and all 52 previously undocumented public symbols across `src/fluctara/globalexp/suite.py` (29) and `src/fluctara/api/v1/globalexp.py` (23) now carry NumPy-style docstrings.

### Fixed (2026-11-23 — WebXR compatibility full-room idempotent join, boolean guards, snapshots and docs)

- `POST /api/v3/webxr/room/join` now treats an existing room participant re-joining a full room
  as idempotent (HTTP 200) instead of failing with HTTP 409 Room full, while continuing to refuse
  new callers when the room is at capacity.
- WebXR pose, hand, eye, biometric sample and room-creation models now reject JSON booleans
  across all numeric fields with HTTP 422, `POST /api/v3/webxr/session/create` returns a fixed
  `"Unknown environment"` refusal without echoing caller input, and session/room read and update
  routes return lock-consistent snapshots.
- Added docstrings to all public models and route handlers in
  `src/fluctara/api/v1/webxrcompat.py`.

### Fixed (2026-11-23 — Health-analytics compatibility boolean guards, overflow-safe means, deduplication and docs)

- `POST /api/v3/health-analytics/metrics` and `/forecasts` now refuse JSON booleans in `value`
  and `horizon_days` with 422 instead of coercing `true`/`false` to `1`/`0`.
- Risk assessment, metric trends and intervention effectiveness now compute averages with
  overflow-safe `math.fsum` scaling so extreme finite readings do not overflow intermediate
  sums to `inf`/`null`.
- `POST /api/v3/health-analytics/cohorts` and `/interventions` deduplicate `member_ids` and
  `user_ids` in insertion order so duplicate entries cannot skew cohort or effectiveness counts.
- Added docstrings to all public enums, request models and route handlers in
  `src/fluctara/api/v1/healthanalyticscompat.py`.

### Fixed (2026-11-23 — Federated compatibility finite guards, small-epsilon budget accounting, dropped-node checks and docs)

- `SubmitUpdateRequest` and `CreateExperimentRequest` on `/api/v3/federated/*` now enforce
  `allow_inf_nan=False` and reject JSON booleans across all numeric request fields, preventing
  `NaN`/`Infinity` weights or metrics from poisoning stored rounds and aggregation.
- `POST /api/v3/federated/private-stats` and `ORMFederatedCompatStore` weight/metric aggregation
  now use overflow-safe `math.fsum` scaling and Popoviciu-bounded standard deviation so extreme
  finite inputs (such as `±1e308`) return finite statistics instead of HTTP 500 or `null`.
- `ORMFederatedCompatStore.charge_and_complete_round` preserves positive `epsilon / 10` charges
  for small budgets (`epsilon < 0.0005`) instead of rounding the cost to `0.0`, and dropped
  participants can no longer be enrolled into experiments or submit updates to training rounds.
- Added docstrings to all public enums, request models and route handlers in
  `src/fluctara/api/v1/federatedcompat.py`.

### Fixed (2026-11-23 — Clinical compatibility numeric guards, lock consistency and dashboard count)

- `POST /api/v3/clinical/statistics/t-test`, `/statistics/responder-rate` and
  `/participants/enroll` now reject non-finite (`NaN`/`Infinity`) values with 422
  instead of returning `null` statistics or storing `NaN` baselines; all numeric
  fields across `/api/v3/clinical/*` also refuse JSON booleans (`true`/`false`),
  and float64 overflow/underflow in effect-size, t-test, responder-rate and
  sample-size calculators returns 422 instead of 500 or silent `null` results.
- `GET /api/v3/clinical/studies/{study_id}/analysis` and study/participant/compliance
  read routes now snapshot shared in-memory state under `_LOCK`, and
  `GET /api/v3/clinical/dashboard/overview` counts only licensed available
  instruments (`instruments_available`) rather than including the unlicensed PSQI.
- Added docstrings to all public models, enums and route handlers in
  `src/fluctara/api/v1/clinicalcompat.py`.

### Fixed (2026-11-23 — V3 marketplace discovery filtering, canonical slugs, input guards, and API docs)

- Suspended plugins are now excluded from `GET /api/v3/marketplace/plugins`, `/plugins/featured`, and
  `/plugins/trending` while remaining directly queryable by id and refused on install.
- Canonicalised and validated plugin slugs (`strip().lower()`, `^[a-z0-9][a-z0-9_-]{0,119}$` -> HTTP 400 on
  malformed slugs) across `POST /api/v3/marketplace/plugins` and `GET /api/v3/marketplace/plugins/slug/{slug}`,
  preventing case/whitespace slug collisions.
- Guarded `POST /api/v3/marketplace/plugins/{plugin_id}/install` against missing developer rows (preventing
  `KeyError` HTTP 500 on orphaned plugins) and rejected JSON booleans on `PublishPluginRequest.price` and
  `AddReviewRequest.rating` (HTTP 422).
- Documented all 35 previously undocumented public enums, schemas, and route handlers in
  `src/fluctara/api/v1/marketplacecompat.py`.

### Fixed (2026-11-23 — Predictive ORM unbounded listings, atomic mutations and NaN guards)

- Removed silent 100-row caps in `ORMPredictiveHealthStore.list_cohorts`, `list_interventions`
  (preventing status filters from dropping older active interventions) and `get_interventions`.
- Converted cohort membership (`add_to_cohort`, `remove_from_cohort`) and intervention lifecycle
  (`start_intervention`, `complete_intervention`, `cancel_intervention`) updates to atomic `_mutate`.
- Rejected boolean and non-finite (`NaN`/`±inf`) values in `record_metric`, `complete_intervention`
  (preventing silent `NaN -> 1.0` clamping), `MetricRequest.value`, and
  `EffectivenessRequest.effectiveness` (`StrictFloat | StrictInt`, `allow_inf_nan=False`, HTTP 422).

### Fixed (2026-11-23 — Chakra assessment boolean guards and cosmic query bounds)

- `POST /api/v1/chakra/assessment` now refuses boolean chakra identifiers (`{"chakra_id": true}`) and boolean or
  non-finite scores (`true`/`false`/`NaN`/`±Infinity`) with HTTP 400 instead of mapping `true` to chakra 1 (`root`)
  or coercing booleans to `1.0`/`0.0`; documented all 4 route handlers in `src/fluctara/api/v1/chakrafreq.py`.
- `GET /api/v1/cosmic/alignments` and `GET /api/v1/cosmic/fixed-stars` now enforce finite query floats
  (`allow_inf_nan=False`) and `orb` within `[0, 180]` degrees, refusing invalid values with HTTP 422.

### Fixed (2026-11-23 — Community ORM browsing, pre-filter caps, challenge membership, numeric guards, and API docs)

- `ORMCommunityStore.browse_protocols` now sorts by `downloads`, `likes`, `rating`, or `recent`/`newest`
  descending (refusing unsupported `sort_by` values with HTTP 422 on `POST /api/v1/community/marketplace/browse`)
  and scans all stored shared protocols (`limit=None`) before visibility, goal, and tag filtering rather than
  truncating at 200 rows.
- Removed premature 100/200-row pre-filter caps from `get_experts`, `get_user_library`, `list_active_sessions`,
  `list_scheduled_sessions`, `get_active_challenges`, and `get_user_challenges`.
- `ORMCommunityStore.update_progress` now requires the caller to be an enrolled challenge participant (matching
  the route's 404 contract) and refuses non-finite, boolean, or non-positive values; `ORMCommunityStore.rate_protocol`
  and `RateRequest`/`CreateChallengeRequest`/`UpdateProgressRequest` refuse non-finite and boolean values.
- `ORMCommunityStore.get_messages` now returns `[]` for `limit <= 0` without a `# type: ignore` suppression, and
  `GET /api/v1/community/sessions/{session_id}/messages` enforces `limit` in `1–200` (422 outside that range).
- Documented all 35 previously undocumented public models and route handlers in `src/fluctara/api/v1/community.py`.

### Fixed (2026-11-23 — V3 notification alert rule finite numeric guards and API documentation)

- `POST /api/v3/notifications/rules` now refuses boolean (`true`/`false`) and non-finite (`NaN`/`±Infinity`)
  condition thresholds with HTTP 400 instead of storing coerced `1.0`/`0.0` or non-finite thresholds.
- `POST /api/v3/notifications/rules/{rule_id}/evaluate` now refuses non-finite (`NaN`/`±Infinity`) and boolean
  `metric_values` with HTTP 422 (`EvaluateAlertRequest` `allow_inf_nan=False` and boolean rejection) so `neq`/`gt`
  rules cannot fire false alerts on invalid numeric readings.
- Documented all 28 previously undocumented public enums, request schemas, and route handlers in
  `src/fluctara/api/v1/notificationscompat.py`.

### Fixed (2026-11-23 — Multi-tenant DNS domain canonicalisation, validation and docs)

- Normalised and validated custom DNS domains (`strip().lower().rstrip(".")` + RFC-1123 hostname
  check) in `POST /api/v3/tenant/tenants/{tenant_id}/domains` and
  `DELETE /api/v3/tenant/tenants/{tenant_id}/domains/{domain}`, closing case/trailing-dot
  cross-tenant duplicate registration bypasses and refusing malformed hostnames with HTTP 400.
- Documented all 30 previously undocumented public enums, models and route handlers in
  `src/fluctara/api/v1/tenantcompat.py`.

### Fixed (2026-11-23 — Clinical validation pre-filter queries, exact overview counts, atomic compliance claim and docs)

- Filtered `ORMValidationStudyStore.list_studies`, `list_participants` and `list_adverse_events`
  before applying optional limits and removed silent 50/100-row truncation on
  `/api/v1/clinicalvalidation/studies`, `/studies/{study_id}/participants`,
  `/studies/{study_id}/adverse-events` and `/dashboard/overview` (now backed by exact `_count_entities`
  SQL totals).
- Made `ORMValidationStudyStore.register_compliance` claim compliance ownership atomically via
  `_store_if_absent`, closing the concurrent check-then-write clobber race on
  `POST /api/v1/clinicalvalidation/compliance/register`.
- Documented all 35 public request models and route handlers in `src/fluctara/api/v1/clinicalvalidation.py`.

### Fixed (2026-11-23 — SCIP zero-variance analytics guard, wearable validation and docs)

- Guarded `POST /api/v3/scip/analytics/compare` and `GET /api/v3/scip/analytics/effectiveness/{protocol}`
  against zero-variance score/delta sets where `scipy.stats` previously returned `NaN` p-values with
  catastrophic-cancellation warnings (or spurious `p_value: 0.0, significant: true` on identical
  non-zero deltas), now returning explicit `p_value: null` and `significant: false`.
- Validated wearable sync entries in `_aggregate_wearable` to refuse missing keys, booleans,
  non-numeric and non-finite values with HTTP 400 instead of HTTP 500.

### Fixed (2026-11-23 — i18n compat number rounding/sign and profile font-scale bounds)

- Fixed `GET /api/v3/i18n/format/number` dropping the negative sign on fractions in `(-1, 0)`
  (e.g. `-0.5` formatted as `"0.50"`), losing integer carry on `.995+` rounding (e.g. `999.999`
  formatted as `"999.00"`), and emitting `"-0.00"` for tiny negative values.
- Enforced `[0.5, 3.0]` `font_size_scale` bounds on `PATCH /api/v3/i18n/accessibility/profiles/{id}`
  to match `POST`, and added `allow_inf_nan=False` to `AccessibilityProfileRequest`.

### Fixed (2026-11-23 — Research collaboration ORM pre-filter truncation, atomicity and review notes)

- `ORMCollaborationStore` filtered queries (`list_dsas`, `list_access_requests`, `list_comments`,
  `get_thread`, `list_versions`, `get_version`, `list_sites`) now filter by study/DSA/dataset
  before applying row limits so earlier records are never hidden behind newer rows in other
  studies or datasets.
- Converted `add_member`, `activate_dsa`, `revoke_dsa`, `review_access`, `update_site_status` and
  `update_enrollment` to atomic `_mutate` updates and persisted `note` in `review_access` and
  `POST /api/v1/researchcollab/access/{request_id}/review`.

### Fixed (2026-11-23 — Clinical certification ORM integrity, atomicity and code filtering)

- `ORMCertificationStore.enroll_participant` and `report_adverse_event` now place server-owned
  identifiers (`trial_id`, `event_id`, `reported_at`) after caller payload fields so caller dicts
  cannot spoof them, record `user_id` ownership on sub-resource rows, and increment trial
  `enrollment`/`adverse_events` counters atomically via `_mutate`.
- `ORMCertificationStore.list_insurance_codes` now filters by `category` before applying `limit`,
  fixing silent 100-row pre-filter truncation on `GET /api/v1/clinicalcert/insurance/codes/{service_type}`.

### Fixed (2026-11-23 — Content library persists ratings/play counts and isolates favourite keys)

- Persisted per-user content ratings (one rating per `(content_id, user_id)`, bound to the
  authenticated caller on `POST /api/v1/content/items/{content_id}/rate` so repeats update in
  place instead of inflating `rating_count`) and play-count increments in `ORMContentLibrary` via
  `GenericStore` (`content_rating` + `content_stats`) so updates survive across requests and
  surface on catalogue reads; validated 1–5 integer ratings and non-empty `user_id` in `rate_content`.
- Replaced the underscore-concatenated favourite key (`{user_id}_{content_id}`) in
  `ORMContentLibrary.toggle_favorite` with a collision-free length-prefixed key
  (`{len(user_id)}:{user_id}:{content_id}`) and owner-scoped reads/deletes, eliminating
  cross-account collisions while preserving legacy row compatibility.
- Added optional `owner` scoping to `ORMContentLibrary.delete_playlist` and removed silent
  100-row listing caps on play history recommendations, playlists, and favourites.

### Fixed (2026-11-23 — Cross-modal master frequency readback and golden-ratio bounds)

- `GET /api/v1/crossmodal/master` previously read a non-existent `_master_frequency` attribute
  and therefore always returned `10.0` even after `POST /api/v1/crossmodal/master` or
  `POST /api/v1/crossmodal/pattern` changed it; it now reads the public `master_frequency`,
  `sync_mode`, and `master_phase` properties on `CrossModalSynchronizer`.
- `GET /api/v1/crossmodal/frequencies/golden` and `golden_ratio_set` now bound `base_hz` to
  finite `(0, 20000]` Hz and `count`/`levels` to `1..32` (HTTP 422 / `ValueError`), preventing
  `OverflowError` HTTP 500 on large `count` (e.g. `2000`) and non-JSON `NaN` responses.

### Fixed (2026-11-23 — Preset category validation, legacy fallback and modulation bounds)

- `GET /api/v1/presets/` and `POST /api/v1/presets/` now validate `category` as `PresetCategory`
  and bound `modulation_depth` to `0.0..1.0` at the Pydantic boundary (HTTP 422 instead of
  unhandled `ValueError` HTTP 500).
- `ORMPresetLibrary.create_user_preset` now validates `PresetCategory(category)` before committing
  a row to the database (preventing unreadable rows from permanently breaking a user's preset
  listing, matching `PresetLibrary`), and `_extract_category` / `_row_to_preset` gracefully fall
  back to `PresetCategory.CUSTOM` on any pre-existing legacy row with an unrecognised category.

### Fixed (2026-11-23 — Multi-tenant member pre-filter truncation, cascade delete and bounds)

- `ORMTenantStore.list_members` and `ORMTenantStore.list_tenants_visible_to` no longer truncate
  stored rows before tenant scoping (and `_effective_role` checks unbounded tenant membership so
  authorisation cannot silently miss members beyond a sibling-tenant cap). `ORMTenantStore.delete_tenant`
  now cascades deletion to the tenant's member and configuration rows, `update_tenant` and
  `update_member_role` run atomically via `_mutate` while protecting immutable identity fields,
  `POST /api/v1/tenants/{tenant_id}/usage` rejects non-finite `value` (`NaN`/`Infinity`, HTTP 422),
  and `GET /api/v1/tenants/{tenant_id}/audit` bounds `limit` to `1..500` (HTTP 422).

### Fixed (2026-11-23 — Marketplace ORM version roster, install deduplication, and rating aggregates)

- Implemented `ORMPluginStore.list_versions` and recorded the initial published version on
  `publish_plugin`, so `GET /api/v1/marketplace/plugins/{plugin_id}/versions` returns the
  plugin's chronological version roster (or 404 when the plugin does not exist) instead of `[]`.
- Enforced one active install per `(plugin_id, user_id)` under per-pair stripe locking in
  `ORMPluginStore.install_plugin`, returning 400 on repeat installs, and decremented the
  plugin's `installs` counter atomically on `uninstall_plugin` (preserving legacy random-keyed
  install row compatibility).
- Updated `ORMPluginStore.add_review` to validate 1–5 integer ratings, enforce one review per
  `(plugin_id, user_id)` (updating the caller's existing review in place rather than allowing
  repeat ballot stuffing), and atomically recompute the plugin's `rating` and `rating_count`
  aggregates across all reviews without a 500-row cap.
- Incremented `developer["plugin_count"]` on `publish_plugin`, disambiguated duplicate plugin
  slugs atomically while backfilling legacy unindexed plugin slugs so legacy entries are never
  shadowed, honoured the `sort` parameter (`installs`, `rating`, `newest`) and tag
  matching in `search_plugins`, removed silent scan caps across listings, and updated the
  marketplace API reference (manual and Sphinx) to match the live routes.

### Fixed (2026-11-23 — AdvancedAI biorhythm forecast bounds, critical-date anchoring, and owner-scoped run logs)

- Bounded `GET /api/v1/advancedai/biorhythm/forecast` `days` (`1..365`, HTTP 422 out of range) and
  `BiorhythmCalculator.forecast` (`ValueError` outside `1..365`), closing an unbounded loop and
  `date.fromordinal` HTTP 500 crash on large horizons.
- Anchored `BiorhythmCalculator.calculate` `critical_days` on `target_date` with a `date.max`
  ordinal guard instead of always reading `date.today()`.
- Added `allow_inf_nan=False` to `SessionLearnRequest`, added optional `user_id` owner provenance
  to `ORMModelStore.log_training_run` / `list_training_runs` (wired from `POST /learn/session`),
  and documented all public symbols across `advancedai/suite.py`, `advancedai/orm_models.py`, and
  `api/v1/advancedai.py`.

### Fixed (2026-11-23 — Reporting filters scan before slicing and mutations run atomically)

- Fixed `ORMReportStore.list_reports`, `list_schedules`, `list_submissions`, and
  `dashboard_metrics` to filter caller-owned records before slicing instead of applying silent row
  caps (`limit`, `100`, `200`, `10000`) ahead of `tenant_id` / `report_id` filters.
- Routed `update_report`, `toggle_schedule`, `submit`, and `update_submission_status` through
  atomic `_mutate` updates, prevented `update_report` from overwriting immutable `user_id` /
  `created_at` fields, bounded `GET /api/v1/reporting/reports` `limit` to `1..500`, and documented
  all public symbols in `orm_reports.py` and `api/v1/reporting.py`.

### Fixed (2026-11-23 — fNIRS MBLL guards, difficulty clamping, and signed deactivation heatmaps)

- Guarded `HemodynamicAnalyzer.calculate_hemodynamics` against non-positive `separation_mm`
  (previously `ZeroDivisionError`), single-element `wavelengths` (previously `IndexError`), and
  non-finite intensities (`NaN`/`±inf`); constrained `HemodynamicsRequest.separation_mm` to
  `1..200` and enabled `allow_inf_nan=False` on `FeedbackRequest` and `ActivationMapRequest`.
- Clamped `threshold_sd` in `NeurofeedbackTrainer.start_training` using the bounded `1..6`
  difficulty instead of the unclamped argument.
- Updated `BrainMapper.create_heatmap` to retain signed cortical deactivation values in
  `[-1.0, 1.0]` by dominant magnitude rather than zeroing all negative values via `max(0.0, ...)`.

### Fixed (2026-11-23 — Per-instrument, per-participant clinical study analysis)

- `ClinicalValidationSuite.analyze_study` no longer pools scores from incomparable instruments (e.g. PHQ-9
  and GAD-7) or treats repeated visits by the same participant as independent arm samples. Results are now
  grouped alphabetically under `instruments`, with one independent observation per participant per instrument
  (`method="change_from_baseline"` by default, computing `last - first` and omitting single-visit participants
  from arm statistics; `method="latest"` remains available as an explicit opt-in), reporting both
  `n_participants` and `n_assessments` per arm and running pairwise Cohen's d and t-tests only when arms have
  at least two independent participants.

### Fixed (2026-11-23 — Theta-gamma session owner isolation and CSPRNG identifiers)

- Scoped `/api/v1/theta-gamma/session/{start,state,adjust,{session_id}/end}` to the
  authenticated caller via `get_current_user_id` so foreign accounts receive an
  indistinguishable HTTP 404 (`"Session not found"`) and cannot read, adjust, or terminate
  another user's active session.
- Replaced colliding millisecond-timestamp session IDs with 96-bit CSPRNG identifiers
  (`tgc_<24 hex>`), timezone-aware UTC `started_at` timestamps, per-owner session bounds
  (`MAX_ACTIVE_SESSIONS_PER_OWNER = 8`) with HTTP 429 refusal at the global ceiling
  (`MAX_ACTIVE_SESSIONS = 1024`) so one account can never evict another user's session, and fixed
  refusal messages without echoing caller input.

### Fixed (2026-11-23 — Analytics charts bind per-request DB sessions and trends follow chronological order)

- Removed the module-global `_engine` cache in `src/fluctara/api/v1/analyticscharts.py` so every
  request to `/api/v1/analytics/charts` and `/api/v1/analytics/users/{id}/*` constructs a
  request-scoped `ORMSessionAnalytics` bound to its own SQLAlchemy session instead of reusing the
  first request's closed session.
- Fixed `ORMSessionAnalytics.get_trends` to fetch sessions unbounded and order them chronologically
  (oldest first) before comparing older vs newer halves, eliminating inverted trend directions on
  database-backed deployments, and added support for `completion`/`completion_rate` and
  `rating`/`post_rating`/`effectiveness` trend metrics.
- Rejected non-finite `current` query values on `PATCH /api/v1/analytics/goals/{goal_id}` with
  HTTP 422 (`allow_inf_nan=False`), added optional `user_id` owner scoping to
  `ORMSessionAnalytics.delete_goal`, and documented public symbols across the touched modules.

### Fixed (2026-11-23 — Reporting suite tenant-scoped dashboard metrics, validation, and docs)

- Hardened `fluctara.reporting.suite.ReportingSuite`: scoped `dashboard_metrics(tenant_id=...)` `pending_submissions` and `active_schedules` to the requested tenant instead of counting across all tenants, fixed `list_reports(limit<=0)` returning items on negative limits, validated report types, schedule frequencies, and submission statuses via `ReportingValidationError`, preserved `submitted_at` on idempotent `submit()` calls, removed the duplicate `NOT_EVALUATED_REASON` definition, defensively copied report metadata, and added native docstrings to all 22 previously undocumented public symbols.

### Fixed (2026-11-23 — Reporting compatibility tenant dashboard isolation, report/submission guards, atomic lock snapshots and API docstrings)

- `GET /api/v3/reporting/dashboard?tenant_id=...` filtered reports by `tenant_id` without filtering submissions, so submissions belonging to other tenants were counted inside the requested tenant's totals and status breakdown; submissions are now filtered to those referencing reports owned by the requested tenant.
- `POST /api/v3/reporting/reports` silently accepted unknown or empty `template_key` values with HTTP 200 and an empty check list; unknown or empty template keys are now refused with HTTP 400 (`Invalid template key`), matching `POST /api/v3/reporting/schedules`.
- `POST /api/v3/reporting/submissions` and `POST /api/v3/reporting/submissions/{submission_id}/submit` now refuse creating or submitting regulatory submissions against an expired report (HTTP 400), and `GET /api/v3/reporting/reports` / `GET /api/v3/reporting/submissions` reject empty-string status/type filters with HTTP 400 instead of silently disabling filtering.
- Validation failures in `/api/v3/reporting/*` now return fixed caller-safe sentences without echoing caller input; `run_schedule` and `create_submission` hold `_LOCK` atomically across check and insert, read/create/template routes return detached snapshots, and all 23 previously undocumented public symbols in `src/fluctara/api/v1/reportingcompat.py` now carry NumPy-style docstrings.

### Fixed (2026-11-23 — i18n profile mass-assignment hardening, contrast-check hex guard, deterministic WCAG audits and API docstrings)

- `I18nAccessibilitySuite.set_profile` previously applied any existing `AccessibilityProfile` attribute on profile updates via `hasattr`/`setattr`, allowing callers to overwrite immutable identity fields (`user_id`, `profile_id`, `updated_at`) and store invalid types; profile updates now restrict writes to an explicit mutable allowlist and validate boolean flags, `color_blind_mode`, `contrast_mode`, and positive finite `font_scale` (`<= 5.0`), mapping `I18nValidationError` to fixed caller-safe HTTP 400 responses.
- `POST /api/v1/i18n/contrast-check` previously crashed with HTTP 500 `ValueError` on 6-character non-hex colour strings (such as `#GGGGGG`); `_relative_luminance` now degrades non-hex inputs to `0.0` consistently with malformed lengths.
- `run_audit` now validates `target_level` against `WCAGLevel` (`A`/`AA`/`AAA`, refusing unknown levels with HTTP 400) and replaces process-randomised `hash()` with deterministic SHA-256 criterion hashing; `list_audits(limit<=0)` now returns `[]` instead of slicing `[-0:]`, `GET /api/v1/i18n/audits` bounds `limit` to `1..200`, and all 42 previously undocumented public symbols across `src/fluctara/i18n/suite.py` (22) and `src/fluctara/api/v1/i18n.py` (20) now carry NumPy-style docstrings.

### Fixed (2026-11-23 — Mobile platform refusal types, OAuth masking, empty platform filters, and API docs)

- Hardened `/api/v1/mobile/*` (`fluctara.mobile.suite` and `fluctara.api.v1.mobile`): replaced bare `ValueError` HTTP translation with explicit `MobileError` / `MobileValidationError` / `MobileNotFoundError` refusals carrying fixed `"Device not found"` (no echoed `device_id`), rejected empty Google Fit OAuth tokens (400) and fully masked short tokens (`< 8` chars) to `"****"`, respected explicit empty `platforms=[]` notification filters and validated platform names, validated string `device_info` fields, and added native docstrings to all 33 previously undocumented public symbols.

### Fixed (2026-11-23 — Visual pattern validation, subharmonic IEEE-754 safety and brightness guard)

- `POST /api/v1/visual/configure` now validates `pattern` against the supported `VisualPattern`
  literals (preserving lazy import of the entrainment engine) and bounds `frequency_hz` (and
  `/api/v1/visual/sync` `audio_beat_hz`) to `(0, 1000]` Hz at the Pydantic boundary (HTTP 422
  instead of an unhandled `ValueError` HTTP 500 on unknown patterns).
- `safe_subharmonic_hz` now computes exact power-of-two octave divisors using IEEE-754
  `math.frexp`/`math.ldexp`, eliminating `OverflowError` on extreme finite frequency-to-ceiling
  ratios, and `VisualEntrainmentController.configure` fails closed to `0.0` brightness on
  non-finite inputs instead of propagating `NaN`.

### Fixed (2026-11-23 — Enterprise CSPRNG telehealth room tokens and atomic session start)

- Replaced deterministic PHI-derived SHA-256 telehealth room tokens in `ORMEnterpriseSuiteStore`
  and `EnterpriseSuite` with 128-bit CSPRNG tokens (`secrets.token_hex(16)`) so room URLs cannot
  be predicted from `(provider_id, patient_id, scheduled_time)` and concurrent sessions never
  collide on the same room URL.
- Converted `ORMEnterpriseSuiteStore.start_telehealth` to atomic `_mutate` updates and documented
  all public classes, methods and route handlers across `enterprise`.

### Fixed (2026-11-23 — White-label SDK embed XSS guard, active licence enforcement and docs)

- Restricted `GenerateEmbedRequest.container_id` to safe HTML DOM identifiers (`^[A-Za-z][A-Za-z0-9_-]{0,63}$`)
  and HTML-escaped interpolated attributes in `POST /api/v3/sdk/licenses/{license_id}/embed`,
  preventing XSS/attribute injection.
- Enforced active non-expired licence checks across `/api/v3/sdk/status`, clinician/patient quota
  enforcement, `patient_portal` widget gating, and premium protocol filtering so suspended or
  expired licences no longer grant paid-tier entitlements.
- Prevented caller-supplied `outcome_data.recorded_at` from overwriting the server timestamp in
  `POST /api/v3/sdk/patients/{patient_id}/sessions/complete`.
- Encoded `api_key` and `api_secret` digest inputs as UTF-8 bytes before `hmac.compare_digest` in
  `POST /api/v3/sdk/licenses/validate` so non-ASCII credentials return `{"valid": false}` instead of
  raising `TypeError` (HTTP 500).
- Documented all 39 public enums, models and route handlers in `src/fluctara/api/v1/sdkcompat.py`.

### Security (2026-11-23 — SDK cross-tenant clinician isolation and embed HTML escaping)

- Enforced that `SDKSuite.add_patient` only binds an active clinician belonging to the target
  organisation (`clinician.org_id == org_id and clinician.active`), closing a cross-tenant
  clinician ID oracle and attachment bug on `POST /api/v1/sdk/organizations/{org_id}/patients`.
- Escaped `widget_id`, `widget_type`, and `api_key` with `html.escape(..., quote=True)` and
  URL-encoded iframe query parameters in `SDKSuite.generate_embed_code`, closing HTML attribute
  breakout injection via caller-controlled widget types.
- Generated SDK licence API keys with `secrets.token_hex(16)` instead of `uuid4`, compared API
  keys as UTF-8 bytes with `hmac.compare_digest` in `SDKSuite.validate_api_key` and
  `DeveloperPortal.validate_key`, and returned defensive shallow copies from `list_protocols` /
  `get_protocol`.

### Fixed (2026-11-23 — Data-collection GDPR erasure deletes records and revokes all active grants)

- Implemented actual owner-scoped erasure in `ORMDataCollectionStore.delete_user_data` so
  `DELETE /api/v1/data/user` removes all persisted consents, data points, outcomes, and
  self-reports owned by the caller instead of returning `{"deleted": True}` without deleting rows.
- Updated `ORMDataCollectionStore.revoke_consent_by_purpose` to revoke every active grant for
  `(user_id, purpose)` without a silent cap so repeated grants cannot keep `has_consent` true.
- Made `ORMDataCollectionStore.export_user_data` unbounded across consents, outcomes, reports,
  and data points, added optional `user_id` owner scoping to `revoke_consent` and
  `delete_data_point`, and documented all public methods.

### Fixed (2026-11-23 — Onboarding pacemaker contraindication safety and request validation)

- Added `pacemaker` to `CONTRAINDICATIONS` (and `GET /api/v1/onboarding/contraindications`) with
  `PACEMAKER_CAUTION`: declaring a cardiac pacemaker or implanted defibrillator now emits an
  absolute-contraindication warning, withholds automated preset recommendations (`""`), deduplicates
  repeated contraindication warnings, and persists `Profile.has_pacemaker = True` in
  `process_and_persist_onboarding`.
- `POST /api/v1/onboarding/process` now validates `experience` as `ExperienceLevel` and bounds
  `age` to `0..150` at the Pydantic request boundary (HTTP 422 instead of an unhandled `ValueError`
  HTTP 500 on unknown experience strings).

### Fixed (2026-11-23 — Percent-encoded query parameters in Terra, Oura, and Dexcom cloud clients)

- `TerraClient` (`get_activity`, `get_sleep`, `get_body`, `get_daily`), `OuraCloudClient`
  (`get_readiness`, `get_sleep`, `get_heart_rate`), and `DexcomClient` (`get_egvs`, `get_events`) now build
  query strings with `urllib.parse.urlencode(..., quote_via=quote)` instead of raw f-string interpolation,
  preventing parameter injection (`&`), fragment truncation (`#`), and `+` corruption in timezone-bearing ISO
  timestamps.

### Fixed (2026-11-23 — Pacemaker contraindication zeroes personalised intensity and phase outputs)

- `ResonanceProfileBuilder._apply_safety` previously returned early on `has_pacemaker=True`
  before clamping `rp.intensity` to `rp.max_intensity = 0.0`, leaving `POST /api/v1/personalization/personalize`
  and all generated `SessionPhase` segments with non-zero intensity while suppressing co-occurring
  contraindication notes; it now evaluates every contraindication flag and clamps `rp.intensity`
  to `0.0` across the profile and all phases.
- `ORMQuestionnaireManager.compute_statistics` now excludes boolean and non-finite (`NaN`/`±inf`)
  response values when averaging numeric scales.

### Fixed (2026-11-23 — Private collaboration channels admit members by invitation only)

- `POST /api/v1/collab/channels/{id}/join` added anyone who knew a channel's id, private and direct channels included,
  and no route removed a member or withdrew access; the `/api/v3/collab-msg` compatibility surface did the same for
  private channels and put the people named at creation straight into them. Owner decision 2026-11-23: a member of a
  private channel invites a user (`POST …/channels/{id}/invitations`), the invitee sees their invitations
  (`GET …/invitations`) and joins with one, which joining consumes; the inviter or the creator can revoke a pending
  invitation (`DELETE …/channels/{id}/invitations/{user}`); the creator can remove a member
  (`DELETE …/channels/{id}/members/{user}`), who then needs a new invitation; anyone else trying to join a private
  channel gets 404, as if it did not exist. A direct channel holds two people: on `/api/v1/collab` the creator
  invites the other, on `/api/v3/collab-msg` both are set when it is created; nobody is removed from it. On the
  compatibility surface the people named when a private channel is created are invited, not added. Open channels are
  unchanged. The manual's collab route table was rewritten from the router (it listed paths that do not exist).

### Fixed (2026-11-23 — HeartMath adapter omits unmeasured coherence)

- `HeartMathAdapter` no longer initialises `coherence` to a fabricated `0.0` or attaches `"coherence": 0.0`
  to heart-rate notifications when the HeartMath coherence GATT characteristic is not subscribed;
  `HeartMathAdapter.coherence` now returns `None` and heart-rate notifications emit only measured heart-rate
  data.

### Fixed (2026-11-23 — Collaboration history and search see every message of a channel)

- `GET /api/v1/collab/channels/{id}/messages` looked at the newest `limit × 5` messages of the whole workspace before
  keeping the channel's own, so a quiet channel in a busy workspace showed fewer messages than it held, or none;
  search looked at the newest 500 messages and 200 channels. Both now consider every stored message, newest first,
  and search checks each match's channel for the caller. `limit` is bounded: 1–200 for history (default 50), 1–100
  for search (default 20); outside it the request is refused with 422.

### Fixed (2026-11-23 — A study's statistics and export carry its recorded data)

- `GET /api/v1/research/studies/{id}/statistics` returned `{"statistics": {}}` and `/export` returned `{"data": []}`
  for every study, while the manual described computed statistics and a JSON or CSV export; the export also accepted
  any `format`. The statistics now count the study's participants (enrolled, withdrawn), adverse events and data
  points, and summarise each metric: count, distinct participants, mean, sample standard deviation (none for a single
  value), minimum and maximum. The in-memory research suite summarises metrics with the same function. The export
  downloads every data point of the study, oldest first, as a JSON or CSV file named after the study (columns
  `datapoint_id, study_id, participant_id, metric, value, recorded_at`); another format is refused with 422. Both
  read every stored record of the study instead of the newest 500 the data listing looks at.

### Fixed (2026-11-23 — Withings sleep summary date formatting)

- `WithingsClient.get_sleep` now formats `startdateymd` and `enddateymd` as strict UTC `YYYY-MM-DD` dates
  (accepting Unix timestamps in seconds, `date`/`datetime` values, or validated `YYYY-MM-DD` strings),
  encodes query parameters with `urllib.parse.urlencode`, and refuses booleans, malformed/non-calendar strings,
  out-of-range timestamps, and reversed date or measure windows before making HTTP requests.

### Changed (2026-11-23 — Public privacy policy and site topic pages for collective sessions)

- Updated `docs/site/privacy-policy.html` (Last updated: 23 November 2026) and the generated
  `docs/site/sessions/index.html` and `docs/site/data-and-privacy/index.html` topic pages
  (`tools/public_topic_content.py`) to describe collective listening rooms plainly: private-by-default
  EVS and self-report scopes (`none`, `aggregate`, `host`, `room`), coarse banded room summaries
  (5-point EVS, 0.5-point calm/alert, 0.1-step synchrony after ~3–4 minutes, `≥ 3` sharers,
  one-hidden protection, 30-second ticks with one skipped tick after changes, immediate withdrawal),
  writer/host-only check-in notes, host-controlled room retention (`RET-GROUP-SESSION`) with member
  seat removal via leave, rights export/erasure rules, `Preview` readiness listing for Listen together,
  and fail-closed opt-in operator research records.

### Added (2026-11-23 — Research records from collective sessions, with each participant's research grant)

- An operator tool, `tools/group_research_records.py --out <new file>`, writes research records from ended group rooms
  (owner decision 2026-11-23); no HTTP route offers them. Only participants whose `PUR-RESEARCH` grant the processing
  gate allows for export are included — and the gate refuses everyone while the research retention profile awaits the
  owner's approval. Records carry salted pseudonyms (a fresh secret salt per run), the protocol, start and end to the
  minute, the member count, the participant's own calm and alert, their score only with an allowing biometric choice,
  and a room band only where everyone it covers is in the file with that value; never a note, a name or a sharing
  choice. The file is created new, owner-readable only.

### Added (2026-11-23 — Group room history, kept until the host deletes the room)

- `GET /api/v1/sessions/group/history` lists the ended rooms the caller hosted or sits in, newest first, with the
  caller's own seat and the bands the caller may receive now (from the room's live state, so a later withdrawal, a
  leave or a post-session check-in shows) — never another member's values. Rooms are kept until their host deletes
  them (owner decision 2026-11-23): `DELETE /api/v1/sessions/group/rooms/{room_id}` or the socket `delete` (host
  only; a waiting or ended room) removes it whole with its join code and invitations and tells connected members
  `room_deleted`, after which no socket on any worker stays in the room. A member removes their own part of an ended
  room by leaving it. The privacy registry records the rule as the approved retention profile `RET-GROUP-SESSION`
  (retention registry `2026-11-23.1`); solo-session retention stays an open owner decision.

### Added (2026-11-23 — The host adapts a group room's protocol or intensity)

- The host of a running or paused room may switch the protocol or set an intensity from 0.5 to 1.5 for everyone
  (socket `adapt`, `POST /api/v1/sessions/group/rooms/{room_id}/adapt`). A new protocol restarts playback from its
  beginning after a 2–30 second lead with no paused time carried over (a paused room stays paused); an intensity
  alone keeps playback going. Every member gets `session_adapted`; `joined` and `status` carry the protocol and
  intensity for late joiners, and a room's view carries its intensity.

### Added (2026-11-23 — How together a group room is: the synchrony index)

- While a participant shares their score, each tick's last score enters a ring of their last ten ticks (shown to
  nobody else, only in their own data export; cleared at once when they choose `none`, withdraw the biometric choice
  or leave). The room's synchrony index — the mean correlation of every pair of sharers over the ticks both have, at
  least six, neither flat; only sharers in such a pair take part — is released like the average (three taking part,
  the one-hidden rule over them, a whole tick after a change) in tenths from −1 to 1: `group_sync` in `status` and
  the host's responses, `group_sync` frames when announced. It shows after about three to four minutes of shared
  scores.

### Added (2026-11-23 — The host reads a group room's responses in one place)

- `GET /api/v1/sessions/group/rooms/{room_id}/responses`, for the room's host only: every participant as shared with
  the host (score, calm, alert and check-in note where the host may see them, else `null`), the released
  `group_avg`, `group_calm` and `group_alert` under the same rules as for any member, and the room's status and
  timing. The latest values only; anyone else gets the room's not-found body.

### Fixed (2026-11-23 — An export and an erasure cover a member's seats in other hosts' group rooms)

- A group room is stored with its host, so a subject-rights export and erasure missed a participant's seat in a room
  another account hosts — display name, score and its choice, and since today calm, alert and the check-in note. The
  generic component now exports the subject's own places there (never another participant's data) and erasure
  removes the seat and invitation slot, dropping a released average that covered it; the room stays for its other
  members. Component manifest `2026-11-23.1` lists the new family.
- A host's export held each room it hosts as stored, so it carried every other member's score, calm, alert and note
  and their sharing choices regardless of what they shared, and the room's internal release state. A hosted room is
  now exported as the host's own view of it: another member's values only where shared with the host.

### Fixed (2026-11-23 — Joining a group room touches an invitation only when there is one)

- Taking a seat deleted the joiner's invitation row after the room's locked step even when the joiner was never
  invited. That extra unlocked query raced other joins on a shared database connection (the concurrent-join test
  failed about one run in ten, once with a crash of the database driver). The row is now deleted only for an
  account the room listed as invited — exactly when the row exists.

### Added (2026-11-23 — Say how you feel in a group room, and check in after it)

- A group room participant may report `calm` and `alert` (whole numbers 1–5) during the session over `/ws/group`
  (`feeling`) and check in while the room runs, is paused or after it ended
  (`POST /api/v1/sessions/group/rooms/{room_id}/checkin`, with a note of at most 280 characters). Self-report has its
  own sharing choice, `self_report_share` (`none` by default; `POST …/rooms/{room_id}/self-report-share` or the
  socket action), needs no biometric choice and is left alone when that choice is withdrawn. Calm and alert reach whom
  the choice says; the note reaches only its writer and at most the host. Their room averages are released like the
  score's — from three sharers, once a 30-second tick, a whole tick after any change — in 0.5-point bands
  (`group_calm`, `group_alert` in `status`; `feeling_update` / `group_feeling` frames). Only a calm or alert just
  reported can announce its band, and a check-in with only a note tells no socket that it was written.

### Changed (2026-11-23 — A group room's average is released in bands, once a tick)

- The shared EVS average of a group room is never exact any more: it is released at most once per 30-second tick of
  the server clock, rounded to 5 points, and after any change in who shares (or with whom) one whole tick passes
  before the new set's first band. A band that covered a score no longer shared — its owner left, chose `none` or
  withdrew the biometric choice — is dropped at once. It is still given only from three sharers and withheld from a
  viewer for whom exactly one sharer is hidden, now checked both among those sharing now and in the set the band was
  released over. Every surface shows the band (`evs_update`, `group_update`, `status`, `session_ended`,
  `GET …/rooms/{room_id}/evs`), and a read releases a band that is due. The other members get `group_update` only
  when a sharer's score meets a band the room was not told of yet — whoever released it: a read, a share change or a
  private member's score, which itself never announces — no longer after every score.
- A room score must be a number from 0 to 100; anything else (a boolean, NaN, an infinity, text, out of range) is
  refused with `evs_score must be a number from 0 to 100` and stores nothing. The socket page's examples use the
  0–100 scale, and the friends-room row of the socket reference no longer holds the `evs_update` example.

### Added (2026-11-22 — Invite friends into a group room, and find friends' rooms)

- A group room is now `invite` (default) or `friends`. The host invites a friend — the friendship both accounts asked
  for in `/api/v1/gamification/friends` — with `POST /api/v1/sessions/group/rooms/{room_id}/invite`; the invited
  account lists its open invitations under `GET …/rooms/invitations`. A `friends` room is also listed to the host's
  friends under `GET …/rooms/friends`. Listings never show a join code or a roster. A room id alone no longer admits
  anyone: joining by id (`join` with `room_id`, `POST …/rooms/{room_id}/join`) takes only members, invited current
  friends of the host and, for a `friends` room, any current friend of the host; everyone else joins with the room's
  code. A room takes at most as many invitations as seats; none into an ended room and none for a friend already
  seated; taking the seat uses the invitation up at once. Ending the friendship takes back the invitations between
  the two at once and the way in by id; whoever is already in the room stays. A member whose socket dropped attaches
  again by id and gets `joined` with the room's status and timing; `POST …/rooms/{room_id}/join` answers
  `{"joined": true}` for a member already seated.

### Added (2026-11-22 — Group rooms start in step on the server clock)

- The host's start (`/ws/group` `start`, `POST /api/v1/sessions/group/rooms/{room_id}/start`) now takes `lead_seconds`
  (2 to 30, default 5) and fixes the moment playback begins that far ahead. `session_started`, `joined`, `status` and
  the pause frames carry `server_ms`, `starts_at_ms`, `countdown_ms`, `position_ms` and `paused_ms`, so every member's
  client can begin at the same instant and a late joiner at the current position; a new `ping` answers `pong` with
  the server clock for estimating the offset. The REST start answers with the same timing and is announced to the
  connected sockets (before, a REST start told no socket).

### Removed (2026-11-22 — The duplicate multi-person room API `/api/v2/multiperson`)

- The eleven `/api/v2/multiperson/*` routes are retired; they answer 404 and are recorded with their exact contract as
  a retired compatibility family (archive commit `b9e4d654`). Their work moved to the group rooms of
  `/api/v1/sessions/group` and `/ws/group`: create → `POST …/rooms` or `create`; join by code →
  `POST …/rooms/join` or `join` with `code`; leave → `POST …/rooms/{room_id}/leave` or `leave`; start, pause, end →
  the host's `…/start`, `…/pause`, `…/resume`, `…/end`; room read → `GET …/rooms/{room_id}`; per-member readings and
  their average ("coherence") → the EVS score each participant shares only as they choose, with `GET …/evs`. The
  operator `GET /status` and the sync modes have no successor. No app called these routes. Readings such rooms stored
  are still cleared when `PUR-BIOMETRIC` is withdrawn (`fluctara.privacy.retired_multiperson`).

### Added (2026-11-22 — Group rooms get a join code, and the host can pause and resume)

- Every group room now has a six-character join code from an alphabet without look-alike characters, shown to its
  host only (`room_created`, the host's REST room views). Others join with it in any letter case — `/ws/group`
  `join` with `code`, or `POST /api/v1/sessions/group/rooms/join` — and unknown, ended and full codes answer alike;
  ten failed codes in ten minutes lock an account out of joining by code until the window moves on (socket error,
  REST 429). The host may pause a running room and resume it (`pause` / `resume`, `POST …/rooms/{room_id}/pause` and
  `/resume`); every member is told, with the session position, which leaves out the paused time and which `status`
  now reports.

### Changed (2026-11-22 — Only the host ends a group room; participants leave; rooms hold 2 to 10)

- Any member could end a group room for everyone (`/ws/group` `end`, `POST /api/v1/sessions/group/rooms/{room_id}/end`).
  Ending is now the host's alone; a participant leaves with the new `leave` socket action or
  `POST …/rooms/{room_id}/leave`, giving up the seat with its score and sharing choice, and the others are told. A host
  who leaves ends the room for everyone (`session_ended` with `reason: "host_left"`); a dropped socket does not. Rooms
  hold 2 to 10 participants on the socket and over REST alike (REST allowed up to 100). Ending and leaving over REST
  now reach the connected sockets too.

### Changed (2026-11-22 — In a group room a participant's EVS score goes only where they share it)

- With the biometric choice given, `/ws/group` sent each participant's EVS score (computed from EEG) with their
  account id to every member, showed it in every roster, and gave a group average from a single score. Now each
  participant chooses whom their own score goes to — `none` (default), `aggregate`, `host` or `room` — with the new
  `share` socket action or `POST /api/v1/sessions/group/rooms/{room_id}/share`; anything but `none` needs the
  biometric choice. Scores, rosters (`status`, the REST room read) and the average follow that choice; the average
  exists from three sharing participants and is withheld from a viewer who could subtract it down to one hidden
  score. Other members receive a `group_update` with the average instead of the score. Scores no longer cross the
  Redis backplane: other workers get a score-free signal and read the room themselves. Withdrawing the choice also
  resets the sharing choice to `none`.

### Changed (2026-11-22 — A protocol shared with friends reaches the creator's friends)

- A community marketplace share with `visibility: "friends"` was the creator's alone, because no friends relation
  was tied to it. It is now also listed, readable, downloadable, likeable and rateable for the accounts that are the
  creator's friends in `/api/v1/gamification/friends` — the friendship both accounts asked for — checked at every
  request, so ending the friendship ends access (a copy already downloaded stays). Following an account does not make
  it a friend. The compatibility `/api/v3/community` surface keeps treating `friends` as private. The API manual's
  share row named a `creator_id` field and an `unlisted` visibility that do not exist; it now lists the four
  visibilities and who sees each.

### Fixed (2026-11-22 — Group rooms take a participant's EVS score only with the biometric choice)

- The `/ws/group` socket stored each participant's EVS score — computed from EEG — in the room and broadcast it with
  their account id to every member, without the explicit `PUR-BIOMETRIC` choice that the other routes taking body
  readings require. An `evs_update` without the choice is now answered with the `privacy_choice_required` error and
  nothing is stored or sent; withdrawing the choice clears the account's score in every group room (membership and
  display name stay), as `/api/v2/multiperson` already did for its readings.

### Fixed (2026-11-22 — The research export leaves out participants whose consent is withdrawn)

- `POST /api/v2/research-export/export` recorded consent per participant and study (`/consent/record`,
  `/consent/withdraw`) but never consulted it, so a participant who had withdrawn was exported like any other. Records
  naming a participant (by `participant_id`, `user_id` or `subject_id`) whose consent is withdrawn are now withheld
  before de-identification: withdrawn from `study_id` when the export names one, from any study when it does not (or
  names a blank one), since the records do not say which study they belong to; a participant key is read in any letter
  case, as de-identification reads it, and a withdrawal recorded without a study covers every study. The response header `X-Fluctara-Export-Withheld` gives the number
  of records withheld and the audit entry lists the participants; recording the participant's consent again lets the
  records through.

### Fixed (2026-11-22 — A protocol shared as private is no longer listed to everyone)

- The community marketplace (`/api/v1/community/marketplace/*` and the compatibility `/api/v3/community/marketplace/*`)
  stored the visibility a protocol was shared with and then ignored it: browse listed every account's shares and any
  signed-in account could read, download, like or rate a private one, with its creator's account id. Now public and
  community shares are open to every signed-in account and private and friends shares to their creator only (no
  friends relation is defined yet); any other request is answered as not found and changes nothing. On the
  compatibility surface, which has no friends visibility, an unknown visibility now means private instead of community.

### Fixed (2026-11-22 — Onboarding cautions a declared pregnancy)

- `POST /api/v1/onboarding/process` lists `pregnant` among its contraindications but raised a caution only for
  epilepsy, a heart condition and psychiatric medication, so a user who declared a pregnancy was told nothing. It now
  adds "Limited safety data in pregnancy; consult provider before using entrainment", in line with the research
  parameters and clinical protocols, which treat pregnancy as precautionary. The recommended preset is unchanged.

### Fixed (2026-11-22 — BIDS sidecars spell the product name correctly)

- The custom keys of a BIDS `*_eeg.json` sidecar (`BIDSMetadata.to_json`, also written by the research export's BIDS
  format) were spelled `FluctuaraProtocolID`, `FluctuaraProtocolName`, `FluctuaraEVSGrade` and `FluctuaraEVSAvg`; they
  are now `FluctaraProtocolID`, `FluctaraProtocolName`, `FluctaraEVSGrade` and `FluctaraEVSAvg`. A reader of earlier
  exports finds the old spelling there.

### Fixed (2026-11-22 — A portable profile import can no longer expand into the server's memory)

- `POST /api/v1/profile/import` and `POST /api/v1/profiles/import` with `format: portable` ran `gzip.decompress` on
  the caller's base64 without a bound: within the 1 MiB request limit a signed-in caller could send a document that
  inflates to about 800 MB, decoded and parsed again after that. The document now inflates to at most 1 MiB, the same
  limit as a plain JSON import; beyond it, for a gzip stream cut short, or with bytes after the stream, the import
  answers `success: false` with the reason and nothing is expanded further.

### Fixed (2026-11-22 — The research export answers with its archive and keeps no copy on the server)

- `POST /api/v2/research-export/export` wrote each export (data, data dictionary, zip) under
  `<system temp>/fluctara_research_export/exports/`, one directory shared by every account's service, answered with the
  server paths and never served or removed the files — so the data, identifiers included at de-identification level
  `none`, stayed on the server while the caller never received it. The route now answers with the zip archive itself
  (`application/zip`, named in `Content-Disposition`; `X-Fluctara-Export-Format` and `X-Fluctara-Export-Records`
  carry the format and record count). The export is built in a directory made for the call and removed before the
  answer, also when writing fails; `compress: false` still returns a zip, with the members stored uncompressed. The
  JSON body with `files`, `directory`, `zip_file` and `data_dictionary` paths is gone. Directories left by earlier
  versions under the old path are not touched by this change. The documented Python unit test count is now 8,200+.
- **Security:** the keys of the export's `data` named its CSV files unchecked, so a key such as `../../x` or an
  absolute path wrote a `.csv` file outside the export directory wherever the service could write (also in the
  releases before this one, whose export directory was the shared temp one). A key must now be one of the record
  kinds (`audio_params`, `biometrics`, `eeg`, `effectiveness`, `questionnaires`, `sessions`), else the request is a
  400 that writes nothing; every file written or archived is also checked to resolve inside the export directory.

### Changed (2026-11-22 — Documented test counts refreshed)

- `tools/repo_metrics.py --write`: the Rust test count is now 860+ (two PID controller tests crossed the boundary)
  and the Python test count 15,000+ in README, ARCHITECTURE, PIPELINE, VALIDATION and the architecture overview, so
  `repo_metrics.py --check` and its unit test pass again.

### Fixed (2026-11-22 — Bluetooth heart-rate packets with an energy field no longer add a false beat interval)

- `WearableAdapter.parse_hr_notification` (BLE Heart Rate Measurement, 0x2A37) ignored flag bit 3, so in a packet
  that carries the 2-byte Energy Expended field the energy value was read as the first R-R interval and every real
  interval followed it. The Polar, Oura, Whoop, generic BLE heart-rate, Lief and HeartMath adapters deliver through
  it, so their HRV series gained a bogus beat whenever a strap sent energy. The field is now skipped; the web app's
  parser already did.

### Fixed (2026-11-22 — The gamma session preview is synthesised at the session's frequency)

- `POST /api/v2/gamma/session/start` with a custom `frequency_hz` started the session at that frequency but
  synthesised its 10 s `preview` at 40 Hz, because `ClinicalProtocolGenerator.generate_gamma` never read
  `GammaConfig.frequency`. The generator now modulates at the configured frequency (40 Hz by default) on the native
  and NumPy paths, names it as `frequency_hz` in its result, and refuses a frequency that is not finite and positive
  with `ValueError`. A custom `frequency_hz` of zero or below is now a 400 at `/safety-check` and `/session/start`;
  above 45 Hz it is still accepted with the existing warning. A JSON boolean on `frequency_hz`,
  `carrier_frequency`, `modulation_depth` or `duration_min` is now a 400 "must be numeric" instead of counting as
  1 or 0.

### Fixed (2026-11-22 — The native PID controller no longer panics on a negative integral gain or a bad range)

- `ClosedLoopController.pid_controller` (`RustPidController`) with a negative `ki` crashed on its first `update`
  (the integral bound came out negative and the native clamp panicked); the bound now uses `|ki|`, so a
  reverse-acting controller runs and its integral term stays within the output span. An output range with
  `output_min > output_max` or a NaN bound is refused with `ValueError` when the controller is built instead of
  crashing later; infinite bounds remain allowed, and where the integral bound is undefined (equal infinite bounds, or
  an infinite `ki` over an infinite span) the integral is left unclamped instead of crashing.

### Fixed (2026-11-22 — Chronotype post-lunch dip classification is now reachable)

- `fluctara.protocols.chronotype._determine_phase` now evaluates the `POST_LUNCH_DIP` window
  (`4 < hours_awake < 7` and `alertness < 0.5`) before the broader `hours_awake < 8`
  `WAKE_MAINTENANCE` check, so `estimate_state` and circadian state endpoints can classify
  midday alertness dips as `post_lunch_dip` instead of shadowing them under `wake_maintenance`.

### Changed (2026-11-22 — CI jobs pin their runner image)

- The 18 CI jobs that ran on `ubuntu-latest` run on `ubuntu-26.04`, the image `ubuntu-latest` resolves to today
  (20261116.202.1), so a later move of `ubuntu-latest` cannot change them silently; the six jobs pinned to
  `ubuntu-24.04` (FFmpeg and the compiled engine) stay there. `.github/actionlint.yaml` lists the label, which
  Actionlint 1.7.12 does not know yet.

### Security (2026-11-22 — A secret scan that runs while the repository is private)

- A `secret-scan` CI job scans the whole history with gitleaks v8.30.1 (installed from a pinned revision) on every
  push, with `.gitleaks.toml` (the default rules; only the generic high-entropy heuristic is muted under `tests/`) and
  a reviewed `.gitleaksignore` of five findings that are not secrets, and `tools/secret_scan_negative_control.sh`
  proves on each run that planted tokens inside and outside `tests/` and a planted key under `src/` still fail it.
  The tracked pre-commit hook scans each staged change with the same rules. Hosted secret scanning runs only while the
  repository is public.

### Fixed (2026-11-22 — Sessions WebSocket handles malformed and non-object frames)

- `/ws/sessions` now answers malformed JSON, binary frames, and non-object JSON payloads with
  `{"type": "error", "msg": "message must be a JSON object"}` instead of terminating the handler with an unhandled
  exception, and always removes the socket from the subscriber list on exit.

### Security (2026-11-22 — The signal reading routes need the biometric choice)

- `POST /api/v1/biometrics/hrv/add`, `/eeg/band_powers`, `/eeg/peak_frequency`, `/eeg/artifact_check` and `/coherence`,
  `POST /api/v1/evs/sample`, `/samples` and `/baseline/sample`, and `POST /api/v1/protocols/theta-gamma/pac` answer 403
  `privacy_choice_required` without `PUR-BIOMETRIC`; the closed loop's own `ingest` with data or a frame answers the
  socket refusal frame and takes nothing in. The PAC route now needs a signed-in caller and takes at most 65 536
  samples. The demonstrations stay open without a choice. Only `/api/v1/scpn/compile`, whose inputs are typed calibration
  numbers, and the two research validators remain pending in the biometric route inventory.

### Security (2026-11-22 — Plain-identifier placeholder substitution in localization)

- `POST /api/v3/localization/translate` and `GET /api/v3/localization/accessibility/aria/{element}` now substitute only
  plain `{identifier}` placeholders instead of calling Python `str.format`, blocking format-string attribute traversal,
  width-specifier memory amplification, and HTTP 500 errors on unclosed braces.

### Added (2026-11-22 — A closed-loop demonstration that takes no reading)

- `/ws/closedloop` accepts `start` with `demo: true`: the connection then drives a separate demonstration loop of the
  account, fed by `demo_ingest {coherence, step}` steps whose R-R interval and EEG frame the server makes; `ingest` is
  refused in that mode and `demo_ingest` outside it. The account's own loop, its history and its sensors are not
  touched, so the app's simulated source no longer sends synthetic values through the reading path. The documented
  integration test count follows (6,600+).

### Changed (2026-11-22 — The ledger records the app's theta–gamma demonstration)

- The API surface ledger's copy of the app consumption snapshot is the app's current one (`e98b7ae8`): the theta–gamma
  page calls `POST /api/v1/protocols/theta-gamma/demo/pac` instead of the reading route (still 299 requests). The
  recorded source commit and the documented workflows follow.

### Fixed (2026-11-22 — Delivery routes return 422 on invalid or unknown channels)

- `POST /api/v1/delivery/receipts` now validates each entry of `expected_channel_ids` against the contract identifier
  pattern and rejects duplicate channel IDs with HTTP 422 instead of raising an unhandled validation error (500).
- `POST /api/v1/delivery/receipts/{receipt_id}/events` now translates an event targeting a channel absent from the
  receipt header into HTTP 422 instead of returning HTTP 500.

### Added (2026-11-22 — A theta–gamma demonstration that takes no reading)

- `POST /api/v1/protocols/theta-gamma/demo/pac` makes a synthetic theta–gamma signal on the server from `theta_hz`,
  `gamma_hz` and `coupling` and measures it with the estimator of `/theta-gamma/pac`. It needs a signed-in caller but
  no biometric choice and refuses any other field, so the app's theta–gamma page no longer sends a synthetic signal
  through the route for real readings. The generator (`coupled_theta_gamma`) reproduces the app's former formula.

### Changed (2026-11-22 — The ledger records the app's EVS demonstration)

- The API surface ledger's copy of the app consumption snapshot is the app's current one (`e9eaf78f`): the EVS
  dashboard calls the three demonstration routes and no longer the eight routes of the account's own scorer it fed with
  synthetic voltages (299 requests). The recorded source commit and the documented count follow.

### Added (2026-11-22 — An EVS demonstration that takes no reading)

- `POST /api/v1/evs/demo/start`, `/demo/step` and `/demo/stop` run a demonstration session on a scorer of the caller's
  own, apart from the account's scorer: the server makes the synthetic resting baseline and each second of EEG from
  generator settings (`target_hz`, `actual_hz`, `step`). They need no biometric choice and refuse any other field, so
  the app's EVS dashboard no longer sends synthetic voltages through the routes for real readings. The EVS theory
  pages no longer say that one scorer serves the whole process (it has been one per account).

### Changed (2026-11-22 — The ledger records the app's demonstration lab)

- The API surface ledger's copy of the app consumption snapshot is the app's current one (`6a3a2015`): the simulation
  lab calls `POST /api/v1/biometrics/demo/step` and no longer the six routes for real readings it used for synthetic
  values (304 requests). The recorded source commit and the documented count follow.

### Security (2026-11-22 — Password reset rotates the account session epoch)

- `UserStore.update_password` now increments `users.security_epoch` inside the same `BEGIN IMMEDIATE` transaction as the
  password hash and passkey epoch rotation, so confirming a password reset immediately invalidates pre-reset access
  tokens and pending `fluctara_mfa` login challenges rather than waiting for their TTLs to expire.

### Added (2026-11-22 — A demonstration lab that takes no reading)

- `POST /api/v1/biometrics/demo/step` makes a synthetic R-R interval and EEG window on the server from generator settings
  (`coherence`, `step`, `brain_hz`, `restart`) and analyses them in a demonstration buffer of the caller's own, apart
  from the HRV buffer. It needs no biometric choice and refuses any other field, so the app's simulation lab no longer
  sends synthetic values through the routes for real readings. The generators (`fluctara.biometrics.demo_signals`)
  reproduce the app's former browser formulas.

### Changed (2026-11-22 — Coverage floors follow the measured totals)

- The combined coverage gate rises from 98.30 % to 99.29 %, the total run 45002551128 measured at 6f22ae3f (pyproject,
  the coverage-evidence workflow, preflight and the documents that state it), and the `scpn/bridge.py` gate from
  97.52 % to 98.41 %. The two integration-runtime gates measured exactly their floors (99.80 % and 99.70 %) and stay.

### Fixed (2026-11-22 — The resonance test and ARSIS context follow the biometric choice)

- `POST /api/v2/breath-pacer/resonance/test/{test_id}/hrv` scored heart beats without the biometric choice (it only kept
  them with it); it now answers 403 `privacy_choice_required` without `PUR-BIOMETRIC`.
- `POST /api/v1/arsis/recommendations` and `/api/v2/arsis/recommendations` took HRV, heart rate and the other context
  values without the choice; a context that supplies any value now needs `PUR-BIOMETRIC`, and a recommendation without
  context, or with only empty fields, needs none. (The predictor alias already checked any context it was sent.)

### Fixed (2026-11-21 — Kept free-form keys that name body readings follow the biometric choice)

- `POST /api/v1/notifications/send` keeps its `context` as the notification's metadata, and the v3 routes
  `POST /api/v3/notifications/send`, `/send-template` and `/rules/{rule_id}/evaluate` keep metadata, template
  variables and metric values. A key named like a body reading, at any depth of objects and lists, now needs
  `PUR-BIOMETRIC`, and withdrawing the choice deletes such notifications. A fired v3 alert now keeps its metric values
  in its metadata as well as in its text, so the withdrawal finds it.
- `POST /api/v2/phase14/adaptive/record-session` refuses with 422 an extra parameter (at any depth) or a modality
  score named like a body reading: parameters are settings and modality scores rate modalities.

### Added (2026-11-21 — Tonal renders name their carrier and delivered level)

- `POST /api/v1/protocols/gamma/generate` and `/vagus/generate` results carry `X-Fluctara-Carrier-Hz` and
  `X-Fluctara-Carrier-Level-dBFS`, the level measured on the delivered samples (per ear the loudest Hann-weighted
  100 ms sine-equivalent level over the first 10 s, never above the ear's sample peak, the louder ear counting), so a
  player can target a level above the listener's hearing threshold. Both headers are exposed to the browser.

### Fixed (2026-11-21 — Metrics named like body readings follow the biometric choice)

- `POST /api/v1/notifications/rules/evaluate` and `POST /api/v3/ai-gen/outcomes` take caller-named metrics and keep
  them. A metric named like a body reading (`hrv_rmssd`, `heart_rate`, …) now needs `PUR-BIOMETRIC`; withdrawing the
  choice deletes the notifications fired from such metrics and removes such metrics from the outcomes.
- `/api/v1/temporal` channels form one namespace every signed-in account can read; a channel named like a body reading
  is now refused with 422.
- A name counts as a body reading whatever its capitals, outer spaces, separators or camel case (`Heart_Rate`,
  `HeartRate`, ` hrv `), and the abbreviations `hr`, `bpm` and `ibi` count too.

### Added (2026-11-21 — Portable experience sensory-safety veto, decoded PCM verification and claim classification)

- Portable experience export (`POST /api/v1/studio/experience-bundles/export`) and `ExperienceRights` accept an optional
  signed `claim_classification` (`"exploratory"` or `"cultural"`, omitted when unset so six-key v1 archives stay
  byte-identical) validated through `fluctara.claims.policy.validate_initial_claim` and rendered in `README.txt`.
- Portable experience export and import (`src/fluctara/studio/experience_safety_veto.py`,
  `src/fluctara/studio/experience_pcm_digest.py`) enforce a local sensory-safety and claim-policy veto before saving any
  project (`[20 Hz, 0.80 * Nyquist]` carriers and right-ear binaural `carrier + beat`, `(0, 100] Hz` beat/pulse bounds, pre-clamp
  `sample_peak <= 2.0` and `<= 10 %` clipped samples, refusal of `> 3 Hz` audiovisual scene-cut flash trains and
  unverified clinical cure/treatment claims with a fixed 422 caller-safe sentence) and unconditionally verify decoded
  RIFF WAVE and lossless FLAC canonical PCM SHA-256 digests against `receipt.json` before any Studio project write.

### Fixed (2026-11-21 — A glucose reading no longer travels in the URL)

- `GET /api/v1/cgm/adaptation?glucose_mg_dl=…` put the reading in the query string, where proxies and access logs
  keep it. The operation is now `POST /api/v1/cgm/adaptation` with the reading in the body (`GET` answers 405), and a
  reading needs `PUR-BIOMETRIC`; without one it still answers 501.
- `POST /api/v2/cgm-report/generate-from-data` rendered a report from glucose readings without checking the choice;
  it now answers 403 without it, and a refused report charges no export unit.
- The biometric route inventory now treats `glucose…` field names as readings.

### Fixed (2026-11-21 — Withdrawal drops the compiled Kuramoto program and an ended session's telemetry)

- A compiled Kuramoto program of `/api/v1/scpn` can carry the calibration passport's measured anchors and
  connectivity weights from recordings; it stayed in memory for up to an hour after `PUR-BIOMETRIC` was withdrawn
  and is now dropped at once. A UPDE simulation bridge stays.
- An orchestrated session ended by the withdrawal now also empties the telemetry and EVS scores of an orchestrator
  instance still held by a request in flight.
- `POST /api/v1/scpn/compile`, which the app calls and which takes calibration values and connectivity weights, is
  listed in the biometric route inventory as pending the owner's decision.

### Fixed (2026-11-21 — Voice history, session ticks and the EVS socket follow the biometric choice)

- Withdrawing `PUR-BIOMETRIC` left the voice biomarker history of `/api/v1/voiceai` (pitch, jitter, shimmer,
  harmonics-to-noise ratio, speaking rate, pause ratio, stress, fatigue and mood estimates); it is now deleted.
- A session tick with data, over `POST /api/v1/orchestrator/tick` or the `/ws/orchestrator` `tick` action, carries
  the caller's EEG voltages or heart intervals and now needs the choice (403, or the `privacy_choice_required`
  frame on the socket); an empty tick still advances the session clock.
- The `/ws/evs` `baseline_data` and `samples` actions now need the choice; without it the socket answers the
  refusal frame and drops the connection's scorer with the voltages it already held. Withdrawing the choice drops the
  scorer of every open `/ws/evs` socket of the account at once.

### Fixed (2026-11-21 — EEG, fNIRS, glucose, heart and voice readings need the biometric choice)

- Nine operations used body readings without checking `PUR-BIOMETRIC`: `POST /api/v1/biometrics/loop/adapt`,
  `POST /api/v1/protocols/iaf/from-eeg`, `POST /api/v1/fnirs/analyze/hemodynamics` and `/analyze/signal-quality`,
  `POST /api/v1/cgm/summary`, `/hourly` and `/export/csv`, `POST /api/v1/spaceweather/alerts/hrv-correlation` and
  `POST /api/v1/voiceai/voice/analyze`, which also keeps the measured voice biomarkers. Each now answers 403
  `privacy_choice_required` without the choice; a refused CSV export charges no export unit. The fixed-example
  `GET` fNIRS analyses stay open.
- The biometric route inventory matched only body-part field names, so an EEG segment named `signal`, EEG
  `voltages` or glucose `readings` went unseen. Its scan now also matches generic reading names on fields that
  hold numbers or lists, and accepts a direct `PUR-BIOMETRIC` purpose check as the gate. The app-called EEG band,
  peak and artifact analyses, the theta–gamma coupling measure and the EVS sample routes are listed as pending
  the owner's decision; the cymatics sound signal and the measure-qualification criteria are listed as carrying
  no reading.

### Fixed (2026-11-21 — Withdrawing the biometric choice clears the streaming engines)

- Withdrawing `PUR-BIOMETRIC` left the readings that four streaming engines hold in process memory until their
  30-minute idle expiry: the R-R intervals buffered by `/api/v1/biometrics` with its closed-loop controller, the EVS
  scorer's EEG baseline and scored windows, the closed-loop coordinator's ingested frames and history, and the
  session orchestrator's samples and telemetry. Each now has a forgetter in `BIOMETRIC_FORGETTERS`; a running
  orchestrated session ends without being summarised or recorded.
- `/ws/closedloop` and `/ws/orchestrator` now look the account's coordinator and orchestrator up for every message,
  so a socket opened before the withdrawal continues from a new, stopped loop or idle orchestrator.
- `AccountState.pop` returns and forgets one account's instance without creating one.

### Fixed (2026-11-21 — The package declares the operating system it is tested on)

- Every CI job runs on Linux, but the package metadata named no operating system. `pyproject.toml` now carries the
  `Operating System :: POSIX :: Linux` classifier.

### Fixed (2026-11-21 — The protocol optimiser suggests the same arm with and without the engine)

- The UCB optimiser chose different parameter arms for the same history depending on whether the compiled engine
  was installed: the engine's `py_ucb1_select` returned the last of equal scores (`Iterator::max_by`) where the
  Python floor took the first, and the Python floor started from a score of -1, so when every score fell below -1
  (strongly negative rewards) it always returned the first arm instead of the best. Both now return the first true
  maximum, and a score that is not a number never wins. `tests/unit/test_optimizer_ucb_parity.py` replays seeded
  histories with ties, mixed and strongly negative rewards on both implementations; the tie and negative-reward
  replays and the direct engine check fail on the previous code.

### Added (2026-11-21 — Negative controls for the lint, type and coverage gates)

- Nothing showed that ruff, strict mypy or the coverage floor refuse anything, so a configuration change that
  disabled a rule, strict typing or the floor would pass every later change. `tests/unit/test_tool_calibration.py`
  runs each tool with this repository's configuration on an input it must refuse (an unused import: F401; an
  unannotated function: `no-untyped-def`; a run at 80 %: exit 2 below the configured `fail_under`) and on the
  corrected input, which must pass.

### Fixed (2026-11-21 — The Rust workspace declares the toolchain it is built and tested with)

- `fluctara-rs` declared `rust-version = "1.85"`, but no crate inherited it and the locked dependencies need rustc
  1.95 (`lock_api` 0.5, `parking_lot` 0.13, `parking_lot_core` 0.10), so the workspace never built with its declared
  minimum; CI builds with 1.98.1 only. The workspace now declares 1.98, all 17 crates inherit it, and Cargo refuses
  an older toolchain by name (checked with 1.85.0); 1.98.0 and 1.98.1 build. Two comments that still promised 1.85
  are corrected.

### Fixed (2026-11-21 — The running service reports the commit it was deployed from)

- `/health` reported only the package version, so two deployments of one version could not be told apart from the
  running service, and `deploy/update.sh` accepted any healthy answer after the restart. Every health answer now
  carries `release`: the full commit ID the deployment scripts write to `DEPLOYED_SHA` at the root of the
  application tree, read once when the process starts (`FLUCTARA_RELEASE_RECORD` names another path), or
  `unrecorded` without a well-formed record. `deploy/update.sh` fails, keeping the staged tree, unless the restarted
  service reports the release it has just recorded.

### Security (2026-11-21 — The dependency auditor is installed from a hash-pinned lock)

- The security job installed `pip==26.2.1` and `pip-audit==2.10.1` by version alone, so the auditor's own
  dependency tree (29 packages) was resolved from PyPI at run time while every lock it audited was hash-pinned. Both
  now come from `requirements-ci-audit-py3.12.txt` (`uv pip compile … --generate-hashes`, constrained to the base CI
  lock), installed with `--require-hashes`; the audit loop covers the new lock like every other. The local audit in
  `docs/trust/sbom/README.md` installs the auditor from the same lock.

### Fixed (2026-11-21 — Wellness AI predictions are the same with and without the engine)

- `/api/v3/wellness-ai/predict` added its 5.0 baseline after the engine's linear predictor, which clamps its result
  to 0–100, so a negative weighted sum was raised to 0 before the baseline: with the engine installed, high stress
  or poor sleep inputs predicted 2.5 where the Python sum gives, for example, 1.25. The baseline is now the
  predictor's intercept, and both implementations give the same value for every input; a test scores every
  prediction and risk type through the routes on both and compares them.

### Fixed (2026-11-21 — The legacy compatibility sockets respect the biometric choice and each account)

- `/ws/biometrics`, `/ws/adaptation` and `/ws/audio` took heart rate, HRV, coherence and biofeedback without the
  `PUR-BIOMETRIC` choice and kept them after a withdrawal: their in-memory store was missing from
  `BIOMETRIC_FORGETTERS`. Those actions now need the choice (the breath-pacer socket's answer, now shared from
  `fluctara.ws.auth`), and a withdrawal drops the readings, the adaptation derived from them and the last
  biofeedback; sessions and audio parameters stay.
- `/ws/connections` (and `/ws/audio/sessions`) reported how many sessions every account held; they now count the
  caller's own.
- `/ws/audio/sessions` was registered after `/ws/audio/{client_id}`, so it opened an audio session named
  "sessions" instead of listing connections; it is now matched first.
- A message that was not a JSON object, or a `chakra_id` that was not a number, ended the socket with a server
  error; both are now answered with an error and the socket stays open.

### Fixed (2026-11-21 — An external closed-loop update no longer ends calibration)

- The compatibility closed loop returned to `running` after every adaptation, whatever state it interrupted. An
  external update (the ARSIS bridge's, or any `apply_external_parameters` call) to an idle or calibrating loop
  therefore ended calibration at once: the loop never recorded its baseline, adapted on uncalibrated readings and
  never computed recovery against a baseline. An adaptation now returns the loop to the state it interrupted, so
  calibration completes on its thirty samples.

### Fixed (2026-11-21 — A retried session history creation replays instead of conflicting)

- `POST /api/v1/session-history` bound its idempotency key to the stored snapshot, which carries the server's own
  `recorded_at`, so every retry of the same request (same key, receipt and command) answered 409 "history
  idempotency key is bound to different content" instead of returning the original record. The key now binds the
  receipt, command and result; the original record, with its first `recorded_at`, is replayed. The session
  history tests now drive only the production routes: retries, rebound keys, digest and receipt refusals (absent,
  other IR, missing checkpoints, altered events), annotation and deletion conflicts, offline sync outcomes, an
  altered cursor, a qualification change that stops exact replay, an export past one hundred records, and races
  in which the production store commits on a second connection between a route's read and its write.

### Fixed (2026-11-21 — Session history deletion honours the revision the caller saw)

- Deleting a session history compared `expected_revision` with the revision it had just read and then wrote the
  redaction without a revision condition, so an annotation committed by another request in between was
  overwritten: the deletion went ahead against a revision the caller never saw and reused that annotation's
  revision number. The redaction is now one conditional update on the expected revision, as annotation appends
  already were, and a change in between is refused as a conflict ("session history changed concurrently"),
  directly and through offline sync. New tests drive the store through exact replays, rebound idempotency keys,
  lost insert races, revisions changed on another connection and forged or altered cursors, and every refusal of
  the annotation and offline sync contracts.

### Fixed (2026-11-21 — Qualification targets refuse whitespace-only versions, as the Rust contract does)

- The Rust qualification contract trims each target version and refuses an empty result as an incomplete tuple,
  but the Python mirror and the JSON Schemas only required one character, so a create request with a firmware,
  operating-system, application or protocol version of `" "` was stored as a claim the Rust contract refuses.
  Python, the qualification schema and the measure-qualification schema (which embeds the same target) now
  refuse a version with no visible character ("version must contain a non-whitespace character"); a version
  with surrounding space is still kept verbatim. A Rust test pins the same refusal, and a new refusal table covers
  every other qualification rule (timestamps, signatures, tuples, evidence semantics, creation, appends,
  transitions, the canonical wire form); the qualification schema is now checked against the shared fixture.

### Fixed (2026-11-21 — Frames refuse boolean samples, as the Rust contract does)

- The frame contract's sample payload and numeric vectors meant to refuse booleans, but numeric coercion turned a
  JSON `true` into the sample 1 (and `1.0` in a vector) before the check ran, so Python accepted frames the Rust
  contract refuses. Booleans are now refused before coercion, with the same messages ("boolean is not a numeric
  sample", "typed value does not match kind or bounds"); a test sends the wire form. Every other frame refusal,
  and the extension bounds, now have a test.

### Fixed (2026-11-21 — The effectiveness scorer refuses values it cannot score)

- `POST /api/v1/intelligence/effectiveness` took `baseline` and `measurements` as untyped mappings: a `NaN`
  measurement scored the session 100 ("exceptional") on the Python implementation, because Python's `min` and
  `max` drop a `nan` depending on argument order, and `nan` on the native one, while a text value answered 500. A
  known key must now be a finite number, and `pause_count` a whole one, or the route answers 400 naming the key;
  unknown keys are still ignored. `score_session` and `neural_efficiency` refuse non-finite values themselves
  (`ValueError`), so no other caller can score them either. The manual's example used keys the scorer does not
  know (`heart_rate`, `stress_level`, `hrv_rmssd` among the measurements), which were silently ignored; it now
  uses the fields and lists them.

### Fixed (2026-11-21 — One local preflight that runs CI's own gate commands)

- There were two local entrypoints and neither matched CI: `make preflight` rewrote files (`ruff format`) and ran no
  mypy, bandit or documentation gate, while `tools/preflight.py` linted and type-checked narrower paths than CI, ran
  `pre-commit` (which also rewrites), skipped the browser qualification CI runs
  (`tests/e2e/qualify_sleep_observation_panel.py`) and none of the documentation, REUSE, alignment or public site
  validators. `make preflight` and `make coverage` now run `tools/preflight.py`, whose gates are CI's exact commands:
  lint and format checks and strict mypy over CI's paths, the Git hook typing, REUSE, environment alignment, the CI
  environment contract, bandit, the documentation ceilings and self-test, the manual and Sphinx builds, the public
  catalogue, evidence, reliability, SEO, search and site validators, rustdoc and doctests with warnings denied.
- `tools/audit_ci_command_parity.py` proves it from the files and runs in the workflow-policy job and in preflight:
  every preflight gate runs in a CI step, and every CI gate command is a preflight gate or recorded in
  `tools/ci_command_parity.json` as CI-only (16, each with its reason: network audits, the PostgreSQL service, the
  export volume, the pull request's base) or as a local variant of a CI command (the two pytest runs, which use CI's
  custody mount and shards). Its calibration breaks each rule, and the workflow-governance coverage step holds it at
  100 % of lines and branches. The README's extension build command now names the extension crate.

### Fixed (2026-11-21 — Production installs the locked dependency set)

- `deploy/setup.sh` and `deploy/update.sh` installed the Python dependencies with `pip install -e ".[all]"`, so each
  deploy resolved whatever the version ranges allowed; a rehearsal on 2026-11-21 resolved, among others, fastapi
  0.165.0, pydantic 2.14.4 and numpy 2.5.5, none of which CI tests. Both now install
  `docs/trust/sbom/requirements-runtime-py3.12.txt` with `--require-hashes`, the 80 packages the runtime SBOM
  describes and the same pins CI tests, then the project with `--no-deps -e .`; setup pins maturin 1.15.0. On a
  venv resolved the old way the new step installed all 80 at their locked versions, `pip check` found nothing
  broken and the app imported. The first locked deploy moves production to these versions, also where an earlier
  deploy installed newer ones. The deploy script tests pin the order, and the SBOM and deploy READMEs say so.

### Changed (2026-11-21 — One storage durability rule for Studio exports and their test harnesses)

- The rule that decides whether Studio export storage is durable (a persistent local filesystem other than the
  system root, judged at the nearest existing ancestor, from a bounded read of the mount table) is now public in
  `fluctara.studio.export_runtime` (`durable_device_ids`, `on_durable_storage`, `read_mountinfo`), and the export
  runtime validates its paths with it. The real-browser harness `tests/e2e/serve_audio_runtime.py` imports these
  instead of keeping its own copy, and a test proves the harness holds the production objects. A mount-table line
  too short to name a filesystem type now counts as not durable instead of raising `IndexError`.
- The harness answers the frontend suites' setup questions itself: `serve_audio_runtime.py probe --preflight` runs
  its native-stream and host-tool preflight, and `probe --durable-scratch CANDIDATE...` prints the first candidate
  the production rule accepts, or exits 1 with the reason. Its refusal now names the candidates it checked.

### Fixed (2026-11-21 — The container image builds and serves like production)

- The image could not be built: maturin ran on the Rust workspace root, which is not a package, and the wheel
  install that followed would have hidden any failure behind `|| true`. The native engine wheel is now built for the
  runtime's own CPython 3.12 from the locked crate graph (`--locked`, the `fluctara-python` manifest, with the C++
  and OpenSSL build dependencies), and the build fails if the engine does not import.
- The runtime installs the hash-pinned dependency set the runtime SBOM describes
  (`docs/trust/sbom/requirements-runtime-py3.12.txt`) and the project without dependencies, instead of resolving the
  version ranges anew; it runs the whole release tree as an editable install, like production.
- Every store lives in the `/data` volume under production's names. Before, the ORM database fell back to a file in
  the read-only application directory and `/health` reported it unavailable. The container migrates the database
  (`alembic upgrade head`) before it serves (`deploy/container-start.sh`); mail stays in the local sink; Debian's
  FFmpeg is included for Studio exports. `docker-compose.yml` no longer overrides the database path.
- `tests/unit/test_container_image.py` pins these steps, and the README records the qualification on ML350: health
  and database ok, a binaural WAV of exactly its declared length rendered by the native engine, an anonymous HTTP
  render refused, the container healthy.

### Changed (2026-11-21 — Biometric readings travel only in request bodies)

- In a query string, readings are written to every proxy and access log on the way. None of these routes is called by
  the app:
  - `/api/v1/ans/classify` is now `POST` with a JSON body (`lf_hf_ratio`, `rmssd`, `heart_rate`, same bounds); the old
    `GET` answers 405.
  - `POST /api/v1/apollo/recommend` takes `state`, `time_of_day`, `hrv` and `stress` in its body; `GET
    /api/v1/apollo/recommend` still answers without a reading and refuses an `hrv` in the query string with 400.
  - `POST /api/v1/analytics/session/{session_id}/log/biofeedback` takes `hrv_coherence`, `brain_state` and `arousal` in
    its body (finite numbers only) instead of the query string.
- The biometric route inventory gains a test that fails for any operation taking readings in the query string.

### Fixed (2026-11-21 — The documentation ceiling records which languages a run measured)

- `tools/documentation_audit.py --update` recorded cargo and rustc versions and the Rust argv in `measured_with` even
  when only Python was measured. The record now names `measured_languages`, takes a measured language's versions,
  argv and source revision (`python_source_revision`, `rust_source_revision`) anew, and keeps the earlier provenance
  of a language it did not measure; a record from before gives its `source_revision` to that language.

### Fixed (2026-11-21 — The WebXR mapping refuses patterns it does not map)

- `POST /api/v1/webxr/mapping` accepted any `pattern`, echoed it and always returned the Metatron nodes. The engine
  maps Metatron only, so another pattern is now refused with 422 naming `metatron`.

### Fixed (2026-11-21 — A restored database keeps its source's WAL mode)

- `fluctara ops sqlite-backup` writes each backup as a self-contained rollback-journal database, so every restored
  database came back in `journal_mode=DELETE`; a store that does not set WAL on connect then ran without concurrent
  readers after a restore. The manifest now records each source's journal mode and `sqlite-restore` (and the migration
  safety gate) gives a WAL source's database its WAL mode back. A manifest without the field restores as before; an
  unknown mode in a manifest is refused.

### Fixed (2026-11-21 — A purchased file changed within one timestamp tick is hashed again)

- Guest downloads of purchased files cached an integrity verdict keyed by the file's device, inode, size, mtime and
  ctime. A same-size rewrite inside one filesystem timestamp tick keeps all of them, so a cached verdict could vouch for
  bytes it never hashed. As in git's racy-timestamp rule, a verdict is now cached only for a file whose last status
  change is more than two seconds older than the check; a younger file is hashed on every request. The custody test
  that changed a file during verification now moves its mtime explicitly instead of relying on the clock.

### Fixed (2026-11-21 — Clinical statistics refuse input they cannot answer)

- The statistics calculators of `/api/v1/clinicalvalidation` and `/api/v3/clinical` (and the in-process validation
  suite) no longer invent results. Groups or paired differences that do not vary answered Cohen's d or t as 0
  ("negligible", "not significant") or divided by a 1e-9 standard error; they are now refused with 422 and a fixed
  sentence (`fluctara.clinicalvalidation.statistics_inputs`). On `/api/v1` a one-value group, paired or responder
  scores of different lengths (formerly truncated silently), a responder rate without pairs or with a threshold below
  one, and a sample size without a positive effect or with an alpha or power outside (0, 1) are refused the same way;
  an effect size below 0.01 is no longer floored to 0.01. On `/api/v3` a responder rate without pairs or with a
  threshold at or below zero is refused. A study analysis whose arms do not vary records the comparison as undefined.

### Fixed (2026-11-20 — Clinical questionnaires are scored by the catalogue on every clinical surface)

- `/api/v1/clinicalvalidation` (instrument scoring and recorded assessments), the compatibility study routes
  `/api/v3/clinical` and the in-process validation suite no longer sum raw answers. They score through the shared
  questionnaire catalogue (`fluctara.clinicalvalidation.instrument_scoring`): answers that do not fit the instrument
  are refused with 422 and the catalogue's sentence, reverse-scored items are reversed, an instrument Fluctara holds no
  licence for is refused (`/api/v1`: 403 "Selected questionnaire requires an external publisher licence that is not
  active."; `/api/v3`: 409 with the catalogue's reason, as before), and a PHQ-9 with item 9 above zero carries
  `safety_flags` and `crisis_support` with the verified crisis contacts whatever the total. A refused assessment is
  not stored. The `/api/v1` instrument listing names each instrument's licence and availability.
- Refusals on these surfaces no longer echo the caller's identifiers: "Instrument not found", "Compliance record not
  found", "Unknown instrument", "Invalid blinding" and "Invalid randomization".

### Added (2026-11-20 — Signed offline listening leases)

- `POST /api/v1/membership/listening/offline-lease` signs an Ed25519 lease that lets a paid membership (the tiers whose
  listening policy allows offline listening) start a local plan offline for at most 24 hours and never beyond the paid
  period; `GET /api/v1/membership/listening/offline-keys` lists the public keys a client pins to verify it. The lease
  names the account only by a domain-separated SHA-256 digest. Keys are configured apart from the session token keys
  (`FLUCTARA_OFFLINE_LEASE_SIGNING_KEY`, `FLUCTARA_OFFLINE_LEASE_KEY_ID`, `FLUCTARA_OFFLINE_LEASE_VERIFY_KEYS`); without
  a valid key the route refuses with a fixed sentence.
- The app now keeps that lease and checks it before an offline start, so the API surface ledger's copy of the app
  consumption snapshot lists both lease operations (309 requests). The public privacy policy names the new browser
  entry `fluctara_offline_listening_lease_v1`, says that an offline reload keeps the cached account copy until the
  connection returns, and lists the lease among the stores the in-app controls clear.

### Fixed (2026-11-19 — Readings recorded with a clinical outcome need the biometric choice)

- `POST /api/v1/clinical/record` stored EVS values computed from EEG, band powers and HRV metrics without checking
  `PUR-BIOMETRIC`, and kept them after a withdrawal. A request that sends them now answers 403
  `privacy_choice_required` without the choice (protocol and duration alone stay open). Withdrawing `PUR-BIOMETRIC`
  resets those fields of the caller's outcomes, wherever they were recorded, to the no-data values and keeps the
  outcomes (`RET-BIOMETRIC`). No route remains in the inventory's scheduled list; the pending ones wait for the owner's
  decisions.

### Fixed (2026-11-19 — Heart beats sent to a pacer session or socket need the biometric choice)

- `POST /api/v2/breath-pacer/session/{session_id}/hrv` and the `hrv` and `resonance_hrv` actions of the native socket
  `/ws/breath-pacer/{session_id}` scored RR intervals without checking `PUR-BIOMETRIC`. The route now answers 403
  `privacy_choice_required` and the socket an `error` with that code without the choice. Withdrawing `PUR-BIOMETRIC`
  clears the beat windows and coherence of the caller's sessions and tests in both engines and keeps the sessions
  (`RET-BIOMETRIC`). The breath-pacer HRV section, documented only in the manual, is now in the Sphinx reference too.

### Fixed (2026-11-19 — Readings sent with session updates and coaching need the biometric choice)

- `POST /api/v1/lazarus/sessions/update` with `biometric_coherence`, `POST /api/v1/coach/{session_id}/message` with
  `biometric_context` and `POST /api/v1/analytics/session/{session_id}/log/biofeedback` used readings without checking
  `PUR-BIOMETRIC`. They now answer 403 `privacy_choice_required` without the choice; a simulation step or a coaching
  message without readings stays open. The coherence reading only modulates the simulation and the context only shapes
  the reply, so neither is kept; withdrawing `PUR-BIOMETRIC` drops the assessment sessions' biofeedback logs and keeps
  their other logs (`RET-BIOMETRIC`).

### Fixed (2026-11-19 — Session recordings of readings need the biometric choice and leave with it)

- `POST /api/v1/sessions/{session_id}/recording` stored timeline samples with EVS, HRV, heart-rate and EEG band values
  without checking `PUR-BIOMETRIC`, and kept them after a withdrawal. A batch with readings now answers 403
  `privacy_choice_required` without the choice (protocol-only samples stay open), and withdrawing `PUR-BIOMETRIC`
  deletes the recording samples of the caller's sessions while keeping the sessions (`RET-BIOMETRIC`). The recording
  routes are now documented with session persistence.

### Fixed (2026-11-19 — Readings recorded with a data-collection outcome need the biometric choice)

- `POST /api/v1/data/outcomes` stored a `biometrics` dict with the outcome without checking `PUR-BIOMETRIC`, and kept
  it after a withdrawal. An outcome with readings now answers 403 `privacy_choice_required` without the choice (one
  without readings stays open), and withdrawing `PUR-BIOMETRIC` empties the readings of the caller's outcomes while
  keeping the outcomes (`RET-BIOMETRIC`).

### Fixed (2026-11-19 — Readings recorded with an analytics session need the biometric choice)

- `POST /api/v1/analytics/sessions/record` and `/api/v3/analytics/sessions/record` stored a `biometrics` dict with the
  session without checking `PUR-BIOMETRIC`, and kept it after a withdrawal. A session with readings now answers 403
  `privacy_choice_required` without the choice (a session without readings stays open), and withdrawing
  `PUR-BIOMETRIC` empties the readings of the caller's recorded sessions in the database and the compatibility store
  while keeping the sessions (`RET-BIOMETRIC`).

### Fixed (2026-11-19 — Recommenders and analyses that take readings need the biometric choice)

- `POST /api/v2/coach/recommend` and `/api/v2/predictor/recommend` with `biometrics`, and `/api/v3/therapy/analyze/text`
  and `/analyze/biometric-fusion` with `biometrics`, used or echoed readings without checking `PUR-BIOMETRIC`. They
  keep nothing, but now answer 403 `privacy_choice_required` without the choice; a self-assessment, a goal or a text
  alone needs none. The route inventory lists the four as gated.

### Fixed (2026-11-19 — Advanced AI requests with readings need the biometric choice)

- `POST /api/v1/advancedai/recommend` with `biometrics` and, under `/api/v3/advanced-ai`, a recommendation with current
  biometrics, a protocol with a current state, the real-time adjustment and a session outcome recorded with readings
  used the readings without checking `PUR-BIOMETRIC`. They now answer 403 `privacy_choice_required` without the
  choice; the same requests without readings stay open. Withdrawing `PUR-BIOMETRIC` removes the readings from the
  caller's recorded outcomes and keeps the outcomes (`RET-BIOMETRIC`). The route inventory lists the five as gated.

### Fixed (2026-11-19 — Calculators that read HRV, EEG or fNIRS need the biometric choice)

- `POST /api/v1/discovery/polyvagal`, `/api/v1/discovery/readiness` with `pre_hrv_rmssd`, `/api/v1/fnirs/fusion/analyze`
  and `/validate`, `/api/v1/hrv/scan` and `/adjust`, and `GET /api/v1/apollo/recommend` with `hrv` took readings without
  checking `PUR-BIOMETRIC`. They keep nothing, but now answer 403 `privacy_choice_required` without the choice; the same
  requests without readings stay open. The route inventory lists the seven as gated.

### Added (2026-11-19 — An inventory of the routes that receive biometric values)

- `fluctara.privacy.biometric_routes` lists every operation that receives biometric values as gated, pending (with
  the reason) or carrying no reading, and a test scans every route's body and query fields so a new route that takes
  readings cannot go unlisted, and a gated endpoint that stops checking `PUR-BIOMETRIC` fails. 39 operations are
  gated; the first scan found 32 more, listed as pending: 25 scheduled for gating, five that the app calls (four
  operations and the older path of one) waiting for the owner's decision, and two research validators waiting for a
  research-consent decision.

### Fixed (2026-11-19 — The HRV-based ANS selector needs the biometric choice)

- `POST /api/v1/protocols/ans/select` selected a protocol from the caller's RMSSD, SDNN and LF/HF powers without
  checking `PUR-BIOMETRIC`. It keeps nothing, but now answers 403 `privacy_choice_required` without the choice.

### Fixed (2026-11-19 — VIBRANA entrainment readings need the biometric choice)

- `POST /api/v2/vibrana-entrainment/sync/audio-biometric` used heart rate, HRV and an EEG band without checking
  `PUR-BIOMETRIC`, and in the `biometric_adaptive` mode kept visual parameters scaled by HRV. With `biometrics` it now
  answers 403 `privacy_choice_required` without the choice (audio alone stays open), and withdrawing `PUR-BIOMETRIC`
  clears the caller's last visual parameters (`RET-BIOMETRIC`). The bridge is now documented with the audio API.

### Fixed (2026-11-19 — Effectiveness scoring needs the biometric choice and leaves with it)

- `POST /api/v2/effectiveness/baseline` and `/calculate` stored a heart-rate, HRV, stress, coherence and EEG
  baseline and scores computed from session measurements, and `POST /api/v1/intelligence/effectiveness` scored a
  baseline against measurements, without checking `PUR-BIOMETRIC`. All three now answer 403
  `privacy_choice_required` without the choice, and withdrawing `PUR-BIOMETRIC` drops the caller's baseline and
  scores (`RET-BIOMETRIC`). The effectiveness routes are now documented with the intelligence API.

### Fixed (2026-11-19 — Supplied EEG in adaptive sessions needs the biometric choice)

- `POST /api/v2/adaptive/session/{id}/baseline` with `eeg_samples` and `/sample` with `eeg_data` took EEG supplied by
  the client without checking `PUR-BIOMETRIC`. They now answer 403 `privacy_choice_required` without the choice; the
  simulated path stays open. Withdrawing `PUR-BIOMETRIC` drops the caller's adaptive sessions (`RET-BIOMETRIC`). The
  adaptive routes, documented only in the manual, are now in the Sphinx reference too.

### Fixed (2026-11-19 — XR gaze and heart readings need the biometric choice)

- `POST /api/v3/xr/eye-tracking/record` kept gaze fixations, and `POST /api/v3/webxr/session/{id}/eye` and
  `/biometrics` took gaze and heart samples, without checking `PUR-BIOMETRIC`. All three now answer 403
  `privacy_choice_required` without the choice (pose and hand samples stay open), and withdrawing `PUR-BIOMETRIC`
  drops the fixations kept for the caller's XR sessions (`RET-BIOMETRIC`).

### Fixed (2026-11-19 — Protocol tuning and scripts need the biometric choice for biometrics)

- `/api/v3/ai` (a session started with biometrics, session update and end, an outcome score of current biometrics,
  protocol optimisation) and `/api/v5/ai-content` (a script generated from a biometric context, real-time
  adaptation, dynamic mix) used EEG, heart-rate, HRV, coherence and stress values without checking `PUR-BIOMETRIC`
  and kept them, or values computed from them, after a withdrawal. They now answer 403 `privacy_choice_required`
  without the choice; the same requests without biometrics stay open. Withdrawing `PUR-BIOMETRIC` drops the tuning
  sessions and achievement scores and the scripts labelled from biometrics (`RET-BIOMETRIC`); ratings, counts and
  unlabelled scripts stay.

### Fixed (2026-11-19 — Group-session readings need the biometric choice and leave with it)

- `POST /api/v2/multiperson/rooms/{room_id}/biometrics` stored a participant's heart rate, HRV, breathing,
  coherence, EEG and skin readings, which every member of the room can read, without checking `PUR-BIOMETRIC`, and
  kept them after a withdrawal. It now answers 403 `privacy_choice_required` without the choice, and withdrawing
  `PUR-BIOMETRIC` clears the account's readings in every room it takes part in (`RET-BIOMETRIC`). The multi-person
  rooms are now documented with the community API.

### Fixed (2026-11-19 — The closed loop needs the biometric choice and leaves with it)

- `POST /api/v2/closedloop/start` and `/ingest` calibrated on and adapted to heart-rate, heart-rate-variability,
  coherence, breathing, EEG band, skin, temperature and glucose readings without checking `PUR-BIOMETRIC`, and kept
  the baseline and signature history after a withdrawal. They now answer 403 `privacy_choice_required` without the
  choice. Withdrawing `PUR-BIOMETRIC` drops the caller's loop and stops and drops the caller's
  `/api/v2/arsis-closedloop` bridge with the adaptation results it recorded (`RET-BIOMETRIC`); other accounts keep
  theirs.

### Fixed (2026-11-19 — Autonomic metrics need the biometric choice and leave with it)

- `POST /api/v1/ans/session/start` with initial metrics, `/session/update`, `/recommend` with current metrics and
  `GET /api/v1/ans/classify` used and kept LF/HF power, RMSSD, coherence, heart rate and breathing rate without
  checking `PUR-BIOMETRIC`. They now answer 403 `privacy_choice_required` without the choice (a session without
  metrics and a goal-only recommendation stay open), and withdrawing `PUR-BIOMETRIC` drops the caller's ANS sessions
  with their metrics (`RET-BIOMETRIC`). The ANS routes are now documented in the protocols API reference.

### Fixed (2026-11-19 — Wearable readings need the biometric choice and leave with it)

- `POST /api/v2/apple-watch/healthkit/push` and `/session/start` stored heart rates and RR intervals without checking
  `PUR-BIOMETRIC`; they now answer 403 `privacy_choice_required` without the choice. A signed Terra webhook was kept
  for every connection; it is now retained only when the owning account has made the biometric choice, and the
  answer reports `retained`. A `deauth` or `access_revoked` event removed the Terra user but left its retained events
  where no export or erasure could reach them; they now go with the user. Withdrawing `PUR-BIOMETRIC` drops the
  account's pushed samples, watch sessions and retained Terra events (`RET-BIOMETRIC`); registered watches and
  provider connections stay.

### Fixed (2026-11-19 — Continuous monitoring needs the biometric choice and leaves with it)

- `POST /api/v2/monitor/session/start`, `/session/{id}/sample`, `/baseline` and `/baseline/calculate` stored heart
  rate, heart-rate variability, stress, coherence and breathing readings without checking `PUR-BIOMETRIC`, and kept
  them after a withdrawal. They now answer 403 `privacy_choice_required` without the choice, and withdrawing
  `PUR-BIOMETRIC` drops the caller's monitoring sessions with their samples and alerts, and the caller's baseline
  (`RET-BIOMETRIC`); other accounts keep theirs.

### Fixed (2026-11-19 — Reported biometric states need the biometric choice)

- `POST /api/v1/intelligence/optimize/adapt`, `/optimize/outcome` with biometric states, `/monitor/start` and
  `/monitor/sample` processed heart rate, heart-rate variability, stress and coherence without checking
  `PUR-BIOMETRIC`. They now answer 403 `privacy_choice_required` without the choice (an outcome with only a reward
  stays open), and withdrawing `PUR-BIOMETRIC` drops the Q-table learned from the caller's states and the caller's
  monitoring sessions (`RET-BIOMETRIC`).

### Fixed (2026-11-19 — fNIRS recordings need the biometric choice and leave with it)

- `POST /api/v1/fnirs/session/start`, `/training/start` and `/training/{id}/feedback` stored brain readings
  (sessions, and trainings that keep the fed-back hemodynamic values) without checking `PUR-BIOMETRIC`, which the
  purpose registry defines as an explicit grant, and kept them after a withdrawal. They now answer 403
  `privacy_choice_required` without the choice, and withdrawing `PUR-BIOMETRIC` deletes the account's fNIRS sessions
  and trainings (`RET-BIOMETRIC`); connected-device records stay.

### Changed (2026-11-19 — A heart-beat-derived resonance rate is kept only with the biometric choices)

- The breath pacer's resonance sweep derives its optimum from heart-beat intervals. It is now stored as the account's
  resonance frequency only when the caller holds `PUR-BIOMETRIC` and `PUR-PERSONALISE` (the passport anchor already
  needed both), and each stored row records its source (`measured_hrv_sweep` or `user_entered`). Withdrawing
  `PUR-BIOMETRIC` deletes a sweep-derived frequency, and rows stored before the source was recorded, as
  `RET-BIOMETRIC` requires; a frequency the user set explicitly stays. Without the choices a sweep still reports its
  optimum and keeps nothing.

### Added (2026-11-19 — Functional harmonic carriers, acoustic dose metering and 8-hour ambient soundscapes)

- `fluctara-audio::functional` (`RustVelvetPinkCarrier`, `RustHarmonicTriadGenerator`, `py_master_lufs_dbtp` and
  `py_compute_laeq_dba`) and `fluctara.audio.functional_carriers` provide deterministic `1/f^alpha` velvet-pink
  narrowband carriers, 3-voice harmonic binaural triads across standard (`standard_440`, `scientific_c256`), `cultural`
  (`verdi_432`, `solfeggio_528`) and `exploratory` (`schumann_harmonic_7_83`, `earth_synodic_136_10`) tuning
  anchors, `-16 LUFS` / `-1 dBTP` loudness mastering, and IEC 61672-1 Class-1 A-weighted `LAeq` dose projection.
- `GET /api/v1/audio/functional-carriers/catalogue`, `POST /api/v1/audio/functional-carriers/dose` and
  `POST /api/v1/audio/functional-carriers/render` expose tuning metadata, `LEX,8h` dose projections and 24-bit WAV
  exports with non-clinical claim-stage disclosures enforced through `claims/policy.py`, and the app consumption copy
  is refreshed from `fluctara-app` `d4b628c3` (307 requests) with a surface-ledger binding test.
- Seven qualified `1.1.0` (`28,800 s` / 8-hour) continuous ambient soundscape variants join the active `1.0.0`
  (`1,800 s`) entries in `soundscape_library`, and active `X-Fluctara-Listening-Admission` leases meter
  `POST /api/v1/audio/ambient/chunks` against a dedicated 16,200-chunk per-lease allowance instead of the general daily
  HTTP request budget.

### Added (2026-11-19 — The resonance sweep and display link are used by the app)

- `fluctara-app` now runs the breath pacer's resonance sweep from `/calibration` (start, state and interval routes
  under `/api/v2/breath-pacer/resonance/test/`) with a Web Bluetooth heart-rate strap, and links the passport to the
  account's instrument-measured display profiles. The consumption copy is refreshed (303 requests) and a registry
  test binds the three sweep operations to the app.

### Added (2026-11-19 — The calibration passport has its app page)

- `fluctara-app` now reads, saves and deletes the passport on its `/calibration` page (headphone check, per-ear
  hearing thresholds, tinnitus match). The consumption copy is refreshed from that app commit, the
  `calibration_passport` registration is recorded as `in_app`, and a test binds the three custody operations to the
  app while the EEG upload route stays unreached by it.

### Fixed (2026-11-19 — The device socket is recorded as used by the app)

- The browser sensor bus in `fluctara-app` connects to `/ws/devices`, and the server's copy of the app consumption
  snapshot has contained that socket since its last refresh, but the surface ledger still recorded the registration
  as `finish_then_port`, so the real-registry ledger check failed. The record is now `in_app`, the copy names the app
  commit it was taken from, and a test binds the socket to the app. A socket connection is still not physical
  acquisition or output qualification.

### Changed (2026-11-19 — Biometric choices can be granted; withdrawing one removes the passport's measured anchors)

- The owner set the biometric retention profile (`RET-BIOMETRIC`): delete without undue delay after withdrawal,
  session end or account closure. `PUR-BIOMETRIC` can therefore be granted (it answered 409 before), and
  withdrawing it writes a calibration passport revision without the measured alpha frequency and breathing rate,
  keeping every other component. Other stores that may hold biometric-derived data do not yet delete on withdrawal;
  account erasure still removes them.

### Added (2026-11-19 — Measured calibration anchors come only from the server's own measurements)

- `POST /api/v1/calibration/passport/iaf-from-eeg` measures the alpha frequency from a resting EEG channel (Welch +
  1/f background) and records it as `measured_eeg` with the recording's content address; no peak means `422` and no
  write. A breath-pacer resonance sweep that completes with every tested rate measured records its optimum as
  `measured_hrv_sweep`. Both need `PUR-BIOMETRIC` and `PUR-PERSONALISE`; `PUR-BIOMETRIC` stays closed until the
  owner approves its retention profile, so until then no passport carries a measured anchor.

### Added (2026-11-19 — Personal calibration passport)

- `GET/POST/DELETE /api/v1/calibration/passport`: an owner-scoped, revisioned, sealed record of the account's
  alpha frequency, resonance breathing rate, per-ear hearing thresholds, headphone check, tinnitus match and display
  profile link, each with its provenance, time and source record. Writes need the `PUR-PERSONALISE` choice. Measured
  provenance (`measured_eeg`, `measured_hrv_sweep`) is written only by the server; a client may carry it forward but
  not introduce or change it, and `calibrated_anchors` is true only when both measured anchors are present. This is
  the record the simulation compiler will read instead of a client-supplied "calibrated" flag.

### Fixed (2026-11-19 — The SQL scan refuses injection structure, not SQL words)

- The input scan refused any JSON or form body in which an SQL verb was later followed by `FROM`, `INTO`, `SET` or
  `TABLE`, so notes such as "I had to select a song from the list" or "delete my data from the app" were answered with
  400, while `' OR '1'='1`, `x' or 1=1` and quote-comment forms passed. It now looks for injection structure in both
  the Python and the native scanner (`UNION SELECT`, a stacked statement after `;`, a quote followed by a tautology or
  a `--`/`/*` comment, `DROP`/`ALTER`/`TRUNCATE TABLE`). The native scanner compiles its patterns once instead of on
  every request.

### Security (2026-11-19 — Rotating the auth secret keeps MFA accounts usable)

- Stored TOTP secrets are sealed with a key derived from `FLUCTARA_AUTH_SECRET`, so rotating that secret made every
  one unreadable and left each MFA account with its recovery codes only (an account without them was locked out).
  `FLUCTARA_AUTH_SECRET_PREVIOUS` (comma-separated, newest first) now holds the earlier secrets during a rotation: a
  TOTP secret sealed under one of them is opened and re-sealed under the current secret when read, and the process
  MFA store re-seals every row when it starts, after which the previous secret can be removed. Legacy pre-AEAD rows
  are accepted only when they open to a base32 secret, so a wrong key never yields a usable value.

### Fixed (2026-11-19 — The protocol optimiser learns per account and says what it rests on)

- `/api/v1/intelligence/optimize/adapt` used one Q-table for every account, and nothing ever trained it (no caller
  sent a next state), so it always answered with random parameters presented as a learned policy; Q-table actions and
  the bandit's 100 arms also lay on one diagonal on which all eight parameters rose together. Each account now has its
  own Q-table, trained by its own `/optimize/outcome` reports with `next_biometric_state`; an action is the binned
  parameter set the account reported; `/optimize/adapt` returns `basis` (`learned`, `exploration`,
  `no_learned_policy` with a null action); the bandit's arms are a Halton set over the whole parameter box; a
  non-finite state is refused; `/optimize` reports `confidence: null` and `observed_sessions` instead of a confidence
  that only counted sessions; `ProtocolOptimizer.forget` drops an account's in-memory state.

### Fixed (2026-11-19 — Federated rounds honour revocation, membership and quorum)

- The operator federation registry let a revoked participant join and submit, counted repeated joins and repeated
  updates, accepted updates from participants who never joined, started rounds without members and aggregated a
  single update, and re-aggregated finished rounds. Rounds now start only with `min_participants` active members,
  take one update per active member with the round's weight length, and are aggregated once from at least
  `min_participants` active members' updates (updates of members revoked after submitting are left out); refusals
  answer 409, a malformed update 422. The in-memory `FederatedCoordinator` applies the same rules to its DP rounds
  and reports the composed δ (`delta_spent`).

### Fixed (2026-11-19 — Advanced AI recommendations report only the account's own ratings)

- `/api/v1/advancedai/recommend` returned its time-of-day ranking score as `predicted_effectiveness` (up to 1.25 on a
  0–1 scale) and a `confidence` that grew with the number of recorded sessions, and the analytical coach stated "78%
  reduction in subjective stress after 3 sessions" and similar mechanisms as facts. `predicted_effectiveness` is now
  the mean of the account's last five recorded ratings for the recommended goal, or `null`; the ranking value is
  `heuristic_score`; `confidence` is `null`; the coaching lines make no outcome or physiological claims. The
  `/api/v3/advanced-ai/recommend` compatibility route no longer reports a fixed 60.0 and an invented confidence
  without recorded outcomes.

### Fixed (2026-11-19 — A halted safety kernel emits nothing until it is reactivated)

- `SafetyKernel::stream_output` (and `RustSafetyKernel.stream_output`) never read the kernel's active flag: after a
  halt the next stream emitted again without `reactivate`, and an `emergency_stop` from another thread did not stop
  a stream in progress. The flag is now read before every token; a halted kernel returns
  `[KERNEL INTERRUPT: KERNEL INACTIVE]`. `StreamingKernel` already read it.

### Security (2026-11-19 — Account routes under /auth/ check CSRF and read the Bearer header first)

- Routes under `/api/v1/auth/` resolve their own session because the API middleware exempts that prefix. They read
  the access cookie before the Bearer header and never checked CSRF, so a cookie-authenticated `POST` to `/mfa/*`,
  `/logout-all`, `/preferences` or passkey registration needed no `X-CSRF-Token`, and a stale cookie hid a valid
  Bearer token. They now use the middleware's rule: Bearer first, cookie only without one, and a cookie-authenticated
  write must echo the `fl_csrf` cookie or is refused with 403. `/refresh` and `/logout` read only the refresh cookie
  and are unchanged, so a browser session can always end itself.

### Security (2026-11-19 — Browser socket handshakes come from an admitted origin)

- Authenticated WebSocket endpoints accepted a handshake from any page origin, so a foreign page in a signed-in
  browser could open `/ws/*` with the session cookie (cross-site WebSocket hijacking). A browser handshake whose
  `Origin` is not one of the CORS origins the app admits (`FLUCTARA_CORS_ORIGINS`, or the production defaults) now
  closes with 1008 before any message, even with a valid token. Clients that send no `Origin` header are unchanged.

### Security (2026-11-19 — An erased account's sessions end at erasure)

- A missing account row read as security epoch 0, the epoch every token of a new account carries, so after account
  erasure the last access token kept opening HTTP routes and sockets for its remaining 15 minutes (and could write
  new data for the erased id). Erasure (`DELETE /api/v1/privacy/data`, and `UserStore.delete_user`) now leaves a
  tombstone in the auth database with only the opaque id, the erasure time and the epoch at erasure; an erased id
  reads as epoch −1, which no token carries. Ids that never had a row keep epoch 0. A token that was current at
  erasure may still repeat `DELETE /api/v1/privacy/data` — and nothing else — so a lost receipt can be replayed and a
  job left partial by a failing component can be finished. Tombstones are pruned after 30 days.

### Fixed (2026-11-19 — The stochastic SCPN sums every neighbour's coupling with equal weight)

- `StochasticSCPN::step` (`fluctara-sc`) summed the coupling products with a chain of two-input MUXes,
  `sum = MUX(sum, x_j)`, which weights the first neighbour 2⁻¹⁵ and the last ½ in a 16-oscillator population; the
  decoded "sum" followed whichever oscillators came last (seven neighbours pulling with sin 0.9 read 0.12 instead of
  3.15 when they came first). The products now go through a balanced MUX tree padded with zero streams to a power of
  two `P`, so each carries weight `1/P`, and the decoded mean times `P` estimates the sum in any order. A lone
  oscillator gets no coupling term.

### Fixed (2026-11-19 — Phase derivatives take the short way round the 0/2π wrap)

- `SECFunctional::frequency_penalty` differentiated wrapped phases directly, so a layer stepping from just below 2π to
  just above 0 read as a jump of nearly −2π/dt and spiked the functional for that step. The difference is now wrapped
  into (−π, π] first (valid while |ω·dt| < π).
- The SCPN bridge's beat mapping (`SCPNBridge.audio_mapping`) read the same raw step: across the wrap a 0.1 rad step
  gave 40 Hz (the clamp) instead of 1 Hz. It now takes the step on the circle.

### Fixed (2026-11-19 — SSGF micro-cycle noise diffuses as √dt and the L16 gate reads a windowed PLV)

- `MicroCycleEngine::step` added the noise term `noise_amp·√dt·N` to the phase derivative and then multiplied the
  whole derivative by `dt`, so each random increment scaled as `dt^(3/2)`: at `dt = 0.01` the phase variance per step
  was 1.0·10⁻⁶ instead of 0.01. The noise increment is now added after the drift step (Euler–Maruyama), as the UPDE
  and compiled Kuramoto steppers already did.
- `SSGFEngine` fed the L16 PLV gate the instantaneous `|cos(θ6 − θ8)|`, whose mean for independent phases is
  2/π ≈ 0.64, above the default 0.6 threshold, while a pair locked one radian apart read 0.54. It now passes the
  phase-locking value over the last `plv_window` outer steps, `|mean exp(i(θ6 − θ8))|`.

### Fixed (2026-11-19 — L16 cost-weight controllers respond to their costs)

- The L16 controller's λ7, λ8 and λ10 PI loops target zero cost but used the direct-acting error
  `setpoint − measured`; with a nonnegative cost the error was never positive, so every weight sat at the 0.01 output
  floor whatever the cost (the existing test only checked "> 0"). `PIState` gains `reverse_acting` (serde default
  false, so stored states read unchanged) and `PIState::reverse`; the three weight loops are reverse acting and now
  rise with their costs and grow while a cost persists. `nu_star` is unchanged. The SSGF engine still does not apply
  the weights; that remains a documented suggestion.

### Fixed (2026-11-19 — fNIRS hemodynamics use one coefficient table, decadic optical density and the trained direction)

- The modified Beer-Lambert conversion had extinction coefficients only for 760, 850 and 940 nm, from mixed sources
  (760 nm about 2.4× and 940 nm HbO 2.3× off Prahl's tabulation), and fell back to guessed values for the 660, 695,
  730 and 830 nm wavelengths of four supported devices (660 nm HbO 1.4 against 0.3196, 4.4× too high). It also took
  optical density with a natural logarithm. Coefficients now come from Prahl's compilation (omlc.org) at every
  supported wavelength, optical density is −log₁₀(I/I₀), and another wavelength is refused (`unsupported_wavelength`):
  known concentration changes round-trip exactly for every device pair.
- `coe` was ΔHbO/(ΔHbO + ΔHbR), unbounded as the total change approached zero; it is now the cerebral oxygen exchange
  of Kato (2004), (ΔHbR − ΔHbO)/√2.
- The stress-reduction (HbR) and relaxation (HbT) neurofeedback protocols rewarded a rise in the measure they are meant
  to lower. Decrease protocols now count a fall as success, and feedback reports `target_direction`.
- `/api/v1/fnirs/wavelengths` lists every supported wavelength as `supported_wavelengths_nm`.

### Fixed (2026-11-19 — The synthetic neuron's phase locking needs a whole drive cycle)

- `LIFNeuronEntrainment.simulate_entrainment` computed the phase-locking value over every spike, so a constant 0 Hz
  drive scored PLV 1.0 ("strong") and, through the API, a 0.1 Hz drive over one second — a tenth of a cycle, in which
  every spike shares nearly one phase — scored 0.98 ("strong"); the frequency-response grid's sub-1 Hz points looked
  best-locked for the same reason. PLV is now computed over the spikes within the whole drive cycles the run spans; a
  run shorter than one cycle reports PLV 0 with the new `plv_status: insufficient_cycles`. Frequency-grid points and
  band comparisons now carry `plv_status` too.

### Fixed (2026-11-19 — IAF detection finds alpha above the 1/f background, not the band edge)

- `detect_iaf` (`fluctara-protocols`) and its numpy fallback took the highest 7–13 Hz bin of a single periodogram as the
  individual alpha frequency whenever the band was not silent. Pink, brown and white noise read as alpha at 7.25,
  7.38 and 12.88 Hz with confidence up to 0.94, and in a 1/f spectrum the "peak" sat at the band's lower edge.
- The spectrum now averages 2-second Hann-windowed segments (Welch), a log-log line fitted over 2–6 and 14–30 Hz
  models the aperiodic background, and the IAF is the alpha bin rising most above it, refined by a parabola. It is
  reported only for a peak inside the band at least 3 dB and three residual standard deviations high; otherwise the
  population 10 Hz with source `default`. On simulated noise this reports alpha in about 1 % of 8-second recordings
  (the previous detector, in every one), while alpha of amplitude 1 on pink noise is found every time within 0.06 Hz
  (p95).
- Non-finite samples give the population default, and the numpy fallback now mirrors the compiled detector exactly
  (Welch segments, fit, thresholds, interpolation and rounding).

### Fixed (2026-11-19 — The EVS baseline is measured on the session windows' scale)

- `EVSScorer::finalize_baseline` zero-padded a baseline shorter than the FFT window and then tapered the whole frame,
  so a 640-sample tone read 9.5 % of its power and every later `relative_increase` was inflated about tenfold; a
  baseline longer than the window used only its first window. Short baselines are now Hann-windowed over their own
  samples and zero-padded (`FFTProcessor::padded_power_spectrum`, normalised so the bins sum to the windowed mean
  square), long ones average every full window at half-window steps, and under one second of samples gives no
  baseline. A short or long baseline of a steady tone now reads within 5 % of a full window.
- `/api/v1/evs/baseline/stop` now says "Collect at least one second of baseline samples" when no baseline results.

### Fixed (2026-11-19 — The closed-loop rules read the metrics they were written for)

- The compiled adaptation rules read their input as stress, coherence, focus and arousal (indices 0–3), but the
  coordinator sent `[EVS score, alpha, theta, beta, delta, gamma, RMSSD, SDNN]`. A well-entrained session (EVS above
  0.7) fired "high stress → −2 Hz", low alpha fired the coherence rule, low theta the focus rule and high beta the
  arousal rule. RMSSD and SDNN were looked up as `rmssd`/`sdnn` while the analyzer returns `rmssd_ms`/`sdnn_ms`, so
  both were always 0, and missing inputs counted as 0, so a packet with no data at all fired two rules.
- The coordinator now builds the four estimates with the definitions the standalone-compatible loop already used,
  moved into `fluctara.closedloop.state_metrics` and shared by both: stress from RMSSD, arousal from mean heart rate,
  focus from alpha/theta, and coherence as the spectral HRV coherence of the RR intervals streamed in the last 64 s.
  An unavailable estimate reaches the rules as NaN, which never fires, and history events record `metrics` as an
  object with `null` for it.

### Fixed (2026-11-19 — HRV analysis: unpadded spectrum, finite sample entropy, complete Python metrics)

- `HRVAnalyzer` (`fluctara-signal`) extended the 4 Hz tachogram to the FFT length by repeating the last interval and
  then removed the mean, which left a step in the series: a pure 0.25 Hz rhythm read LF/HF 0.10, and the same rhythm's
  HF power ranged from 63 to 120 ms² with the recording length. The recording is now centred and Hann-windowed over
  its own samples, zero-padded, and normalised so the bins sum to its mean square: LF/HF at most 0.001 and HF power
  within 2 % across lengths.
- Sample entropy returned +∞ when no pair matched one sample longer (A = 0) and 0, "perfectly regular", when no pair
  matched at all (B = 0). Both now report the largest finite value the series can yield, ln of the number of template
  pairs (Richman & Moorman 2000).
- `RustHRVAnalyzer.analyze()` (PyO3) dropped `sample_entropy`, `dfa_alpha` and `rsa_ms`; `/api/v1/biometrics/hrv/analyze`
  now returns them.

### Fixed (2026-11-19 — HRV coherence measures the resonance peak, over a rolling window)

- The breath pacer scored coherence as RMSSD / SDNN, which rewards beat-to-beat irregularity: a series alternating
  800/900 ms scored 1.0, and a clean 0.1 Hz resonance-breathing rhythm about 0.6. Coherence is now the share of the
  0.0033–0.4 Hz RR power within ±0.015 Hz of the strongest peak between 0.04 and 0.26 Hz (Lomb-Scargle periodogram
  of the beat-sampled tachogram), in Rust (`fluctara-protocols::breath`) and in the identical pure-Python fallback:
  the rhythm now scores 0.95 and the alternation 0.07. It is 0 under 25 s of beats, for series without variation, for
  a non-finite interval and when the power overflows; RMSSD and SDNN are unchanged.
- Coherence was computed from each submitted chunk alone, so a client streaming a few beats at a time could never be
  measured. Sessions and resonance tests (`/api/v2/breath-pacer` and `/ws/breath-pacer`) now keep a rolling window of
  the last 64 s of beats (at most 256); a window under 25 s reports 0 and records no score, so session averages count
  measured windows only. A resonance test restarts the window at the end of the baseline and at every frequency.
- A resonance test that measured no coherence used to report its first frequency as optimal and store it over the
  user's learned frequency. It now reports `optimal_frequency: null` and leaves the stored frequency unchanged.
- RR intervals that are not finite positive milliseconds are refused: HTTP 400 on the REST routes, coherence 0 or an
  error message on the native socket, which previously closed on a non-numeric value. Sessions keep a count of HRV
  updates instead of every submitted interval.

### Added (2026-11-19 — Data-compiled conduction-delayed Kuramoto-Sakaguchi-PRC engine)

- Added `CompiledKuramotoV1` (`fluctara-physics`), PyO3 `RustCompiledKuramoto` (`fluctara-python`), WebAssembly
  `WasmCompiledKuramoto` (`fluctara-wasm`), and `KuramotoProtocolCompiler` (`fluctara.scpn.kuramoto_compiler`),
  integrating $N \in [2, 64]$ coupled phase oscillators with per-node circular $(\sin\theta, \cos\theta)$ conduction-delay
  history rings, compressed-sparse-row $(A_e, B_e)$ Sakaguchi weights, Type-I/Type-II Phase Response Curves,
  runtime-attachable sensor observation projections $H_{ik}$ with latency forward-projection, bounded STDP plasticity,
  and pure-Rust `libm` + `Pcg64Mcg` IEEE-754 determinism across native, Python, and WebAssembly targets.
- Added the SHA-256-verified 16-parcel cortico-thalamo-autonomic prior (`neuro_autonomic_connectome_prior_v1.json`,
  flagged `illustrative: true`), versioned frequency-anchor recipe (`klimesch-1999-genus-smr-hrv.v1` with explicit
  `calibrated: false` on defaults), symmetric `wPLI`/`iCOH` versus directed `PSI` shrinkage rules, `POST /api/v1/scpn/compile`,
  and `/ws/scpn` `compile`/`observe` actions while preserving existing UPDE and `HealingKuramoto` contracts unchanged.

### Fixed (2026-11-19 — SQLite WAL sidecar cleanup on restore and stat-memoised Studio renderer provenance)

- `create_sqlite_backups`, `restore_sqlite_backups` and `sqlite_integrity_check` (`fluctara.ops.sqlite_backup`) now
  normalise copied snapshots to `PRAGMA journal_mode=DELETE`, close SQLite handles deterministically via
  `contextlib.closing`, and unlink stale `-wal`, `-shm` and `-journal` sidecars around atomic target replacement so
  restoring over a WAL-mode database cannot replay uncheckpointed post-backup WAL frames, corrupt pages, or recreate
  read-only WAL sidecars during integrity checks.
- `studio_renderer_identity` (`fluctara.studio.export_identity`) memoises chunked SHA-256 digests and verified
  `ffmpeg`/`ffprobe` `-version` probes keyed by `(path, st_dev, st_ino, st_mtime_ns, st_ctime_ns, st_size)` with bounded
  LRU eviction, eliminating redundant multi-file hashing and subprocess spawns across `/capabilities` and export workers
  while invalidating immediately whenever an artefact or its inode metadata changes on disk.

### Fixed (2026-11-18 — Live headsets produce EEG band powers in the closed loop)

- The coordinator computed band powers only from a single packet holding 256 samples. Live adapters deliver about 25
  samples a packet (an LSL inlet polled every 0.1 s at 256 Hz), so the adaptation rules always saw empty bands. The
  coordinator now keeps the latest 256 samples per channel across packets and computes bands from them.

### Fixed (2026-11-18 — The closed-loop socket survives every adaptation it reports)

- `/ws/closedloop` parsed every adaptation action as a frequency, so an event whose action was `no_action` or
  `switch_protocol:<id>` dropped the connection; a message that was not a JSON object or a `history` count that was
  not an integer did too. Only a finite `adjust_frequency:<hz>` now yields a `frequency_update`, and malformed
  messages are answered with an error while the socket stays open.

### Fixed (2026-11-18 — Closed-loop sessions score entrainment and leave the adapting state)

- The EVS scorer returns no score until it has a target frequency, and the session orchestrator never gave it one,
  so every closed-loop session with the compiled scorer stayed in `adapting`. The coordinator now points the scorer
  at the frequency being played when the session starts and after every closed-loop adjustment, starting from the
  selected protocol's first-phase frequency. During entrainment each sample reached the scorer and the RR-interval
  buffer twice (once from the orchestrator, once from the coordinator); it is now counted once. The `sleep` and
  `meditate` goals named protocols that do not exist (`gentle_relax`, `hrv_coherence`) and now use `deep_sleep` and
  `zen_meditation`.

### Fixed (2026-11-18 — Recorded clinical outcomes survive a restart)

- `/api/v1/clinical/*` kept outcomes in a process-local in-memory database, so every restart lost them and the
  intelligence routes (which read `outcomes.db` beside the ORM database) never saw them. The clinical routes now use
  that same durable store.

### Fixed (2026-11-18 — An unknown healing target is refused with the allowed values)

- `POST /api/v1/lazarus/sessions/start` answered an unknown `target` with 500, and the healing WebSocket's `start`
  action dropped the connection. Both now refuse it with "target must be one of: …" naming every target: 400 over
  REST, an `error` message over the WebSocket, which stays open.

### Fixed (2026-11-18 — Healing sessions no longer lose progress between REST and WebSocket)

- The REST and WebSocket healing routes each held their own simulator and read the durable session only when they
  held no live copy. Once both held one, each continued from its own copy and every save overwrote the other's
  progress (in the regression test, one REST update erased about 97 % of the epigenetic progress thirty WebSocket
  updates had made). Both routes now share one simulator per process.

### Changed (2026-11-18 — The shared sign-in budget is sized from measured capacity)

- The aggregate budget of the sign-in routes was 100 requests per 300 s, which ten client networks could fill to
  refuse sign-in to everyone for five minutes at a time. It protects the process, so it is now sized from the
  measured cost of a password check (PBKDF2-SHA256, 600,000 iterations, about 0.35 s per core on the 4-core
  production host): 600 per 300 s, about a sixth of the host's capacity. `FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS`
  still overrides it.

### Fixed (2026-11-18 — Rate limits count a client once, however it presents itself)

- The rate limiter counted each IPv6 address separately, so one subscriber could rotate through its /64 to get a
  fresh per-client budget and fill the shared budget of the sign-in and purchase routes for everyone. Behind a
  trusted proxy it also took the leftmost `X-Forwarded-For` hop, which the client writes. Clients are now counted per
  network (IPv4 address, IPv6 /64) and by the nearest forwarded hop that is not a trusted proxy. Anonymous daily
  budgets use the same client network.

### Fixed (2026-11-18 — A one-time code is accepted only once)

- `/api/v1/auth/mfa/verify`, `/mfa/enable` and `/mfa/disable` accepted the same TOTP code for its whole 90-second
  window, so an observed code could complete a second login. The step of every accepted code is now recorded per
  account and that step or an earlier one is refused (RFC 6238, section 5.2); the window itself is unchanged.

### Fixed (2026-11-18 — A chunked request body can no longer be buffered without limit)

- The input validator read a JSON or form body whole before checking its size, and a chunked body declares no
  length, so one request to any public route (sign-in included) could make the service hold an unbounded amount of
  memory. The body is now read in chunks and refused with 413 as soon as it passes the 1 MiB cap; a body within the
  cap reaches the endpoint unchanged and is still scanned.

### Fixed (2026-11-18 — Paying members get their tier's daily budgets)

- The authentication middleware gave every account except allowlisted enterprise ones the free tier, so Premium and
  Pro members were held to the free daily request and session budgets. When an account reaches its current budget,
  the quota middleware now reads the member's effective tier from billing (the same resolution as listening
  admission) and applies that tier's budgets. Billing is not touched below the free budget; a paid answer is kept
  until the daily reset, a free answer is checked again after five minutes so an upgrade takes effect, and when
  billing cannot answer the free budget applies and a warning is logged.

### Fixed (2026-11-18 — One anonymous client can no longer exhaust everyone's daily request budget)

- Every unauthenticated request counted against one shared "anonymous" bucket of 10,000 requests a day, so a single
  client could make the liveness probe, sign-in, registration, guest checkout and the payment webhooks answer 429
  for up to a day. Anonymous traffic now has a budget per client network (IPv4 address; IPv6 /64, so rotating
  addresses inside one allocation buys nothing), `/health` and the signature-verified billing and order webhooks are
  never metered, and the number of tracked budgets is bounded.

### Fixed (2026-11-18 — WebXR spatial mapping reaches the compiled engine)

- `POST /api/v1/webxr/mapping` always answered 200 with `{"error": "Rust engine not available"}`, even with the engine
  installed: its PyO3 function was declared (with `#[allow(dead_code)]` hiding the warning) but never registered, and
  the route tests replaced the engine with a stub, so nothing failed. The function is now registered and the route
  returns the engine's seven Metatron nodes; without the engine it answers 503 with the shared audio engine refusal.
  A test against the compiled engine (no stub) covers it, and the frozen export inventory lists the new export.

### Fixed (2026-11-18 — PIPELINE states the PyO3 exports the module registers)

- `PIPELINE.md` claimed 37 PyO3 classes and 76 functions; the module registers 39 and 90 (the installed module agrees).
  `tools/repo_metrics.py` now counts registrations (`add_class::<`, `wrap_pyfunction!(`), not declarations, and the
  figure is bound like the other documented counts.

### Changed (2026-11-18 — The container is described honestly)

- The README's Docker section now says what the container is: a self-hosting and development path, not production (systemd behind Caddy), not built
  in CI, toolchain pins gated by `tools/check_environment_alignment.py`, and without FFmpeg, so Studio exports are
  unavailable in it. The device count in the Devices section is bound like the other counts.

### Fixed (2026-11-18 — Documented codebase counts are measured and cannot drift)

- README, ARCHITECTURE, PIPELINE, VALIDATION and the manual's overview pages quoted counts last regenerated on
  2026-07-26 (10,712 tests, 176 REST routers, a 96 % coverage gate, 596 modules); the tree now has more than 15,000
  test functions, 207 REST routers, a 98.30 % floor and over 1,000 modules, and the README badge claimed
  "10564 passing" and said production hosting was paused. Each figure now sits between invisible
  `<!-- metric:NAME -->` markers; `tools/repo_metrics.py --write` sets them from the live tree, router registry,
  device catalogue and `pyproject.toml`, and `--check` plus a unit test fail when one drifts. Counts of 100 or more
  are stated as lower bounds at two significant digits, so ordinary growth does not churn the documents.
- The static test-count badge is removed (the CI badge shows the state), the docs badge points to the in-repository
  manual instead of the marketing site, the version badge is checked against `pyproject.toml`, the roadmap's v0.1.0
  milestone no longer carries present-day counts, the retained Sphinx pages point to the README for counts, and the
  claim registry records the new binding.

### Fixed (2026-11-18 — Lowering documentation ceilings keeps their measurement evidence)

- `fluctara-doc-audit --update` rewrote `tools/documentation-ceiling.json` from the three keys it owns and dropped
  `bucket_measured_with`, the recorded evidence of how seven Rust crates were first measured (revisions, source
  manifests, negative controls). Every key the command does not own is now carried over unchanged; integration
  tests pin the preserved evidence and the first-update case.

### Changed (2026-11-18 — Security policy and repository metadata match the product)

- `SECURITY.md` named version 0.1.x, a GitHub advisory route that is unavailable while the repository is private, and
  a SvelteKit frontend. It now names the deployed 0.2.x release, a private e-mail route, the actual scope (package,
  crates, deploy and tools, workflows, docs site) and the Next.js frontend; three other documents that still said
  SvelteKit are corrected.
- `.gitattributes` declares LF line endings and binary media; the legacy dashboard assets, committed with CRLF, keep
  their exact bytes. `docs/adr/0001-repository-boundary.md` records the existing backend/frontend split.

### Fixed (2026-11-18 — Studio export browser harness selects non-root durable scratch and preflights streams)

- `tests/e2e/serve_audio_runtime.py` now preflights `fluctara_engine` Studio export streams (`RustStudioTonalStream` and
  `RustStudioNoiseStream`, naming the `maturin develop --release --locked` command without building) plus `ffmpeg`,
  `ffprobe`, `timeout`, and `prlimit`, and selects a `0700` persistent non-root scratch parent (the first durable of
  the system temporary directory, the directory holding the `--state` file and the git-ignored checkout
  `output/e2e-runtime`, after refusing a volatile `FLUCTARA_STUDIO_EXPORT_ROOT`) removed in `finally`, while leaving
  `StudioExportRuntime.durable_paths()` unchanged. The selection is a function with fast unit tests, and the ignore
  rule is anchored to the checkout root (`/output/`).

### Fixed (2026-11-18 — Unknown chronotype is refused with the allowed values)

- `POST /api/v3/advanced-sleep/chronotype/protocol` answered an unknown chronotype with the enum's own message ("'x'
  is not a valid Chronotype"). It now reads "chronotype must be one of: lion, bear, wolf, dolphin". Route tests also
  assert the GENUS session-date refusal and the gamification display-name refusals exactly.

### Fixed (2026-11-18 — Questionnaire answer refusals list the allowed values as words)

- An out-of-range questionnaire answer was refused with a Python list and a repr of the caller's value ("PHQ-9 answer
  9 must be one of [0, 1, 2, 3], got 4"; "got '1'" for a string). It now reads "PHQ-9 answer 9 must be one of: 0, 1,
  2, 3" and does not echo the value, on both therapy APIs.

### Fixed (2026-11-18 — Visual vocabulary refusals read plainly)

- An unknown figure, colour scheme or brightness curve was refused with a Python repr of the name ("'spiral' is not
  a figure this system draws"); the preview route returned it as its 404 detail. The sentences now read "Unknown
  figure: spiral is not a figure this system draws" (likewise for colour schemes and brightness curves). The
  vocabulary tests no longer need `type: ignore`: the runtime refusal of full-field flicker goes through
  `model_validate`, and the lookup parameter is typed.

### Changed (2026-11-18 — Provider-neutral S3 object delivery and shared endpoint validation)

- `ObjectStorageSettings` in `fluctara.commerce.object_storage` now accepts any valid HTTPS S3-compatible origin (or
  loopback HTTP test origin) and lowercase region token (`^[a-z0-9][a-z0-9_-]{0,62}$`) instead of restricting regions
  and hostnames to Hetzner Object Storage, while retaining `head_object` SHA-256/byte-length/media-type verification and
  bounded presigning.
- `validate_s3_endpoint_origin` is now shared between `fluctara.commerce.object_storage` and
  `fluctara.ops.recovery_sources`, rejecting plaintext remote HTTP, non-standard HTTPS ports, embedded credentials,
  non-root paths, query strings, and URL fragments across both surfaces.
- `deploy/README.md`, `deploy/setup.sh`, and the configuration guides record `/srv/fluctara-paid-media`
  (`FLUCTARA_COMMERCE_ASSET_ROOT`) alongside the optional provider-neutral `FLUCTARA_COMMERCE_OBJECT_*` settings.

### Fixed (2026-11-18 — An unset encryption key is a service fault, not a caller error)

- When `FLUCTARA_PHI_ENCRYPTION_KEY` is unset, the body-profile, context-profile, session-history, Experimental Lab
  and privacy field-deletion routes answered with the store's policy refusal — 422 (503 for the lab) whose text named
  server setup ("profile encryption key is required"). The stores now raise `EncryptionKeyUnavailable` (one shared
  class in `fluctara.db.field_seal`; each store's subclass also derives from its policy error), and the routes log it
  and answer 503 with one fixed sentence per surface, for example "Body profiles are temporarily unavailable. Please
  try again later." Production is unaffected while the key is set.
- The Experimental Lab audition and bundle routes answered any `RuntimeError` as 503 with its text; they now answer
  only `SonificationRenderError` (logged, the audio engine sentence), and any other fault is a server error.

### Fixed (2026-11-18 — Auth audit query refusal states the rule)

- `GET /api/v1/auth/audit/events` answered a malformed `event_type` with a Python repr of the input
  ("invalid auth audit event type: 'X'"). It now states the rule: "invalid auth audit event type: it must be 3 to 64
  lowercase letters, digits or underscores, starting with a letter". The internal write path keeps its diagnostic.

### Changed (2026-11-18 — Coherence-healing Python and Rust twins share one coupling matrix and state)

- `fluctara.coherencehealing.simulator.build_coupling_matrix` now overwrites the two cross-hierarchy coupling pairs
  (`K[0, 15]` `0.054999` → `0.05` and `K[4, 6]` `0.396965` → `0.15`) instead of adding to the distance-decay baseline,
  matching `fluctara.scpn.parameters.build_knm_matrix` and `fluctara_physics::params::build_knm_matrix` across all 256
  entries. The model's narrow-band angular rates (`1.329 … 0.991 rad/s`) remain shared by both twins and documented as
  distinct from `OMEGA_N`.
- `CoherenceHealingSimulator` now imports `RustHealingKuramoto` from `fluctara_engine` (failing closed if an installed
  extension lacks the class rather than silently falling back), seeds the pure-Python twin with the exact 64-bit LCG of
  `HealingKuramoto::randomise_phases`, and hydrates `RustHealingKuramoto` across restarts via the new validated
  `HealingKuramoto::set_phases` method. Parity tests pin 500-step trajectories (`atol = 1e-12`) including across a
  persisted-session restart and verify hydration of pre-change stored session rows.

### Fixed (2026-11-18 — Device connections keep driver setup out of the answer)

- `POST /api/v1/devices/connect` answered every `RuntimeError` or `ValueError` from the connection as 400 with its
  text, and the device WebSocket sent the same text in an error frame — including driver setup such as "brainflow not
  installed. Install with: pip install 'fluctara[devices]'". Both now return only authored refusals (an unknown
  catalogue type, `DeviceNotIntegratedError`) as before; any other connection fault is logged and the caller reads
  "The device could not be connected right now. Please try again later." (503 / error frame).

### Fixed (2026-11-18 — Biorhythm date refusals name the field)

- `POST /api/v3/advanced-ai/biorhythm/set-birthdate` and `GET /api/v3/advanced-ai/biorhythm/{user_id}` answered a
  malformed date with "Invalid date format: " followed by Python's parser message. They now read "Invalid date
  format: birth_date must be an ISO date (YYYY-MM-DD)" and "… target_date must be …".

### Fixed (2026-11-18 — Research export refusals name the field in one sentence)

- `POST /api/v2/research-export/export` answered 400 "Invalid parameter: " followed by whatever `ValueError` text
  arose: Pydantic's full error dump (echoing the input and linking to its documentation), an enum's own message
  ("'xml' is not a valid ExportFormat") or `dict()`'s message for a malformed `request`. Each refusal is now one
  sentence after the same prefix: the first invalid field and Pydantic's message for it, "format must be one of: csv,
  json, bids, excel" (likewise for `data_types` and `deidentification_level`), or "request must be an object".

### Fixed (2026-11-18 — Wellness score refusals read plainly and only for unknown types)

- `POST /api/v1/wellnessai/risk/assess` answered an unknown risk type with the text of a `KeyError`, quotes included
  (`"'Unknown risk type: x'"`), and the predict routes of both wellness APIs turned any `KeyError` into "Unknown
  prediction type: …". The fixed-weight rules now raise `UnknownScoreTypeError` (a `KeyError` whose text is the plain
  sentence) for an unknown prediction or risk type; the routes catch only that, so another `KeyError` is a server
  fault.

### Fixed (2026-11-18 — SCPN 503 answers no longer name build steps, settings or paths)

- When no SCPN engine could serve, `/api/v1/scpn` answered 503 "SCPN engine unavailable: build fluctara_engine or set
  SCPN_CODEBASE_PATH" and both SCPN APIs returned the loader's text, which names the configured codebase path and
  missing packages. They now answer "The SCPN engine is unavailable right now. Please try again later." and log the
  cause.

### Fixed (2026-11-18 — Session start shows conflicts and device limits, never driver setup)

- Starting a session answered every `RuntimeError` with its text: 409 on the REST route and an error frame on the
  orchestrator WebSocket. Besides the authored conflict ("Cannot start from state baseline") and the catalogue's
  unconnectable-device sentence, that included driver setup such as "brainflow not installed. Install with: pip
  install 'fluctara[devices]'". The conflict now raises `SessionStateConflict`; the routes return it and
  `DeviceNotIntegratedError` as before (409 / error frame), and any other start fault is logged while the caller reads
  "The session could not start right now. Please try again later." (503 / error frame).

### Fixed (2026-11-18 — Entrainment refusals name the protocols as words and keep build steps in the log)

- Starting an unknown protocol answered with the native lookup's text, which printed the known ids as a Rust list
  (`available: ["deep_sleep", …]`); the entrainment WebSocket also sent the engine's build instructions ("Install
  with: pip install … after maturin develop") when the engine was missing. `ProtocolRunner` now checks the catalogue
  first and raises `UnknownProtocolError` ("Unknown protocol: x. Available: deep_sleep, deep_focus, …"); the REST
  route answers it as 400 and any other `ValueError` is a server fault; the socket sends "Rust engine not available"
  (the REST sentence) and logs the diagnostic.

### Fixed (2026-11-18 — SCPN socket refuses the wrong kind of value with the field's sentence)

- The SCPN WebSocket passed raw JSON values into the bridge, so a string, boolean or list where a number belongs
  answered with Python's own text ("must be real number, not str", "object of type 'int' has no len()"), and an
  integer too large for a float closed the socket with a server fault. The bridge now refuses them with the field's
  sentence ("dt must be a number", "dt must be finite and greater than zero", "field_pressure must be finite",
  "initial_theta must contain 16 finite phase values") and hands the Rust engine plain floats; the socket catches
  only these refusals and stays usable after one.

### Fixed (2026-11-18 — Cosmic refusals name the impossible part and keep renderer text in the log)

- An impossible birth or transit moment answered 400 "Invalid date/time: " followed by Python's own message ("day is
  out of range for month", "cannot convert float infinity to integer"). It now names the part: "Invalid date/time:
  2024-02 has no day 31", "… the hour must be a finite number from 0 to below 24" or "… the year must be from 1 to
  9999". The accepted moments are unchanged.
- The sonification compiler answered 422 with the native renderer's own refusal text and 503 with any `RuntimeError`
  text. Native refusals of a validated request, an unreadable manifest, a PCM shape or a manifest that does not bind
  the PCM now raise `SonificationRenderError`; the route logs it and answers 503 "The audio engine cannot render this
  request right now. Please try again later." Any other `RuntimeError` is a server fault.
- Two sonification validation messages printed Python lists; they now list the identifiers as plain words.

### Changed (2026-11-18 — A backend release runs to completion without its client)

- `deploy/release.sh` streamed `deploy/update.sh` over SSH, so the apply lived only as long as the client session; a
  client stopped mid-run could leave a release half applied. The staged, manifest-proven `deploy/update.sh` now runs
  on the host as a transient unit `fluctara-release-<sha12>-<UTC stamp>`; the client polls it with short SSH calls
  (a failed poll is retried), prints its journal, stops it and fails unless it exited 0. Past
  `FLUCTARA_APPLY_TIMEOUT_SECONDS` the client exits non-zero and names the unit, which keeps running.
- Release tests model the host unit (background run, state, status, journal) and cover a failing updater, a client
  that stops waiting before the unit ends, and a failed status poll; `deploy/README.md` and
  `docs/trust/provenance.md` describe the host-side apply.

### Fixed (2026-11-18 — JSON request bodies refuse unpaired UTF-16 surrogates at the HTTP boundary)

- `json.loads` decodes unpaired UTF-16 surrogate escapes (`\ud800`–`\udfff`) and WTF-8 or UTF-16/UTF-32 surrogate
  sequences into Python strings that strict UTF-8 cannot encode, and Pydantic v2 skips UTF-8 conversion on
  unconstrained `str`, `str | None`, container and `dict[str, Any]` fields — so `POST /api/v1/auth/login` and similar
  JSON routes crashed with a `500` on their first SQLite or UTF-8 write. `JsonUnicodeBoundaryMiddleware` now sits at
  the innermost HTTP boundary (inside authentication, rate limiting, security headers and capability checks), caps
  inspected JSON bodies at `MAX_BODY_BYTES` (1 MiB, including `DELETE`), skips JSON parsing via a linear substring scan
  of the in-memory request bytes when no surrogate escape or WTF-8 surrogate lead byte is present, refuses any lone
  surrogate in values, arrays or object keys (including shadowed duplicate keys) with a `422` `string_unicode` error
  whose echoed input is sanitised with `U+FFFD` (`json_safe` remains in the 422 handler as defence in depth), and
  hands `receive()` back to the underlying ASGI stream after replaying clean bytes once so streaming responses still
  observe `http.disconnect`. Routes that read raw request bytes directly (signed webhooks, form posts and streamed ZIP
  imports) are excluded via `RAW_BODY_ROUTES` and pinned by AST and router tests.

### Fixed (2026-11-18 — Adaptive session routes no longer read any KeyError as a missing session)

- The adaptive entrainment routes turned every `KeyError` into 404 "Adaptive session not found.", so a programming
  error inside the service read as a missing session. The service now raises `AdaptiveSessionNotFoundError` (a
  `KeyError` whose text is the plain sentence) for a missing or foreign session, and the routes catch only that and
  the authored `AdaptiveSessionRefusal`; any other `KeyError` is a server fault. Route tests assert the exact 404 and
  400 bodies and prove an unrelated `KeyError` is a 500 that does not leak its text.

### Fixed (2026-11-18 — Wearable refusals name the field instead of the parser)

- A malformed date on the Apple Watch daily summary or the six Terra data routes answered 400 with Python's parser
  message ("Invalid isoformat string: …"). It now names the query field: "date must be an ISO date (YYYY-MM-DD)",
  "start_date must be an ISO date (YYYY-MM-DD)" or "end_date must be an ISO date (YYYY-MM-DD)".
- The Apple Watch complication refusal printed a Python list; it now reads "complication_type must be one of:
  hrv_gauge, readiness_ring, recovery_score, sleep_quality, strain_bar" on both hardware API versions.
- Route tests assert the exact response of every wearable, Terra, Huawei, EmotiBit and Apple Watch refusal, including
  the Terra webhook's configuration 503, which keeps its diagnostic for the provider as the commerce webhooks do.

### Fixed (2026-11-18 — Mobile refusals read the same in every process)

- The offline-sync refusal for an unknown action printed a Python `set`, so the order of the allowed actions changed
  from one server process to the next; the platform and HealthKit refusals printed Python lists. They now read
  "action must be one of: create, update, delete", "platform must be one of: ios, android, web" and "Unknown HealthKit
  types: … Supported: …" as plain comma-separated words. Route tests assert all three.

### Fixed (2026-11-18 — Enterprise refusals read the same in every process)

- The patient-data export refusal formatted a Python `set` of formats, so the order of the named formats changed
  from one server process to the next and the text showed set syntax; the unsupported-EHR refusal showed a Python
  list. They now read "Format must be one of: ccda, fhir, hl7" and "Unsupported EHR system; supported: epic, cerner,
  allscripts, athenahealth". Route tests assert the exact response of every enterprise refusal.

### Fixed (2026-11-18 — Audio engine failures no longer show native runtime text)

- The audio routes answered an engine failure with the engine's message as `detail`. The generative engine forwards
  model runtime errors verbatim (input shape, inference and tensor extraction), so ONNX Runtime text — tensor shapes,
  node names, model file paths — could reach the caller, and environmental mixes showed operator diagnostics such as
  "rebuild fluctara_engine". Now the engine's own authored refusals pass through as written, and any other engine
  text is logged while the caller reads "The audio engine cannot render this request right now. Please try again
  later." (generative, environmental mix, soundscape library build, and a native module that cannot load).
- An unknown soundscape source version answered 404 with Python's `KeyError` quoting around the sentence, and the
  routes turned any `KeyError` into a 404. The library now raises `SoundscapeSourceNotFoundError` (a `KeyError`
  whose text is the plain sentence), and the routes catch only that; another `KeyError` is a programming error.
- Unit tests pin the pass-through list to sentences the Rust and Python engines raise verbatim.

### Fixed (2026-11-18 — Commerce and billing 503 answers carry no operator diagnostics)

- Commerce and billing routes answered `503` with the provider's or the configuration's own diagnostic — for example
  that a provider access token, the merchant id, the token custody key or the product mapping was missing — and the
  app and the public purchase pages show `detail` as written. They now answer one fixed sentence per surface
  (purchases, checkout, membership, delivery, provider-confirmed activation) from the new
  `fluctara.api.v1.commerce_unavailable`, and the diagnostic goes to the server log with the route surface. Refusals a
  caller can act on keep their authored text and status; webhook routes keep their diagnostics for the provider.
- Incomplete or invalid object-storage settings escaped the purchase-access dependency as an unhandled 500; they are
  the delivery 503 now. Two `type: ignore` comments in the purchase-access routes are gone: object-storage settings
  are built with explicit types, and the reported checkout environment is the contract's literal.
- API docs (Markdown and Sphinx) name the fixed sentences. The four merchant-id and three custody-key checks now share
  one implementation.

### Documentation (2026-11-18 — Publishing a new branch through the attribution gate)

- `.githooks/README.md` documents how to publish a new branch without the whole-ancestry hold: create the remote
  branch at the published `main` commit first, then push the head, so only the new commits are inspected. The gate
  itself is unchanged; a cached remote ref still never implies clearance.

### Documentation (2026-11-18 — Seat identity of the coordination hooks)

- `.githooks/README.md` explains that the coordination `post-commit`/`post-merge` hooks act as the seat recorded in
  the running worktree's own configuration, that the canonical checkout records the project manager seat, and that
  other seats record theirs in their own worktrees. The canonical checkouts of both repositories now record the
  active manager seat instead of a retired one, so commit announcements and claim releases name the right seat.

### Fixed (2026-11-18 — Coherence-healing calibration anchors on their layer pairs)

- The coherence-healing (Lazarus) Python model keyed its four SCPN calibration anchors one-based, so as array
  indices every anchor sat one layer too high: L1↔L2 = 0.302 landed on L2↔L3, and L4↔L5 = 0.154 overwrote the
  decay value of L5↔L6. The anchors are now zero-based, as in the canonical parameters, the documentation and the
  Rust twin; `build_coupling_matrix` gained its docstring. Regression tests check all four anchors in both
  directions through the public builder and the simulator, the decay baseline above the last anchor, and agreement
  with the canonical SCPN matrix. The model's additive cross boosts and its own frequency table differ from the
  Rust twin by design or by drift; that model question is recorded separately and unchanged here.

### Changed (2026-11-18 — Backend release tooling matches the production host)

- `deploy/release.sh` (new) releases a published commit from the canonical checkout: it refuses a commit that is
  not the tip of `origin/main`, stages the exact `git archive` tree on the host, proves it byte for byte against a
  SHA-256 manifest made from the same Git object, and runs that commit's own `deploy/update.sh` there;
  `FLUCTARA_STAGE_ONLY=1` stages for a first provisioning.
- `deploy/update.sh` now applies a staged, verified tree instead of pulling into a Git checkout, which the shared
  host does not keep: it classifies the release by content, backs up the eight databases, syncs the tree with the
  runtime-only paths protected, rebuilds Rust or rehearses migrations only when those trees changed, dry-imports,
  records `DEPLOYED_SHA`, restarts and checks health. Commands run as the service user with that user's `HOME`
  (cargo and pip state), and the Rust build takes two jobs at low priority.
- `deploy/setup.sh` provisions only FLUCTARA's part of the shared host (no web server, certificates or firewall,
  which the host operator owns): user, Rust toolchain in the user's home, tree, venv, native extension, data
  directories, environment file naming the permanent-access and operator variables, schema, and the API and mail
  drain units with the host's resource limits and proxy-header trust. `deploy/env_file.sh` holds the literal
  systemd EnvironmentFile loader both scripts share.
- `deploy/README.md` and `docs/trust/provenance.md` describe the host and the procedure; 30 hermetic tests drive
  the three real scripts with stubbed system commands and real `rsync`.

### Fixed (2026-11-18 — Deterministic clinical study analysis test)

- The clinical study analysis test enrolled five participants by simple randomisation, so in about 37 % of runs
  one arm had fewer than two assessments and the arm comparison never ran; the combined coverage total then moved
  by 0.01 % between CI runs (98.30 % at d49cf986, 98.29 % on the next run) and failed the new ratchet floor. The
  test now uses block randomisation (exactly two participants per arm) and asserts the summaries, Cohen's d with its
  95 % interval and the t statistic exactly; a second test covers the arm without two assessments.

### Changed (2026-11-18 — Coverage floors follow the measured totals)

- Every coverage gate below 100 % is now a ratchet set to the total the last green CI
  measured (run 44295122405 at d49cf986): the combined gate rises from 97.00 % to
  98.30 % (pyproject, the coverage-evidence workflow and preflight), the
  `scpn/bridge.py` gate from 97.5 % to 97.52 %, and the two integration-runtime gates
  from 99.5 % to 99.80 % and from 99 % to 99.70 %. A floor is raised whenever a run
  measures more and never lowered, until each reaches 100 %.

### Changed (2026-11-18 — Descriptive titles on the public site)

- Short page titles now say what the page holds: the programmes index ("Structured
  Audio Sessions to Download"), collections ("Programme Bundles in Preparation"), the
  Evidence Lens ("Claim States, Results, and Limitations"), the terms of sale ("Buying
  Fluctara Audio Sessions") and every programme page ("`<name>` — Audio Programme —
  Fluctara"). The collections description now states what the page offers (158
  characters). Generators, structured data and social tags follow the titles.

### Added (2026-11-18 — Text and data mining reservation on fluctara.com)

- The public site now states the owner's text and data mining reservation (EU DSM
  Art. 4(3)) in machine-readable form: `robots.txt` refuses 30 training and dataset
  crawlers and adds the IETF AI Preferences group `User-agent: __usage_ai-training`
  (honoured by Microsoft from 2027-02-01) while search crawlers and per-request fetch
  agents stay allowed,
  `/.well-known/tdmrep.json` carries the W3C TDMRep reservation for the whole origin,
  and every page has `<meta name="tdm-reservation" content="1">`. The SEO tool writes
  and validates all three, its self-test gains three controls and runs in the Pages
  workflow, and the upload now includes the dot-directory.

### Changed (2026-11-18 — ort 2.0.0-rc.15 and one shared ONNX environment)

- Raise `ort`/`ort-sys` from 2.0.0-rc.13 to rc.15 (#127 had been closed). rc.15
  makes `Session::builder` take an `Environment` and allows one environment per
  process, with no public accessor for the active one, so an engine that built
  its own would lose every model after the first in a process. The new crate
  `fluctara-onnx` builds the environment once; the generative audio engine and
  the LLM facade build their sessions on it. The LLM facade no longer panics
  when no session builder can be created; it falls back as for a missing model.
- `fluctara-llm` gains its first tests, including one that loads a model in the
  audio and LLM engines in the same process. Only crates that run ONNX models
  depend on `fluctara-onnx`, so `ort` stays out of the other crates' SBOMs.

### Fixed (2026-11-18 — Path-neutral Rust SBOMs)

- The 16 per-crate Rust SBOMs published the absolute checkout directory in every
  workspace package ID and had fallen behind `fluctara-rs/Cargo.lock` (42 stale
  component versions, among them libc, log, serde_json and webpki-root-certs).
  `tools/rust_sbom.py generate` now runs the pinned cargo-cyclonedx 0.5.9,
  rewrites the checkout prefix to `path+file://fluctara-rs` and drops the run
  timestamp and serial number, so regeneration is byte-reproducible; `check` and
  `tests/unit/test_rust_sbom.py` refuse an absolute path, run identity, another
  generator, a version absent from `Cargo.lock` or a missing crate. A
  `Cargo.lock` change therefore needs the SBOMs regenerated in the same commit.

### Fixed (2026-11-18 — Unrepresentable timestamps on nine routes)

- Context events, protocol-package compilation, visual calibrations, sonification
  compilation, Lab exploration create and update, both constraint-compile routes,
  session-history creation and body-profile revisions answered a timestamp whose
  UTC instant lies outside the representable range (`9999-12-31T23:59:59-14:00`,
  `0001-01-01T00:00:00+01:00`) with a 500, for the same reason as the claim routes.
  Their contract validators and the claim contracts now normalise through
  `fluctara.utc_instants.utc_instant`, so each route answers 422 naming the field,
  and the edge-runtime `compile` command reports such a request and exits 2 instead
  of ending in an `OverflowError` traceback. Validators of server-generated
  timestamps, which no request reaches, are unchanged.

### Fixed (2026-11-18 — Claim request refusals)

- Claim submissions, promotions and corrections answered an expiry whose UTC
  instant lies outside the representable range (`9999-12-31T23:59:59-14:00`,
  `0001-01-01T00:00:00+01:00`) with a 500: `astimezone` raised `OverflowError`,
  which Pydantic does not turn into a field error. Every claim timestamp now
  refuses such a value with a 422 naming the field.
- Every route answered a JSON string holding an unpaired UTF-16 surrogate escape
  (`"\ud800"`) with a 500: the 422 detail echoed the input and the response could
  not be encoded as UTF-8. The shared validation-error handler now echoes lone
  surrogates as U+FFFD, as it already stringified non-finite numbers.
- The claim write routes translate only their authored refusals (conflict 409,
  policy 422, integrity 503) instead of catching every exception and re-raising
  the unknown ones; responses are unchanged.

### Security (2026-11-16 — Dependency advisories)

- Raise certifi to 2026.10.23, pyasn1 to 0.6.5, setuptools to 84.2.1 and the
  OpenTelemetry API, SDK and exporters to 1.45.2 / 0.66b2 in every affected
  hash-locked Python requirement file; the 1.45.2 exporters add requests and
  charset-normalizer to the runtime set, and the runtime SBOM records 80 packages.
- Raise webpki-root-certs to 1.0.12 in the Rust lock so bundled roots no longer
  trust the distrusted emSign intermediates (RUSTSEC-2026-0383).

### Fixed (2026-11-16 — Purchase checkout redirect)

- Programme pages now authorise the provider checkout origin in `form-action`
  as well as the API origin. Browsers apply `form-action` to the 303 redirect
  that follows the purchase form, so before this change "Continue to secure
  checkout" stayed on the page without an error. The public site gate requires
  the exact directive, and a new test rejects a page that omits the checkout origin.

### Fixed (2026-10-04 — Bounded planetary octaves)

- Reject periods whose reciprocal overflows before the octave loops can hang:
  native Rust and the raw compiled export return NaN; the Python facade raises
  ValueError with either backend. Preserve every accepted period's octave result.
- Exercise the smallest and largest accepted periods in the public backend
  benchmark and refresh both benchmark guides with source-current measurements.

### Documentation (2026-10-04 — Native physics contracts)

- Document and enforce the complete native coupled-phase API with compiling
  examples for UPDE, PI/closure, SEC, healing-model factors and legacy geometry.
- Align both manuals with actual units, state/history, caller validation and
  numerical limits; preserve algorithms, Python exports and benchmark workloads.

### Documentation (2026-10-03 — Native signal contracts)

- Document and enforce the complete native signal API with compiling examples
  for spectra, persistent filters, EEG bands, HRV, associations, voice and EDF.
- Align both manuals with actual units, boundary handling and heuristic/model
  assumptions; preserve numerical routines, Python exports and benchmark workloads.

### Documentation (2026-10-03 — Native SSGF contracts)

- Document and enforce the complete native SSGF API, including caller shapes,
  model units, spectral history, partial gradients and staged outer updates.
- Add compiling examples and paired linked references; describe native limit
  and gate behaviour while preserving numerical and benchmark workloads.

### Repository hygiene (2026-10-03 — Task projection identifiers)

- Recognise complete multi-segment task IDs in the existing TODO parity command.
- Exercise exact identity, real state drift, marker scope and malformed input
  through the command's actual file and process boundary.

### Fixed (2026-10-03 — SSGF C9 gradient)

- Count the layer-nine row-cost derivative once through both symmetric decoders.
- Use the RBF decoder's actual bandwidth in its Jacobian, including small
  positive bandwidths; preserve the configured cost weights and learning rate.
- Check the public gradients against actual finite differences and repeated
  outer-cycle execution; refresh native and Python runtime comparisons.

### Repository hygiene (2026-10-03 — Git attribution hooks)

- Replace obsolete co-authorship checks with the current authorship and neutral seat contract.
- Check complete outbound commit ancestry and install native hooks without overwriting existing hooks.
- Preserve stored commit-message whitespace so outbound checks refuse padded attribution lines.

### Repository hygiene (2026-10-03 — Documentation ownership)

- Add the missing source ownership header to the native entrainment reference.

### Documentation (2026-10-03 — Native entrainment contracts)

- Document and enforce the complete native protocol API, including band
  boundaries, transition curves, caller preconditions and completion residuals.
- Add compiling examples and paired reference guidance; correct the crate map
  and HTTP descriptions while preserving runtime and benchmark behaviour.

### Documentation (2026-10-03 — Native audio contracts)

- Document every public `fluctara-audio` field, variant and function, including
  buffer semantics, units, state, validation and quality/receipt boundaries.
- Enforce crate-wide documentation errors, add runnable examples and align
  both manuals with the actual planar buffers and analytic spatial processor.
  Preserve runtime algorithms, output shapes and benchmark workloads.

### Documentation (2026-10-03 — Native interchange types)

- Document every public `fluctara-types` field, variant and helper, including
  units, explicit absence, validation limits and external evidence boundaries.
- Enforce crate-wide missing-documentation errors and add compiling public API
  examples and paired manual/reference guidance. Preserve runtime and wire behavior.

### Added (2026-10-03 — Sleep and dream journal)

- Add an authenticated English/Slovak journal for complete reported sleep
  history, frozen dream narratives, cue intentions without output and
  transparent civil-clock preferences/rules, including midnight.
- Add bounded private downloads of currently loaded records, account-change
  cleanup and explicit saved-data readback after an uncertain write.

### Added (2026-10-02 — Geometry lab)

- Add an authenticated English/Slovak SSGF workbench with independent account
  and connection geometry, all native logs and audio intent, explicit private
  JSON export, exact unsigned64 seeds and bounded deliberate execution.
- Persist complete private controls in the existing sealed account store;
  saved controls remain usable without the compiled geometry extension.

### Fixed (2026-10-02 — SSGF transport lifecycle)

- Bound REST geometry to the authenticated account and retained independent
  connection geometry for WebSocket users, with finite parameters and bounded
  per-request/session work. Preserved compiled numerical and audio projections.
- Bound the legacy geometry controls through external scripts, with reset,
  reconnect, cumulative-budget and native-unavailable states under the existing
  content policy.
- Added real account-identity revocation regressions through the existing
  socket epoch guard, preserving current authentication and storage semantics.
- Added real compiled/reference regressions, reproducible wrapper/native
  comparison receipts and aligned manual/API references.

- Remove owned browser fixture bootstrap files and temporary databases after
  graceful shutdown or startup failure; refuse existing bootstrap paths.

- Add the complete account-owned evidence findings workspace: exact source selection, structured observations, immutable corrections/history, explicitly confirmed terminal revisions, read-only proposals, suppression-preserving aggregates and full JSON export. English/Slovak controls retain provenance and do not imply clinical validation or history erasure.

- Add an account-owned progress overview with server-timed rewards, source-labelled session reports, goals and achievement criteria. Correct the API's false monthly metric label to the actual newest 100-record window; preserve existing counters and stored data.

### Fixed — Complete API consumer classification

- Classified every registered product area against actual REST/WebSocket routes
  and the current application snapshot. Unrecorded or unclassified registrations
  now fail the same real-application check across all areas.
- Grouped records by product ownership, retaining existing app/server consumers,
  public route shapes and compatibility retention. Construction decisions remain
  distinct from completed interfaces, external access and qualified measurements.
- Updated the native/manual references and the unchanged 100% record-coverage
  gate to include every product-area data owner.

### Fixed — Reported sleep records preserve their actual provenance (2026-10-02)

- Sleep/dream recording routes and the direct memory facade now agree: manually
  entered minutes do not manufacture a sleep score, clock preferences do not
  manufacture hormones/light exposure, and cue requests do not imply output.
  Historical raw JSON and unknown fields survive; read views label unqualified
  historical origin and unavailable measurements explicitly.
- Bounded declarations and completed records reject invalid subsequent writes;
  repeated completion preserves timestamps. SQL compare-and-swap rejects a
  concurrent lost update. Readback stays current when a caller retains ORM cache
  rows. Reading a clock suggestion no longer saves defaults.
- The retained sleep panel labels reported minutes and editorial tone choices,
  renders unavailable scores, and sends hour zero through the current caller-bound
  circadian route. Recording does not start playback or detection. API references
  now describe the actual 13 operations and unchanged tone catalogue accurately.

### Added — ARSIS editorial listening workspace

- Added read-only owner preferences for durable restore without an empty update,
  retaining opaque scheduling fields and refusing nonfinite scalar updates.
- Added explicit catalogue/suggestion selection, ordered preferences, raw tone
  interpretation through existing listening admission, reported session metadata,
  subjective ratings and source-separated history in the English/Slovak app.
- Preserved unknown/zero distinctions and required actual reload and informed
  acknowledgement after an uncertain append, without automatic retries.

### Fixed — ARSIS observation provenance

- Stopped generating clinical EVS/HRV from session controls or completion.
  Kept old history intact and separately excluded identifiable synthetic rows.
- Separated subjective ratings, supplied session EVS rewards and unverified
  legacy scores across ARSIS, Predictor and closed-loop compatibility routes.
- Preserved missing context and valid zeros; labelled editorial ranks and
  returned null for unqualified readiness/effectiveness predictions.
- Retained public profile/catalogue imports and equal-weight Python/Rust/PyO3
  arithmetic. Retired unused clinical-writer constructor injection.

### Added — Single-neuron workspace

- Added an authenticated application workflow for synthetic simulation,
  frequency-grid and fixed-input comparisons, explicit account settings and
  private JSON export. Saved controls use existing SQL/privacy authorities.
- Preserved the entire uint64 replay seed with additive decimal metadata;
  historical numeric API seeds and the numerical model version remain.
- Declared comparison controls and refused invalid saved clocks before
  persistence. Corrupt settings return a fixed unavailable response.

### Fixed — Reproducible single-neuron simulation

- Declared the normalised synthetic LIF model as `fluctara.lif.v1`, with
  bounded finite input, explicit timestep/seed and complete duration coverage.
- Corrected refractory remainder integration and interval-end spike times.
  Default seed 0 restores reproducible Gaussian simulation in the same runtime.
- Refused inverted frequency sweeps, preserved exact endpoints and admitted
  true zero drive. All three operations identify their synthetic basis;
  model descriptions replace personal stimulus advice.
- Preserved legacy model imports and standard-library-only execution.

### Fixed — Deterministic cymatics

- Unified signed Chladni, polar J0 and inclusive Lissajous geometry across
  Python and Rust under `fluctara.cymatics.v2`, with explicit implementation
  provenance, actual amplitude/damping and phase on x.
- Corrected generated-tone sample times, refused missing spectrum sources and
  preserved explicit silence with no invented peak. Enforced finite resource
  budgets through Python, native bindings, HTTP and WebSocket requests.
- Kept valid stream configuration after fixed input refusals and rechecked
  access expiry before work and output. Existing account-epoch guards remain.

### Fixed — App API ownership

- Synchronised the backend consumption snapshot with the app's placement and
  aspect reading requests, preserving exact source-commit provenance.
- Classified all practice registrations and enforced their mounted ownership
  in the real application registry checks. Retained unconsumed routes require
  complete app workflows and qualification before integration or retirement.

### Fixed — Container environment alignment (2026-09-20)

- `Dockerfile` built the Rust extension on `rust:1.84-slim`, below the
  workspace's own declared `rust-version = "1.85"` with `edition = "2024"`, so
  that stage could not compile this workspace at all while six workflows agreed
  on toolchain `1.98.1`. Aligned to `rust:1.98.1-slim`.
- `Dockerfile` installed `maturin` unpinned while `pyproject.toml` and all four
  hash-locked CI requirement sets pin `1.15.0`. Aligned.
- `Dockerfile` used the floating `python:3.12-slim` tag against CI's exact
  `3.12.14`. Aligned.

### Added — Environment alignment gate (2026-09-20)

- `tools/check_environment_alignment.py` requires every declaration of one tool
  to give one answer, reading the pre-commit revisions, `pyproject.toml` pins and
  floors, every generated hash lock, the workflow toolchain fields and the
  container base images as one set. It additionally refuses a container Rust
  image below the workspace's declared minimum, which comparing the CI fields
  against each other would never notice. Runs in CI static analysis and as
  `make alignment` inside `make preflight`.
- Documented the three public items the new tools added, so the `tools`
  documentation-debt ceiling is met rather than raised.

### Added — Closed-loop control admission and shadow qualification (2026-09-20)

- `fluctara.closedloop.trust` decides whether acquired data may drive a command,
  turning the acquisition monitor's continuity and quality outcome into `admit`,
  `hold` or a latched `off`. A producer restart holds; a producer that stops is
  detected by polling `evaluate_silence`. Schema
  `fluctara.control-admission.v1`.
- `ClosedLoopCoordinator` gates a canonical signal frame before any engine runs.
  A refused frame produces no command and is recorded in `trust_receipts()`,
  which is kept separate from the command-side `history()`. `status()` exposes
  the latched state and receipt count; `start()` re-establishes trust.
- `fluctara.replay.shadow_qualification` replays a recording through the real
  controller and the real gate, with artefact, device-loss and restart faults
  injectable, and judges the run against bounds fixed before it ran. Measurement
  and command receipts stay separate. Records saturation at the controller's
  clamp, per-step latency and its dispersion, and the commanded-beat sensitivity
  to coherence. Schema `fluctara.closed-loop-shadow-qualification.v1`.
- `tools/offline_closed_loop_shadow_qualification.py` generates the evidence
  report, stating the latched state beside the verdict so a tick for correct
  control behaviour cannot be read as a usable recording.
- Documentation: `docs/manual/api/closed-loop-shadow.md` and the matching Sphinx
  page, both wired into the site navigation.

### Fixed — Closed-loop replay window cap (2026-09-20)

- `validate_closed_loop` refuses a `max_windows` below one. A cap of zero left no
  control iteration to summarise and the latency percentile over the empty run
  raised `IndexError` from numpy instead of saying so.

### Fixed — Licence delivery and compliance (2026-09-20)

- `LICENSE` reproduces the GNU AGPL v3 verbatim instead of carrying a link in
  place of the licence text, and `LICENSES/AGPL-3.0-or-later.txt` supplies the
  same document for per-file SPDX resolution.
- Aligned the `LICENSE` copyright statement with the SPDX header every source
  file carries; the previous statement disagreed on both the year range and the
  spelling of the copyright holder's name.
- Split the collapsed `SPDX-License-Identifier` line in `CONTRIBUTING.md`,
  `CONTRIBUTORS.md` and `NOTICE.md`, which had made the expression unparseable.
- Replaced a residual legacy attribution block in fourteen package modules that
  contradicted the canonical header above it, and migrated six benchmark,
  example and validation files that carried no SPDX identifier at all.
- `fluctara-llm`, `fluctara-sc` and `fluctara-wasm` declared no licence; all
  sixteen crates now inherit `AGPL-3.0-or-later` from the workspace.
- Corrected the commercial-licensing contact in `README.md`, which named an
  address that appears nowhere else in the repository and that no mail role
  serves.
- Supplied the required `substitution_atlas` input in the personal-constraint
  compiler benchmark, which could not run, and guarded an unchecked optional
  session in the session-management example.

### Added — Licence compliance gate (2026-09-20)

- `reuse lint` runs as a fail-closed `licence` job in CI static analysis and as
  `make licence` inside `make preflight`, against a hash-locked dependency set
  in `requirements-ci-licence-py3.12.txt`.
- Extended `REUSE.toml` to cover repository dotfiles, citation and archive
  metadata, hash-locked dependency sets, operations and privacy JSON, and the
  notebook; the tree is REUSE 3.3 compliant at 2821 of 2821 files.
- Widened the strict mypy and Ruff scopes to the benchmark, example and
  validation trees, which were previously unchecked.
- Pinned licence delivery by test: the root `LICENSE` must open with the
  verbatim licence document, so a reference cannot substitute for delivery.

### Fixed — CI contract alignment (2026-09-20)

- Kept Stripe-only new checkout fail-closed while exercising signed event ordering
  against a persisted pending session; aligned the questionnaire and ORM schema
  inventory tests with their current public and database contracts.
- Kept current setuptools and added a Python 3.11 resource-resolution shim for
  BrainFlow's native loaders; regenerated the hash-locked CI and runtime SBOM inputs.
- Isolated in-memory account SQLite connections by request thread, made the
  dispatcher log assertion observe its real worker-thread output, and measured
  the median of repeated route latency probes to avoid a single runner pause.

### Changed — Dependency and CI toolchain refresh (2026-09-20)

- Regenerated the hash-locked Python CI environments for supported Python 3.11–3.13,
  browser, documentation, Sphinx and typing lanes from the current compatible
  dependency graph. Kept the governed generated-file headers and aligned the
  installed development environment with the Python 3.12 CI lock.
- Updated the compatible Rust workspace lock, pinned the CI Rust toolchain to
  1.98.1 and its Cargo audit installer to 0.22.2; pinned the CI Python patch
  releases for all supported interpreters; and aligned the Ruff pre-commit
  hook with the Python lock. The SHA-2 0.11 change uses explicit lowercase
  hex encoding to retain existing digest contracts.
- Regenerated the committed Python runtime and per-crate Rust SBOMs from the
  refreshed locks, with the runtime SBOM generator updated to the current
  local uv and CycloneDX tool versions. No production deployment is changed
  by this maintenance.
- Aligned the GitHub Pages deployment action with its verified v5.0.1 commit.

### Security — Eight more health stores seal their rows at rest (2026-09-16)

- At-rest sealing is opt-in per store, so a store is unsealed until somebody remembers — and an audit
  of every persistent store showed that most of the ones holding health data never opted in.
  `predictive` (HRV, heart rate, sleep scores), `sleep`, `therapy` (mood entries and therapy
  sessions), `wellnessai`, `fnirs` (brain signals), `hardwarev2` (device readings), `temporal` (a
  person's own signal history) and `voiceai` now seal like the clinical and analytics stores already
  did. Sealing is transparent on read, so existing plaintext rows keep working and new writes are
  ciphertext.
- A test walks every persistent store and fails when a named health engine stops sealing, or when a
  store starts sealing without being named — so the classification is checked rather than remembered.
- **Still unsealed and awaiting a decision:** about forty engines that hold personal but not strictly
  clinical data — what someone said to the voice assistant, their community messages, their
  purchases, their sessions. Extending sealing there is a deployment question, because a production
  instance without `FLUCTARA_PHI_ENCRYPTION_KEY` would begin failing those writes closed.

### Security — Tracker observations are sealed at rest (2026-09-16)

- The tracker's rows hold heart rate, sleep, mood and the supplements someone takes, and they were
  being written as plaintext JSON while the other protected stores seal theirs. `HealthDataStore` now
  seals its payloads with the same AES-GCM field sealing (`fluctara.db.field_seal`), so a stolen
  database file yields ciphertext, and a production deployment without `FLUCTARA_PHI_ENCRYPTION_KEY`
  fails the write instead of storing a health record in the clear.
- Tests assert the stored column is ciphertext with a key configured, that reads still return the
  note and the value, and that a production write without a key raises rather than persisting.

### Added — The tracker shows the mood journal without copying it (2026-09-16)

- A person who already used the mood journal does not have to enter their mood twice. Journal
  entries are projected on read into observations of the types they carry — mood, energy, anxiety and
  hours slept — marked with `projected_from`, which names the record that owns them and the route
  where they can be changed. Nothing is written into the observation store, so there is never a second
  version of the same afternoon, and editing the entry in the journal changes what the tracker shows.
- Deleting a projected entry through the tracker answers **409** naming the journal instead of
  pretending to delete it. A trend reports `projected_entries` so a reader knows how much of the
  sample came from elsewhere.

### Changed — Provider clients address only what the provider publishes (2026-09-16)

- Three cloud clients called endpoints their provider never published. **Garmin**: the
  `connect.garmin.com/modern/proxy` URLs the Connect website uses for itself; Garmin's documented
  route is the Health API of the Connect Developer Program, which admits organisations and pushes to
  registered callbacks. **Eight Sleep**: the private endpoints of the mobile application. **Abbott
  FreeStyle Libre**: the LibreLinkUp application's endpoints, which Abbott does not document and whose
  licence forbids the reverse engineering that made them known — and reaching them would have meant
  holding a person's LibreView email and password. All three now refuse every operation and name what
  a real integration would need.
- `fluctara/devices/provider_endpoints.py` records, for each provider, the documented authorization,
  token and API base URLs, what access requires (developer credentials, partner approval, or nothing
  published), and where that was read. Checked at each provider's own documentation on 2026-09-16.
- **WHOOP was calling a retired API version**: `developer/v1` is retired and its webhooks removed. The
  client reads the documented `developer/v2` base from the reference module, as Oura, Fitbit, Polar,
  Withings and Dexcom now do for their verified addresses.
- Withings' two documented departures from plain OAuth 2.0 — a comma-separated scope and an `action`
  field on the token request — are recorded with the entry; the generic client does not yet implement
  them, so that provider still needs work before it can exchange a code.
- A simulated wearable connection is now the record's own state rather than credentials written onto a
  client, so a client that cannot reach anything never looks connected.

### Added — The personal wellness tracker records what a person observes (2026-09-16)

- `/api/v1/health-data` is the first slice of the wellness hub the owner approved: a person's own
  record of ratings, readings, sleep, meals and supplements. Every observation carries **where it came
  from** (`provenance`: entered, a device, a connected application, or measured during a session) and
  **what permits keeping it** (`consent_basis`), because a number is read differently depending on
  which of those it is.
- Measured types are readings of metrics the product already defines — the 0–10 self-ratings and the
  device metrics — so a trend over tracker data is worded by the same direction rules as everywhere
  else, and rising stress reads as `declining`. No second catalogue of metrics was added.
- `GET /today` needs the caller's IANA time zone and cuts the day at local midnight; an unknown zone is
  refused rather than quietly answered with the server's day. Moments without an offset, values outside
  a type's bounds, intervals that end before they start or last more than a day, and anything timed in
  the future are all refused with the reason.
- Importing from a source needs an active consent covering that source and type, and a record a source
  sends twice is recognised by its dedupe key and kept once. Withdrawing a consent stops further
  imports and says plainly that it deletes nothing, naming the erasure route. Tracker rows are owned by
  the account in the shared store, so the rights pipeline exports and erases them with everything else;
  integration tests hold that for both operations.
- Bounded per account: 50 000 observations, 200 consent records, 500 observations per response.
- The connectors that would import from Oura, WHOOP, Google Health, Huawei or Garmin are not here; no
  route claims a connected source until one exists.

### Fixed — The legacy biofeedback page reads a route that exists (2026-09-16)

- `static/js/biofeedback.js` polled `/api/v1/biometrics/snapshot` every two seconds. There is no such
  route, so the page answered `Offline` for ever and none of its four cards ever filled. It now reads
  `/api/v1/biometrics/hrv/analyze`, which computes HRV from the caller's own buffered R-R intervals,
  and shows RMSSD, the coherence score, the stress index and the autonomic state — the fields that
  answer actually carries. The former `Stress` and `EEG dominant band` cards named values the page had
  no way to obtain; the EEG card is replaced by the autonomic state, which the same answer provides.
- While the buffer is too short the page says so and names how many intervals it holds; when the read
  fails — a deployment without the compiled engine answers 503 — it says that instead of leaving stale
  values on screen. A contract test parses the panel and checks every call and every field against the
  live route, as the space-weather panel's test does.

### Fixed — One cited set of Schumann resonance modes (2026-09-16)

- Four modules carried their own list and they disagreed: `protocols/cross_modal.py` used 7.83, 14.1,
  20.3, 26.4, 32.5, 39.0 and 45.0 Hz, `api/v1/scpn.py` and `api/v1/multiprotocolentrainmentcompat.py`
  used 7.83, 14.3, 20.8, 27.3 and 33.8 Hz, and the Learn entry kept only the fundamental. Both sets
  appear in print, because a measured peak moves with the station, the day-night cycle and solar
  activity — what was wrong was holding two of them as if each were the value.
- `fluctara/protocols/schumann.py` now holds the five published modes, each with the value commonly
  quoted for it and the range published peaks fall in, and names its sources (Schumann 1952; Balser and
  Wagner 1960; Nickolaenko and Hayakawa 2002). Every surface reads it, including the cosmic frequency
  references, whose Schumann entries now carry the spread in their basis. The harmonics published by
  `/api/v1/crossmodal` are the five cited modes; the two extra values, quoted by nothing we could
  cite, are gone.

### Security — The authorization URL encodes every value (2026-09-16)

- `OAuthClient.get_auth_url` interpolated the redirect URI, the scope string and the state straight
  into the query string. Any value containing a reserved character produced a malformed
  authorization request, and a value containing `&` added parameters of its own — including a second
  `redirect_uri`, which some authorization servers read as the last one given. The URL is now built
  with `urlencode`, and an empty state is omitted rather than sent empty. No provider sign-in is wired
  yet; this is the client the provider work will build on.

### Fixed — Every R-R interval in a heart-rate packet reaches the pipeline (2026-09-16)

- A Bluetooth Heart Rate Measurement packet carries as many R-R intervals as fit in it, and each one
  is a separate beat-to-beat measurement. Every adapter looped over them and assigned
  `payload["hr_rr_ms"]` each time, so only the **last** interval of a packet survived and the rest
  were dropped without a trace. HRV is computed from those intervals, so a resting series measured at
  one packet per second lost roughly half its samples — and no downstream check could see it.
- `WearableAdapter.deliver_hr_notification` now delivers one payload per interval, carrying the heart
  rate and any device-specific field (HeartMath's coherence) on each, and one payload without an
  interval when the packet has none. Polar, WHOOP, Oura, the generic heart-rate adapter, Lief and
  HeartMath all use it.

### Fixed — Device adapters refuse what they cannot reach (2026-09-16)

- A BrainFlow adapter opened whatever board the catalogue entry carried, and an entry with no board
  carries `-1`, which BrainFlow reads as its **synthetic board**. Connecting a FocusCalm — a headband
  with no published protocol and no BrainFlow board — would therefore have streamed generated samples
  under the headband's name. `BrainFlowAdapter.connect` now refuses unless the catalogue records a
  local BrainFlow path for the device, and `FocusCalmAdapter` says so instead of claiming board 44.
- `ApolloNeuroAdapter.connect` set a connected flag without touching Bluetooth, and `start_mode`
  answered as if the band had begun to vibrate. Both refuse with what the catalogue requires; the mode
  catalogue is still readable, because the product names those modes.
- `EmotiBitAdapter`, `SpireAdapter`, `MendiAdapter` and `EmotivAdapter` are payload normalisers with no
  transport of any kind, yet each had `connect()`, `disconnect()` and `is_connected`. They now open and
  close a *session* — `open_session`, `close_session`, `session_open` — which says the normaliser is
  ready and claims nothing about a device. The explicitly simulated EmotiBit path is unchanged.
- `DeviceNotIntegratedError` moved to `fluctara.devices.errors` so an adapter can refuse without
  importing the orchestrator that imports it.

### Fixed — One session and one closed loop per account (2026-09-16)

- `/api/v1/orchestrator/*` and `/ws/orchestrator` shared a single process-wide orchestrator, and
  `/api/v1/closedloop/*` and `/ws/closedloop` a single coordinator. Any signed-in caller could read
  another account's session status and telemetry, abort their session, and start or stop their
  adaptation loop; only one session could exist at a time for the whole deployment, and the REST
  orchestrator routes carried no authentication of their own. Both are held per account now
  (`fluctara.sessions.registry`, `fluctara.closedloop.provider`), bounded like the other live signal
  state, and every surface an account uses resolves that account's own instance.
- `POST /api/v1/orchestrator/tick` is new. A session started over REST could not leave baseline,
  because only the socket could feed it. A tick outside a running session answers the current state
  and changes nothing.
- The session summary claimed three things nothing produced: every one of the sixteen atlas layers
  was listed as a `chakra_activation` whatever happened in the session; the circadian recommendation
  was asked for the literal account `default`, one answer shared by everybody; and the forecast
  called a method that does not exist, so the swallowed `AttributeError` meant `predicted_next_evs`
  was never produced at all. All three are gone, and `cgm_available: true` with it. The digital twin
  that can name a protocol is asked about the account whose session it is, and skipped when no
  account owns the session.
- A session no longer names a device as its signal. Every sample the orchestrator scores arrives in
  a tick from the caller; connecting a device registers it and refuses one this server cannot reach,
  but nothing here reads samples from it. `signal_source` is `client_supplied`, and the catalogue
  status of the connected device is reported beside it as `device_integration`.

### Changed — Customer-facing URLs follow the app origin (2026-09-16)

- `FLUCTARA_COMMERCE_PURCHASE_ACCESS_URL`, `…_PURCHASE_DOWNLOAD_URL` and `…_CHECKOUT_SUCCESS_URL`
  defaulted to `https://api.fluctara.com/...`. They now derive from `FLUCTARA_APP_BASE_URL`, which
  serves the app and the API on one host, so an emailed access link, a download ticket and the
  checkout confirmation all stay on the origin the customer already sees. An explicit environment
  value still wins, and the routes behind the paths are unchanged.
- `deploy/README.md` records the app host and what it proxies, and why the api host stays while
  providers still call the URLs registered on it.

### Fixed — Cosmic frequencies carry their source, and every astrological reading says what it is (2026-09-16)

- The cosmic frequency table was a hand-typed list. Three of its numbers were wrong by orders of
  magnitude — the Moon's orbital frequency by three (4e-10 Hz against 4.24e-7 Hz), the galactic year
  by four (1e-12 Hz against 1.41e-16 Hz) — and three had no referent at all: a "Sirius orbit" of
  1e-4 Hz, five orders away from the 50.13-year binary period; an "Andromeda radial" figure that is
  a velocity, not a frequency; and a 40 Hz "gamma resonance" that is a brainwave target, not a
  cosmic phenomenon. `fluctara.cosmic.frequencies` now holds each reference with its basis, the
  period it was divided out of and the source that documents that period; the unsourced entries and
  the undocumented `schumann_delta` are gone, and the Schumann modes are keyed `schumann`,
  `schumann_mode_2` and `schumann_mode_3`. `GET /api/v3/cosmic/frequencies/{body}` returns the
  basis, the period and the source alongside the frequency.
- `/api/v2/cgp-enhanced/*` returned transit interpretations, retrograde readings, daily forecasts
  and session recommendations with no statement of what they are. Every one of those responses now
  carries the same sentence the other astrological surfaces carry: positions are astronomy, the
  meanings are cultural tradition, not evidence-based science, and not for clinical decisions. The
  sentence lives in `fluctara.cosmic.tradition` and the three routers that had their own copy now
  read it from there.
- `/api/v2/cgp-enhanced/status` reported `status: operational` and `version: 1.0.0` as literals and
  listed its own features; it returns the catalogues it serves and the disclaimer. The transit
  reading no longer reports a fixed `intensity: moderate` — nothing measured an intensity.

### Fixed — An empty register is not compliance, and uncounted usage is not zero (2026-09-16)

- `GET /api/v3/global/compliance/{region_id}/check` answered `compliance_percent: 100.0` and
  `is_compliant: true` for a region with no recorded requirement at all, so a region nobody had
  configured read as fully compliant. The answer now reports `satisfied_percent` and
  `mandatory_requirements_met` as `null` when nothing is recorded, and carries a `basis` saying
  what the answer rests on: requirements an operator recorded and evidence an operator attached —
  nothing audits the deployment or certifies a framework.
- `POST /api/v3/global/partners/{partner_id}/certify` recorded a certification with no author. The
  record and the response now name the operator who declared it.
- `GET /api/v3/global/status` reported `status: healthy` and `version: 1.0.0` as literals; it now
  reports the measured service health and the running version.
- `GET /api/v3/tenant/tenants/{tenant_id}/usage` reported `sessions: 0`, `patients: 0` and
  `api_calls: 0` against tier limits, which a tenant would read as measured consumption. Nothing in
  this service attributes those to a tenant, so they are named under `not_measured` with the reason;
  the member count, which is counted, stays in `usage`.

### Fixed — Monitoring and availability answers come from what is recorded (2026-09-16)

- `GET /api/v2/monitoring/metrics` reported `total_requests`, `total_errors`, `requests_per_minute`,
  `error_rate_percent`, `avg_response_time_ms`, `active_users` and `active_api_keys` from module
  counters that nothing ever incremented, so an operator read zeros and a `healthy` status as if
  they had been measured. The route now reads the Prometheus registry the HTTP middleware writes
  into and reports the requests it observed, the 5xx count, the server-error rate and the mean
  response time; the rate and the mean are `null` while nothing has been observed. When metrics are
  not enabled for the process there is nothing to read and the route answers 501 with what an
  operator would have to turn on. `active_users` and `active_api_keys` are gone — no such count
  exists.
- `GET /api/v2/monitoring/logs` paged an empty list that nothing ever appended to, which reads as
  "no requests were served". It answers 501 and names where the records are: the process access log.
- `GET /api/v2/monitoring/health` returned a hardcoded `healthy` and version `1.0.0`. It now returns
  the service's own health answer — the API line, a `SELECT 1` against the database and the running
  version — shared with the public `/health` route through `fluctara.ops.service_health`.
- The feature-availability aliases (`/api/v3/status`, `/api/v3/phases-36-40/status`,
  `/api/v3/phase6a…6d/status`, `/api/v3/phase13/status`) answered `available: true` with a
  hand-written feature list for every capability they named, including voice biomarkers, a digital
  twin, bone conduction and Garmin, Whoop and Apple Watch integration — none of which this
  deployment can perform. Each alias now reports the route prefixes it stands for and whether they
  are mounted in the running application, and the wearable alias reports each device's integration
  status and requirement from the device catalogue. `/api/v3/status` reports the measured service
  health. No route claims a feature is available any more.

### Security — SDK licence secrets are stored as a digest and compared in constant time (2026-09-16)

- `POST /api/v3/sdk/licenses` kept the generated `api_secret` in the licence record in clear text.
  Anyone who could read the licence store held every integrator's secret. The record now keeps only
  `api_secret_digest`, a SHA-256 digest of the secret; the secret itself is returned once, in the
  issuing response, and is never stored or served again.
- `POST /api/v3/sdk/licenses/validate` compared the presented key and secret with `==`, whose
  running time depends on how many leading characters match. Both comparisons now use
  `hmac.compare_digest`, and the secret is compared as a digest.
- `GET /api/v3/sdk/licenses/{license_id}` never carried the secret and still does not carry the
  digest, so an integrator who loses the secret has to be issued a new licence. The licence store
  lives in process memory, so no licence issued before this change survives to be migrated.

### Fixed — An accessibility audit that scored a hash, and platform counts on the last surfaces (2026-09-16)

- `POST /api/v3/i18n/accessibility/wcag/audit` returned an accessibility score derived from the
  characters of the URL, with failure and warning counts scaled from that number, issues all
  labelled rule 1.1.1 and two fixed recommendations. No page was ever fetched. It answers 501 and
  says what an audit would need; the audit store and its reader are gone, so a stored audit cannot
  be read back either.
- `/api/v3/enterprise/status` listed `hipaa_compliance`, `ehr_integration`, `telehealth` and
  `provider_dashboard` as features beside zero organisations and zero providers. There is no
  enterprise surface behind that path: the status says `not_implemented`, the feature list is empty
  and the reason is stated.
- `/api/v3/tenant/status` counted every organisation and member on the platform for any signed-in
  caller and is operator-only. `/api/v3/i18n/status` and `/api/v3/localization/status` counted every
  account's accessibility profiles; they report the catalogue and the caller's own.

### Fixed — Cloud sync counts one rating per account and keeps its totals to operators (2026-09-16)

- `/api/v3/cloud/protocols/rate` let the same account rate a protocol again and again, each
  rating pulling the average; an account now has one rating per protocol and a second replaces
  the first.
- `/api/v3/cloud/insights` reported shared protocols, ratings and how many accounts had a cloud
  session open to any signed-in caller; it requires the operator role.
- The login route stored the email address the client sent in process memory, where no export or
  erasure could reach it. The session records when it opened; the email is echoed back and not
  kept.
- The module docstring claimed that login accepted any user id without validation and that sharing
  enforced no ownership. Neither had been true since the account-binding work; the description now
  matches the code, and the caveats that are still true stay.

### Fixed — The regulatory surfaces state the rules, not progress we have not made (2026-09-16)

- `/api/v3/clinical-cert/roadmap` published phases with statuses: preclinical "complete", FDA
  510(k) "in progress", and a `current_phase` of `fda_510k`. No submission exists. The roadmap now
  lists the steps of a certification route with the standard or article behind each, and every
  regulatory answer carries `regulatory_status`: no submission, no clearance, no CE marking, and
  the medical-device question undetermined.
- The 510(k) checklist marked items complete (device description, substantial equivalence,
  biocompatibility, labelling); it now lists what a submission contains, with no completion state.
  The EU answer marked every requirement `applicable: true`, deciding a classification nobody had
  assessed; it now lists what Regulation (EU) 2017/745 requires with the article that says so.
- `/regulatory/gap-analysis/{region}` returned three gaps with severities, effort in weeks and a
  readiness score of 0.62 — all fixed values. It answers 501. The v1 compliance-gap calculator
  compares only the items the caller reports against the submission contents, and says so.
- Reimbursement was computed from invented rates (85, 110, 130 US dollars) and payer multipliers
  and published as money; the v1 store returned a flat 0.0. Codes are published without rates and
  a calculation answers 501 with what a real one needs. The certification roadmap's cost estimates
  (250 000 to 500 000 US dollars), its 18 to 24 month timeline and its recommended device class are
  gone.
- All of this reference content is now in one module, `fluctara.clinicalcert.reference`, shared by
  the v1 and v3 surfaces, with its sources named.

### Fixed — The clinical study routes read one questionnaire catalogue, and refuse what we may not use (2026-09-16)

- `/api/v3/clinical` carried its own copy of PHQ-9, GAD-7 and the Pittsburgh Sleep Quality Index with
  hand-written cut-offs. The instruments now come from `fluctara.wellness.questionnaires.catalogue`, so
  bands, sources, licence and availability match the questionnaire surface instead of drifting from it.
- The PSQI is owned by the University of Pittsburgh: free for non-commercial research and education,
  licensed to commercial entities for a fee (checked 2026-09-16 at sleep.pitt.edu/psqi). It is now
  listed as unavailable with that licence, and naming it as a study outcome, recording an assessment
  against it or asking for a score answers 409 — as the therapy surface already does for PSS-10, the
  Insomnia Severity Index and WEMWBS.
- PHQ-9's lowest band is published as `minimal`, the name its authors use, instead of `none`.

### Changed — Platform-wide counts are operator state everywhere (2026-09-16)

- `/api/v3/webxr/status`, `/api/v3/xr/status` and `/api/v3/content/status` join them: they reported how
  many immersive sessions and rooms run across the platform, and how often the whole catalogue had been
  played, to any signed-in caller.
- `/api/v3/spatial/status` dropped `scene_count`, the number of scenes every account held; the geometry
  types and palettes a client needs stay public to signed-in callers.

- `/api/v3/collab-msg/status`, `/api/v3/marketplace/status`, `/api/v2/multiperson/status` and
  `/api/v3/notifications/status` reported counts across every account — channels, messages, people
  online, developers, plugins, installs, rooms, templates, notifications, rules and escalations — to
  any signed-in caller. They now require the operator role, as the health-analytics, community, data
  and tuning aggregates already do. Availability is answered for everyone by the public `/health`.

### Security — Community surfaces publish chosen names, not account identifiers (2026-09-16)

- `/api/v3/community` challenge leaderboards listed every participant's account id with their progress to
  any signed-in caller, in the challenge view, the active list and the per-user list. Rows now carry the
  participant's community display name, their self-reported progress and `is_you`; a challenge names its
  creator by display name.
- `GET /api/v3/community/challenges/user/{id}` answered for whichever account the path named, telling any
  caller which challenges someone takes part in. It answers for the caller and ignores the path segment.
- Chat messages, shared protocols and hosted sessions carried a display name taken from the request body,
  so a caller could appear under someone else's name. The name now comes from the caller's community
  profile; the request fields are accepted for contract parity and ignored, and an account without a
  profile appears as `Member`.
- `/api/v3/community/status` counts across the whole platform and is operator-only. Challenge progress is
  bounded and labelled `self_reported`, chat keeps the most recent 1000 messages per session, and profile
  text fields are bounded.

### Fixed — The Samsung Health client no longer names endpoints Samsung does not publish (2026-09-16)

- `devices/wearables/samsung.py` declared OAuth endpoints under `account.samsung.com` and an API base
  of `data.samsunghealth.com/api`, and fetched steps, sleep and heart rate from it. That host is in no
  Samsung documentation: Samsung Health data reaches an application only through the Android Health
  Data SDK, used by an app whose package name and keystore SHA-256 are registered after a partner
  request (checked 2026-09-16 at developer.samsung.com/health/data/overview.html and /process.html).
- The client keeps its place as the named home of the Samsung path in the device catalogue and refuses
  every read with the catalogue requirement, so nothing presents the integration as closer than it is.

### Fixed — Research data collection says where it is kept, and stops calling a clear an erasure (2026-09-16)

- `DELETE /api/v3/data/user/{id}` was documented as "GDPR-compliant deletion of all user-linked
  data" and answered `deleted: true`, while it only dropped consents and outcomes from process
  memory. It now reports its scope and names `/api/v1/privacy/rights/jobs`, which erases an account's
  data with a receipt.
- Consents recorded here are not in the purpose registry and do not survive a restart. Every answer
  carries `storage_note` saying so and pointing at `/api/v1/privacy/consent`.
- `/status`, `/statistics` and `/population/statistics` counted every account's records for any
  signed-in caller; they now require the operator role. The population answer no longer carries an
  `avg_session_duration` of 0.0 or an empty `most_used_protocols`, because nothing here records a
  session or a protocol.
- Outcomes are bounded per account (10 000) and their context maps are flat and bounded.

### Fixed — The AI-named routes say what they compute, and their stores are bounded (2026-09-16)

- `/api/v3/ai` reported a "predicted achievement" that added two points per past session, an "optimal
  duration" from a curve fitted to nothing, invented optimal and avoid hours with a confidence, an
  account profile of EEG-band "responsiveness" (it was the mean achievement of four goals), hard-coded
  preferences and peak hours, an "adaptation rate" of sessions × 0.05 and a constant "plateau
  threshold", and fleet-wide simulated Q-learning statistics to any signed-in caller. What is left is
  measured or recorded: the score of the supplied biometrics with its basis, the caller's own past
  scores, catalogue hours marked `personalised: false`, and operator-only platform counts.
- `/api/v3/ai-gen` published mean self-ratings as `efficacy_by_goal` with a confidence of 0.3 plus 0.05
  per outcome, and stage "adaptive conditions" nothing acts on. It now returns `mean_rating_by_goal`
  with its basis, no confidence, and stages without invented adaptivity. Templates were an ownerless
  shared catalogue any account could add to and read; each belongs to its creator.
- `/api/v5/ai-content` announced "Stress detected" and "Optimizing for …" from client-sent values and
  returned an always-empty `adapted_parameters`. State labels are published as threshold rules over
  reported values with their basis, adaptations say `applied: false`, and the empty field is gone.
- `/api/v2/natural-language` answered "Starting a focus session." with a confidence of 0.85 while
  nothing started. It now answers what it understood, with `performed: false` and a confidence of 1.0
  or 0.0 from whether a keyword matched.
- Every store in these families is bounded per account (sessions, blueprints, templates, outcomes,
  scripts, conversations) and the free text, context and metric maps they carry are bounded too.

### Fixed — Compliance reports say that nothing was evaluated, and cost nothing (2026-09-16)

- `/api/v3/reporting/checks/run` reported every GDPR, HIPAA and usage check as `pass` with a
  score of 0.92, and `/api/v3/reporting/checks/score` returned a constant 0.92 (or 0.9 plus
  0.01 per template) with the status `compliant`. Nothing inspects the deployment, the records
  or the controls: checks are now listed as `not_evaluated` with the reason, and the score route
  answers 501 instead of an invented regulatory claim.
- Report records (v1 and v3) carry `status: requested`, `content_status: not_generated` and the
  reason, because no document is compiled. `fluctara.reporting.suite`, which no route serves,
  marked every rule `passed: true`; its checks are now unevaluated and its dashboard counts
  listed and evaluated rules instead of a pass rate.
- `POST /api/v1/reporting/reports`, `POST /api/v3/reporting/reports` and
  `POST /api/v3/reporting/schedules/{schedule_id}/run` charged one export unit each for those
  empty records. They charge nothing now; an export unit pays for a deliverable.
- A schedule carries `runs_automatically: false`: nothing runs a schedule on its own.

### Fixed — Health analytics words trends by direction and keeps platform totals to operators (2026-09-16)

- `/api/v3/health-analytics` called every rising series `improving`, so a rising stress index or resting
  heart rate read as improvement. Each category now carries a direction
  (`fluctara.analytics.metric_categories`) and the wording comes from the shared predictive trend rule.
- A forecast multiplied a per-reading slope by days and called it `slope_per_day`, and carried a
  `confidence` of 0.3 + 0.03 per sample. It now fits recorded time in days, needs 3 readings spanning a
  day (400 with the counts otherwise), returns per-day `predicted_values`, `method`, `samples_used`,
  `span_days` and `forecast_from`, and no invented confidence.
- A risk level was published as `critical` with nothing saying what produced it; the level now carries
  `method` and a `basis` that names every threshold and weight and states they are product design values,
  not clinical cut-offs.
- `/status`, `/risk/distribution` and `/population/summary` served the counts and risk distribution of
  every account on the platform to any signed-in caller; they now require the operator role, as the
  equivalent predictive population route does.

### Security — Voice command history belongs to the account that spoke it (2026-09-16)

- `/api/v1/voice` and `/api/v3/voice` kept one shared command log: `GET /history` served every
  account's spoken text to any signed-in caller, and `DELETE /history` deleted all of it for
  everyone. The v1 log was persisted, so it accumulated across restarts. Each account now has its
  own history, owned by it, which also carries the text into that account's personal-data export
  and erasure; the rows the shared log left behind are never read again.
- Bounds: command text is limited to 1000 characters, a history keeps the most recent 500 commands
  per account, and the history limit is 1–200.
- `/api/v3/voice/execute` answered `executed: true` although no route starts a session, changes
  audio or reaches a device; it now answers `executed: false` with
  `reason: parsed_only_no_action_performed`. `/api/v3/voice/status` reported the shared log's size
  and now reports the caller's own. The compatibility routes use the same persisted parser as v1
  instead of a process-wide one that was lost on restart.

### Added — Sessions earn XP, coins, streaks and achievements from server-measured time (2026-09-16)

- Nothing awarded XP, coins, streak days or achievements: the client award routes were removed
  on 2026-09-15 and the session orchestrator had called a method that does not exist.
  `POST /api/v1/gamification/sessions/{history_id}/award` now awards the caller for one of its
  session-history records.
- Delivery receipt events record `received_at`, the server time each checkpoint was accepted,
  inside the authenticated event chain; changing or removing it fails verification, and events
  stored earlier keep verifying. Awards read only these times: per channel from `delivered` to
  the next `stopped`, channels merged, capped at the compiled session duration.
- Time an earlier award covered earns nothing again, so repeating the call or overlapping
  sessions cannot multiply rewards. 10 XP per whole minute and one coin per 5 minutes up to 4
  hours a UTC day; a session counts once at 60 seconds of its own new time; a UTC day with 60
  covered seconds is an active day, and `streak_days` is the run ending today or yesterday.
  Receipts older than 48 hours earn nothing.
- Progress adds `sessions_completed` and `listening_minutes`; `streak_days` is derived from the
  active days instead of a stored number. Achievements for sessions and streaks are earned in
  the same write; the others have no server-side count yet and carry `evaluated: false`.
- The session screen reports natural playback end as a stop and requests the award after each
  stop.

### Fixed — Wellness scores say what they are, and crisis risk is no longer scored (2026-09-15)

- `/api/v1/wellnessai` and `/api/v3/wellness-ai` scored a "crisis risk" (up to `critical`, with
  `requires_attention`) from two to four hand-weighted numbers. A number cannot tell anyone they are
  safe; crisis risk is now refused with 400 and crisis contacts, and is listed as `not_scored`.
- Trends called rising stress and anxiety "improving": v3 compared half-means for every metric,
  v1 fitted a slope over reading index. Both now use the predictive-health trend rule over the
  window's values, worded by each rating's direction (`fluctara.wellness.self_ratings`), and v3's
  `window_days` is applied.
- Trajectories were invented: v3 added a sine wobble to one score, v1 decayed a score towards 5.
  A trajectory now extrapolates the caller's own recorded ratings (least squares over time,
  clamped to 0–10) and is empty, or lists the type in `insufficient_history`, until three ratings
  span a day.
- Predictions carried a `confidence` that only counted the supplied features; recommendations
  carried invented `expected_impact` and `confidence`; v3 model info claimed "Real-time with batch
  learning". These are removed or corrected, and every fixed-weight score now carries `method`
  (`fixed_weight_rule`) and `basis`. An unknown prediction type is 400 instead of a neutral 5.
- Recommendation and insight texts no longer claim "evidence-based" or "anti-inflammatory" effects,
  a baseline or a trend they never computed, or a "brainwave state"; nutrition advice is kept as
  plain meal and water habits pending the planned nutrition and supplements section.
- v1 accepted any metric name, value, timestamp string and batch size; an unparsable timestamp
  later failed the dashboard. Requests are bounded, timestamps must be ISO-8601, each account keeps
  its latest 10 000 values, and stored values with a bad timestamp are skipped. The session
  orchestrator's call to a non-existent wellness risk method is removed.

### Safety — Questionnaires follow their published scoring and self-harm language gets crisis contacts (2026-09-15)

- `POST /api/v3/therapy/session/{id}/message` recognised suicide language, raised the crisis level
  and still replied "I hear you. Let's explore that feeling together."; `/api/v1/therapy` replied
  with US numbers only (988, Crisis Text Line). Both now answer with crisis contacts checked on
  2026-09-15 at their sources — Switzerland 143 and 147, Slovakia 0800 800 566, Germany
  TelefonSeelsorge, Austria 142, UK and Ireland Samaritans 116 123, US 988 — emergency numbers
  (112 in the EU, 144 or 112 in Switzerland, 999 or 112 in the UK, 911 in the US) and the Find A
  Helpline directory; an optional `region` selects the caller's numbers, and the response carries
  them as `crisis_support`. `/crisis-resources` lists the same contacts.
- The self-harm rule (`fluctara.wellness.crisis_support`) matches a wider English phrase list as
  whole words; the v1 distortion matcher matched any word of a distortion's identifier, so "or" in
  "work" flagged all-or-nothing thinking in almost every message. Distortion cues are now whole-word
  phrases (`fluctara.wellness.distortion_cues`).
- PHQ-9 answers of 15–19 were labelled "severe" on v3; they are moderately severe as published.
  Any PHQ-9 answer above zero on item 9 (thoughts of self-harm) now returns a
  `self_harm_thoughts_reported` flag and crisis contacts whatever the total.
- Answers were not validated: v1 and v3 scored any integers (for example 100 per item, negatives,
  or the wrong number of answers on v1). A response set must now answer every item with an allowed
  value (422 on v1, 400 on v3).
- PSS-10 was summed without reversing items 4, 5, 7 and 8, WEMWBS scores below 40 were labelled
  "minimal" and 70 was the only "high" score, and the item wording of PSS-10, ISI and WEMWBS was
  paraphrased. PSS-10 has no published cut-offs and WEMWBS none either. Their commercial use needs
  permission (PSS-10) or a licence (ISI, WEMWBS) that Fluctara does not hold, so they are listed
  with the reason and refused with 409; their scoring rules are recorded, and progress rescored
  from stored responses reads earlier results correctly. The `PCL5` measure name without a measure
  is removed.
- Exercises carried unsourced "strong"/"moderate" evidence grades, shown in the app; they are
  removed. Request text and lists on both surfaces are bounded (4 000 characters for messages and
  thoughts, 32 profile entries of 256 characters), and a non-text affirmation seed no longer
  causes a server error.
- The legacy dashboard labelled template replies "Therapist", inserted messages unescaped and read
  a session field the API does not return; it now says "Scripted reply", escapes every string and
  reads the session id.

### Security — Rewards are written by the server, never awarded by a request (2026-09-15)

- `/api/v1/gamification` let any signed-in account add itself unlimited XP and coins
  (`/xp/add`, `/coins/add`), extend its streak (`/streak/update`), set any leaderboard value under
  any score key (`/leaderboard/update`) and create challenges with any reward. These routes are
  removed, and challenge creation requires the operator role. Nothing on the server awarded XP for
  a session either: the session orchestrator called a method that did not exist; that call is
  removed. Awarding for completed sessions is not switched on yet, and the rewards screen says so.
- The v1 reward routes listed unlockables and partner rewards from stored rows that nothing wrote,
  so both lists were empty, while the in-memory rewards code beside them carried "10 premium audio
  protocols", a "10% subscription discount", "Plant a Tree" and partner offers from Headspace, Oura
  and Calm, none of which existed; a purchase answered `purchased: true` without deducting coins
  and a redemption confirmed any identifier. `/rewards/unlockables`, `/rewards/purchase/{id}`,
  `/rewards/partners` and `/rewards/redeem/{id}` are removed with that code. `/api/v3/gamification/rewards/redeem` issued voucher codes for invented "25% off
  Calm" and "CHF 50 off Oura" offers paid with a balance named by the client; partner rewards are
  now empty and every redemption is refused. Partner rewards will exist only through a partner
  programme with signed agreements.
- The global leaderboard published account identifiers (the app showed their first eight
  characters). It now lists only accounts that opt in under a display name (2–32 characters, no
  invisible characters, no `@`), ranked by the XP the server holds, with no account identifier.
- Friendship needs both accounts to ask; `/api/v3/gamification` wrote the relation into the other
  account without its consent. Challenge views show a participant count and the caller's own
  progress instead of every participant's account id; progress is self-reported, bounded and
  credits no reward.
- `/api/v3/gamification`: XP, coins, streaks and achievement checks are operator adjustments;
  earning an achievement now credits its XP and coins; purchases spend the stored balance once per
  unlock; the leaderboard score follows stored XP.

### Fixed — One level curve and honest skill trees (2026-09-15)

- The progress record computed `level = 1 + xp // 1000` while `/levels` published a different curve
  whose last two levels both required 60 000 XP, and `/progress/level` reported 0 XP to the next
  level at every 1 000 XP boundary. Every level now comes from one 20-level curve
  (`fluctara.rewards.levels`) and `/levels` gives the span to the next level.
- Skill-tree nodes promised "attention span +10%", "stress recovery −15%" and features that do not
  exist, and unlocking one spent XP and lowered the level. Nodes are now progression markers that
  claim no effect, and unlocking spends no XP.
- The achievement catalogue and the caller's earned achievements were read from rows nothing wrote,
  so both were always empty; they come from the catalogue in code.
- Rewards code is organised by responsibility: `fluctara.rewards.levels`, `achievements`,
  `skill_trees`, `challenges`, `leaderboard` and `store`, with routes in
  `fluctara.api.v1.rewards`; the in-memory `GamificationSuite` and `ORMGamificationStore` are
  removed. Stored progress keeps the `gamification` engine name.

### Security — Compatibility routes act only on the signed-in account (2026-09-15)

- `/api/v3/advanced-ai`, `/api/v3/wellness-ai` and `/api/v3/analytics` took the account from the
  request's `user_id` (path or body) instead of the token, so any signed-in account could read and
  change another account's coach chat history, birth date and learned patterns, wellness values and
  dashboard, and session history, goals, insights and exports. A request naming another account is
  now refused with 403; a request naming none acts on the caller. The data was held in process
  memory only.
- Selecting the advanced-ai provider (`POST /api/v3/advanced-ai/config/api-key`) changed a
  process-wide setting for everyone and now requires the operator role.
- Per-account stores are bounded: 200 chat entries, 10 000 wellness values, 10 000 analytics
  sessions, goals and insights; a chat message holds at most 4 000 characters and a wellness batch
  at most 500 points, validated as a whole before anything is stored.
- `/api/v2/coach` took the account from the path or body the same way, so any signed-in account
  could read and overwrite another account's coach preferences, statistics, insights, progress,
  sessions and ratings; it is bound to the token as above. `/api/v3/coach` kept every account's
  sessions under one shared key, so each account's fingerprint, insights and state mixed everyone's
  sessions; each account now has its own. Coach stores hold at most 10 000 sessions and 10 000
  ratings per account, stored text fields are length-bounded, and a refused preference update no
  longer creates a profile.
- `POST /api/v1/predictive/cohorts/{cohort_id}/members` enrolled whichever account the body named,
  and cohort reads returned every member's account id to any signed-in account. A caller now enrols
  and withdraws only itself (naming another account is refused with 403, for operators too), and the
  answer carries the member count and the caller's own membership. Defining, listing and reading
  cohorts and `GET /api/v1/predictive/population` require the operator role; cohort names hold at
  most 128 characters, descriptions 2 000 and criteria 64 keys.

### Fixed — Predictive health uses one metric vocabulary with each metric's direction (2026-09-15)

- The `/api/v1/predictive/metrics` catalogue offered `evs`, `hrv_rmssd`, `hrv_coherence`,
  `session_duration` and `adaptation_count`, while risk assessment and the population summary only
  counted `hrv`, `evs_score`, `heart_rate`, `stress_index`, `mood_score`, `focus_score` and
  `pain_level`; readings recorded under catalogue identifiers never reached either, and any string
  was accepted as a metric type. One registry now defines eleven metrics with unit and direction;
  any other metric type is refused with 422 when recording, reading, or asking for a trend or
  forecast. Stored units come from the registry.
- Trends treated every rise as improving, so falling stress or pain read as "declining" and raised
  the risk level. Trends are now worded by direction (`improving`/`declining`, or `rising`/`falling`
  for neutral metrics) from the fitted change as a percentage of the mean, with the continuous
  monitor's thresholds (5 %, heart rate 3 %), instead of one absolute slope of 0.05 for every unit.
- The risk rule counted a stable metric as 0.3 of a risk factor, so an account whose metrics were
  all stable was "moderate". The level now follows the share of declining metrics with a
  direction, and the answer states its `basis`, `declining_share` and `metrics_assessed`.
- Forecasts extrapolated per reading while calling the steps days, and reported a `confidence`
  that was only the number of readings divided by 30. They now fit against recording time in days,
  need three readings spanning a day, and report `slope_per_day`, `samples_used`, `span_days`,
  `forecast_from` and `method` instead of `confidence`.
- Trends, forecasts, risk and the population summary read every stored reading instead of the
  newest 100 rows across all types; reading metrics filters by type before the limit and returns
  the newest first. `limit`, `window` and `horizon_days` are bounded, and `source` holds at most
  64 characters.
- The predictive API reference (md and rst) is rewritten from the code.

### Fixed — Simulated EmotiBit has no invented address (2026-09-15)

- `GET /api/v2/emotibit/discover` listed the simulated EmotiBit with the private address
  `192.168.1.44`, an identifier no device has; `ip_address` is now `null`.

### Fixed — CGM profile hours and report window (2026-09-15)

- `GET /api/v2/cgm/agp` grouped readings by UTC hour, so for a person in Central European time
  the ambulatory glucose profile was shifted by one or two hours. It now groups by the hour in
  the IANA time zone `tz` (default `UTC`, daylight saving included, unknown zones 422) and names
  the zone in `time_zone`.
- `GET /api/v2/cgm/daily-report` labelled the last 288 readings with the server's local calendar
  date. It now names the first and last reading used in `window_start` and `window_end` (UTC).

### Changed — CGM adaptation answers as a rule, not as advice (2026-09-15)

- `GET /api/v1/cgm/adaptation` returned `optimal_session_window` ("post-meal 60–90 min",
  "anytime", "wait 30 min") without any source, next to "Hypoglycaemia detected — pause
  entrainment, alert user", a detection and an alert that do not exist. The window is removed;
  `severity` is replaced by `glucose_range` (`below_range`, `in_range`, `above_range`), the
  recommendation states the rule ("Below 70 mg/dL: the rule pauses entrainment"), and `basis`
  names the International Consensus on Time in Range as the source of the 70 and 180 mg/dL
  thresholds and the actions as this application's rule, not medical guidance.

### Fixed — Session orchestrator names its signal source (2026-09-15)

- `/api/v1/orchestrator/start` and `/ws/orchestrator` turned a device type the catalogue does not
  list (for example `muse` or `crown`) into the synthetic EEG device without saying so. Such a
  device type is now refused: 422 over REST, an error frame over the WebSocket.
- Start, status, every telemetry event and the session summary carry `signal_source`: the
  catalogue integration status of the connected device (`simulated_unqualified` for synthetic
  EEG) or `client_supplied` for data sent in WebSocket ticks.
- A device the server cannot connect answered 409 but left a session identifier behind; the
  orchestrator now stays idle with no session.
- An invalid start field over the WebSocket (unknown device type, a non-positive or non-numeric
  duration) closed the socket with an unhandled error; it now answers an error frame naming the
  field and keeps the socket open.

### Fixed — EVS and biometrics state belongs to the signed-in account (2026-09-15)

- `/api/v1/evs` kept one scorer and session clock, and `/api/v1/biometrics` one HRV buffer and
  closed-loop controller, for the whole server process. Every signed-in account fed and read the
  same state, so one person's EEG samples or R-R intervals changed another person's baseline,
  snapshots, session summary and HRV analysis. Each account now has its own instances, held in
  memory for up to 1024 accounts and 30 idle minutes.
- `POST /api/v1/evs/samples` and `/baseline/sample` accept at most 65 536 voltages per request,
  `GET /api/v1/evs/history` accepts `n` from 1 to 10 000, and coherence series are capped at
  65 536 values; all were unbounded.
- `GET /api/v1/evs/samples` always answered an empty list; it returns the recent snapshots.

### Security — Subscription checkout cannot redirect the payer off the app (2026-09-15)

- `POST /api/v1/billing/checkout/session` passed the request's `success_url` and `cancel_url` to
  Polar or Stripe unchecked, so a provider checkout link created by any signed-in account and
  opened by someone else could send them to an arbitrary site after paying or cancelling. Both must now have exactly the scheme and host of
  `FLUCTARA_APP_BASE_URL` (default `https://app.fluctara.com`) and at most 2048 characters;
  anything else is refused with 422. The app sends neither field and is unaffected.
- The billing API reference no longer shows a `user_id` body field or an `ENTERPRISE` checkout tier;
  the account comes from the token and self-service checkout offers Premium and Pro.

### Fixed — Default customer URLs lead to pages that exist; no plain-HTTP CORS origin (2026-09-15)

- Without an override, emailed purchase access links pointed at `https://fluctara.com/purchase/access/`
  and Polar's success redirect at `https://fluctara.com/purchase/confirmation`; the website has
  neither page and both answered 404 on 2026-09-15. The defaults are now the server's own
  access-link exchange (which the storefront runbook already required) and confirmation page, and the
  cancel return URL names the programme directory without a redirect. A test resolves each default
  against the routes and website pages that serve it.
- Stripe subscription checkout returned to `https://fluctara.com/app/billing`, which does not exist;
  it now returns to the app's membership screen, as Polar checkout already did.
- The default CORS origins allowed `http://app.fluctara.com` with credentials; only HTTPS origins
  remain.

### Fixed — Space weather is measured or absent, never invented (2026-09-15)

- Without the live NOAA feed, `/api/v1/spaceweather/current` answered with a randomly generated Kp
  index and solar wind labelled `simulated`, and the app showed them as current conditions. It also
  derived a "Schumann resonance" and a "cosmic-ray flux" from Kp by formula, and scored an
  "entrainment outlook" with confidence and suggested frequencies. The route now returns the
  estimated planetary Kp and solar wind measured by NOAA SWPC, or no values and the reason; the
  Schumann resonance and cosmic-ray flux are listed as not measured; no outlook or recommendation
  is made.
- The live solar-wind parser read the newest row of a product that interleaves several spacecraft.
  On 2026-09-15 that row came from an inactive spacecraft, with a proton density 25 times the
  operational one. Only rows NOAA marks active are read, and the spacecraft is reported.
- The storm scale stopped at G4; Kp 9 is now G5.
- Per-user "correlations" computed from Kp alone, space-weather recommendations, the HRV impact
  estimate, the Schumann compatibility route and `/api/v1/hrv/adjust` answer 501. History is empty
  instead of synthesised. Alerts state storm level and solar-wind speed without session advice.
- HRV–Kp correlations report Pearson's r with its two-sided p-value, leave out metrics that were not
  supplied instead of filling them, report an undefined coefficient as null, and no longer pair
  readings with a fixed Schumann frequency or a Kp-derived cosmic-ray value.
- The session orchestrator no longer switches to a grounding protocol during a geomagnetic storm; it
  records the conditions measured when the session starts, read once so that no sample waits on the
  feed. The CGP space-weather route serves the same observation.
- The static dashboard's space-weather panel read fields the route never returned and always showed
  the storm level as "quiet", and requested alerts with a method the route rejects. It now shows the
  measurement or the reason there is none and the evaluated alerts, with values set as text.

### Fixed — EEG band powers count every frequency once and SMR targets can verify (2026-09-15)

- The engine measured beta from 15 Hz while the API and the ported CCW source define it from 13 Hz,
  so power between 13 and 15 Hz counted in no band. It also included both edges of every band, so
  a spectrum bin at exactly 4, 8, 13 or 30 Hz counted in two bands. Band powers are now the five
  contiguous half-open bands delta [0.5, 4), theta [4, 8), alpha [8, 13), beta [13, 30) and gamma
  [30, 100] Hz, and the total is the spectrum's power from 0.5 to 100 Hz.
- The sensorimotor rhythm, 12–15 Hz, is now measured as `smr` beside the five bands. It overlaps
  alpha and beta, so it is not part of the total or the dominant band. EEG band-power results, EVS
  baselines and EVS snapshots carry it, and `GET /api/v2/eeg/bands` lists it.
- An EVS target between 13 and 15 Hz classifies as SMR, and the engine answered zero power for SMR,
  so such a target could never score above 40 or verify. It now scores against the SMR sub-band.
- `EVSConfig.artifact_threshold_uv` was accepted and ignored: the scorer always rejected windows
  above 150 µV. It now uses the configured threshold. The 150 µV default was attributed to Welch
  (1967), a paper on spectral estimation; the citation is removed.
- The EVS theory page described Welch averaging, a signal-quality term in the score, a percentage
  relative increase, five-band targets and endpoints the API does not have. It now states the
  single Hann-windowed FFT, the exact composite, confidence and grading rules, both band models,
  the real endpoints, and that the routes keep one scorer for the whole server process.

### Changed — Maintenance (2026-09-15)

- `fluctara.evs.scorer` carried a lint suppression for an import it uses; the suppression is gone
  and every public member of `EVSScorer` now documents its contract, including that a target
  between 13 and 15 Hz cannot score above 40 and that a short baseline inflates relative increases.
- The Rust workspace listed `fluctara-sc` twice and `fluctara-llm` three times in `members`; each
  crate is now listed once. The 16 workspace members are unchanged.

### Added — API surface ledger (2026-09-15)

- Every lazy router registration (215) and every route mounted outside the registry (8) now has a
  record in `fluctara.api.v1.surface_ledger_records`: product area, disposition (`in_app`,
  `server_only`, `port`, `finish_then_port`, `retire`, `owner_decision`, `triage_pending`),
  consumers other than the app, and the reason for every decision. It is the basis for moving each
  capability into the app and retiring what nothing uses.
- Use by the app is derived, not declared: a copy of the app's consumption snapshot
  (`app_api_consumption.json`, from `fluctara-app` commit `7e6c749`) is matched against the
  flattened routes by intersecting path patterns, so an unresolved part of an app request can
  never make a used route look unused. The public website's forms and links in `docs/site` are
  read the same way.
- Tests fail when a registration or server route has no record, when `in_app` disagrees with what
  the app reaches, when the website reaches a record that does not name it, when an app or website
  request reaches no mounted route, when two registrations mount the same operation, and when the
  `triage_pending` count leaves its measured ceiling (162).
- `tools/check_app_api_consumption.py` compares the copy with the sibling app checkout and updates
  it on request.
- The lazy-registry page listed 74 routers and startup figures from when the registry was
  introduced; it now states the current 215 registrations and the budgets the startup tests
  enforce.

### Documentation — Device claims match the catalogue (2026-09-15)

- README, architecture notes, roadmap and the user guide claimed 30 or "30+" device integrations
  and described cloud, HealthKit, complication and biofeedback integrations that do not exist.
  They now state the catalogue: 30 device types, of which OpenBCI Cyton, Muse 2, Muse S and
  Neurosity Crown connect through BrainFlow on a local installation, unqualified; two are
  simulated; the other 24 are not integrated, each with its requirement. The claim registry row
  now names a command that verifies the count.
- The connect examples in the user guide, the first-session guide and the closed-loop tutorial
  sent a `params` object the API does not accept, omitted the account token, and described the
  synthetic source as band-realistic with configurable artefacts. They now use the real request
  fields, the capability descriptor for physical devices, and describe the synthetic sine with
  noise.
- The threat model and data-flow notes said provider OAuth tokens are held server-side and device
  clouds receive token exchanges and biometric pulls. No device-cloud client is wired; they now
  say so.

### Fixed — Glucose routes no longer invent readings, alerts or clinical findings (2026-09-15)

- `GET /api/v1/cgm/adaptation` drew a random glucose value and trend on every request and could
  report "Hypoglycaemia detected — pause entrainment, alert user". It now applies the rule only to
  `glucose_mg_dl` and `trend` supplied by the caller and answers 501 without a reading.
- `/api/v2/cgm` generated a 24-hour glucose trace on the first read even when nothing was
  connected and served it as the account's data. Readings now exist only after
  `connect/simulated`, carry `simulated: true`, and are discarded on disconnect. The AGP curves
  came from fixed sines and are now each hour's median and quartiles of the readings, with the
  real span; the unsourced estimated A1c is replaced by the glucose management indicator; the
  fixed "detected" dawn-phenomenon and post-prandial patterns are gone (`/patterns` answers 501).
- `GET /api/v2/cgm-report/generate` built the account's report from a synthetic trace labelled
  `dexcom_g7`, with recommendations. It answers 501; `generate-from-data` still reports on sent
  readings, and its HTML now escapes every value.
- Malformed readings on `/api/v1/cgm/summary`, `/hourly` and `/export/csv` caused a server error;
  they are now 422. The hourly profile reported 0 mg/dL for hours without readings and failed on
  an hour such as `24`; empty hours are `null` and such timestamps are skipped. The CSV export
  quotes values and neutralises cells a spreadsheet would run as formulas.
- `/api/v1/cgm/demo-readings` is a fixed labelled demonstration day instead of random values.

### Fixed — `/api/v2/eeg` no longer records generated EEG under a real device's name (2026-09-15)

- Connecting any catalogued EEG type, such as `muse_2`, succeeded, and the session then reported
  band powers, peak frequency and an entrainment ratio from a signal generated at the target
  frequency, labelled with that device. Only the simulated source connects now; a physical EEG
  type answers 501 and points to `/api/v1/devices`. Snapshots, summaries and the stop answer carry
  `simulated: true` and state that the numbers describe the generator.
- Without the Rust engine, band powers came from a curve centred on the target frequency and the
  peak was the target itself. The Python path now computes the engine's Hann-windowed spectrum
  and matches it to within 1e-9 relative. A target below 0.5 Hz maps to delta instead of alpha.
- The device list states each EEG device's integration and whether it connects on this route.

### Fixed — FocusCalm, Apollo Neuro and standalone device routes no longer invent devices (2026-09-15)

- `/api/v1/focuscalm` minted a "connected" headband on every request, returned fixed calibration
  baselines and computed focus and calm scores from a sine of the elapsed time. FocusCalm has no
  published protocol and no BrainFlow board: scans now find nothing, connecting, calibrating and
  starting a session answer 501 with that requirement, and device and session ids are 404.
- `/api/v1/apollo` returned a stub device with a made-up Bluetooth address and ran vibe sessions
  with no device. Scans find nothing, connecting and starting a vibe answer 501, and session ids
  are 404. The recommendation says it comes from a fixed table that ignores `hrv` and `stress`.
- The standalone `/api/v1/devices` and `/api/v3/devices` routes returned fixed scan results and
  serial ports, created connected devices for any id or name, and served heart rate, HRV, EEG and
  PPG values computed from sines of the clock, a random calibration noise floor and fixed library
  versions. They now store nothing: connecting, sample reads, calibration and port listing answer
  501; lists and counts are empty; `/available` and `/eeg/supported` come from the device
  catalogue; `/libraries/status` reports the installed BrainFlow and bleak packages.
- Refusals for catalogued devices take their requirement from the device catalogue.

### Fixed — Hardware v2 routes no longer accept any token as a provider connection (2026-09-15)

- `/api/v1/hardwarev2` and `/api/v3/hardware-v2` stored any string as an Oura, WHOOP, Garmin,
  Polar or Apple Watch access token, reported the provider as connected, and returned readiness
  and recovery values computed from a hash of the user id and the date. No provider client
  exists. Connecting, Oura readiness, WHOOP recovery, Apple Watch complications and standalone
  sessions now answer 501 with the provider and what the operator would need; a token is neither
  stored nor echoed.
- The provider list dropped its fixed `accuracy` figures and capability flags, which no
  measurement or code backed, and states each provider's `integration` and `requirement` from the
  device catalogue. The v3 root status reports `available: false`.
- Connections and sessions stored by earlier versions stay readable by their owner and can still
  be disconnected, but are reported as `unverified` and `not_recording` instead of connected and
  active. An unknown provider in a status request is 404.
- The operator dashboard's Wearables v2 panel no longer asks for a token or fetches readings; it
  shows each provider's status and requirement and can disconnect a stored connection. The devices
  panel lost a token-pairing prompt that nothing called and that posted to the same refused route.

### Fixed — Wearable compatibility routes no longer invent provider connections (2026-09-15)

- `POST /api/v2/wearables/auth/callback` and `POST /api/v2/huawei/auth/callback` turned any
  code into a stored "authenticated" connection with made-up access and refresh tokens, although
  no Garmin, WHOOP or Huawei token exchange exists. Both callbacks and both `auth-url` routes now
  answer 501 with the provider, `integration: not_integrated` and what the operator would need.
  Only connections created by `connect-simulated` exist, and every generated value and summary is
  marked `simulated: true`.
- `POST /api/v2/dexcom/connect` asked for a Dexcom user name and password, kept them in memory
  and then served generated glucose readings as the account's data. The route reads no body now;
  connecting, current and historical readings and polling answer 501, and the status route says
  that no connection exists.
- Terra data routes returned generated sleep, activity, body and nutrition values for users added
  by a real Terra webhook, and the widget route returned a Terra URL that no Terra session stood
  behind. Data for such users and the widget now answer 501; simulated Terra users keep generated
  data marked `simulated: true`, and the status route reports `simulated_only`.
- The device privacy export no longer lists Dexcom or widget records, which the service no
  longer keeps.

### Fixed — Device connections report what exists and refuse what does not (2026-09-15)

- Connecting any physical device other than OpenBCI Cyton, Muse and Neurosity Crown opened
  BrainFlow's synthetic board, because those catalogue entries carry board id −1, and reported the
  device as connected with `qualification: discovered`. Such devices are now refused with 409 and
  the reason, over REST and WebSocket, before any descriptor or consent check.
- The catalogue lists, for every device, each path by which its data could arrive (local
  BrainFlow, browser Bluetooth or serial, the Emotiv Cortex app, vendor cloud OAuth, a vendor SDK
  or a companion app) with its status and requirement, and an overall `integration` and
  `server_connectable`. A reached adapter reports `adapter_implemented_unqualified`; no device is
  presented as qualified.
- Neurosity Crown used BrainFlow board 25 (ANT Neuro EE-411) and read the package-number row as
  its first EEG channel; it now uses the Crown board (23) and EEG rows 1–8. Muse 2 and Muse S use
  BrainFlow's native Bluetooth boards instead of the BLED112-dongle boards. FocusCalm no longer
  names board 44 (Mentalab Explore); no FocusCalm board exists. A test compares every BrainFlow
  entry with the installed board registry.

### Fixed — Privacy exports of billing, listening and render records (2026-09-15)

- Access and portability exports left out listening start admissions, render operations and
  capacity windows, stored render requests, failure reasons, retained result receipts and the
  provider subscription state, all of which the billing database holds per account. They are
  exported now; worker settlement tokens and the audio itself are not. Encrypted render records
  are never exported as absent: without the key the billing component fails as retryable, and
  changed or corrupt records fail it without retry for operator review. The component manifest
  is `2026-09-15.2`.
- Exports dropped every `ip_address`, `user_agent`, `requested_ip_hash` and `user_agent_hash`
  column, so consent evidence lost the IP address recorded with it. These network values are
  exported now. The application component also exports the subject's audit entries, which
  `/audit` already returned.
- Exports included rendered mail bodies, and a queued or failed message still holds its live
  verification, password-reset or unsubscribe link. Bodies are withheld; the subject, template,
  status and body hash remain. Provider checkout URLs, which embed the checkout's client
  secret, stay withheld, also where they appear inside stored provider payloads.
- Provider webhook events are matched only by identifiers the server or provider generated, so a
  client-chosen value such as a listening intent cannot select another customer's event.
- Export reads use a read-only connection with fixed queries in a stable order. A write-ahead-log
  database is read in one snapshot; a rollback-journal database is read statement by statement,
  and webhook events and render records in pages that finish before any row is processed,
  because a snapshot or a statement still being read there keeps render admissions and webhook
  writes waiting. Billing erasure still retains every row and no longer
  needs the encryption key to count render records.
- A test still read the body of the multichannel archive after that response became streamed; it
  now reads the streamed chunks.

### Fixed — Continuous monitor compatibility routes (2026-09-15)

- A sample for a completed `/api/v2/monitor` session was stored and then failed with 500; it is
  refused with 409 and nothing is stored. Stopping a completed session returns it unchanged, and
  alerts can be acknowledged after the session ends (they answered `false`).
- A baseline calculated from a history value such as `"nan"` became NaN, returned invalid JSON and
  derived a stress of 100 for every later sample. Samples, baselines and history values are now
  finite and within physiological ranges, and data sources are one of the five known devices;
  anything else is 422.
- One user could grow the process without limit. A user runs at most three active sessions and
  keeps at most 20; a session holds at most 21 600 samples. Requests beyond a limit are 409.
- The mean and standard deviation without the engine now use the engine's arithmetic, so
  thresholds and trends no longer differ between backends.

### Fixed — Chaos attractor names and noise seeds agree on both backends (2026-09-15)

- The chaos routes accept exactly `lorenz`, `rossler`, `chen`, `sprott`, `chua`, `halvorsen`,
  `thomas` and `aizawa`, and refuse another name with 422 before admission. The compiled engine
  matched names exactly while the NumPy floor ignored case, so `Lorenz` rendered only without the
  engine. The generator catalogue lists the names.
- A noise `seed` above 2^64 − 1 is refused with 422 before admission; the compiled generator,
  which keeps its seed in 64 bits, answered it with an unhandled 500.

### Security — Inbound bounce handling (2026-09-15)

- A delivery-status recipient field built from a long run of repeated `@` made the address
  pattern backtrack quadratically: 16 000 characters took 2.7 s, so one message sent to a role
  mailbox could stall IMAP polling for hours. The field is now read in linear time.
- A message that looks like a bounce suppressed optional mail for every address it named, and a
  single report could name any number of addresses. Optional mail is now suppressed only for
  failed recipients that FLUCTARA has sent mail to, and at most 100 recipients of one bounce are
  considered; events record how many were verified.
- IMAP polling downloaded every message whole. A message over 10 MiB, or whose size the server
  does not report, is now read from its header only and recorded as a blocked review event with
  its size.

### Added — Backend timings for the cosmic kernels and the direct audio generators (2026-09-14)

- `benchmarks/python/bench_cosmic_backends.py` times the galactic conversion, planetary frequency,
  CGP angular separation and house Ascendants on the compiled engine and the Python backend in one
  process and checks their results agree; `benchmarks/python/profile_audio_generators.py` measures
  peak memory and time of each direct generator in fresh processes. Results for both backends are
  on the Cosmic Kernel Backends and Audio Generation Performance pages.

### Fixed — Documentation build and hardware description (2026-09-14)

- The audio API page described the measurement host as a 12-core workstation; it has 6 cores and
  12 threads.
- Two section headings (the bounded-memory section of the audio API page, Polar observers on the
  ephemeris page) broke the Sphinx build with warnings treated as errors.

### Fixed — Audio generators render in bounded memory (2026-09-14)

- `/api/v1/audio/binaural`, `/monaural`, `/isochronic`, `/noise`, `/chaos`, `/binaural/chaos`,
  `/isochronic/chaos`, `/mix` and `/multichannel` render, encode and seal one block of 65 536 frames
  at a time with the same bytes as before, instead of building each file in memory (up to about 21
  times the file: 1.13 GB for five minutes of a binaural beat, 3.5 GB for 30 seconds of 32-carrier
  stems). Measured extra memory is 8–17 MB for every shape up to an hour at 44.1 kHz, a 4.29 GB WAV
  and a 3.39 GB stem archive. Each response declares its exact size. Each render reads its signal
  once to check it before writing.
- The compiled engine gains block primitives that continue one render across calls: the mixer's
  `generate_range`, the chaos integrator's `raw_modulation` and the chaos-modulated generators'
  `generate_chaos_modulated_from`.
- `/chaos` wrote a file of undefined samples when the attractor diverged at the requested step
  (`chen` at `dt` 0.1, `lorenz` at 1.0); it now refuses with 422 and releases the unit.
- A render whose data exceeds the 4 GiB size field of a WAV file (an hour at 192 kHz in 32-bit
  float) is refused with 422 before admission instead of failing after rendering.
- The `/multichannel` archive has fixed timestamps, so the same request gives the same file.

### Fixed — Galactic coordinates and one set of star positions (2026-09-14)

- `equatorial_to_galactic` left the galactic longitude of the celestial pole and its sign out of
  the longitude, in Python and in the compiled engine: Sagittarius A* came out at 57° instead of
  359.94°, and the engine did not wrap the result. Both now give the Reid & Brunthaler (2004)
  values (Sgr A* 359.944°, −0.046°; Sirius 227.23°; Deneb 84.28°) with the same expressions, and
  the latitude is kept inside the arcsine's domain at the poles.
- The lean body list behind `/api/v1/cosmic/bodies` and the alignment routes kept a third copy of
  star positions; it now takes positions, magnitudes and distances from the catalogue, keeping only
  its experimental frequency assignments. Its pulsar frequencies follow the catalogue's ATNF
  timing (Crab 29.947 Hz instead of 29.85 Hz).

### Fixed — Deep-sky catalogue checked against SIMBAD and the ATNF Pulsar Catalogue (2026-09-14)

- Coordinates of the Hyades (1.1° off), the Coma Star Cluster (0.7°), the Virgo Cluster centre
  (1.0°), the Sagittarius Dwarf, Celaeno, Electra and the Vela pulsar now match SIMBAD. The Great
  Attractor stood 28° from any published position and now marks its core, the Norma Cluster
  (ACO 3627); the Shapley Supercluster marks its core cluster ACO 3558. Beehive, Hyades, Coma and
  Pleiades distances follow their Gaia parallaxes, and the seven Pleiades sit at the cluster's
  distance instead of individual Hipparcos values up to 20 % apart. V magnitudes follow SIMBAD.
- The Crab pulsar's timing was about 1 % off (33.085 ms, 30.225 Hz); it is now the ATNF value
  (33.392 ms, 29.947 Hz, characteristic age 1,260 years). PSR J1748-2446ad's spin-down and age,
  which no catalogue measures, are no longer invented.
- `zodiac_tradition` labels were hand-typed and up to 26° wrong (galactic anticentre "2°
  Gemini/Cancer cusp" at 26° Gemini); they now state the J2000 tropical position computed from the
  coordinates.
- The `/api/v3/cosmic` compatibility tables typed their own longitudes, up to 300° wrong (the
  Large Magellanic Cloud at 82° instead of 312°, Vela at 130° instead of 153°). They now take
  positions and distances from the catalogue; Geminga and PSR B1937+21 use SIMBAD positions and
  ATNF periods and distances (B1937+21 is 11,400 light years away, not 3,600).
- Reference values are stored in `tests/fixtures/cosmic/catalogue_sources_2026-09-14.json` and the
  tests hold the catalogue to them. Missing docstrings in both modules are added.

### Fixed — CGP helpers agree with and without the compiled engine (2026-09-14)

- `planetary_frequency_hz` returned the raw `1 / period` in hertz without the engine and the
  period transposed by octaves into 100–1000 Hz with it, a factor of 2^32 apart. The Python path is
  now an exact port (a sidereal year gives 136.10 Hz), invalid periods raise `ValueError`, and the
  engine returns NaN for them instead of looping forever on zero, negative or infinite periods.
- `fluctara.cosmic.cgp.ecliptic_longitude` returned `None` without the engine and a circular
  heliocentric mean longitude with it; it now returns the apparent geocentric longitude every
  chart uses. The engine's circular model stays exported and is documented as such.
- The CGP score's dominant element sent Uranus, Neptune, Pluto, the lunar node and Chiron to
  "fire"; elements now follow each body's modern domicile, and bodies that rule no sign report
  `unassigned`.

### Fixed — Charts for polar observers (2026-09-14)

- Within the southern polar circle the Ascendant was 180° wrong, in Python and in the compiled
  engine (at −70° it read 305° where Swiss Ephemeris gives 125°), which also turned the houses and
  the Arabic Parts around. The Ascendant is now kept within 180° after the Midheaven within both
  polar circles, as Swiss Ephemeris does.
- Placidus houses do not exist within the polar circles; the clamped computation produced cusps
  out of order and repeated. Such charts now use Porphyry houses, like Swiss Ephemeris, and say so:
  `house_system` reports `porphyry` next to `requested_house_system`.
- `POST /api/v1/cosmic/chart` and `/api/v1/cosmic/transits` refuse latitudes beyond ±90° and
  longitudes beyond ±180°.

### Added — Learn library ported from the CCW compilation with its facts corrected (2026-09-14)

- `fluctara.learn` holds 66 entries on planets, signs, houses, aspects, lunar phases, sacred
  geometry, biological rhythms, EEG bands and correlation statistics, ported from the predecessor
  application's educational compilation. Every section and fact carries an evidence class
  (astronomy, mathematics, established science, history, contested research, cultural tradition,
  esoteric tradition) and its sources, and each entry records what the port changed.
- The compilation's astronomy is recomputed from the ephemeris: Sun ingress windows for
  1950–2050, Mercury's 161 retrograde loops in 2000–2050 and Saturn return ages. The stated
  second and third return ages were a year early. Rulerships, dignities, elements and aspect
  orbs are derived from the chart scheme, and the traditional rulerships of Mars, Jupiter and
  Saturn are no longer written as replacements.
- Science and history are checked against the literature. Fixed "optimal" clock times,
  entrainment benefits, Schumann health claims, golden-ratio examples, the Platonic-solid claim for
  the Flower of Life (recomputed: two of the five cannot be drawn along their symmetry axes) and the
  Merkaba field size are corrected or labelled. Claims that sacred geometry appears in a user's
  biometric data are removed.
- The correlation reading described a negative correlation as both signals falling, gave r = 0
  a negative direction, called r = 0.7 moderate and ignored the sign of a lag; it is corrected,
  and aspect readings now match either order of the two planets.
- `GET /api/v1/learn`, `/api/v1/learn/entries`, `/api/v1/learn/entries/{topic}/{key}` and the
  placement, aspect and correlation readings serve the library. The index lists the chart
  vocabulary without an entry yet (North Node, Chiron, semi-sextile).
- The lazy router registry gains docstrings.

### Fixed — Chart patterns are real and reported once (2026-09-14)

- A Grand Trine was reported for any two trines over three planets, even when the third pair
  was not trine (two trines sharing a body can leave the others conjunct), and the same
  configuration was listed once per pair of its trines. T-Square and Yod order followed set
  iteration and changed between processes. Each pattern now requires all of its aspects, is listed
  once with bodies in planet order, and the list order is stable.

### Added — COSMIC observatory routes for sky, natal chart, transits and lunations (2026-09-14)

- `GET /api/v1/cosmic/sky`, `POST /api/v1/cosmic/natal`, `POST /api/v1/cosmic/natal/transits` and
  `GET /api/v1/cosmic/lunations` return typed snapshots on the corrected ephemeris. A snapshot
  holds positions, motion, dignities, aspects, patterns, lunar phase and fixed-star contacts,
  plus angles, houses, house placement and Arabic Parts when a place is given. Transits carry the
  ephemeris records of both moments, and lunations are refined to within a second of DE421 through the
  JPL file (about 45 seconds through the approximate model). Moments must carry a
  UTC offset, so birth times cannot lose their time zone. Every response carries its ephemeris
  record and the experimental disclaimer.
- The provenance catalogue's computed-ephemeris layer, previously an unconfigured and blocked
  provider, now lists the JPL-file and approximate sources.

### Fixed — COSMIC positions are real apparent geocentric longitudes (2026-09-14)

- Charts, transits, returns, lunation scans, the CGP score and the realtime routes took
  heliocentric mean longitudes for geocentric positions, in Python and in the compiled engine.
  Mercury appeared up to 179.8° from the Sun and Venus up to 179.9° (real limits about 28° and
  47°), no planet was ever retrograde, and the module described this as valid astronomy. Positions
  are now apparent geocentric longitudes of the true equinox of date with real daily motion. The
  new `fluctara.cosmic.ephemeris` module serves them from a JPL SPK file through Skyfield when one
  is configured (DE421 agrees with JPL Horizons within 1.8″), and otherwise from JPL approximate
  planetary elements, the Meeus ELP-2000/82 lunar series and JPL Horizons osculating elements for
  Pluto and Chiron (worst residual 0.37°, Saturn). The engine implements the same model and matches
  it bit for bit; an engine that does not is refused at first use.
- Chart, return and realtime payloads carry an `ephemeris` record with the source, SPK file and
  any bodies served outside their validated span. `GET /api/v1/cgp/realtime/status` reported
  `skyfield` whenever the package was installed, although no ephemeris file was loaded; it now
  reports the source actually serving positions.
- The realtime Skyfield path read geometric positions of the J2000 equinox, 0.36° behind the
  equinox of date in 2026, and downloaded the file into the working directory rather than the
  cache; it now reads apparent places of date through the shared loader.
- Aware datetimes with a non-UTC offset were read as UTC wall-clock time in chart positions and
  houses; the offset is now applied.
- `applying` compared the two bodies' speeds only, so a faster body that had already passed the
  exact aspect was still applying; it now follows the orb's actual rate of change, in charts and in
  the realtime aspect calculator.
- Fixed-star longitudes were of the J2000 equinox while positions were of date, and several were
  wrong (Aldebaran by 0.16°, Rigel by 1.6°). Stars are now recomputed from SIMBAD and precessed to
  the chart's moment.
- Returns always reported the birth moment itself with orb 0, and significant dates never reported
  a full moon; both scans are corrected and read the whole scan as one ephemeris series.

### Security — IMAP intake verifies the server certificate (2026-09-14)

- IMAP polling opened `imaplib.IMAP4_SSL` without an SSL context, which in Python uses an
  unverified context: the certificate and host name were not checked, so the role-mailbox
  credentials could be captured by an interceptor, although the code and documentation stated
  that TLS verification was required. Polling now uses `ssl.create_default_context()` and a
  30-second socket timeout. IMAP intake is disabled by default and gated; no deployment is known
  to have enabled it.

### Fixed — IMAP intake identifies, pages and parses role mailboxes correctly (2026-09-14)

- Polling searched `UNSEEN` in a read-only session, so messages were never marked seen: once more
  than `max_messages` were unread, later mail was never ingested, and messages without a
  `Message-ID` were recorded again on every poll. Messages are now identified by `UIDVALIDITY` and
  UID, fetched with `BODY.PEEK[]`, and each poll takes the oldest ones not yet ingested.
- Bounces suppressed only the first failed recipient, took recipients from delayed-delivery
  notices as hard bounces, and ignored the `message/delivery-status` part where Postfix and other
  MTAs report recipients. Every permanently failed recipient (`Action: failed` or a 5.x.x status,
  or `X-Failed-Recipients`) is now suppressed, delays suppress nothing, and the event records the
  count and domains of failed recipients.
- `SQLiteMailStore.add_suppression` returned a new ID even when it updated an existing entry, so
  the returned ID did not exist; it now returns the stored entry's ID.

### Fixed — Adaptive protocol routes validate input and score sessions alike on both backends (2026-09-14)

- `/api/v2/phase14/adaptive` accepted unbounded session scores and parameters, unknown goals and
  malformed profile imports; unknown goals, unparsable parameters or imports and extreme
  durations reached the service and answered 500. Goals are now typed, scores are 0–100 (ratios or
  percentages), known session parameters stay within the optimiser's bounds, `alpha_peak` and the
  imported alpha frequency within 5–15 Hz, generated protocols last at most 24 hours,
  `max_modalities` is 1–11 and imports keep the exported types and ranges — all 422.
- Without the compiled engine, session scores outside 0–100 were not clamped, so the optimisers
  learned different scores than with it; both backends now clamp identically.
- Insights mixed units: sessions sent as ratios averaged below 50 and always recommended more
  intensity. Insights now report percentages whatever unit the sessions used.
- A profile built without modality ratings made insights fail; profiles now always start with
  every modality at neutral effectiveness.

### Fixed — Legacy multi-carrier and multichannel generation renders again (2026-09-14)

- `POST /generate-multicarrier`, `/generate-multichannel` and `/generate-multichannel/full-body`
  forwarded to the audio mix routes with carriers the compiled mixer refuses, so they always
  failed with it, and without it they rendered in memory outside the render queue. They are now
  queued generators (`Idempotency-Key`, one `audio_generations` unit, exact size estimate) that
  restore the CCW Standalone synthesis block by block: per-carrier binaural, isochronic and hybrid
  beats with the four mixing strategies and session fades, and a stored ZIP of ear, body-region
  and 192 kHz ultrasonic WAVs with a manifest.
- Owner-approved corrections of the original: exact sample time, 5 ms pulse edges without steps,
  fades that fit short renders, valid WAVs at the requested bit depth, real frequency modulation
  for `fm`, and a designed habituation drift (the original never applied it). Every WAV must fit
  4 GiB (422 otherwise); body and ultrasonic lists hold at most 32 channels; unknown nodes,
  elements, layers, waveforms and strategies are 422. The full-body route takes the original's
  query parameters.
- `PcmWavStream` can write mono files, and `fluctara.audio.zip_stream` streams stored ZIP
  archives of known length with ZIP64 records when needed.

### Changed — Mix carriers are validated before admission (2026-09-14)

- `POST /api/v1/audio/mix` and `/multichannel` accepted any list of carrier dicts; unknown types,
  missing fields, non-finite values and unlimited carrier counts were admitted and failed or
  rendered inside the worker. Carriers are now typed by `type` (`binaural` or `isochronic`) with
  explicit ranges, a request combines at most 32 carriers, and a tone at or above half the sample
  rate is refused; all of these answer 422 before a unit is reserved. A binaural carrier's
  `phase_offset` is still accepted and, as before, has no effect on the mix.

### Fixed — Audio renders without the compiled engine equal the engine's (2026-09-14)

- Without `fluctara_engine`, `/api/v1/audio/binaural` and `/isochronic` used float64 sines,
  clipped amplitudes and, for isochronic audio, a different pulse edge; `/mix` rendered every
  carrier as binaural, normalised the peak, skipped equal-loudness balance and golden-angle
  phases, filled in missing carrier fields and invented a 400 Hz carrier for an empty mix; and
  `/multichannel` added a fade and phase offsets the engine does not. These paths now use exact
  ports of the engine's wavetable generators and multi-carrier mixer
  (`fluctara.audio.lut_oscillator`, `fluctara.audio.lut_mixer`): every sample is equal, a carrier
  the engine refuses is refused with the same exception, and an empty mix is silence.
- `/multichannel` archives list stems in carrier order with either backend; the engine returned
  them in hash order, which changed between processes.
- The `/api/v1/vibrana/audio` block renderer now equals the compiled engine byte for byte
  (previously within 16 codes); the equal-loudness rules follow the engine for NaN frequencies.

### Security — VIBRANA state belongs to each account (2026-09-14)

- `/api/v1/vibrana/configure`, `/session/start`, `/session/stop`, `/sync`, `/geometry`,
  `/geometry/calculate`, `/petals/activate`, `/state` and `/status`, the `/ws/vibrana` socket and
  `/api/v2/vibrana-entrainment/status` shared one process-wide visualizer, so one account's mode,
  pattern, session, coherence and petals changed what every other account read and
  synchronised with. Each account now owns its visualizer (`fluctara.sacredgeometry.accounts`),
  shared by that account's REST calls, sockets and entrainment status. State stays in process
  memory and resets on restart, as before; the catalogue, constants, colours and audio routes are
  unchanged.

### Changed — Protocol template audio renders through the queue; streams render to cache block by block (2026-09-14)

- `POST /api/v1/protocols/templates/{protocol_id}/audio` built the whole file in memory inside
  the request, outside the render queue, with `duration_s` unbounded. It is now a queued
  generator (`Idempotency-Key`, one `audio_generations` unit, exact size estimate); an unknown id
  is 404 before admission, `duration_s` is at most 3600, and a file beyond the 4 GiB WAV size
  limit or with an empty phase is 422.
- `GET /api/v1/stream/audio` rendered a cache miss in memory and concurrent Range requests could
  each render it. The cache file is now written block by block, one render per file at a time,
  and a failed render leaves no partial file; `POST /api/v1/stream/tokens` refuses streams that
  cannot be one WAV file (422).
- The template renderer is byte-identical to the previous renderer with the compiled engine
  (measured over every template, rates from 8 to 192 kHz, all bit depths and with an info
  chunk), so files already sold keep their digests. Without the compiled engine the renderer now
  produces the same bytes instead of a different floating-point sine
  (`fluctara.audio.lut_oscillator`); the audio quality contract's NumPy digest is updated to the
  engine digest accordingly. `PcmWavStream` gains an optional RIFF info chunk.

### Changed — Immersive audio restores the original sounds and renders through the queue (2026-09-14)

- `POST /api/v3/immersive/spatial-audio`, `/colored-noise`, `/asmr` and `/journey` built whole
  files in memory inside the request (a 120-minute noise render aborted the process in the
  compiled generator under a 9 GB address limit). They are now queued generators
  (`Idempotency-Key`, one `audio_generations` unit, exact size estimate, authenticated caller)
  that render block by block; 120 minutes of noise peak at 109 MB and a 60-minute forest
  journey at 118 MB for the whole process.
- **Deterministic:** ASMR and journey renders were seeded from Python's per-process string
  hash, so the same request produced different files in different processes (measured: two
  digests for one `rain` request). Every random choice is now seeded from the request.
- **Sound change (owner decision):** the compatibility renderer had reduced every ASMR trigger
  to the same pink noise, journeys to brown noise with one tone, grey noise to white noise and
  the random walk to a hard pan. The original Phase 38 synthesis is restored: tapping,
  scratching, water and nature triggers; forest, ocean, space and temple journeys; octave
  pink, differenced blue and violet, and inverse A-weighted grey noise; spatial paths panning
  a 0.3 tone. Rain, whisper and fire triggers and cave and mountain journeys, which the
  original named but never rendered, are new designs. Filters run forward twice (the squared
  magnitude of the original zero-phase filtering); pan moves every sample; grey noise is
  bounded between 20 Hz and 20 kHz; brown noise uses the engine's clamped walk. Levels: noise
  peaks at `volume`, ASMR at `0.8 × intensity`, journeys at `intensity / 1.2`.

### Changed — Clinical expansion audio renders through the queue at 44.1 kHz (2026-09-14)

- The nine `POST /api/v3/clinical-expansion/*` audio routes built their audio in memory
  inside the request at 2 kHz (measured peak 3.12 GB for a 12-hour psychedelic session). They
  are now queued generators (`Idempotency-Key`, one `audio_generations` unit, exact size
  estimate, 200, 202, 409, 428 or 429) that render block by block at 44.1 kHz, the rate of the
  original engine; a 6.75-hour session peaks at 117 MB for the whole process.
- **API change:** `duration_hours` of a psychedelic session is at most 6.75 (was 12): a longer
  44.1 kHz stereo 16-bit file exceeds the 4 GiB WAV size limit. `/session` `params` are
  validated before admission with the bounds of the dedicated routes (422 instead of 400 or an
  unbounded render), unknown clinical types and enum values are 422, and `/autism-sensory`
  `state` accepts 1–40 letters, digits, `_` or `-` (it is written into the download name).
- **Sound change — sample rate:** every render is 44.1 kHz instead of 2 kHz.
- **Sound change — pain management:** the right ear was `sin 2π(528 + beat(t)) t`, so for
  alternating, pulsed and wave pain types its frequency jumped at each switch and swept far
  outside the intended beat (up to 12 894 codes from the fixed render in one minute). The right
  ear's phase is now the integral of `528 Hz + beat`.
- **Sound change — Schumann and heartbeat tones:** grounding, psychedelic integration and the
  session's onset and integration phases added 7.83 Hz and 1–2 Hz as bare, inaudible tones.
  The 7.83 Hz rhythm now rides its carrier with `delivery` `amplitude_modulation` (default) or
  `binaural` (new field on `/ptsd-support`, `/psychedelic-session`, `/psychedelic-integration`
  and in session params), and the heartbeat is a loudness envelope beating once a second.
- Unchanged sounds match the previous renderers at 44.1 kHz with float64 time within one code;
  the Python noise floor renders identical samples.

### Changed — Advanced sleep audio renders through the queue with bounded memory (2026-09-14)

- `POST /api/v3/advanced-sleep/induction`, `/dream/rem-enhancement`, `/dream/lucid`,
  `/polyphasic/power-nap` and `/session` built their audio in memory inside the request
  (measured peak 3.07 GB for a 15-minute induction and 1.63 GB for a 10-minute power nap;
  a 480-minute session could not be rendered at all). They are now queued generators:
  `Idempotency-Key`, one `audio_generations` unit, exact output-size estimate, 200, 202,
  409, 428 or 429 like the other queued generators. Renders stream block by block; a
  405-minute session peaks at 118 MB for the whole process.
- **API change:** `/session` accepts at most 405 minutes (was 480): a longer 44.1 kHz stereo
  16-bit render exceeds the 4 GiB WAV size limit. `additional_params` are validated before
  admission (`wake_duration` 15–60 and `return_duration` 30–120 for `wbtb`, `interval`
  5–120 minutes for `reality_check`, known stages for `sleep_induction`) and an invalid value
  is refused with 422 instead of 400 or an unbounded render.
- **Sound change — wake back to bed:** the 10 Hz, 6 Hz and 40 Hz rhythms played as bare,
  nearly inaudible tones. They now ride a 200 Hz carrier, with `delivery`
  `amplitude_modulation` (default, the rhythm is the loudness) or `binaural` (the rhythm is
  the difference between the ears) on `/dream/lucid` and on `wbtb` sessions; the rhythm
  glides from 10 Hz to 6 Hz over the 30 s transition.
- **Sound change — power nap:** the beat now descends from 10 Hz to 4 Hz, holds 4 Hz and rises
  to 12 Hz as a 200 Hz binaural beat; before, a fixed 4 Hz beat played with the intended ramp
  added only as an inaudible tone.
- **Sound change — reality check:** the cue was documented as a 200→400 Hz sweep but its
  formula rose from 200 Hz to 600 Hz; it now sweeps 200→400 Hz.
- **Sound change — all renders:** time was float32, so tones distorted as a render went on (a
  unit 206 Hz tone was off by up to 0.76 at 120 minutes and 1.75 at 405 minutes). Time and
  frequency glides are now float64; induction, REM enhancement, core sleep and the corrected
  reality check match the previous renderers with float64 axes within one code.
- `fluctara.audio.stateful_dsp` adds brown noise equal to the compiled engine's sample for
  sample, with or without the extension.

### Changed — Generative soundscapes render through the queue with bounded memory (2026-09-14)

- `POST /api/v3/ai-voice/generative-soundscape` built the whole hour in memory inside the
  request (measured peak 936 MB at 60 minutes) outside the render queue. It is now a queued
  generator: it requires an `Idempotency-Key`, reserves one `audio_generations` unit and
  answers 200, 202, 409, 428 or 429 like the other queued generators. The worker renders and
  seals the WAV block by block (measured peak 114 MB for the whole process at 60 minutes).
- **Sound change:** the previous renderer computed time in float32, so phase drifted as the
  render went on; at 60 minutes samples differed by up to 6 121 of 32 767 codes from the
  intended signal. Time is now float64, and the streamed render matches the previous
  renderer with float64 time within one code for every style.
- Without the compiled engine the renderer no longer falls back to FFT noise and brick-wall
  filtering with a different level: `fluctara.audio.stateful_dsp` reproduces the engine's
  pink noise sample for sample and its biquad lowpass to within 1e-15.

### Fixed — Tinnitus notch below 0 Hz is refused before admission (2026-09-14)

- `POST /api/v1/protocols/tinnitus/generate` with `notched_music` accepted a notch reaching
  0 Hz (for example `tinnitus_frequency` 250 Hz with `notch_width` 2000 Hz); the request was
  admitted to the render queue and failed in the worker with 500. The request model now
  refuses it with 422 before admission. Other tinnitus protocols ignore `notch_width`.

### Added — Adjustable carrier and binaural delivery for vagal rhythms (2026-09-14)

- `POST /api/v1/protocols/vagus/generate` accepts `carrier_hz`, a whole number of hertz
  from 100 to 600 (default 432), and `delivery`: `amplitude_modulation` (default, mono,
  the rhythm is the loudness envelope of the carrier) or `binaural` (stereo, left ear the
  carrier, right ear the carrier plus the rhythm, so the 0.1, 1, 10 or 25 ± 1.5 Hz rhythm
  is the frequency difference between the ears; headphones required). The right ear's
  phase is the carrier phase plus the rhythm phase, so the gliding anti-stress rhythm is
  exact at every sample. Both deliveries peak at `intensity`; the binaural tone is
  4.26 dB louder in RMS at equal peak.
- `POST /api/v3/clinical-protocols/vagus` accepts the same `carrier_hz` and `delivery`.
  Without `carrier_hz` anti-stress, digestive and sleep-preparation renders are
  sample-identical to before (measured: no 16-bit code differs).
- **Sound change:** the default carrier of every `/api/v1/protocols/vagus/generate` mode
  and of v3 anti-inflammatory moves from 500 Hz to 432 Hz; at `carrier_hz` 500 the
  amplitude-modulated output is sample-identical to before. The v1 download name now
  carries carrier and delivery, e.g. `protocol_vagus_low_frequency_432hz_binaural_30.0s.wav`.
- The rhythm definitions live in `fluctara.audio.rhythm_delivery` and
  `protocol_generator_audio.vagal_rhythm`; renders refuse a carrier plus rhythm at or above
  Nyquist.

### Fixed — Equal-loudness compensation in the multi-carrier mixer (2026-09-13)

- The compiled mixer used `40 − SPL₄₀(f)` as carrier gain: low carriers were attenuated
  (a lone 100 Hz carrier peaked at 0.10 where 1 kHz peaked at 0.68) and 3–5 kHz carriers
  were boosted to ×3, clipping mixes (200 Hz + 4 kHz peaked at 1.67; 400 + 440 + 4000 Hz
  at 2.38). Gains are now `SPL₄₀(f) − 40 dB`, clamped to 0.1–3 and divided by the largest
  gain in the mix: carriers are balanced without becoming louder than uncompensated.
  Measured after the fix: a lone carrier peaks at 0.68 at any frequency, 200 Hz + 4 kHz at
  0.53, 400 + 440 + 4000 Hz at 1.06 (three full-amplitude carriers exceed full scale
  without compensation too).
- **Sound change:** every compiled stereo mix with more than one carrier
  (`/api/v1/audio/mix`, Studio mixes, VIBRANA healing and cosmic) changes level balance.
  Multichannel stems are unchanged. The Rust test that asserted the attenuation under the
  name `iso226_compensation_boosts_low_freq` now asserts the boost.

### Changed — VIBRANA audio is queued and rendered from its request (2026-09-13)

- `POST /api/v1/vibrana/audio` requires an `Idempotency-Key`, reserves one
  `audio_generations` unit and renders block by block at 16, 24 or 32 bits. Previously a
  3600 s render at 192 kHz was built in memory inside the request handler.
- The request now carries `mode` and `field_strength`. Before, the sound depended on the
  shared engine state that any caller could change through `/configure`.
- The focus mode is a 14 Hz binaural beat on a 280 Hz carrier like the other modes below
  20 Hz; it previously played 14 Hz and 18 Hz tones that were inaudible. Other modes
  match the previous compiled-engine output within 8 of 32 767 sample codes.
- `PcmWavStream` writes 24-bit PCM and 32-bit float and can keep rendered levels.

### Fixed — Protocol generate routes return audio (2026-09-13)

- `POST /api/v1/protocols/{gamma,vagus,hrv,tinnitus}/generate` never returned audio:
  since the migration from the CCW Phase 36 engine they synthesised a whole signal only
  to return peak statistics as JSON, the tinnitus route discarded its render, and
  `duration_s` had no upper bound. They now return 44.1 kHz WAV renders through the
  render queue with `audio_generations` accounting and an `Idempotency-Key`, rendered
  block by block. **Breaking:** the JSON statistics response is gone.
- Every parameter has explicit bounds (`duration_s` ≤ 3600 s, carrier 20–16 000 Hz,
  intensity ≤ 1, breathing 3–12/min, tinnitus 250–16 000 Hz, notch 50–2000 Hz) and the
  vagus `mode` and tinnitus `protocol` are closed lists (`masking` is now documented).
- Vagal rhythms below the audible band (1, 10 and 25 Hz) modulate a 500 Hz carrier
  instead of being played as inaudible tones; the clinical-protocol `anti_inflammatory`
  render is corrected the same way.
- Stereo renders may share one normalisation scale across channels
  (`PcmWavStream.measure(linked=True)`), used by binaural gamma so both ears keep their
  balance.

### Changed — Clinical-protocol renders use the render queue and audio capacity (2026-09-13)

- `POST /api/v3/clinical-protocols/{gamma,vagus,hrv-coherence,tinnitus}` now require an
  `Idempotency-Key`, reserve one `audio_generations` unit and answer like the
  `/api/v1/audio` generators (200, 202, 409, 428, 429). Previously they rendered inside
  the request handler without any capacity accounting.
- The render worker seals each WAV block by block; the exact output size is checked
  against the result storage budget before rendering.

### Changed — Queued render results are sealed as they are produced (2026-09-13)

- A render worker no longer reads its result back after publishing it. Settlement uses
  the publication receipt; delivery still verifies every chunk before streaming.
  Previously each queued render held its result a second time in memory after
  publication.
- Result publication seals 256 KiB chunks into an unlinked spool beside the billing
  database while hashing, stops as soon as the spool exceeds the remaining storage
  budget, and holds the database write lock only while copying sealed chunks in.
- Generators may stream their output (`RenderedStreamResponse`) and declare an output
  size estimate for the pre-render storage check.

### Fixed — Clinical-protocol audio renders stream with bounded memory (2026-09-13)

- `POST /api/v3/clinical-protocols/{gamma,vagus,hrv-coherence,tinnitus}` rendered the
  whole file in memory: a 10-minute gamma render peaked at 1.49 GB and a 10-minute
  tinnitus render at 1.19 GB of resident memory, so one request at the admitted
  maximum could exhaust a small API host. Renders now stream in blocks with a
  declared `Content-Length`; a 60-minute render peaks at about 50 MB.
- Sample time is now computed in float64. The former float32 time base was coarser
  than the sample period after about four minutes at 44.1 kHz and smeared every tone
  in longer renders.
- Vagus `intensity` now sets the output peak (gentle 0.35, moderate 0.55, strong
  0.75); peak normalisation had previously cancelled it, so all three were identical.
- Notched tinnitus noise now removes the ±250 Hz band with short-time spectral masking
  (8 192-sample square-root Hann frames at 50 % overlap) instead of one whole-file
  transform; outside the notch the noise is reconstructed exactly.
- Parameters the renderers cannot represent (frequencies at or above Nyquist, unknown
  modes, non-positive durations) are refused instead of silently falling back.

### Removed — Retired standalone compatibility services (2026-09-05)

- Removed the standalone auth v3, developer portal, integration-partner,
  integration-hub and SDK-core partner shims: 47 operations across six router
  registrations. These routes are no longer served or advertised in OpenAPI.
- Canonical platform authentication, membership, billing, streaming and purchased
  content access remain available. Legacy shim identities and keys have no
  automatic migration or replacement; use platform accounts for current services.
- Historical implementations and their tests are recoverable at Git commit
  `e12b270165b16e4f653d99f3c42d0a50d65ea392`. The exact retired method/path manifest
  is preserved in `tests/fixtures/retired_compatibility_routes.json`.

### Added — Reviewed accessibility substitution atlas (2026-08-28)

- Added a versioned, content-addressed server-held atlas for explicit visual,
  tactile, and non-stimulatory text alternatives, with time-bounded review,
  lifecycle moderation and Draft 2020-12 schema validation.
- Candidate registration and personal constraint compilation now fail closed
  on source, target, policy, tag, contraindication, qualification or review
  mismatches and never substitute a modality without an explicit profile choice.
- Results disclose sensory load, uncertainty, setup requirements, provenance
  and the exact non-equivalence boundary; recipes preserve only target-package
  declared goals and make no experiential, physiological or outcome claim.

### Added — Measured physical multichannel routing (2026-08-28)

- Added strict 2-, 4-, and 8-route PipeWire inventory, low-level full-duplex
  probing and digest-bound receipts for channel identity, latency, skew, gain,
  SNR, headroom, crosstalk, disconnects, fallback and downmix state.
- Added fail-closed CLI operations, private raw-capture custody, a Draft 2020-12
  plan/evidence schema and an operator calibration guide. The evidence boundary
  is measured routing only, not acoustic pressure, hearing safety, tolerability
  or efficacy.
- Added exact 100 percent statement-and-branch coverage ratchets for the new
  contracts, measurement engine and physical PipeWire adapter.

### Added — Portable disaster recovery and provider exit (2026-08-27)

- Added encrypted, authenticated recovery bundles spanning databases, private
  object masters, passports, receipts, evidence, catalogue/site builds, queues,
  user exports and value-free secret/configuration references.
- Added explicit SQLite, PostgreSQL custom-archive, filesystem and
  S3-compatible export adapters plus isolated restore, key-loss, RPO/RTO,
  continuity-preparation and marker-safe rollback controls.
- Added fail-closed deletion-tombstone reconciliation and a real restored
  commerce canary that proves entitlement, complete digest-bound download and
  provider-independent purchase export, with Draft 2020-12 contracts and exact
  100 percent statement-and-branch coverage.

### Added — Privacy-sovereign edge runtime (2026-08-27)

- Added authenticated, expiring and monotonic local protocol-package custody
  with pinned Ed25519 release keys, exact optional attestation tuples and the
  same capability, qualification and safety compiler used by the server.
- Added bounded transient signal conditioning, AES-256-GCM package and derived
  event custody, tamper-evident recovery, safe offline/restart behavior and
  acknowledgement-gated ciphertext deletion without retaining raw samples.
- Added purpose-bound selective-disclosure batches and exact acknowledgements
  shared across Python, Rust and Draft 2020-12 JSON Schema, plus a local process
  interface and an exact 100 percent statement-and-branch coverage ratchet.

### Added — N-of-1 Experiment Studio (2026-08-27)

- Added owner-scoped, content-addressed personal A/B studies that freeze exact
  active and qualified programme versions, a prespecified primary outcome,
  deterministic paired assignment, washout, early-period exclusion, adherence,
  missingness, stop rules, deviations and adverse events before interpretation.
- Added descriptive complete-period analysis, an exact sign-flip randomisation
  result, deterministic AR(1) null calibration, current safety re-checks and a
  digest-authenticated export. The contract explicitly forbids causal,
  efficacy, diagnostic, therapeutic and population-generalisation claims.
- Added the authenticated `/experiments` application workspace with readable
  programme names, protocol and safety status, observation and event capture,
  and limitations-first results. Backend and frontend owners have exact 100
  percent statement/line, branch and function coverage ratchets.

### Changed — Honest exposure projection and carryover labels (2026-08-27)

- Reframed fixed ceiling, half-maximum exposure, decay-rate and half-life
  parameters as explicitly uncalibrated population priors with bounded,
  unquantified or undefined uncertainty instead of personal estimates.
- Renamed projected outputs to response units, added deterministic non-causal
  carryover diagnostics, and removed optimal-timing and fitted-tolerance claims
  from canonical API, coach, persistence and native documentation surfaces.
- Kept the separately observation-fitted washout tracker distinct, preserved
  legacy stored records and frontend routes through honest compatibility
  translation, decomposed prior contracts from the projection model, and added
  exact 100 percent line-and-branch coverage gates for every changed owner.

### Added — End-to-end timing truth qualification (2026-08-27)

- Added a digest-bound, setup-specific timing contract for the complete path
  from sensor-to-frame capture through clock correction, controller, compiler,
  scheduler, actuator, physical output, and delivery receipt.
- Deterministic analysis keeps measured, inferred, and unavailable timestamps
  distinct; enforces latency, uncertainty, drift, stall, buffering, loss and
  fault-detection budgets; and separates replay, loopback, and instrumented
  evidence authority.
- Reports enter the independent V3 verification history without automatic
  stage promotion. Replay and loopback cannot claim physical end-to-end
  qualification, while hardware stages remain owner-gated until an exact setup
  and instruments are available.

### Added — Independent V3 measure qualification (2026-08-27)

- Added owner-scoped verification, analytical-validation, and
  clinical-validation states for one exact base qualification, with no
  composite validated flag and no promotion from engineering evidence to a
  clinical claim.
- Immutable revisions retain objective acceptance metrics, eligible reviews,
  negative and inconclusive results, correction links, automatic expiry, and
  digest-only external dataset custody. Clinical evidence remains separately
  authority-gated and requires distinct clinical and statistical reviewers.
- Added authenticated reads, operator-only mutations, a Draft 2020-12 partner
  schema, reversible relational migration, native documentation, and exact
  100 percent line-and-branch gates for the new pipeline and decomposed legacy
  qualification owners.

### Added — Outcome and endpoint registry (2026-08-27)

- Added authenticated owner-scoped outcome registries with immutable,
  predecessor-linked revisions, canonical SHA-256 receipts, exact history,
  optimistic revision checks, and fail-closed integrity verification.
- The closed vocabulary separates subjective goals, observed signals, digital
  measures, validated outcomes, harms, adherence, context, and operations; it
  also keeps responsiveness separate from meaningful-change interpretation.
- Analysis contracts prespecify endpoint purpose, estimand, observation window,
  aggregation, missingness, multiplicity, surrogate status, and a bounded
  non-clinical claim ceiling. A Draft 2020-12 JSON Schema is included.

### Added — Private COSMIC Experimental Lab workspace (2026-08-26)

- Added encrypted owner-scoped custody for bounded hypotheses, exact COSMIC
  source snapshots, datasets, mappings and annotations with immutable optimistic
  revisions and value-free deletion evidence.
- Added authenticated create, list, read, revise, audition, deterministic
  reproducibility-export and deletion routes with BOLA-safe lookups and a lower
  Lab-specific resource ceiling.
- Every response and export is fixed to ``exploratory_not_validated`` and
  structurally forbids public sharing, product conversion and claim promotion;
  the accessible workspace never autoplays.

### Changed — PyO3 binding ownership decomposition (2026-08-26)

- Replaced the 3,358-line compiled-extension GODFILE with a 67-line top-level
  initializer and cohesive engine, physics, audio, signal/control, protocol,
  intelligence, and scientific/analytics binding modules.
- Preserved the exact 122-name Python-visible export inventory and kept each
  domain's registration beside its implementation; no numerical or API
  contract changed.

### Added — Provenance-preserving COSMIC sonification compiler (2026-08-26)

- Added a Rust-owned, Python-mirrored phase-continuous sinusoidal renderer and
  authenticated compiler API for bounded, versioned datasets with embedded
  COSMIC provenance snapshots.
- Mapping passports preserve scaling, ranges, outlier and missingness policy,
  uncertainty, staleness, time compression, renderer backend and accessible
  explanations; deterministic archives include WAV, IR, quality and build
  receipts, and a text transcript.
- Every audition passes the objective Audio Quality Kernel and explicitly
  remains a representation, not evidence of causal, physical, astronomical,
  biological or therapeutic influence.

### Added — Public reliability and correction ledger (2026-08-26)

- Added a fail-closed static ``/reliability/`` trust surface for reviewed
  aggregate release quality, known issues, corrections, withdrawals,
  compatibility, recovery status, and evidence changes.
- Exact owner and security approval, disclosure delay, redacted non-exploit
  content, source digests, immutable revision ancestry, review expiry, and
  visible stale-status alarms are required before a record can render.
- The tracked projection remains disabled and empty; this change publishes no
  incident, operational detail, or reliability claim.

### Added — Calibration-first onboarding (2026-08-26)

- Replaced the one-screen health-oriented setup with a progressive, fully
  skippable comfort and accessibility journey covering audio, motion, tactile
  support, devices, accessibility, goals, consent, and uncertainty.
- Drafts remain browser-local until explicit optional personalisation consent;
  saving reuses the encrypted revisioned Body and Sensory Profile and exposes
  its digest as a calibration receipt plus an owner-visible profile diff.
- Goals choose an immediate preset from the value-free server catalogue but are
  not persisted until a reviewed selectively revocable goal field exists.
- Added direct withdrawal and exact-field deletion, existing sovereignty export
  routing, no-device and prefer-not-to-answer paths, and a real HTTP composition
  test. Calibration is explicitly not medical testing.

### Added — Curated creator/studio programme pipeline (2026-08-26)

- Added an invitation-bound offline intake that verifies bounded regular source
  and rights-evidence files against an already verified programme candidate.
- Independent rights and programme reviewers must be distinct from the creator,
  studio, and each other; rejected corrections and withdrawals form an
  immutable predecessor-linked receipt history.
- Royalty shares reconcile deterministically in integer minor units, but the
  output is an accounting preview only. Every record remains
  `candidate_not_published`; there is no onboarding, contract, network,
  provider, payment, upload, publication, or sale operation.

### Changed — Evidence-led landing and signal showcase (2026-08-26)

- The zero-offer landing now leads with an honest first-release availability
  action and a release-standard preview; approved catalogue input switches the
  same generated CTA surface back to direct programme discovery.
- Added a self-hosted, static-by-default showcase for sinusoidal phase geometry,
  simulated cymatics, and visual-stimulus design, including the future YouTube
  transcode and calibrated-delivery boundaries.
- Demoted the optional app action, restored Collections to landing navigation,
  tightened heading and empty-state composition, removed the unshipped Inter
  declaration, and removed unused legacy landing CSS without raising the site
  byte budget.

### Added — Local bring-your-own-track analysis (2026-08-26)

- Added a bounded, upload-free WAVE analyser for objective loudness, peak, DC,
  silence, spectrum, channel and caller-declared seam observations, with an
  optional local comparison to an authenticated programme reference.
- The closed self-hashed report omits file paths and raw audio, states its
  derivative-identification risk, and never emits a therapeutic-quality,
  efficacy, authorship, ownership, entitlement or copyright verdict.
- Version one accepts regular non-symlink RIFF/WAVE PCM16, PCM24 and
  IEEE-float32 files only; it invokes no external codec or subprocess.

### Added — PostgreSQL support for the ORM layer (2026-07-22)

- The GenericStore upsert now dispatches the INSERT flavour by the bound
  dialect (SQLite and PostgreSQL share the `on_conflict_do_update` API;
  any other dialect raises loudly instead of emitting foreign syntax).
- New `postgres` extra (`psycopg[binary]`), also folded into `all`;
  `FLUCTARA_DB_URL=postgresql+psycopg://...` selects PostgreSQL end to end
  (the engine factory and Alembic already honoured the URL override).
- New CI `postgres` job: a disposable service container proves the Alembic
  chain applies cleanly on PostgreSQL and that upsert/owner-COALESCE/delete/
  concurrency semantics match SQLite exactly
  (`tests/integration/test_postgres_parity.py`, hermetic elsewhere).

### Added — Cold-start route warm-up (2026-07-22)

- `fluctara.platform.route_warmup`: FastAPI 0.139 defers `include_router`
  flattening to the first matching request, which stalled a cold server's
  event loop (~16 s dev, far longer on 2-vCPU prod) while the first request
  burst raced the per-proxy build lock. The app lifespan now materialises all
  included-router tables during startup — before the socket binds — so an
  open port again means "ready to serve".

### Fixed — E2E lane rot + CI wiring (2026-07-22)

- `tests/e2e` now runs in CI (both plain Python lanes, the Rust lane, and the
  coverage shards); it had been `--ignore`d everywhere and rotted: four tests
  asserted pre-hardening contracts (fabricated voice biomarkers, non-owner
  twin reads, flattened `app.routes`). Tests updated to the honest-measurement
  and owner-scoped contracts and to walk FastAPI 0.139's lazy router proxies.
- Playwright panel smoke: collection-safe without the e2e extra
  (`importorskip`), browsers from the default cache instead of a
  machine-specific path, server readiness = served `/health` 200, and server
  logs go to a file — an undrained stdout PIPE filled at ~64 KiB under the
  browser's request storm and froze the server's event loop mid-test.
- `deploy/update.sh` is layout-robust (split prod checkout/venv), skips
  unchanged Rust/migration work, dry-imports before restarting, and polls
  `/health` through the cold start; hermetic test harness added.

## [0.2.0] — 2026-07-21

First tagged release. Everything below accumulated on top of the 0.1.0
foundation; the entries dated 2026-07-21 are new in this release.

### Added — Observability (2026-07-21)

- `fluctara.telemetry`: Prometheus metrics (`MetricsRegistry` + `MetricsMiddleware`
  - a `/metrics` endpoint), a Sentry-compatible error sink
  (`init_error_tracking`, `send_default_pii=False`), and OpenTelemetry OTLP
  tracing (`init_tracing` + `TracingMiddleware`). All three are import-guarded,
  gated on config (`FLUCTARA_METRICS_ENABLED`, `FLUCTARA_SENTRY_DSN`,
  `FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT`) and default-off, so the request path
  is unchanged unless enabled. New optional `observability` extra.

### Added — Device ingestion & embeddable SDK (2026-07-21)

- Raw-signal device sources: an EDF replay device and a Lab Streaming Layer
  (LSL) adapter mirroring the BrainFlow adapter contract, both import-guarded.
- `fluctara.embed.RegulationSession` — an embeddable closed-loop SDK that runs
  the safe-band controller in-process (no server, database, or hardware), with
  `observe`, `apply_protocol_shift`, dose-response `guidance`, and
  `observe_stream` (quality-weighted phase-coherence from raw EEG channels).

### Added — WebSocket Redis backplane (2026-07-21)

- `fluctara.ws.backplane` relays WebSocket broadcasts across workers through a
  Redis pub/sub channel (gated on `FLUCTARA_REDIS_URL`, import-guarded); the
  sessions, notifications, and group-session fan-outs deliver locally then relay.
  Default behaviour (no URL) stays in-process. New optional `backplane` extra.

### Changed — CI coverage matrix sharded (2026-07-21)

- The pure-Python coverage run is split three ways on 3.12 (round-robin over the
  sorted test-file list); `coverage-gate` combines the shard partials and
  enforces the 90 % floor on the union, cutting the coverage critical path from
  ~80 min to ~31 min. Python 3.11/3.13 run as plain full-suite passes. The
  `main-protection` ruleset now requires `coverage-gate`.

### Changed — Documentation & dependencies (2026-07-21)

- README, ARCHITECTURE, VALIDATION, ROADMAP and the Sphinx docs gained a clearer
  "what is this / who for / what you can build" narrative, a getting-started
  overview page, and a runnable quickstart notebook; all counts refreshed to
  10,564 tests / 589 modules / 2,084 REST operations.
- CI lockfiles and the Rust `Cargo.lock` refreshed (coverage, ruff, websockets,
  fastapi, aiohttp, standardwebhooks, yarl, regex), superseding the pending
  Dependabot bumps.

### Fixed — Non-finite request-model sweep closed (2026-07-18)

- Final batch of the non-finite sweep: every remaining request model across the
  API surface whose float fields were neither already bounded nor a
  server-output `*Response` now carries `ConfigDict(allow_inf_nan=False)` — 52
  models across 39 modules (theta-gamma, EVS, sleep-stage, research t-test,
  temporal ingest, spatial scene, predictive metrics, ANS, EEG, gamification,
  community, wellness, somatic, devices, presets and more). A static AST audit
  confirms zero unbounded/single-bounded client float fields remain
  unguarded across `api/v1`. `test_nonfinite_request_sweep` drives a
  representative route per subsystem; the config is uniform and exercised at
  import by each module's existing tests

### Fixed — Finite-only spatial/federated/control request models (2026-07-18)

- The non-finite model sweep reaches the spatial-state, federated-learning and
  control surfaces: 14 request models across `webxrcompat` (pose/hand/eye/
  biometric samples — spatial state, including nested `list[list[float]]`
  joints), `federated` (differential-privacy epsilon/delta/clip params and
  model weights fed into aggregation), `multipersoncompat` (shared session
  biometrics), `scpncompat` (physics/control init), `monitorcompat` (live
  telemetry) and `cosmic` (astronomical chart/transit maths) now carry
  `ConfigDict(allow_inf_nan=False)`, so a NaN spatial coordinate, an infinite
  privacy budget, a non-finite model weight or control parameter — scalar or
  nested list/dict element — is a `422` before it corrupts shared state or the
  computation. New `test_nonfinite_state_requests` pins the gate across all six
  modules

### Fixed — Finite-only session/clinical/control request models (2026-07-17)

- The non-finite model sweep continues into the data-ingest surface, where
  client floats are stored as session telemetry or fed into clinical/control
  maths: 14 request models across `sessions` (recording telemetry — 13
  biometric floats per sample), `effectiveness_compat` (biometric baseline),
  `discovery` (readiness/dose/reproducibility/polyvagal/washout clinical
  maths), `scipcompat` (patient records, session/outcome records, job submit)
  and `ssgfcompat` (gradient-flow control init) now carry
  `ConfigDict(allow_inf_nan=False)`, so a NaN telemetry sample, an infinite
  clinical measurement or a non-finite control parameter is a `422` before it
  is stored or computed on. New `test_nonfinite_clinical_requests` pins the
  gate across all five modules

### Fixed — Finite-only signal/compute request models (2026-07-17)

- The non-finite model sweep continues into the signal/compute request surface,
  where client floats flow into real DSP / PLL control / spectral maths: 17
  request models across `fnirs`, `crossmodal`, `cymatics`, `voiceai` and
  `intelligence` now carry `ConfigDict(allow_inf_nan=False)`, so a NaN fNIRS
  intensity, an infinite cross-modal frequency (`gt=0` alone admitted `+inf`), a
  non-finite Chladni/Lissajous/spectrum frequency, a NaN audio sample or a
  non-finite biometric monitor value — scalar or `list[float]` element — is a
  `422` before it reaches the computation. New
  `test_nonfinite_compute_requests` pins the gate across all five modules

### Fixed — Finite-only protocol-generation request models (2026-07-17)

- The non-finite model sweep reaches the clinical-protocol generation surface,
  whose request floats feed real audio/DSP synthesis: nine `/api/v1/protocols/*`
  request models (Gamma/Vagus/HRV/Tinnitus generate, PAC, IAF-from-EEG,
  ANS-select, template audio, breath HRV) now carry
  `ConfigDict(allow_inf_nan=False)`, so a NaN carrier frequency, an infinite
  duration (`gt=0` alone admitted `+Infinity`), a non-finite theta/gamma band
  or a NaN inside the EEG/PAC `list[float]` signal is a `422` instead of
  poisoning signal generation. New `TestNonFiniteRequestNumericsAre422` pins
  the gate; `protocols.py` changed lines are covered at import

### Security — Operator role gate on globalexp operational records (2026-07-17)

- Extends the operator-role authorisation (introduced for monitoring and
  `/api/v3/global/*`) to the second global-expansion surface,
  `/api/v1/globalexp/*`: the residency policies, regional partners, regulatory
  documents and deployment records are tenant-global operator configuration
  shared across all callers (`GenericStore.user_id` is `None`), yet any
  authenticated caller could previously read and mutate them (write shared
  residency/partner/document/deployment state, certify partners, activate
  deployments)
- All 14 operational-record routes now carry `require_operator` (403 for an
  authenticated non-operator, 401 anonymous); the static region and
  compliance-framework catalogues stay open reference metadata. New
  `test_globalexp_authz` pins the 403/401 gate on every operational route and
  the catalogues staying open; `globalexp.py` is at 100% line+branch

### Security — Operator role gate on operator-shaped compat routes (2026-07-17)

- New function-level authorisation layer (`fluctara.platform.roles` +
  `deps.require_operator`) closes a broken-function-level-authorisation
  (BFLA) gap: monitoring telemetry and tenant-global expansion configuration
  are operator-shaped surfaces, but any authenticated caller could read
  platform metrics/logs or read and rewrite shared operator configuration
  (regions, compliance evidence, residency policies, regional partners,
  regulatory documents, deployment records)
- Operators are configured through `FLUCTARA_OPERATOR_USERS` (comma-separated
  allowlist, mirroring `FLUCTARA_ENTERPRISE_USERS`); the AuthMiddleware
  resolves it into `request.state.is_operator`, and `require_operator` refuses
  a non-operator with `403` (unauthenticated stays `401`, fail-closed when
  unset)
- Applied to `/api/v2/monitoring/{metrics,logs}` (health stays an open
  liveness probe) and the whole `/api/v3/global/*` router; new negative tests
  assert `403` for an authenticated non-operator on every route, positive
  paths exercise an operator token, and `roles`/`require_operator` are at 100%
  line+branch. `partnerscompat`/`federatedcompat` were already owner-scoped
  (no change); `globalexp` (`/api/v1/globalexp/*`) is a separate adjacent
  instance tracked as a follow-up

### Fixed — Finite-only control-path and persistence models (2026-07-17)

- The non-finite sweep extended to the models that drive device frequencies,
  closed loops, DSP synthesis and persisted session records — 17 models
  across 12 modules now carry `ConfigDict(allow_inf_nan=False)`:
  `adaptiveprotocolcompat` (Generate/RecordSession), `advancedaicompat`
  BiometricContext, `aicontentcompat` RealTimeAdaptation, `analytics`
  CreateGoalRequest, `arsisclosedloop` ManualApplyRequest (device
  frequency), `arsis` (BiometricContext/SessionRecord), `audio`
  (Binaural/Monaural/BinauralChaos `phase_offset`), `braincoach`
  DebriefRequest, `breathpacer` (HRVUpdate/ResonanceTestConfig), `clinical`
  RecordRequest, `closedloopcompat` (BiometricInput/StartLoopRequest) and
  `hrvextras` HRVPairInput — `gt=0`/`ge=0` alone admitted `+Infinity` and a
  plain float admitted NaN

### Fixed — Non-finite input echoes no longer crash 422 responses (2026-07-17)

- App-wide pre-existing defect: FastAPI's default validation-error handler
  echoes the offending input in the 422 detail, and Starlette's
  `JSONResponse` (`json.dumps` with `allow_nan=False`) refuses to serialise a
  non-finite echo — so ANY bounded float field receiving JSON `NaN`/`Infinity`
  surfaced as a 500 instead of its 422. New
  `middleware/validation_errors.py` handler mirrors the default 422 shape and
  stringifies non-finite floats in the detail (`"nan"`/`"inf"`/`"-inf"`)
- Clinical-statistics and biometrics-DSP request models now carry
  `model_config = ConfigDict(allow_inf_nan=False)` so non-finite values are
  rejected as `finite_number` validation errors instead of flowing into
  t-tests, effect sizes, responder rates, sample-size maths, EEG band powers,
  coherence and closed-loop adaptation as NaN results dressed as science:
  `clinicalvalidation` (ArmRequest, EffectSizeRequest, TTestRequest,
  ResponderRateRequest, SampleSizeRequest), `clinicalcompat`
  (StatisticalAnalysisRequest, SampleSizeRequest — `gt=0` alone admitted
  `+Infinity`), `biometrics` (EEGSignalRequest, CoherenceRequest,
  AdaptationRequest — list elements are validated too)

### Fixed — Non-finite client numerics rejected (2026-07-17)

- Every free-form-dict numeric coercion behind the compat surface now rejects
  JSON `NaN`/`Infinity` with a 400 naming the field. `float()` accepts
  non-finite values without raising, so the existing `(TypeError, ValueError)`
  guards failed open: a NaN `frequency_hz` passed the gamma `> 45.0` safety
  gate (every NaN comparison is False), a NaN HealthKit sample turned the
  day's `heart_rate_avg` into NaN, NaN glucose crashed cgm-report JSON
  serialisation (500), NaN chakra scores sailed through the range guards and
  the `min`/`max` clamp, and non-finite values poisoned stored AI protocols,
  gamma session configs and effectiveness aggregates
- `int(float("inf"))` raises `OverflowError`, not `ValueError` — a JSON
  `Infinity` in `session_data['pause_count']`, `custom_goal['sessions']` or
  `progress_data['sessions']` surfaced as a raw 500; the int coercers now
  catch it as a 400
- Hardened coercers: `aicompat._protocol_number` (now shared by
  `/session/start`), `gamma_compat._coerce_numeric_config` (including the
  previously unvalidated numeric `duration_min` fast path),
  `effectiveness_compat._client_float`/`_client_int`,
  `gamificationcompat._client_int`, `cgmreportcompat._reading_glucose`,
  `devices/wearables_compat._numeric_sample_value` and
  `chakrafreq._coerce_score`
- New route-driven regression suite (`test_nonfinite_client_numeric_is_400`)
  plus branch close-out tests: chakrafreq to 100% line+branch (score-range
  guards, answer normalisation, defensive paths) and the missing gamification
  cross-user 403

### Changed — Documentation counts and CI-gate tables (2026-07-17)

- Regenerated every codebase count in README, ROADMAP, VALIDATION, ARCHITECTURE and PIPELINE from `tools/repo_metrics.py` (16 crates / 152 modules / 610 Rust tests, 560 Python modules, 175 REST routers / 2,083 operations, 15 WebSocket routers / 25 endpoints, 9,578 Python + 610 Rust test functions, 55 Sphinx pages, 30 catalogued devices, 37 PyClasses + 76 PyFunctions)
- ROADMAP gains a delivered-since-April section (database-backed persistence for the 16 module stores, fidelity upgrades, live NOAA SWPC feed, hardening) and folds the completed WebXR/Federated item out of v0.2.0
- VALIDATION and the README CI table now match `ci.yml` as it runs: bandit medium+ gate, hash-locked installs, the `python-with-rust` full-suite job, mypy and security jobs as required gates, and the e2e suite labelled as local Playwright tests excluded from CI
- `repo_metrics.py`: the dead `orm_engines` counter (its `orm_engine.py` naming no longer exists, so it silently reported 0) is replaced by `persistent_stores`, counting `PersistentEngineMixin` subclasses (54), with floor-contract tests so a future rename cannot silently zero the figure again

### Added — Cosmic catalogue (2026-06-30)

- Extended cosmic-body catalogue (`fluctara.cosmic.catalogue`) porting the standalone cosmic map: galactic features, Local Group galaxies, open clusters and the Orion nebula, the seven principal Pleiades, supercluster reference points, timed pulsars and an extended fixed-star catalogue with the four Royal Watchers
- Ecliptic longitudes (and zodiac binning) are computed from each body's J2000 equatorial coordinates through the Rust-accelerated transform, rather than tabulated as constants
- Query surface: bodies by type and by scale, cosmic-metronome pulsar frequencies, zodiac positions, catalogue statistics and the Sun's galactic position
- New routes under `/api/v1/cosmic/catalogue/{bodies,body/{key},metronome,zodiac,statistics,galactic-position}`

### Fixed — Cosmic ecliptic normalisation (2026-06-30)

- The Rust `equatorial_to_ecliptic` path returned the ecliptic longitude unwrapped; it is now normalised to `[0, 360)` to match the NumPy fallback
- `EclipticCoord.zodiac_sign` now floor-divides a normalised longitude, so a negative longitude no longer selects the adjacent sign

### Changed — Documentation counts (2026-06-30)

- Reconciled stale and self-contradicting codebase counts in README, ARCHITECTURE and PIPELINE against the working tree and the live router registry (16 crates, 548 Python modules, 175 REST routers / 2,075 operations, 15 WebSocket routers / 25 endpoints, 8,929 Python + 545 Rust tests)
- Corrected the web platform reference from SvelteKit to Next.js and the `cd fluctura-rs` quick-start typo
- Added `tools/repo_metrics.py` as the single regenerable source of truth for these counts

### Security — IDOR hardening (2026-04-17)

- Predictive `user_id` routes now require token-bound identity; unauthenticated or mismatched callers are rejected
- Integration coverage at `tests/integration/test_user_path_isolation.py`

### Changed — Repository hygiene (2026-04-17)

- Dead `user_id` alias handlers removed across analytics, billing, community, developercompat, notifications, personalization, privacy, therapy
- Helper identifiers normalised to British English
- `.githooks/pre-push` enforces `Co-Authored-By: Arcane Sapience` trailer on every commit

### Fixed — CI (2026-04-17)

- `fluctara-analytics::biometric_goal_bonus` rewritten with match guards; resolves 5 × `collapsible_match` lint errors under Rust 1.95 `-D warnings`

### Changed — Actions infrastructure (2026-04-18)

- `actions/upload-pages-artifact` bumped from v4 to v5

### Added — Wave 3 Cross-Domain Discovery (2026-03-29)

- **Discovery Engine** — automated cross-domain correlation finder: spacing effect, circadian response, HRV stratification, habituation curves, frequency response
- **Session Context Model** — pre-session readiness score (0–100) from sleep, HRV, circadian, stress, spacing, experience
- **Heart-Brain Coherence** — HRV×EEG alpha coupling with lagged analysis (Park et al. 2014)

### Added — Wave 1 Unprecedented Features (2026-03-29)

- **Heun stochastic trapezoidal integrator** for UPDE — O(dt) convergence replacing Euler-Maruyama O(√dt)
- **Welch's averaged periodogram** — variance-reduced spectral estimation for EVS and EEG
- **Non-linear HRV metrics**: sample entropy (Richman & Moorman 2000) + DFA scaling exponent α (Peng et al. 1995)
- **Chirped binaural beats** — frequency sweep (linear/sinusoidal) to prevent cortical habituation
- **ISO 226 equal-loudness normalisation** — perceptual loudness compensation per carrier in mixer
- **Stochastic resonance injection** — optimal noise addition for enhanced neural oscillation detection
- **IAF-relative frequency targeting** (Klimesch 1999) — beat_hz = IAF × intent factor
- **Real-time closed-loop frequency controller** — PID from HRV coherence with ±2 Hz adaptation
- **Sigmoid phase transitions** — logistic S-curve for psychoacoustic smoothness
- **Adverse event tracking** — clinical safety: symptoms, severity, rate computation
- **Ultradian BRAC attention cycles** (Kleitman 1982) — evidence-based replacement for biorhythm

### Added — Wave 2 Unprecedented Features (2026-03-29)

- **Spectral entropy** — consciousness complexity proxy from normalised power spectrum (BIS grade)
- **Permutation entropy** — ordinal pattern complexity (Bandt & Pompe 2002)
- **1/f spectral slope** — power-law exponent tracking (Voytek et al. 2015)
- **Phase-locking value (PLV)** — direct stimulus-brain synchronisation (Lachaux et al. 1999)
- **Respiratory sinus arrhythmia (RSA)** — vagal tone from RR intervals (Porges 2007)
- **Multi-type artifact classifier** — Blink/Muscle/Movement/Clean from EEG windows
- **Dose-response model** — pharmacokinetic Emax for cumulative entrainment exposure (novel)
- **Washout period tracker** — post-session effect decay half-life estimation (novel)
- **Reproducibility coefficient** — response consistency scoring + protocol rotation (novel)
- **Polyvagal state classifier** — ventral vagal / sympathetic / dorsal vagal (Porges 2011)
- **Sleep debt accumulator** — Borbély-inspired deficit tracking with intensity adjustment
- **Neural efficiency index** — EVS per unit audio power × duration (novel)

### Security (2026-03-29)

- WebSocket token authentication on all 10 endpoints (query param + HMAC verification)
- Removed hardcoded dev secret — ephemeral fallback with warning
- Auth rate limiting (10 req/5 min per IP)
- Password minimum raised to 8 characters
- Dev CORS origins isolated behind FLUCTARA_DEV_MODE=1
- mypy and pip-audit now blocking in CI (was advisory)
- Coverage gate raised to 90% (was 75%)

### Performance (2026-03-29)

- DB indexes on protocol_id, device_type, instrument

### Added

- Add cross-modal accessibility substitution atlas v2 (`substitution_atlas_v2.json` and `fluctara.accessibility-substitution-atlas.v2.schema.json`) while keeping v1 intact, supporting `visual -> audio/tactile`, `audio_air -> audio_bone`, `binaural -> monaural / spatial_am / tactile`, and conservative `high_sensory_load -> gentle` substitutions in `compile_personal_constraints` and the live personalization API.

- **Native Rust host core (`fluctara-host-core`):** added versioned C99 ABI (`include/fluctara_host.h`, 34 `catch_unwind`-guarded symbols) and UniFFI Swift/Kotlin/Python bindings exposing the shared DSP, closed-loop, and signal engines with verified 0-ULP bit-exact parity against shipped `fluctara-wasm`, refreshed 19-crate Rust CycloneDX SBOMs, documentation ceilings, and reproducible WebAssembly input provenance.
- Elite Phase 1A: Alembic migration infrastructure + repository pattern
- Elite Phase 1B: ORM-backed engines (user, privacy, notifications, groups, SCIP)
- Elite Phase 1C: GenericStore model + PersistentEngineMixin — all 36 in-memory engines now have ORM-backed alternatives (5 batches: analytics/content/sleep/predictive/protocols, community/gamification/marketplace/collab, clinical, enterprise, remaining 15)
- Elite Phase 2: 7 Rust performance modules (correlation, voice analysis, EDF+, Bayesian, predictor, cymatics, CGP)
- Elite Phase 3: Test hardening — 1,217 Python tests + 347 Rust = 1,564 total
  - SpaceWeatherEngine (13 tests), alerts (8), HRV correlation (4)
  - CircuitBreaker (8), RetryPolicy (3), FallbackRegistry (3)
  - 6 integration lifecycle tests (session, sleep→wellness, therapy→report, group, predictive, user isolation)
- Phase 5A: CI coverage gate raised to 75%, pre-commit hooks (ruff)
- Phase 5B: Dockerfile with non-root user, HEALTHCHECK, /health with DB subsystem check
- Phase 5C: Enterprise repo hardening (ARCHITECTURE, CONTRIBUTING, SECURITY, GOVERNANCE, SUPPORT, CONTRIBUTORS, CITATION.cff, Makefile, .github templates)
- API route wiring: 38/44 routes migrated from in-memory _lazy() to Depends(get_db) + ORM engines
  - Batch 1: analytics, content, sleep, predictive, protocols (extended with business logic)
  - Batch 2: community, gamification, marketplace, collab
  - Batch 3: clinical cert/validation, data collection, reporting, research
  - Batch 4: enterprise, federated, multitenant, sdk
  - Batch 5: remaining 15 modules + special routes (notifications, privacy, personalization)
- OpenAPI docs auto-published via GitHub Pages (openapi.json generated on push)
- Server startup benchmark: create_app() ~2.7s for 748 routes
- ELITE_PLAN.md: 5-phase roadmap (9/10 elite criteria met, only frontend pending)
- PORTING_PLAN.md: 10-batch CCW feature parity plan

## [0.1.0] — 2026-03-24

### Added

- Full feature parity with predecessor engine (all 10 porting batches)
- 11 Rust crates (347 tests): types, physics, consciousness, core, ssgf, audio, signal, closedloop, entrainment, evs, python
- 60+ Python domain modules (~1,041 tests) covering audio, biometrics, clinical, devices, entrainment, EVS, intelligence, personalization, protocols, therapy, and more
- 748 API routes across 67+ endpoint groups
- 16 SQLAlchemy ORM models with Alembic migrations
- Privacy engine (GDPR/HIPAA), personalization engine, SCIP adaptive protocol
- 10 evidence-based research presets, questionnaire system, cognitive battery
- Medical terminology (LOINC, ICD-10, CPT), clinical reports
- AI brain coach, content generator, knowledge base
- CGP scoring, space weather alerts, error recovery
- Visual entrainment, audiovisual sync, CGM reports, educational content
- Group sessions, 30+ device integrations
- CI: Python 3.11/3.12/3.13, Rust, mypy, pip-audit, cargo-audit
- Static landing page at fluctara.com via GitHub Pages
