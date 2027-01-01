.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Sleep, circadian and dream protocols documentation

Reported sleep, clock preferences and dream records
===================================================

**Module:** ``src/fluctara/api/v1/sleep.py`` **Prefix:**
``/api/v1/sleep``

These 19 authenticated operations use the caller's account and
sealed ``ORMSleepStore`` persistence. They record declarations; they do
not detect sleep, measure hormones, compute a validated quality score or
emit audio/haptic cues. The authenticated app page at ``/sleep`` and retained dashboard display these
same distinctions. See :doc:`../userguide/sleep-journal` for the complete
recording workflow, uncertain-write readback and bounded private download. Advanced-sleep audio rendering is a separate API and is
not controlled by these recording routes.

Sleep debt from a supplied history
----------------------------------

The standalone calculation uses ``POST /api/v3/advanced-sleep/debt/calculate``.
Send a JSON list of nights in chronological order. Sign in for every request.
Before sending a non-empty list, obtain the account's explicit ``PUR-BIOMETRIC``
choice. Without it, the API returns HTTP 403. An empty list returns a zero-day
result and an empty plan without asking for that choice.

For each entry, ``hours`` is a number from 0 to 24 and ``quality`` is a multiplier
from 0 to 1. Both endpoints are inclusive. The defaults for omitted fields are
7 hours and a multiplier of 1. Numeric strings are accepted. A boolean, a null
value, a non-finite number or an out-of-range value returns HTTP 400.

The calculation multiplies hours by quality and uses the last seven entries
in list order, or all entries for a shorter list. It compares their sum with
an eight-hour reference per entry. The optional ``date`` does not reorder the
list. For example, ``[{"hours": 5, "quality": 0.8}]`` gives four effective hours
and a four-hour estimated shortfall. This is an illustrative calculation based
on reported values. The service keeps no history between requests. It does
not read or change the separate sleep journal. Withdrawing consent blocks
later submissions of personal history.

Journal consent
---------------

The nine session and dream operations require the caller's explicit ``PUR-BIOMETRIC``
consent, including list and detail reads. Without it the API returns HTTP 403
with ``privacy_choice_required`` before looking up a record. The same rule applies
to ``POST /tmr/plans/{plan_id}/recall``, including the sleep disruption flag.
Without consent the plan list omits private entries by returning empty
``recall_logs`` arrays. This alone cannot prove that an account has no saved reports.

The upgrade leaves older records in place. Without a current grant, the
journal hides them, including records from accounts that declined before
the upgrade. A grant gives access to any reports still stored. The account
export and erasure operations also cover hidden records.

A new refusal or withdrawal deletes the account's sleep and dream records,
including stage totals and cue requests. It removes morning reports from
existing plans. Granting consent again cannot restore deleted records.
While cleanup is pending, reads of sleep and dream reports return HTTP 503
with ``consent_cleanup_pending``. The plan list keeps recall logs hidden.

Clock preferences, the stage catalogue and the plans themselves remain
available. Owners can still delete plans. Separate EEG permission checks on gated cues continue to apply.

Record provenance and unavailable values
----------------------------------------

New records carry ``measurement_source: "user_report"``. Unlabelled
historical records carry ``"legacy_unknown"``, including after a new
reported stage is appended. Each new stage entry has its own
``user_report`` source and recording timestamp. Reads preserve the
historical stored JSON and unknown fields without migration.

``sleep_score``, ``melatonin_onset_est``, ``optimal_nap_window``,
``light_exposure_min`` and ``rem_detected`` are ``null``: no
corresponding measurement exists here. Recorded N3/REM minute totals sum
the minutes supplied for those labels, not detected sleep.
``frequency_source: "editorial_catalogue"`` identifies unvalidated tone
choices in Hz. Historical dream frequencies remain ``legacy_unknown``.
``protocol`` in a clock suggestion is ``null``; no executable audio
protocol is inferred.

``POST /dreams/{session_id}/cue`` records intent only.
``cue_requests``
increments, ``cues_sent`` and ``lucidity_cues_sent`` are zero, and
``output_emitted`` is false. No output transport is attached. Historical
counters were not delivery receipts.

REST operations
---------------

Paths below follow ``/api/v1/sleep``. No request accepts a ``user_id``
body field.

