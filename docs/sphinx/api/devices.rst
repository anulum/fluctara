.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Devices and hardware integration

Devices & Hardware Integration
===============================

This page documents the core device-management API (``/api/v1/devices``),
the Hardware Integration v2 API (``/api/v1/hardwarev2`` and its
``/api/v3/hardware-v2`` compatibility surface) and the wearable compatibility
routes under ``/api/v2``. The last two keep their request shapes but have no
provider integration behind them; they say so and answer 501 where a provider
would be needed.

``/api/v1/devices`` — Device Management
-----------------------------------------

**Module:** ``src/fluctara/api/v1/devices.py``
**Prefix:** ``/api/v1/devices``

Manages the lifecycle of biometric input devices (EEG headsets, HR
monitors, fNIRS sensors, synthetic test sources). The ``DeviceOrchestrator``
singleton maintains active connections and streams data to consumers.

The catalogue selects adapter implementations only and is returned with
``authority: catalogue_only``. It is not capability evidence. Physical REST
and WebSocket connections require an owner-scoped descriptor recorded through
the :doc:`capabilities` API. Synthetic devices remain explicitly
``simulated_unqualified``.

Integration status
^^^^^^^^^^^^^^^^^^

Every catalogue entry lists ``paths``: each way its data could reach FLUCTARA
(``synthetic``, ``brainflow_local``, ``lsl_local``, ``web_bluetooth``,
``web_serial``, ``web_usb``, ``emotiv_cortex_local``, ``cloud_oauth``, ``vendor_sdk``,
``companion_app`` or ``none``) with a ``status`` and a plain ``requirement``.
The entry's ``integration`` is its strongest path status:

- ``simulated_unqualified`` — a generated source for testing, never a physical
  signal.
- ``adapter_implemented_unqualified`` — code exists that can reach the device;
  no physical test has qualified it.
- ``operator_access_required`` — a client exists, but the operator must
  register an application, account or agreement.
- ``not_integrated`` — nothing can reach the device yet; the requirement says
  what is missing.

Polar H10 and Polar Verity Sense each list two paths. Use ``web_bluetooth``
for a direct browser stream. The ``cloud_oauth`` path imports saved Polar
Flow records through AccessLink v3 in Settings → Integrations → Polar.
Both paths have status ``adapter_implemented_unqualified``. Neither opens
a live connection on the server.

No device is ``hardware_qualified``; that needs a record in the
:doc:`qualification` registry. ``server_connectable`` is true only for a
``brainflow_local`` or ``lsl_local`` adapter that a user-local runtime can open
with the device attached: OpenBCI Cyton (USB dongle, serial port), OpenBCI
Cyton+Daisy (16-channel USB dongle), OpenBCI Ganglion (BLE dongle or host BLE),
Muse 2, Muse S and Muse 2016 (native Bluetooth or a BLED112 dongle),
NeuroPawn Knight and Knight IMU (USB serial),
Mentalab Explore and Explore+ (classic Bluetooth),
Enophone (paired over Bluetooth first), BrainBit
and Callibri Yellow (on Windows or macOS; BrainBit also through a BLED112
dongle), FreeEEG32, FreeEEG128 and IronBCI32 (serial port), Neurosity Crown (on
the same network), g.tec Unicorn Hybrid Black (paired over Bluetooth; the first
paired headset is opened), Shimmer3 GSR+ (the original, hardware version 3;
its Bluetooth serial port; EDA only) and local-network Lab Streaming Layer
(``lsl_stream``) inlets. Local hardware transports are disabled under the
hosted production profile
(``FLUCTARA_PRODUCTION=true`` or ``FLUCTARA_LOCAL_HARDWARE_ENABLED=false``),
where physical opens fail closed with HTTP 409 or a WebSocket error. Every
other physical type is refused with 409 and its requirements before any
descriptor or consent check, and no physical type ever falls back to
BrainFlow's synthetic board. A successful physical connection reports
``qualification: adapter_implemented_unqualified``.

Send ``openbci_ganglion_native`` with ``mac_address`` for Ganglion firmware 3.
Omit ``serial_port``. Board 46 matches the address exactly. The live driver
starts the signal stream without enabling the accelerometer. Replay retains
recorded motion channels. The adapter awaits physical qualification.

Send ``neuropawn_knight`` or ``neuropawn_knight_imu`` with the local
``serial_port``. The live connection requires biometric consent before
it opens the port. It enables inputs 1 to 8 at gain 12. Disconnecting
cancels pending commands. Replay sends no commands.

Both models use one 125 Hz preset. The two electrode status bytes
remain in the raw bench capture. The ten-second setup counts towards
the requested bench duration. Choose a longer duration to collect data.

Knight IMU adds acceleration in m/s², angular velocity in rad/s and
magnetic flux density in µT. The compact view uses g, degrees per
second and milligauss. If any sample has all nine axes at zero, the
frame keeps the raw values and marks the channels ``not_reported``.
The compact view omits motion for that block and keeps the EEG.

Use ``mentalab_explore_4``, ``mentalab_explore_8``, ``mentalab_explore_plus_8``
or ``mentalab_explore_plus_32`` with a paired classic Bluetooth ``mac_address``
(six hexadecimal pairs separated by colons). Omit ``serial_port``. Only
legacy packets with all inputs enabled at 250 Hz are supported. Verify
the settings on the unit. The driver declares its rate independently of
the measured sample timing.

