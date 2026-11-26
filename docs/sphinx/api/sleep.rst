Reported sleep, clock preferences and dream records
===================================================

**Module:** ``src/fluctara/api/v1/sleep.py`` **Prefix:**
``/api/v1/sleep``

These 13 authenticated recording operations use the caller's account and
sealed ``ORMSleepStore`` persistence. They record declarations; they do
not detect sleep, measure hormones, compute a validated quality score or
emit audio/haptic cues. The authenticated app page at ``/sleep`` and retained dashboard display these
same distinctions. See :doc:`../userguide/sleep-journal` for the complete
recording workflow, uncertain-write readback and bounded private download. Advanced-sleep audio rendering is a separate API and is
not controlled by these recording routes.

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

The historical ``/cue`` name records intent only: ``cue_requests``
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