.. list-table::
   :header-rows: 1
   :widths: 10 30 25 35

   * - Method
     - Path
     - Input
     - Result
   * - POST
     - ``/sessions/start``
     - ``target_stage``, default ``n3``
     - Open a reported document; no playback starts.
   * - POST
     - ``/sessions/{session_id}/stage``
     - Stage label and ``duration_min``
     - Append one report; full record plus editorial ``recommended_frequency`` midpoint in Hz.
   * - POST
     - ``/sessions/{session_id}/stop``
     - None
     - Complete once; unknown score and stable repeated-stop timestamp.
   * - GET
     - ``/sessions/{session_id}``
     - Record ID
     - Independent source-labelled snapshot.
   * - GET
     - ``/sessions``
     - ``limit``, default 20, range 1–100
     - ``{"sessions": [...]}``, newest first.
   * - POST
     - ``/circadian/profile``
     - Chronotype, wake/sleep preferences
     - Explicitly save reported inputs; unknown hormone/light values.
   * - GET
     - ``/circadian``
     - None
     - Caller profile or JSON ``null`` when absent.
   * - GET
     - ``/circadian/recommend``
     - ``hour``, default 12, integer 0–23
     - Clock-only editorial suggestion; never saves defaults.
   * - POST
     - ``/dreams/start``
     - ``protocol``, default ``lucid_induction``
     - Open a journal intent, with unknown REM and no emitted cues.
   * - POST
     - ``/dreams/{session_id}/cue``
     - None
     - Record intent; explicit non-delivery receipt.
   * - POST
     - ``/dreams/{session_id}/stop``
     - Optional ``dream_report`` in body
     - Freeze caller narrative and completion timestamp.
   * - GET
     - ``/dreams``
     - ``limit``, default 20, range 1–100
     - ``{"sessions": [...]}``, newest first.
   * - GET
     - ``/stages``
     - None
     - Exact declared catalogue with ``physiological_measurement: false``.
   * - POST
     - ``/audio/render``
     - Session type, slice offset/chunk or bounded TMR cue
     - Stereo 16-bit WAV stream metered via ``X-Fluctara-Listening-Admission`` (up to 8 h).
   * - GET
     - ``/tmr/plans``
     - ``limit``, default 20, range 1–100
     - Caller's sealed 24-hour TMR plans, cue catalogue, safety bounds, and citations.
   * - POST
     - ``/tmr/plans``
     - Cue preset, learning label, mode, safety bounds
     - Create a sealed TMR plan (``gated_eeg`` default; ``open_loop`` requires explicit opt-in & warning acknowledgement).
   * - POST
     - ``/tmr/plans/{plan_id}/evaluate-gate``
     - Causal ``eeg_uv`` and optional ``imu_delta_g`` (``PUR-BIOMETRIC`` required)
     - Shared causal N2/N3 sleep authenticity & micro-arousal veto decision.
   * - POST
     - ``/tmr/plans/{plan_id}/recall``
     - ``recall_notes`` (``<= 8000``), ``confidence_rating`` (``1–5``), ``sleep_disrupted``
     - Append one sealed-at-rest morning recall log entry.
   * - DELETE
     - ``/tmr/plans/{plan_id}``
     - Plan ID
     - Erase the caller's TMR plan and all associated morning recall logs.

Missing and foreign session IDs return 404. Authentication failures
return 401. Malformed labels, clocks, out-of-range values and extra body
fields return 422. Closed/full/concurrently changed records return 409.
Database/decryption errors propagate as failed requests; they do not
become fabricated empty success.

Inputs and lifecycle
--------------------

Stages: ``awake``, ``n1``, ``n2``, ``n3``, ``rem``. ``duration_min`` is
finite, within 0–1440, and belongs to the supplied stage; its default is
zero. A document holds at most 1024 stage reports. The historical
``recommended_frequency`` name is retained for existing consumers with
explicit editorial provenance.

.. code:: json

   {"stage": "n3", "duration_min": 12.5}

Chronotypes are caller self-descriptions: ``early``, ``morning``,
``intermediate``, ``late``, ``evening``. Defaults are intermediate,
07:00 wake, 23:00 sleep. Clock strings use strict HH:MM and must differ.
No timezone or physiological phase is inferred. Clock rules handle
minutes and day wrap, using the interval from wake to sleep and the
requested civil hour. Responses identify
``rule_id: "reported_clock_segments_v1"``, the supplied clocks and
``profile_source`` (``user_report``, ``legacy_unknown`` or ephemeral
``editorial_default``). Chronotype names do not produce hormone
predictions.

.. code:: json

   {"chronotype": "evening", "wake_time": "08:30", "sleep_time": "00:30"}

Historical dream intent identifiers are ``lucid_induction``,
``dream_recall``, ``nightmare_relief``, ``creative_incubation``; their
names are not efficacy claims. A dream report is at most 8000 Unicode
characters. Cue intent count is bounded to 1024. A repeated stop with
the same narrative returns the same completed record; replacement of a
completed narrative and further stage/cue appends return 409.

.. code:: json

   {"dream_report": "I remember a lake. This is my personal report."}

Stage/cue appends are not idempotent. If acknowledgement is uncertain,
read back the record/list before deciding to retry. Clients must not
automatically replay an append. A concurrent conflict requires
reloading. Starting again creates a separate record. New record IDs
contain 32 hexadecimal characters; old IDs remain readable. Direct
``SleepSuite`` dataclasses are independent snapshots: obtain a fresh
view after writing rather than expecting a previously returned object to
change in place.

Declared tone catalogue
-----------------------

These ranges are unchanged editorial values, not measured EEG bands or
treatment targets. Retrieve them via ``GET /api/v1/sleep/stages``.

============ ====== =======
Caller label Low Hz High Hz
============ ====== =======
``awake``    8.0    30.0
``n1``       4.0    8.0
``n2``       2.0    6.0
``n3``       0.5    4.0
``rem``      4.0    30.0
============ ====== =======

Source: ``fluctara.sleep.observations.STAGE_FREQUENCIES``, re-exported
by ``suite``. Shared projections and input contracts live in
``sleep/observations.py``; explicit clock-only rules in
``sleep/clock_rules.py``. The direct memory facade and SQL API share the
same recording semantics. This repair requires no stored-data migration.

Unified causal sleep cue gate and ONNX weight verification
----------------------------------------------------------

``fluctara.sleep.sleep_gate`` wraps the native Rust ``SleepCueGate``
(``fluctara_closedloop::sleep_gate``) and fail-closed ONNX SHA-256
verification helpers (``fluctara_onnx``):

- ``UnifiedSleepCueGate`` enforces sustained ``0.5–4.0 Hz`` delta/total
  ratio and slow-wave RMS entry hysteresis (``60 s`` default) before
  admitting overnight cues, and enforces an immediate ``30 s`` cooldown
  veto upon ``8–13 Hz`` alpha bursts, ``18–30 Hz`` high-beta arousals,
  dynamic IMU motion, or non-finite samples.
- ``verify_onnx_model_sha256`` and ``resolve_biosignal_backend`` refuse
  unpinned or tampered ONNX weights fail-closed while falling back to the
  deterministic rule-based DSP gate when no ONNX model is configured.
- All outputs carry an explicit non-clinical scope boundary: they are
  deterministic cue-safety gating signals, not clinical polysomnography
  or medical sleep staging.


Sleep audio synthesis and 24-hour Targeted Memory Reactivation (TMR)
--------------------------------------------------------------------

``POST /api/v1/sleep/audio/render`` streams bounded phase-continuous 16-bit stereo WAV
slices (``sleep_induction``, ``rem_enhancement``, ``wbtb``, ``power_nap``,
``core_sleep``, ``reality_check`` (``interval_minutes >= 0.5``)) across sessions up to 8 hours (``28,800 s``), as
well as safety-capped ``tmr_cue`` renders. Active ``X-Fluctara-Listening-Admission``
leases verify active ownership pre-render and meter the exact validated rendered
slice duration (``X-Fluctara-Sleep-Slice-Seconds``) only after a 2xx WAV response,
so failed renders meter zero seconds and final clipped slices meter their exact
duration. Slices use a fixed session-wide scale with only the full-session onset/offset
fade (no per-slice boundary dips) and report the actual rendered peak in
``X-Fluctara-Sleep-Peak-dBFS``.

Overnight TMR cueing enforces fail-closed acoustic caps (``<= -12 dB`` relative to
the sleep bed, ``<= -24 dBFS`` absolute peak, ``>= 500 ms`` half-cosine onset/offset
ramps), gates EEG-staged replay through :class:`fluctara.sleep.sleep_gate.UnifiedSleepCueGate`
under ``PUR-BIOMETRIC`` consent via a stateful per-``(owner, plan_id)`` gate
registry (binding overnight ``gated_sleep`` and ``open_loop_sleep`` renders to a
saved ``plan_id``, enforcing server-policy hysteresis and non-bypassable arousal
cooldowns, registering ``forget_tmr_gate_sessions`` in ``BIOMETRIC_FORGETTERS``, and
returning HTTP 409 on any active veto, cooldown reset attempt, or missing/stale gate
decision), keeps open-loop cueing OFF by default unless
explicitly opted in with sleep-disturbance warning acknowledgement (badged
``contested_research``), and seals TMR plans and morning recall logs at rest in
:class:`fluctara.sleep.orm_store.ORMSleepStore`.

Python API
----------

``SleepSuite`` exposes the direct in-memory reported-record facade over the
same contracts as ``ORMSleepStore``. ``SleepDebtTracker`` enforces finite
non-boolean bounds (``target_hours`` in ``(0, 24]``, ``decay_rate`` in
``[0, 1]``, and reported ``hours`` in ``[0, 24]``), adds daily shortfalls
directly, and applies ``0.7`` diminishing-returns recovery to oversleep
surpluses down to a ``0.0`` floor.

.. automodule:: fluctara.sleep.suite
   :members:
