.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — protocols documentation

Clinical Protocols
==================

**Module:** ``src/fluctara/api/v1/protocols/`` (one module per protocol family)
**Prefix:** ``/api/v1/protocols``

The protocols API generates clinically referenced audio stimulation and
manages protocol sessions. It covers eight protocol types: gamma
entrainment (40 Hz), vagus nerve stimulation (SSP-inspired), HRV
biofeedback breathing guides, tinnitus therapy (notched music, residual
inhibition), individual alpha frequency (IAF) personalisation,
theta-gamma coupling, autonomic nervous system (ANS) protocol selection,
and breath pacing.

The four ``/…/generate`` routes return WAV audio through the durable render
queue (see `Generated audio`_); session lifecycle management uses the
ORM-backed ``ORMProtocolSessionStore``.

For the underlying clinical evidence and protocol design rationale, see
:doc:`../theory/clinical-protocols`.

Endpoints
---------

.. list-table::
   :header-rows: 1
   :widths: 10 28 20 42

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/gamma/generate``
     - ``GammaRequest``
     - Queued. WAV of a carrier amplitude-modulated at 40 Hz, stereo with a
       40 Hz binaural beat unless ``include_binaural`` is false. The result
       names its carrier and the level it is delivered at:
       ``X-Fluctara-Carrier-Hz`` and ``X-Fluctara-Carrier-Level-dBFS`` (per
       ear the loudest Hann-weighted 100 ms sine-equivalent level over the
       first 10 s, never above the ear's sample peak, the louder ear counting;
       ``silent`` for a silent render), so a player can target a level above
       the listener's hearing threshold.
   * - POST
     - ``/vagus/generate``
     - ``VagusRequest``
     - Queued. WAV of the mode's rhythm on a ``carrier_hz`` tone (default
       432 Hz), amplitude-modulated or binaural, peaking at ``intensity``.
       The result names its carrier and delivered level like
       ``/gamma/generate``.
   * - POST
     - ``/hrv/generate``
     - ``HRVRequest``
     - Queued. Mono WAV breathing pacer gliding 300–400 Hz once per breath at
       ``breathing_rate`` breaths/min.
   * - POST
     - ``/tinnitus/generate``
     - ``TinnitusRequest``
     - Queued. Mono WAV of notched pink noise, pink masking noise,
       residual-inhibition bursts or brown noise.
   * - GET
     - ``/info/{protocol_type}``
     - —
     - Retrieve protocol metadata (``name``, ``duration_minutes``, clinical
       ``references``, and protocol-specific fields) for all eight built-in
       protocol types. Unknown types return HTTP 404.
   * - GET
     - ``/types``
     - —
     - List all available protocol types: ``gamma``, ``vagus``,
       ``hrv``, ``tinnitus``, ``iaf``, ``theta_gamma``, ``ans``,
       ``breath_pacer``.
   * - GET
     - ``/templates``
     - —
     - List all built-in phase-scheduled protocol templates with their
       canonical ``template_sha256`` digests.
   * - GET
     - ``/templates/categories``
     - —
     - List protocol template categories and counts.
   * - GET
     - ``/templates/popular``
     - —
     - List the most popular protocol templates (``limit`` query parameter
       1–50, default 10; values outside 1–50 return HTTP 422).
   * - GET
     - ``/templates/search``
     - —
     - Search protocol templates with a non-blank query ``q`` (1–128
       characters; empty or whitespace-only queries return HTTP 422).
   * - GET
     - ``/templates/category/{category}``
     - —
     - List protocol templates in one category (unknown category returns
       HTTP 404).
   * - GET
     - ``/templates/{protocol_id}``
     - —
     - Fetch one protocol template by identifier with its
       ``template_sha256`` digest (unknown identifier returns HTTP 404).
   * - POST
     - ``/templates/{protocol_id}/audio``
     - ``TemplateAudioBody``
     - Queued. Stream a phase-scheduled WAV render of the named template
       (``extra="forbid"``; unknown identifier returns HTTP 404 before
       admission).
   * - POST
     - ``/templates/{protocol_id}/session/start``
     - —
     - Start a persisted, owner-scoped guided template session
       (``POST /session/start/{protocol_id}`` standalone alias; unknown
       template returns HTTP 404).
   * - GET
     - ``/session/{session_id}``
     - —
     - Return the caller's own guided template session state
       (``GET /templates/session/{session_id}`` alias; unknown or foreign
       sessions return HTTP 404).
   * - POST
     - ``/session/{session_id}/next``
     - —
     - Advance the caller's own guided template session to its next phase
       (``POST /templates/session/{session_id}/next`` alias; unknown or
       foreign sessions return HTTP 404).
   * - POST
     - ``/session/{session_id}/stop``
     - —
     - Stop the caller's own guided template session
       (``POST /templates/session/{session_id}/stop`` alias; unknown or
       foreign sessions return HTTP 404).
   * - POST
     - ``/iaf/estimate``
     - ``IAFEstimateRequest``
     - Estimate individual alpha frequency from age and traits.
       Returns ``iaf_hz``, personalised band boundaries, and an
       entrainment recommendation for the given cognitive state.
   * - POST
     - ``/iaf/from-eeg``
     - ``IAFFromEEGRequest``
     - Detect IAF from a raw EEG signal of 1–65 536 finite numeric samples
       with ``sample_rate`` above 0 and at most 100 000 Hz (default 256 Hz;
       booleans, empty or oversized signals, or out-of-range rates are 422,
       since 2026-11-24): the alpha peak above the 1/f background. Returns
       ``iaf_hz``, bands, and confidence. Keeps nothing; the recording is
       biometric, so it needs the explicit ``PUR-BIOMETRIC`` choice (403
       ``privacy_choice_required`` without it, since 2026-11-21).
   * - POST
     - ``/theta-gamma/pac``
     - ``PACRequest``
     - Measure phase-amplitude coupling (PAC) between theta phase and
       gamma amplitude via the scale-invariant Tort et al. (2010) 18-bin
       KL-divergence Modulation Index (``modulation_index`` and
       ``coupling_strength`` in ``[0, 1]``, rounded to 6 decimals)
       alongside raw Canolty et al. (2006) Mean Vector Length
       (``raw_mvl``) in an EEG signal of 1–65 536 finite numeric samples
       with ``sample_rate`` above 0 and at most 100 000 Hz and
       ``theta_hz``, ``gamma_hz``, ``bandwidth`` (theta half-width,
       default 2.0 Hz), and optional ``gamma_bandwidth`` (amplitude
       half-width, default ``theta_hz + 4.0`` Hz so
       ``gamma_hz ± theta_hz`` modulation sidebands stay inside the
       band; explicit values ``<= theta_hz`` are refused with 422) above
       0 and at most 50 000 Hz (booleans or out-of-range values are 422,
       since 2026-11-24). Finite-length uncoupled noise carries a small
       positive bias (at ``n = 1024`` samples, white-noise median MI is
       ~0.0014 and 95th percentile ~0.0027; at ``n = 4096``, median is
       ~0.0004 and 95th percentile ~0.0006), so values near 0.001 on
       short windows should not be treated as coupling without a longer
       window or surrogate control. Signed in; the signal is a reading,
       so it needs the explicit ``PUR-BIOMETRIC`` choice (403
       ``privacy_choice_required`` without it, since 2026-11-22).
   * - POST
     - ``/theta-gamma/demo/pac``
     - ``DemoPACRequest``
     - Demonstration: the server makes four seconds of a synthetic
       theta–gamma signal at 256 Hz from ``theta_hz`` (≤ 12), ``gamma_hz``
       (≤ 100) and ``coupling`` (0–1) and measures it with the same
       estimator, both bands ``theta_hz + 4`` Hz wide on either side.
       Returns ``source: "synthetic"`` with the PAC result. Signed-in
       callers only; takes no reading (any other field is a 422) and needs
       no choice (since 2026-11-22).
   * - GET
     - ``/theta-gamma/modes``
     - —
     - List available theta-gamma coupling modes with their default
       configurations.
   * - POST
     - ``/ans/select``
     - ``ANSSelectRequest``
     - Select the optimal ANS protocol based on HRV metrics (RMSSD,
       SDNN, LF/HF) and the user's goal (balance, activation, or
       calming). Keeps nothing; the metrics are biometric, so it needs
       the explicit ``PUR-BIOMETRIC`` choice (403
       ``privacy_choice_required`` without it, since 2026-11-19).
   * - GET
     - ``/ans/protocols``
     - —
     - List all ANS protocol definitions with their parameters and
       target autonomic effects.
   * - POST
     - ``/breath/start``
     - ``BreathStartRequest``
     - Create a breath pacer session with the specified breathing
       pattern (``coherence``, ``box``, ``relaxation_478``,
       ``physiological_sigh``); the session carries the pattern's ordered
       ``phases``.
   * - GET
     - ``/breath/patterns``
     - —
     - List the breathing patterns: ordered ``phases`` in seconds, rate,
       name, ``citation``, ``timing_source`` and ``source_protocol``.
   * - POST
     - ``/sessions/start``
     - ``SessionStartRequest``
     - Start an ORM-persisted protocol session with the given type and
       optional configuration override.
   * - POST
     - ``/sessions/{session_id}/stop``
     - —
     - Stop a running protocol session. Returns 404 if the session is
       not found.
   * - GET
     - ``/sessions``
     - —
     - List recent protocol sessions. Accepts optional ``limit`` query
       parameter (1–200, default 20).