The default preset carries EEG or the selected EMG and ECG rows in µV.
The 20 Hz auxiliary preset carries recorder motion. The compact projection
converts acceleration to g and angular velocity to degrees per second.
The 1 Hz ancillary preset reports ``device_temperature_channels`` in °C,
``light_channels`` in lux and ``battery_channels`` as estimated percentages.
Replay uses the supplied preset files without opening a radio.

The local BrainFlow routes ``muse_s_bled`` and ``muse_2_bled`` require a
nonblank ``serial_port`` for the BLED112 dongle. They reject a supplied
``mac_address`` because the driver cannot use it to select a headset.
For Muse S and Muse 2, the default ``p21`` command on either local transport
enables four EEG channels at 256 Hz and motion at 52 Hz. A recording
with an ancillary file also replays the three 64 Hz optical rows as signed
counts. This does not establish that every sensor was active during capture.

Each BrainFlow preset has its own clock. The adapter checks every
timestamp in a block and compares the first one with the previous block's
last valid time. Equal times are allowed. A backwards step adds one
``source_timestamp_non_monotonic`` warning. The frame still carries its
original first and last times. Drift is measured from the end of the
first valid block, relative to the host's monotonic clock.

A negative, non-finite or unrepresentable time anywhere in a block adds
``source_timestamp_invalid``. That frame keeps its samples and sequence
but omits source timing and drift. The next block uses the last valid
clock reading. Live sessions and recorded captures apply the same checks.

For BrainFlow IDs 58 through 63, use the original board ID with a local
default preset recording. Playback marks all frames as simulated. The
files omit individual sample loss flags. On Sync-Trio, Sync-Octo and
OB3000, ECG occupies a separate row and uses the EEG timestamp. The
adapter reports unverified ECG alignment on that channel. Live connections
are disabled for all six models.

EmotiBit connections are disabled. The BrainFlow 5.24.0 driver does not
limit the size of an EmotiBit packet. REST returns HTTP 409 and WebSocket
returns an error before opening the device. File playback remains available
for recorded signals and never opens the EmotiBit network transport.

Replay, BrainFlow, LSL, and Chromium browser ``web_bluetooth`` / ``web_serial`` /
``web_usb`` adapters (including OpenBCI Cyton/Daisy 33-byte ADS1299 binary,
OpenBCI Ganglion ``0xFE84`` 18/19-bit delta decompression, and FTDI/CP2102
WebUSB bridges, each reported as ``adapter_implemented_unqualified`` with
default 10-20 ``channel_map`` labels) emit canonical ``fluctara.frame.v1``
signal frames. ``BrainFlowAdapter`` queries BrainFlow board descriptors dynamically
across default, auxiliary and ancillary presets (``eeg``, ``ppg``, ``eda``,
``temperature``, ``accel``, ``gyro`` and ``marker`` channels), adapts its
polling cadence (6 ms default within 4–8 ms at ``>= 250 Hz``; configurable in
4–250 ms), and reports ``source_timestamp_ns`` and ``clock_drift_ns``
for valid timestamp rows alongside host-monotonic receipt ticks.
``LslAdapter`` is wired into ``DeviceOrchestrator`` (``device_type:
lsl_stream``), polls locally every 10 ms, periodically samples
``inlet.time_correction()`` (default every 5 s, bounded by
``min(0.1, stall_timeout / 4)`` s), converts remote LSL timestamps into
host-monotonic nanoseconds (``TimeRole.EXPERIMENT_CORRECTED``), and records
``lsl_time_correction_s`` and residual ``lsl_clock_uncertainty_ns`` in frame
provenance; opt-in local-runtime ``LslStimulusOutlet`` broadcasts synchronised
``FluctaraStimulus`` (carrier/beat/AM envelope, phase and marker code) and
``FluctaraMetrics`` (order parameter, trust-gate state, coherence and refusal
code — omitting raw identity fields, though discoverable on the local LAN and
carrying biometric-derived metrics, so account-scoped callers enforce
``PUR-BIOMETRIC`` via ``owner`` and ``biometric_consent_checker`` before
opening) streams for research rigs. Every sensor frame arriving on a physical
connection (including BrainFlow modalities and any LSL stream type such as
``EEG``, ``ExG``, ``PPG``, ``EDA``, ``NIRS``, ``Gaze`` or ``MoCap``, regardless
of channel naming or client-supplied ``frame.source.simulated``) requires an
active ``PUR-BIOMETRIC`` grant ("Optional biometric and sensor processing")
before admission or retention, and withdrawing ``PUR-BIOMETRIC`` or erasing the
account stops physical streams and clears cached frames on both REST and
WebSocket device orchestrators via ``BIOMETRIC_FORGETTERS``. The
orchestrator's compatibility projection retains that record under ``frame``
while exposing the older channel-major fields alongside auxiliary modality
channels and timestamp provenance. Adapter replay certification is documented
in :doc:`device_conformance`; it is not physical device qualification.

For a local BrainFlow connection, the REST and WebSocket connect requests accept
optional ``brainflow_exg_montage`` assignments. Each entry selects a physical
``row`` and a modality (``eeg``, ``emg``, ``ecg`` or ``eog``) under preset
0, 1 or 2. The board descriptor must advertise the chosen modality on a shared
ExG row already admitted by the unit policy. Reclassifying a row retains its
samples, unit and order. These settings apply to the current connection and require
an authenticated account with both device and biometric consent before opening
the board. On biometric withdrawal the affected connection closes and its cached
samples are cleared.

A stream that dies ends instead of freezing (since 2026-11-25). When a BrainFlow
board's transport fails while streaming (a USB or radio drop, or its session
released), the adapter marks itself disconnected and reports the loss once.
The orchestrator then drops the connection and its latest sample, so neither
the device status nor the latest reading shows it and ``/ws/devices`` stops
sending its frames; it unplugs the stream from the closed-loop coordinator,
which zeroes any Kuramoto slots bound to it; and it records the loss for the
device's owner. This holds from the stream's first poll, and a board whose
stream fails to start is released and its connect fails. Reconnecting is an
explicit connect. The LSL adapter, not yet behind a route, opens its inlet
without automatic recovery and ends the same way when its source vanishes or
the stream stays silent past its stall bound (2 s by default); a stream without
a positive, finite nominal sample rate is refused at connect, since canonical
frames need one.

Signal-path qualification of physical units on the bench, and the ladder that
derives each path's rung from committed evidence, is documented in
:doc:`device_bench`.

Smartwatch acquisition and recovery constraints differ by platform and mode.
The vendor-neutral edge-node contract, official-source matrix, bounded offline
buffer and cursor replay are documented in :doc:`edge_sync`.

Instrument-derived visual calibration
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The authenticated ``/api/v1/capabilities/visual-calibrations`` collection
retains immutable current revisions for display optical metrology. A submission
binds its display fingerprint, exact capability revision, active qualification
version, channel calibration identity, meter and meter-calibration reference,
expiry, full-range luminance/CIE x-y transfer curve, refresh/VRR envelope,
viewing geometry, ambient illuminance, and measurement uncertainty. The server
accepts it only when the exact display exposes a current instrument-measured
visual actuator and the active qualification names that actuator.

These profiles make calibrated browser execution possible; they do not qualify
a display or make a photosensitivity or exposure-safety claim. A missing,
expired, stale, non-instrumented, or tuple-mismatched profile must result in no
flicker output. Spatial-pattern photosensitivity screening
(``fluctara.visualization.photosensitivity.screen_frame``, ``screen``,
``screen_rgb_frame_spatial``, and the matching browser guard
``screenSpatialPatternFrame`` / ``screenRgbaFrameSpatialPattern``) scans every
horizontal row and every vertical column across the whole frame together with
sixteen centred diametric traverses (``k*pi/16``) and three concentric
azimuthal rings (``25 %``, ``50 %``, ``75 %`` of the inscribed radius) centred
on the frame midpoint (fitting centred cymatic figures while rows and columns
cover off-centre gratings). Resampled radial and azimuthal traverses apply a
3-tap transverse median filter (``+/-1.5 px``) and 5-tap longitudinal binomial
anti-aliasing, with double-angle nematic coherence and radial-spoke alignment
rejecting closed-ring double counting of parallel gratings while still catching
radial pinwheels. Contrast is measured absolutely per traverse via a
peak/trough Schmitt trigger requiring at least ``0.10`` bar-to-bar difference
with the darker bar below ``0.80`` (``20 cd/m^2`` below ``160 cd/m^2`` on a
``200 cd/m^2`` SDR reference display per ITU-R BT.1702-3 Annex 1, Guideline 1
and informative Attachment 1; HDR displays above ``160 cd/m^2`` require the
stricter ``1/17`` Michelson contrast rule, which is not yet enforced here), so
bright overlays elsewhere in the frame cannot mask a grating, and ``lit_fraction`` reports the contrast-binarised lit-bar
pixel fraction rather than mean luminance (isoluminant fields with luminance
range below ``0.10`` carry zero luminance stripe pairs). Results are evaluated
against ITU-R BT.1702-3 Annex 1 Guideline 2 / Attachment 1 area and pair limits
(``> 5`` pairs above ``25 %`` oscillating or ``40 %`` stationary), the Epilepsy
Foundation stripe-pair caps (``<= 5`` oscillating, ``<= 8`` drifting), and the
``[1.0, 8.0]`` cycles-per-degree provocative grating band; pending an explicit
owner policy decision between single-cycle whole-frame enforcement (which fails
every delivered cymatic figure at some viewing distance) and a
sustained-grating rule, ``MINIMUM_PROVOCATIVE_CYCLES`` currently requires five
contiguous in-band cycles (matching the ``> 5``-pair broadcast trigger rather
than acting as a stricter independent axis below six pairs).

Use ``POST /api/v1/capabilities/visual-calibrations`` to append or replay
a revision. ``GET /api/v1/capabilities/visual-calibrations`` lists the
signed-in account's current profiles. To read one of them, call
``GET /api/v1/capabilities/visual-calibrations/{profile_id}``.

REST Endpoints
^^^^^^^^^^^^^^

.. list-table::
   :header-rows: 1
   :widths: 10 25 20 45

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/catalog``
     - ---
     - List every catalogue device type with ``category``, ``board_id``,
       ``eeg_channels``, ``sample_rate``, ``display_name``,
       ``integration``, ``server_connectable`` and ``paths``. Returns
       ``{"authority": "catalogue_only",
       "negotiation_required_for_physical": true, "devices": [...]}``.
   * - POST
     - ``/connect``
     - ``ConnectRequest``
     - Connect a synthetic source (``eeg_frequency_hz`` or ``hr_bpm``) or a
       server-connectable physical device. A physical device needs
       ``discovery_device_id`` of a present or degraded descriptor with the
       same ``catalogue_type``, a ``PUR-DEVICE`` grant, and
       ``allow_unqualified_device`` for an unrecognised device; optional
       ``serial_port`` and ``mac_address`` reach the adapter. 402 when the
       plan has no room for one more device (see the device allowance under
       membership), 409 for a device without an adapter or without a usable
       descriptor, 404 for an unknown descriptor, 400 when the adapter
       cannot open the device.
   * - POST
     - ``/disconnect``
     - ``DisconnectRequest``
     - Disconnect a device by ``device_id``. Returns
       ``{"status": "disconnected"}``. 404 if the device is not found.
   * - GET
     - ``/status``
     - ---
     - Summary of all active connections: device IDs, types, connection
       timestamps, and streaming state.
   * - GET
     - ``/data``
     - ---
     - Return the latest data frame from all connected devices. Fields
       include canonical ``frame`` plus compatibility ``eeg_channels``,
       ``sample_rate``, ``hr_rr_ms``, and ``timestamp`` values. Returns nulls
       when no device is streaming.

Request Models
^^^^^^^^^^^^^^

REST and WebSocket clients must send ``allow_unqualified_device`` as a JSON boolean
when supplied. Both transports reject strings and numeric substitutes. Synthetic
``hr_bpm`` accepts a JSON number above 0 and at most 300, and
``eeg_frequency_hz`` one above 0 and at most 128. Omit them or send ``null`` to
use the defaults. Invalid fields return HTTP 422 or a socket error before a
driver starts. An account runs at most 8 synthetic devices over REST and 8 over
its sockets; one more is refused with HTTP 400 or a socket error until another
one is disconnected.

**ConnectRequest:**

.. code-block:: json

   {
     "device_type": "synthetic_eeg",
     "eeg_frequency_hz": 10.0
   }

**DisconnectRequest:**

.. code-block:: json

   {
     "device_id": "dev_abc123"
   }

``/api/v1/hardwarev2`` — Hardware Integration v2
--------------------------------------------------

**Module:** ``src/fluctara/api/v1/hardwarev2.py``
**Prefix:** ``/api/v1/hardwarev2``
**Service:** ``src/fluctara/hardwarev2/wearables.py``

The compatibility module ``src/fluctara/api/v1/hardwarev2compat.py``
also serves the hardware API under ``/api/v3/hardware-v2``. Use
``POST /api/v3/hardware-v2/connect`` with the provider in the body,
``DELETE /api/v3/hardware-v2/disconnect/{provider}`` to disconnect and
``GET /api/v3/hardware-v2/status`` for the overall status. Both versions
share one store and take the account from the token. They ignore a
``user_id`` supplied in the body or query.

These hardware routes have no Oura, WHOOP, Garmin, Polar AccessLink or
HealthKit client, watchOS app or standalone recorder. The wellness tracker
imports saved records from Oura, WHOOP, Withings and Polar separately. Linking a
tracker account does not enable hardware readiness or recovery routes.
Earlier versions accepted any string as an
access token, reported the provider as connected, returned readiness and
recovery values derived from a hash of the user id and the date, and listed a
fixed ``accuracy`` for each provider; none of that came from a device.

REST Endpoints
^^^^^^^^^^^^^^

.. list-table::
   :header-rows: 1
   :widths: 10 35 20 35

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/providers``
     - ---
     - The five providers with ``name``, ``features`` (what the vendor
       offers), ``auth_method``, and the hardware API's ``integration``
       and ``requirement``.
   * - POST
     - ``/providers/{provider}/connect``
     - ``ConnectRequest``
     - 501. The token is not verified, stored or echoed. An unknown provider
       is 404.
   * - POST
     - ``/providers/{provider}/disconnect``
     - ---
     - Marks a connection stored by an earlier version as ``disconnected``;
       404 if none is stored.
   * - GET
     - ``/status/{provider}``
     - ---
     - ``not_connected``, or a stored connection with ``status: unverified``
       (stored as connected, never checked) or ``disconnected``; always with
       ``integration`` and ``requirement``. An unknown provider is 404.
   * - GET
     - ``/oura/readiness``
     - ---
     - 501; no Oura data is read.
   * - GET
     - ``/whoop/recovery``
     - ---
     - 501; no WHOOP data is read.
   * - POST
     - ``/apple-watch/complication``
     - ``ComplicationRequest``
     - 400 for a ``complication_type`` other than ``hrv_gauge``,
       ``readiness_ring``, ``strain_bar``, ``recovery_score`` or
       ``sleep_quality``; otherwise 501, because complications need a
       FLUCTARA watchOS app.
   * - POST
     - ``/standalone-session``
     - ``StandaloneSessionRequest``
     - 501; nothing would record the session. Record devices through
       ``/api/v1/devices``.
   * - GET
     - ``/standalone-session/{session_id}``
     - ---
     - A session stored by an earlier version, reported with
       ``status: not_recording`` and ``recording: false``; another account's
       or a missing session is 404.

A 501 body has the form shown in the ``/api/v2`` section below, with
``provider`` set to the provider, ``apple_watch`` or ``standalone_recorder``.
The operator dashboard's Wearables v2 panel shows the same status and
requirement per provider and offers only the disconnect of a stored
connection.

Request Models
^^^^^^^^^^^^^^

**ConnectRequest (hardwarev2):** on ``/api/v3/hardware-v2/connect`` the body
also carries ``provider``.

.. code-block:: json

   {
     "access_token": "provider_access_token",
     "refresh_token": "provider_refresh_token"
   }

**ComplicationRequest:**

.. code-block:: json

   {
     "complication_type": "hrv_gauge",
     "data_source": "oura"
   }

**StandaloneSessionRequest:**

.. code-block:: json

   {
     "device_type": "polar_h10",
     "config": {"sample_rate_hz": 130}
   }

``/api/v2`` — Wearable compatibility routes
---------------------------------------------

**Module:** ``src/fluctara/api/v1/wearablescompat/``
**Service:** ``src/fluctara/devices/wearables_compat.py``, with one bridge per provider in
``src/fluctara/devices/wearables_compat_bridges/``

These routes keep the request shapes of the standalone wearable bridge. Every
route needs an authenticated account except ``GET /api/v2/terra/providers``
and the signed ``POST /api/v2/terra/webhook``. These bridge routes cannot reach a vendor account.
Tracker imports use separate provider clients.

Status counts belong to the signed-in account.
``GET /api/v2/apple-watch/status`` counts its registered devices and running sessions.
``GET /api/v2/wearables/status`` counts its connected Garmin and WHOOP providers.
On ``GET /api/v2/terra/status``, ``connected_users`` counts the Terra connections
listed for that account by ``GET /api/v2/terra/users``.
A query parameter cannot select another account.

.. list-table::
   :header-rows: 1

   * - Prefix
     - What works
     - What is refused
   * - ``/api/v2/apple-watch``
     - Watches and HealthKit samples reported by a companion app; sessions and
       summaries computed from those samples.
       ``POST /healthkit/push`` validates heart rate and RR samples before storing
       or streaming any part of a batch. A non-numeric or non-finite reading
       returns 400 and leaves the batch unapplied. Both live sessions and daily
       summaries use the first non-null value, including zero, in this order
       for heart rate (``heart_rate``, ``hr_bpm``, ``value``) and RR intervals
       (``hr_rr_ms``, ``rr_ms``, ``value``). Numeric strings are accepted.
       Booleans and empty strings are invalid.
       ``POST /healthkit/sync`` counts retained samples from the last ``days_back``
       days (1 to 90, default 7). Both ends of the returned UTC interval count.
       Heart rate and RR timestamps use ISO 8601. A missing timestamp defaults
       to receipt time. A timestamp without an offset means UTC.
       Invalid timestamps reject the batch with 400. Older records with unreadable
       timestamps are excluded from both counts and daily summaries.
       The daily summary converts offsets to UTC before selecting a calendar day.
       ``GET /daily-summary`` takes a
       ``date``, by default the current UTC day. ``POST /connect-simulated`` creates one separate watch marked
       ``simulated: true`` per account and returns it on subsequent calls.
       Companion watches keep their registration and session history.
       ``POST /register`` returns 409 if the device ID belongs to the simulator.
     - ---
   * - ``/api/v2/wearables`` (Garmin, WHOOP)
     - ``POST /connect-simulated``; stress, recovery, sleep, activity, strain
       and readiness then return generated values, each entry and summary
       marked ``simulated: true``.
     - ``GET /auth-url`` and ``POST /auth/callback`` answer 501; no token is
       created. An unknown provider is 400.
   * - ``/api/v2/huawei``
     - ``POST /connect-simulated``; the data routes then return generated
       values marked ``simulated: true``.
     - ``GET /auth-url`` and ``POST /auth/callback`` answer 501.
   * - ``/api/v2/terra``
     - ``POST /connect/simulated`` creates a simulated Terra user owned by the
       caller; its data routes return generated values marked
       ``simulated: true`` for an inclusive date range of up to 90 days. Each signed ``auth`` event establishes a connection and checks the incoming
       account's ``PUR-BIOMETRIC`` choice before storing the event.
       A change of owner removes previous events.
       Readings require an established connection and the owner's consent.
       A reading received before linking, with a conflicting account, or during
       a replacement that invalidates its consent check returns ``retained: false``.
       Matching ``deauth`` and ``access_revoked`` events remove the connection and its readings.
       ``GET /status`` reports ``simulated_only``.
     - ``POST /connect/widget`` answers 501 and returns no widget URL. Data
       routes for a user added by a real webhook answer 501, because nothing
       can read that user's data. A date range spanning more than 90 days
       answers 400.
   * - ``/api/v2/emotibit``
     - A simulated EmotiBit only (``POST /connect/simulated``); snapshots and
       signal views are generated, and ``GET /discover`` lists it with
       ``ip_address: null``.
     - ---
   * - ``/api/v2/dexcom``
     - ``GET /status`` reports ``connected: false`` with the requirement;
       ``POST /disconnect`` succeeds and changes nothing.
     - ``POST /connect``, ``GET /current``, ``GET /readings`` and both polling
       routes answer 501. The connect route reads no body, so a Dexcom user
       name or password is never accepted, logged or stored.

A refusal has status 501 and this body; it names no credential or user value:

.. code-block:: json

   {
     "detail": "Provider sign-in is not integrated for garmin. Needs Garmin Health API partner approval for the operator.",
     "provider": "garmin",
     "integration": "not_integrated",
     "requirement": "Needs Garmin Health API partner approval for the operator."
   }

Without a connection, Garmin stress and WHOOP strain, the Huawei data routes
and the EmotiBit views answer 400, while recovery, sleep and activity return
an empty list. Sessions, Terra users and EmotiBit devices of another account
answer exactly like missing ones.

**Apple Watch erasure.** While biometric erasure is pending for the signed-in
account, watch status, HealthKit sync, session state, session stop and the
daily summary return HTTP 503 with ``consent_cleanup_pending``. Retry after
the interval in ``Retry-After``. Registration and the device list remain
available. After erasure, a request to stop a deleted session returns 404.

**Biometric choice.** Heart rates and RR intervals are biometric, so
``POST /api/v2/apple-watch/healthkit/push`` and
``POST /api/v2/apple-watch/session/start`` need the explicit ``PUR-BIOMETRIC``
choice and otherwise answer 403 ``privacy_choice_required`` (reason
``missing_grant``); registering a watch does not. Withdrawing
``PUR-BIOMETRIC`` drops the account's pushed samples, its watch sessions with
their readings and the Terra events retained for its connections; registered
watches and provider connections stay. Until 2026-11-19 pushed samples and
every verified Terra webhook were kept without the choice, and a ``deauth``
left the connection's retained events in memory where no export or erasure
could reach them. The simulated providers generate their values from a seed
and hold no person's readings.

``/api/v2/eeg`` — Simulated EEG sessions
-----------------------------------------

**Modules:** ``src/fluctara/api/v1/eeg.py``, ``src/fluctara/api/v1/eeg_compat.py``

``GET /devices`` lists ``simulated`` first and then every catalogued EEG device
with its ``integration`` and ``connects_here``. Only ``simulated`` (the
catalogue's ``synthetic_eeg``) connects on this route; a physical EEG type
answers 501 with this route's limit and the catalogue requirement, and an
unknown type answers 400. Physical EEG connects through ``/api/v1/devices``
and streams over ``/ws/devices``.

A session generates a signal at its ``target_frequency`` (default 10 Hz) with
a 10 Hz component and a harmonic, and analyses it with a Hann-windowed
256-sample spectrum at 256 Hz. Band powers, peak frequency, dominant band and
``entrainment_ratio`` therefore describe the generator, not a person; every
snapshot, summary and stop answer carries ``simulated: true`` and that
``basis``. Without the Rust engine the same spectrum is computed in Python and
matches the engine to within 1e-9 relative. Earlier versions connected any
catalogued EEG type, labelled the generated signal with that device's name,
and without the engine reported band powers from a curve centred on the target
and the target itself as the peak.

Band powers use the five contiguous bands ``GET /bands`` lists — delta
[0.5, 4), theta [4, 8), alpha [8, 13), beta [13, 30), gamma [30, 100] Hz, a bin
on a shared edge in the upper band — and add ``smr``, the 12–15 Hz sub-band,
which overlaps alpha and beta and is not part of the total or the dominant
band. Until 2026-09-15 the engine's beta started at 15 Hz, so power between 13
and 15 Hz counted in no band.

Glucose (CGM) routes
--------------------

**Modules:** ``src/fluctara/api/v1/cgmreports.py``,
``src/fluctara/api/v1/cgmcompat.py``, ``src/fluctara/api/v1/cgmreportcompat.py``,
``src/fluctara/devices/metabolic/cgm_reports.py``

No glucose sensor is integrated (Dexcom and FreeStyle Libre need operator
applications; see the catalogue). Every value on these routes is either supplied
by the caller or explicitly simulated.

.. list-table::
   :header-rows: 1

   * - Prefix
     - Behaviour
   * - ``/api/v1/cgm``
     - ``POST /adaptation`` applies the protocol rule (pause below 70 mg/dL,
       shift to alpha above 180 mg/dL, otherwise continue) to
       ``glucose_mg_dl`` and optional ``trend`` in the request body (since
       2026-11-21 the reading no longer travels in the query string, where
       proxies and access logs keep it; ``GET`` answers 405) — a reading
       needs the explicit ``PUR-BIOMETRIC`` choice —, answering
       ``source: caller_supplied``, the reading's ``glucose_range``
       (``below_range``, ``in_range``, ``above_range``), the rule's
       ``protocol_action`` and ``recommendation``, and ``basis`` (the 70 and
       180 mg/dL bounds come from the International Consensus on Time in
       Range; the actions are this application's rule, not medical guidance);
       without ``glucose_mg_dl`` it answers 501.
       ``POST /demo-readings`` returns a fixed demonstration day of 96 readings
       marked ``simulated: true``. ``POST /summary``, ``/hourly`` and
       ``/export/csv`` work on the readings in the request; each reading needs
       a finite ``value_mg_dl`` (422 otherwise). Glucose readings are
       biometric, so the three need the explicit ``PUR-BIOMETRIC`` choice (403
       ``privacy_choice_required`` without it, since 2026-11-21; a refused
       export charges no export unit). The hourly profile reports
       ``null`` for an hour without readings and skips a timestamp without an
       hour 00–23. The CSV export quotes text and prefixes cells that start
       with ``=``, ``+``, ``-``, ``@``, tab or carriage return with an
       apostrophe.
   * - ``/api/v2/cgm``
     - Nothing exists until ``POST /connect/simulated``, which adds 24 hours of
       5-minute readings marked ``simulated: true``; ``POST /disconnect``
       discards them. Views of the stream say ``simulated: true``:
       ``statistics`` reports the glucose management indicator
       (``gmi_percent`` = 3.31 + 0.02392 × mean mg/dL); ``agp`` groups the
       readings by their hour in the IANA time zone ``tz`` (default ``UTC``;
       an unknown zone is 422), computes each hour's median and quartiles, and
       reports ``time_zone`` and the stream's actual span in
       ``agp_window_days``; ``chart`` filters by ``hours``; ``daily-report``
       covers the last 288 readings, names their first and last UTC instants in
       ``window_start`` and ``window_end``, and reports
       ``time_in_range_pct: null`` without readings.
       ``GET /patterns`` answers 501.
   * - ``/api/v2/cgm-report``
     - ``GET /generate`` answers 501, because the account has no readings.
       ``POST /generate-from-data`` builds the HTML or JSON report from the
       readings sent, escaping every value in HTML; the readings need the
       explicit ``PUR-BIOMETRIC`` choice (since 2026-11-21; a refused report
       charges no export unit); ``GET /status`` reports
       ``account_readings_available: false``.

Earlier versions generated a glucose trace on the first read of ``/api/v2/cgm``
even without a connection and served it as the account's data, drew the AGP
curves from fixed sines, reported an estimated A1c from an unsourced formula,
returned fixed "detected" patterns with made-up confidences, drew a random
glucose value on every ``/adaptation`` request and reported hypoglycaemia or
hyperglycaemia from it, and built ``/api/v2/cgm-report/generate`` from a
synthetic trace labelled ``dexcom_g7``.

Standalone device compatibility routes
--------------------------------------

**Modules:** ``src/fluctara/api/v1/focuscalmcompat.py``,
``src/fluctara/api/v1/apollocompat.py``, ``src/fluctara/api/v1/devicescompat.py``

These routes keep the paths and request shapes of the standalone client. None
of them reaches hardware and none stores anything; real connections use
``/api/v1/devices`` and ``/ws/devices``. Earlier versions returned fixed scan
results with made-up Bluetooth addresses and serial ports, created
"connected" devices for any id or name, and served focus, calm, EEG, PPG,
heart-rate and HRV values computed from sines of the clock, a random
calibration noise floor and fixed library versions.

.. list-table::
   :header-rows: 1

   * - Prefix
     - What works
     - What is refused or empty
   * - ``/api/v1/focuscalm``
     - ``POST /scan`` answers ``available: false``, no devices, and the
       catalogue requirement (no published protocol, no BrainFlow board).
     - ``connect``, ``calibrate`` and ``session/start`` answer 501
       (``provider: focuscalm``). ``session/stop``, ``metrics`` and
       ``device/{id}`` answer 404; ``disconnect`` removes nothing.
   * - ``/api/v1/apollo``
     - ``POST /scan`` answers no devices with the catalogue requirement.
       ``GET /vibes`` lists the fixed vibe entries; ``GET /recommend`` looks
       up a fixed table by state and time of day and says in ``basis`` that
       ``hrv`` and ``stress`` are not used; an ``hrv`` value travels only in
       the body of ``POST /recommend`` (in the query string it is refused
       with 400, since 2026-11-21, so proxies and access logs never keep it)
       and, as a reading the request carries, needs the explicit
       ``PUR-BIOMETRIC`` choice (403 ``privacy_choice_required`` without it,
       since 2026-11-19).
     - ``connect`` and ``vibe/start`` (after the vibe name is validated)
       answer 501 (``provider: apollo_neuro``). ``vibe/stop``, ``intensity``
       and ``session/{id}`` answer 404; ``disconnect`` removes nothing.
   * - ``/api/v1/devices`` (compat)
     - ``POST /scan`` answers no devices with the requirement; the list,
       ``dashboard``, ``health`` and ``data/aggregated`` report no devices
       and no values.
     - ``POST /{device_id}/connect`` answers 501
       (``provider: hardware_bridge``); every other per-device route answers
       404.
   * - ``/api/v3/devices``
     - ``GET /available`` names the EEG devices ``/api/v1/devices`` can
       connect in this server process; ``GET /eeg/supported`` lists the
       catalogue's EEG devices with ``integration`` and
       ``server_connectable``, giving channels and sample rate only where an
       adapter reads them; ``GET /libraries/status`` reports whether
       BrainFlow and bleak are installed and their versions; ``GET /status``
       reports ``available: false``.
     - ``eeg/connect``, ``ble/connect``, ``data/current``, ``data/eeg``,
       ``data/hrv``, ``data/heart-rate``, ``calibrate`` and ``serial-ports``
       answer 501. Disconnects and stream control report zero devices; a
       named device is 404.

WebSocket ``/ws/devices``
--------------------------

**Module:** ``src/fluctara/ws/devices.py``

Full-duplex WebSocket for device control and real-time EEG/HR data
streaming. Once a device is connected, the server pushes ``eeg_data``
frames continuously until the device is disconnected.

Connection
^^^^^^^^^^

.. code-block:: text

   ws://host:port/ws/devices

Actions
^^^^^^^

.. list-table::
   :header-rows: 1
   :widths: 15 35 50

   * - Action
     - Parameters
     - Server Response
   * - ``connect``
     - ``device_type`` (required); synthetic: ``eeg_frequency_hz`` or
       ``hr_bpm``; physical: ``discovery_device_id``,
       ``allow_unqualified_device``, ``serial_port``, ``mac_address``
     - ``{"type": "connected", "device_id": "...", "qualification": "...",
       ...}``, or ``{"type": "error", "code": "privacy_choice_required",
       "purpose": "PUR-DEVICE", "reason": "<reason>"}`` (carrying the
       ``ProcessingGate`` denial code: ``missing_grant``, ``withdrawn``,
       ``expired``, ``restricted``, or ``objected``) when a physical
       device lacks ``PUR-DEVICE``, or ``{"type": "error", "msg": "..."}`` for
       the same refusals as REST. Withdrawing ``PUR-DEVICE`` disconnects
       physical devices on this socket manager as well as REST. After
       connection, the server pushes ``{"type": "eeg_data", ...}`` frames.
   * - ``disconnect``
     - ``device_id``
     - ``{"type": "disconnected", "device_id": "..."}``. Stops data
       streaming for the device.
   * - ``status``
     - ---
     - ``{"type": "status", ...}`` with all active connections.
   * - ``ingest_frame``
     - ``frame`` (``fluctara.frame.v1`` ``SignalFrame``)
     - ``{"type": "frame_ingested", ...}``. Every client ``ingest_frame``
       payload targets the account's own closed-loop coordinator and requires
       ``PUR-BIOMETRIC`` regardless of ``frame.source.simulated``, otherwise
       answering ``{"type": "error", "code": "privacy_choice_required",
       "purpose": "PUR-BIOMETRIC", "reason": "<reason>"}`` with the
       ``ProcessingGate`` denial code (``missing_grant``, ``withdrawn``,
       ``expired``, ``restricted``, or ``objected``) without
       updating the coordinator (matching ``/ws/closedloop``).

Data Stream
^^^^^^^^^^^

After a successful ``connect``, the server pushes data frames at the
device's native sample rate. New clients consume the canonical ``frame``;
legacy fields remain a compatibility projection:

.. code-block:: text

   {
     "type": "eeg_data",
     "frame": {"schema": "fluctara.frame.v1", "frame_type": "signal", "...": "..."},
     "eeg_channels": [[0.12, -0.34]],
     "sample_rate": 256.0,
     "timestamp": 1711234567.89
   }

The stream is managed by an internal listener queue (capacity 100).
Disconnecting the WebSocket automatically removes the listener and
cancels the drain task.

Source Files
------------

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - Device REST routes
     - ``src/fluctara/api/v1/devices.py``
   * - Hardware v2 REST routes
     - ``src/fluctara/api/v1/hardwarev2.py``
   * - Wearable compatibility routes
     - ``src/fluctara/api/v1/wearablescompat/``
   * - Wearable compatibility service
     - ``src/fluctara/devices/wearables_compat.py``
   * - Wearable provider bridges
     - ``src/fluctara/devices/wearables_compat_bridges/``
   * - Provider refusal (HTTP 501)
     - ``src/fluctara/devices/provider_integration.py``
   * - Standalone device compatibility routes
     - ``src/fluctara/api/v1/focuscalmcompat.py``, ``apollocompat.py``, ``devicescompat.py``
   * - Simulated EEG sessions
     - ``src/fluctara/api/v1/eeg.py``, ``eeg_compat.py``
   * - Glucose (CGM) routes
     - ``src/fluctara/api/v1/cgmreports.py``, ``cgmcompat.py``, ``cgmreportcompat.py``, ``src/fluctara/devices/metabolic/cgm_reports.py``
   * - Device WebSocket
     - ``src/fluctara/ws/devices.py``
   * - Device orchestrator
     - ``src/fluctara/devices/orchestrator.py``
   * - Device catalog
     - ``src/fluctara/devices/catalog.py``
   * - Wearable provider surface
     - ``src/fluctara/hardwarev2/wearables.py``
   * - Hardware v3 compatibility routes
     - ``src/fluctara/api/v1/hardwarev2compat.py``
   * - Hardware v2 ORM engine
     - ``src/fluctara/hardwarev2/orm_devices.py``

Browser Web Bluetooth Drivers
-----------------------------

The browser sensor bus provides Chromium desktop/Android Web Bluetooth drivers (``adapter_implemented_unqualified`` in ``DEVICE_CATALOG``) for **Polar H10** (Polar PMD with control-point acknowledgement, 130 Hz signed 24-bit ECG, 25/50/100/200 Hz 3-axis accelerometer including uncompressed and delta-compressed frames, and Pan-Tompkins RR extraction with host-receive timing; hardware timing qualification remains open) and **Muse 2 / Muse S** (``0xFE8D`` ``p21``/``p50`` 256 Hz 12-bit EEG, 64 Hz 24-bit PPG, 52 Hz IMU, packet-loss quality annotations, and signal-derived electrode contact quality). **Polar Verity Sense** supports 55/135 Hz four-channel optical PPG, quality-gated optical PPI and 52 Hz acceleration over Web Bluetooth. It lacks ECG. Safari, iOS WebKit, and Firefox do not expose Web Bluetooth and require a native host.