Request Models
--------------

**GammaRequest:**

.. code-block:: json

   {
     "duration_s": 30.0,
     "carrier_frequency": 250.0,
     "modulation_depth": 0.8,
     "include_binaural": true
   }

**VagusRequest:**

.. code-block:: json

   {
     "duration_s": 30.0,
     "mode": "ssp_inspired",
     "intensity": 0.7,
     "carrier_hz": 432,
     "delivery": "amplitude_modulation"
   }

**HRVRequest:**

.. code-block:: json

   {
     "duration_s": 30.0,
     "breathing_rate": 6.0
   }

**TinnitusRequest:**

.. code-block:: json

   {
     "duration_s": 30.0,
     "protocol": "notched_music",
     "tinnitus_frequency": 4000.0,
     "notch_width": 500.0
   }

Supported ``protocol`` values: ``notched_music``,
``residual_inhibition``, ``masking``. ``neuromodulation`` is refused with 422
and its reason: no cited protocol for sound aimed at the tinnitus pitch has
been approved (since 2026-11-25).

Generated audio
~~~~~~~~~~~~~~~

The four generate routes are queued generators under the admission and
recovery contract of the audio API (:doc:`audio`): an Idempotency-Key is
required, each new render reserves one ``audio_generations`` unit, and the
answer is 200 with the WAV, 202 while rendering, 409 for a reused key with
changed parameters, 428 without a key or 429 at capacity. Every render is
44.1 kHz 16-bit PCM, faded linearly over up to 30 s at each end (half the
render when it is shorter) and rendered block by block. ``duration_s`` is
greater than 0 and at most 3600.

.. list-table::
   :header-rows: 1
   :widths: 12 34 54

   * - Route
     - Parameters and bounds
     - Signal
   * - ``gamma``
     - ``carrier_frequency`` 20–16 000 Hz, ``modulation_depth`` 0–1,
       ``include_binaural``
     - ``carrier · ½(1 + depth · sin 2π·40t)``; binaural adds the carrier left
       and a tone 40 Hz higher right at 0.3 each. Both ears share one scale,
       peak 0.8.
   * - ``vagus``
     - ``mode``, ``intensity`` above 0 and at most 1 (output peak),
       ``carrier_hz`` whole hertz 100–600 (default 432), ``delivery``
       ``amplitude_modulation`` (default) or ``binaural``
     - The mode's rhythm on the carrier, see `Vagal rhythm delivery`_.
       Amplitude modulation is mono; binaural is stereo with both ears on one
       scale.
   * - ``hrv``
     - ``breathing_rate`` 3–12 breaths/min
     - Tone gliding from 300 Hz up to 400 Hz and back once per breath, peak 0.3.
   * - ``tinnitus``
     - ``protocol``, ``tinnitus_frequency`` 250–16 000 Hz, ``notch_width``
       50–2000 Hz; for ``notched_music`` the notch must stay above 0 Hz
       (``tinnitus_frequency − notch_width/2 > 0``), else 422
     - ``notched_music``: pink noise with ``tinnitus_frequency ± notch_width/2``
       removed, peak 0.6. ``masking``: pink noise and ``residual_inhibition``:
       pink noise for the first 10 s of every 30 s; these two peak at 0.3.
       ``neuromodulation``: 422 with its reason, before anything is queued or
       charged.

Vagal rhythm delivery
^^^^^^^^^^^^^^^^^^^^^

The vagal rhythms lie below the audible band, so a tone at the rhythm
frequency would not be heard. Each rhythm is carried by an audible tone of
``carrier_hz`` (c), and is described by its phase φ(t):

.. list-table::
   :header-rows: 1
   :widths: 20 25 35 20

   * - ``mode``
     - Rhythm
     - φ(t)
     - Gate
   * - ``ssp_inspired``
     - 0.1 Hz
     - 2π·0.1t
     - —
   * - ``low_frequency``
     - 1 Hz
     - 2π·1t
     - —
   * - ``anti_stress``
     - 25 ± 1.5 Hz, one glide every 10 s
     - 2π·25t + 15(1 − cos 2π·0.1t)
     - —
   * - ``anti_inflammatory``
     - 10 Hz
     - 2π·10t
     - sounds while sin 2π·0.5t > 0, one second in two

- **amplitude_modulation** (mono): ``sin(2π·c·t) · ½(1 + sin φ(t))``. The
  rhythm is the loudness envelope of the sound, audible from loudspeakers and
  headphones; the spectrum holds the carrier and sidebands at c ± rhythm.
- **binaural** (stereo): left ``sin(2π·c·t)``, right ``sin(2π·c·t + φ(t))``.
  Each ear hears a steady tone; the right ear's instantaneous frequency is
  c + φ′(t)/2π, so the rhythm is the frequency difference between the ears —
  for example 432 Hz left and 442 Hz right for 10 Hz. The rhythm is in neither
  channel alone and forms only when each ear receives its own channel, so
  binaural delivery requires headphones. A difference below about 1 Hz
  (``ssp_inspired``) is heard as a slow drift of the tone between the ears
  rather than as a beat.

Both deliveries start with the ears in phase and are normalised to the same
output peak, ``intensity``; at equal peak the binaural tone is 4.26 dB louder
in RMS than the amplitude-modulated one, because the envelope ½(1 + sin φ) has
a mean square of 3/8 (RMS 0.303 against 0.495 at ``intensity`` 0.7,
measured). The file name carries the choice, for example
``protocol_vagus_anti_inflammatory_432hz_binaural_30.0s.wav``. The same
definitions drive the in-browser vagal player, so a live preview and a rendered
file sound alike.

These routes produce sound; they make no clinical-outcome claim. Their
signals follow the CCW Phase 36 engine the routes were migrated from, which
the migration had reduced to returning peak statistics without audio.

**IAFEstimateRequest:**

.. code-block:: json

   {
     "age": 35,
     "meditation_experience": false,
     "cognitive_state": "resting"
   }

``age`` must be a strict integer from 5 to 100, ``meditation_experience``
must be a strict boolean, and unknown fields are rejected with HTTP 422
(``extra="forbid"``). ``cognitive_state`` (1–64 characters, default
``resting``, which yields ``"recommendation": null``) returns a target
recommendation for ``relaxation``, ``meditation``, ``focus``, ``creativity``,
``sleep``, and ``memory``.

**IAFFromEEGRequest:**

.. code-block:: json

   {
     "signal": [0.12, -0.05, 0.33, "..."],
     "sample_rate": 256.0
   }

Unknown fields are rejected with HTTP 422 (``extra="forbid"``).

**PACRequest:**

.. code-block:: json

   {
     "signal": [0.12, -0.05, 0.33, "..."],
     "sample_rate": 256.0,
     "theta_hz": 6.0,
     "gamma_hz": 40.0,
     "bandwidth": 2.0,
     "gamma_bandwidth": 10.0
   }

``gamma_bandwidth`` is optional and defaults to ``theta_hz + 4.0`` Hz so
amplitude modulation sidebands at ``gamma_hz ± theta_hz`` remain inside the
gamma band while theta stays at ``theta_hz ± bandwidth``. Explicit
``gamma_bandwidth <= theta_hz`` and unknown fields (``extra="forbid"``) are
refused with HTTP 422.

**ANSSelectRequest:**

.. code-block:: json

   {
     "rmssd_ms": 42.0,
     "sdnn_ms": 55.0,
     "lf_power": 0.35,
     "hf_power": 0.25,
     "goal": "balance"
   }

``rmssd_ms``, ``sdnn_ms``, ``lf_power``, and ``hf_power`` must be finite
non-negative JSON numbers (``>= 0``, rejecting booleans and numeric strings),
``goal`` must be a non-empty string (1–64 characters), and unknown fields are
rejected with HTTP 422 (``extra="forbid"``).

**BreathStartRequest:**

.. code-block:: json

   {
     "pattern": "coherence"
   }

Caller identity is bound from the bearer token rather than the request body.
``pattern`` must be one of ``coherence``, ``box``, ``relaxation_478``, or
``physiological_sigh``; unknown patterns or extra fields return HTTP 422
(``BreathHRVRequest`` likewise requires a strict positive finite ``ibi_ms``
with ``extra="forbid"``).

**SessionStartRequest:**

.. code-block:: json

   {
     "protocol_type": "gamma",
     "config": {"carrier_frequency": 300.0}
   }

``protocol_type`` must be one of the eight built-in protocol types listed by
``GET /types``, ``config`` accepts optional finite JSON key-value settings,
and unknown fields are rejected with HTTP 422 (``extra="forbid"``). The four
``/…/generate`` models (``GammaRequest``, ``VagusRequest``, ``HRVRequest``,
``TinnitusRequest``) and ``TemplateAudioBody`` also enforce
``extra="forbid"`` (and strict boolean ``include_binaural`` on
``GammaRequest``).

Breath pacer: HRV coherence
---------------------------

The breath-pacer sessions and resonance tests under ``/api/v2/breath-pacer``
(and the native socket ``/ws/breath-pacer/{session_id}``) accept RR intervals
while the user breathes, and answer with coherence from 0 to 1. The measure is
described under :doc:`../theory/clinical-protocols`.

``POST /api/v2/breath-pacer/session/{session_id}/hrv`` with
``{"rr_intervals": [ms, …]}`` adds 2 to 4 096 beats to the session's window and returns
``coherence``, ``coherence_avg`` (last ten scores), ``coherence_level`` and
``sample_count`` (HRV updates so far).
``POST /api/v2/breath-pacer/resonance/test/{test_id}/hrv`` adds beats to the
current phase's window and returns ``phase``, ``current_coherence``,
``current_frequency_idx`` and ``optimal_frequency``.

- **Input.** At least two finite values (422 otherwise), each a positive
  number of milliseconds; anything else is refused with 400
  ``RR intervals must be finite positive milliseconds`` and does not enter the
  window. On the native socket the ``hrv`` action answers coherence 0 and
  ``resonance_hrv`` answers that message as ``error``.
- **Window.** Each session keeps the last 64 s of beats received (at most
  256), so beats may arrive in chunks of any size. Until the window spans 25 s
  and holds ten beats, coherence is 0 and no score is recorded; session
  averages and summaries count recorded scores only.
- **Resonance tests.** The window restarts when the baseline ends and whenever
  the test moves to the next frequency, so each frequency is scored only from
  beats breathed at it. The optimal frequency is the one with the highest mean
  coherence. If no frequency measured any coherence, ``optimal_frequency`` is
  ``null`` and a stored resonance frequency is left unchanged. A completed
  sweep in which every tested frequency was measured also becomes the
  ``measured_hrv_sweep`` breathing anchor of the calibration passport, when the
  caller holds ``PUR-BIOMETRIC`` and ``PUR-PERSONALISE``. The optimum is
  derived from heart beats, so it is kept as the account's resonance frequency
  (for a test started with ``user_id``) only with those two choices, recorded
  with its source; withdrawing ``PUR-BIOMETRIC`` deletes it, while a frequency
  set through ``/resonance/user/{user_id}`` is the user's own entry and stays.
- **Biometric choice.** Heart beats are biometric.
  ``POST /session/{session_id}/hrv`` and the native socket's ``hrv`` and
  ``resonance_hrv`` actions need the explicit ``PUR-BIOMETRIC`` choice: the
  route answers 403 ``privacy_choice_required`` and the socket answers an
  ``error`` with code ``privacy_choice_required`` (since 2026-11-19).
  ``POST /resonance/test/{test_id}/hrv`` needs it too (403
  ``privacy_choice_required``, since 2026-11-22); with it but without the
  personalisation choice the sweep can still score beats
  in memory. It cannot save a measured rate or passport entry.
  Withdrawing ``PUR-BIOMETRIC`` clears beat windows and coherence
  for the caller's sessions and tests. A finished session then
  reports the same summary as a session without heart data.
- **Session continuity.** Each REST session and native socket sweep uses a
  fresh beat window after a new biometric decision, including withdrawal
  followed by renewed consent on another worker. The next state read,
  compatibility socket update, stop summary or sweep advance excludes earlier
  scores. Breathing patterns, clocks and the current step continue. If the
  decision changes during scoring, the server discards the result and returns
  HTTP 403 or a socket ``privacy_choice_required`` error. Send new beats only
  after consent is active.
- **REST sweep progress.** Withdrawal preserves the phase, timing and frequency
  labels even for a test started without ``user_id``. Each score in
  ``results_so_far`` returns to zero and ``optimal_frequency`` becomes
  ``null``. Other accounts keep their results. A new biometric decision starts
  a fresh window on the next read or update, including on another worker. A
  decision change during scoring causes HTTP 403 (``withdrawn`` after
  withdrawal or ``choice_changed`` after renewal). Start a new sweep to
  measure every frequency again.

ANS sessions: ``/api/v1/ans``
-----------------------------

**Module:** ``src/fluctara/api/v1/ans.py``

``GET /protocols``, ``GET /protocols/{protocol_type}``, ``POST /recommend``,
``POST /session/start``, ``POST /session/update``,
``POST /session/{id}/advance``, ``GET /session/{id}/status``,
``POST /session/{id}/end``, ``GET /breath-patterns`` and ``POST /classify``
(body ``{"lf_hf_ratio", "rmssd", "heart_rate"}``; readings never travel in the
URL, so they stay out of proxy and access logs — the former ``GET /classify?…``
answers 405). A session belongs to the account that started it; another account's session
answers 404 like a missing one. Sessions live in the serving process.
``GET /breath-patterns`` lists the cited breathing patterns of the breath pacer
(:doc:`../theory/clinical-protocols`): each with ``breathing_rate_bpm``,
``inhalation_seconds`` (every inhale, the second inhale of cyclic sighing
included), ``exhalation_seconds``, ordered ``phases``, ``citation``,
``timing_source`` and ``source_protocol``. The former ``standard``,
``relaxing`` and ``vagal`` entries are gone: ``standard`` repeated
``coherence``, and the other two had no source for their timing.

**Session timing and retries.** Send ``elapsed_seconds`` as a nonnegative,
finite JSON number to ``POST /session/update``. A boolean or numeric string
returns 422. During an active session you can correct the latest reading
at the same elapsed time. An older reading returns 409 and leaves the
accepted sample unchanged.

Each ``POST /session/{id}/advance`` moves one phase while active. Check
``GET /session/{id}/status`` before retrying an advance. Advancing past the
last phase or calling ``POST /session/{id}/end`` completes the session.
The first completion fixes the end time and final state. Further advances
return the completed snapshot and repeated ends return the same summary.
A metric update after completion returns 409. Concurrent requests within
the serving process see a consistent phase and measurement snapshot.

**Biometric choice.** LF/HF power, RMSSD, coherence, heart rate and breathing
rate are biometric, so a session started with ``initial_metrics``,
``POST /session/update``, ``POST /recommend`` with ``current_metrics`` and
``POST /classify`` need the explicit ``PUR-BIOMETRIC`` choice and otherwise
answer 403 ``privacy_choice_required`` (reason ``missing_grant``); a session
without metrics and a goal-only recommendation do not. Withdrawing
``PUR-BIOMETRIC`` drops the caller's sessions with their metrics. Until
2026-11-19 these requests used and kept the metrics without checking the
choice.

Cardiorespiratory sensorics: ``/api/v1/ans/cardiorespiratory``
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

**Module:** ``src/fluctara/api/v1/ans_cardiorespiratory.py``
(library package ``fluctara.devices.cardiorespiratory``)

.. list-table::
   :header-rows: 1
   :widths: 10 34 20 36

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/api/v1/ans/cardiorespiratory/profiles``
     - —
     - Return cardiorespiratory hardware reference profiles with honest transport
       status (dual-band RIP, nasal capnographs, and cloud-only Emfit QS BCG
       marked ``NOT_INTEGRATED``; generic local-LAN JSON BCG bridge marked
       ``ADAPTER_IMPLEMENTED_UNQUALIFIED``).
   * - POST
     - ``/api/v1/ans/cardiorespiratory/rip``
     - ``DualRipRequest``
     - Compute Konno–Mead thoracoabdominal phase angle, asynchrony index,
       paradox ratio, demeaned ``weighted_rip_sum`` in caller units
       (uncalibrated with default ``0.5 / 0.5`` weights), and breathing rate.
       Requires ``PUR-BIOMETRIC``.
   * - POST
     - ``/api/v1/ans/cardiorespiratory/capnography-guard``
     - ``CapnographyGuardRequest``
     - Extract ``EtCO2`` from a capnogram waveform (or evaluate a scalar
       ``etco2_mmhg`` reading) and return an advisory slowed target-cadence
       ceiling whenever ``EtCO2`` falls below the configured threshold
       (``30.0 mmHg`` default; resting normocapnia ``35–45 mmHg``).
       Requires ``PUR-BIOMETRIC``.
   * - POST
     - ``/api/v1/ans/cardiorespiratory/scg-ptt``
     - ``ScgPttRequest``
     - Pair ECG R-peaks with sternal SCG (``R–AO`` interval, 30–220 ms, PEP
       surrogate) and/or distal PPG intersecting-tangent systolic foot
       (``PAT = PEP + PTT``, 50–500 ms), plus joint beat-by-beat true vascular
       ``PTT = t_PPG_foot − t_AO`` (20–450 ms) when both waveforms are supplied.
       Requires ``PUR-BIOMETRIC``.

.. automodule:: fluctara.devices.cardiorespiratory.dual_rip
   :members:

.. automodule:: fluctara.devices.cardiorespiratory.capnography
   :members:

.. automodule:: fluctara.devices.cardiorespiratory.scg_ptt
   :members:

.. automodule:: fluctara.devices.cardiorespiratory.local_bcg
   :members:

.. automodule:: fluctara.api.v1.ans_cardiorespiratory
   :members:

Standalone protocol sessions
----------------------------

The standalone catalogue lives at ``/api/v2/protocols``. Sign in to read
``GET /status``, ``GET /list``, ``GET /categories`` or ``GET /{protocol_id}``.
Use ``GET /popular?limit=10`` for descending popularity (1 to 50 results),
``GET /category/{category}`` for a case-insensitive category, and
``GET /search?q=alpha`` to match names, descriptions and tags with at
least two characters.

The process retains the last 16 sessions started by each account. A
seventeenth start retires the oldest one even if it is still active.
Reading, advancing or stopping a session leaves its place unchanged.

``POST /session/start/{protocol_id}`` starts at phase zero. Use the returned
identifier with ``GET /session/{session_id}``. Only the account that started
the session can read or change it. Missing and foreign sessions return 404.
These sessions live in the server process and disappear on restart.

``POST /session/{session_id}/next`` advances one phase. Advancing past the
last phase sets ``status`` to ``completed`` and clears ``current_phase``.
``POST /session/{session_id}/stop`` sets ``status`` to ``stopped`` and retains
the current phase. Once either action ends the session, both return the
same final state and ``stopped_at`` time. If a response is lost while the
session is active, read its phase before retrying an advance.

.. automodule:: fluctara.api.v1.protocols
   :members:
