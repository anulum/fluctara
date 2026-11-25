Protocol Reference
==================

This page provides a practical reference for all entrainment protocols.
For the underlying science, see :doc:`../theory/clinical-protocols`.

Protocol Overview
------------------

.. list-table::
   :header-rows: 1
   :widths: 15 15 15 15 40

   * - Protocol
     - Target Hz
     - Duration
     - Device needed
     - Primary use
   * - Gamma
     - 40
     - 60 min
     - Optional
     - Cognitive enhancement, Alzheimer's research
   * - Vagus
     - 20
     - 30 min
     - Optional
     - Stress reduction, vagal tone
   * - HRV
     - 0.1
     - 20 min
     - HR sensor
     - Heart rate coherence training
   * - Tinnitus
     - Variable
     - 30 min
     - Optional
     - Tinnitus symptom management
   * - ANS
     - Variable
     - 20 min
     - HR sensor
     - Autonomic nervous system balance
   * - Breath
     - 0.1
     - 15 min
     - Optional
     - Guided resonance breathing
   * - Chronotype
     - Variable
     - Variable
     - None
     - Session timing optimisation
   * - IAF
     - Individual
     - 10 min
     - EEG
     - Individual alpha frequency calibration
   * - Cross-modal
     - Variable
     - Variable
     - Multi-device
     - Audio + visual + haptic entrainment

Starting a Protocol
--------------------

All protocols follow the same API pattern:

.. code-block:: bash

   # Start with defaults
   curl -X POST http://localhost:8000/api/v1/protocols/{protocol}/start

   # Start with custom duration
   curl -X POST http://localhost:8000/api/v1/protocols/{protocol}/start \
     -H "Content-Type: application/json" \
     -d '{"duration_min": 30}'

Replace ``{protocol}`` with: ``gamma``, ``vagus``, ``hrv``,
``tinnitus``, ``ans``, ``breath``.

Managing Sessions
------------------

.. code-block:: bash

   # List active sessions
   curl http://localhost:8000/api/v1/protocols/sessions

   # Get session details
   curl http://localhost:8000/api/v1/protocols/session/{session_id}

   # End a session early
   curl -X POST http://localhost:8000/api/v1/protocols/session/{session_id}/end

Protocol-Specific Configuration
---------------------------------

**Tinnitus (requires tinnitus frequency):**

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/protocols/tinnitus/start \
     -d '{
       "method": "notched_music",
       "tinnitus_hz": 6000,
       "notch_width_hz": 500
     }'

Methods: ``notched_music``, ``residual_inhibition``, ``masking``.
``neuromodulation`` is refused with 422 and its reason: no cited protocol for
sound aimed at the tinnitus pitch has been approved (since 2026-11-25).

**ANS (requires mode selection):**

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/protocols/ans/start \
     -d '{"mode": "parasympathetic"}'

Modes: ``parasympathetic``, ``sympathetic``, ``balanced``,
``vagal_tone``, ``stress_recovery``.

**Breath pacer (custom breathing rate):**

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/protocols/breath/start \
     -d '{
       "breaths_per_minute": 6.0,
       "inhale_ratio": 0.4,
       "exhale_ratio": 0.6
     }'

**IAF calibration (requires EEG):**

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/protocols/iaf/calibrate \
     -d '{"duration_s": 60, "eyes": "closed"}'

Returns the detected peak alpha frequency for the individual user.

Session Design Guide
---------------------

**Morning focus protocol:**

1. Breath pacer (5 min, 6 bpm) — parasympathetic activation
2. Alpha entrainment (10 min, IAF) — calm alertness
3. Beta entrainment (15 min, 16 Hz) — active focus

**Evening wind-down:**

1. Alpha entrainment (10 min) — transition from work
2. Theta entrainment (10 min, 6 Hz) — deep relaxation
3. Delta entrainment (10 min, 2 Hz) — sleep preparation

**Clinical session:**

1. HRV coherence training (10 min) — establish baseline coherence
2. Gamma protocol (60 min) — clinical stimulation
3. Post-session PHQ-9 assessment

See :doc:`../tutorials/clinical-protocol` for the full clinical workflow.

.. _arsis-editorial-listening:

ARSIS editorial listening
-------------------------

Open Listen → ARSIS suggestions (``/arsis``) and sign in. English and Slovak
follow the account's interface preference. Select a declared editorial goal or
leave selection to the server's UTC scheduling policy. Optional caller context
starts absent: RMSSD/SDNN use ms, heart rate BPM and other inputs 0–100. A valid
zero stays zero. Suggestions show declared Hz/minute controls, editorial rank
and source-supplied reasons. Rank predicts no clinical benefit; readiness and
expected clinical effectiveness remain unknown. Catalogue selection is also
available without a recommendation.

Preferences
~~~~~~~~~~~

Explicitly save ordered goals, reorder or remove them, and reload to restore
committed owner data. Six UTC schedule buckets allow a goal or automatic fallback.
Unknown scheduling values remain retained until explicitly edited. Generic finite
scalar preferences have no clinical units or effect on playback volume. The
existing scalar/scheduling maps merge, so the editor offers no false deletion.

Playback
~~~~~~~~

Select a catalogue entry, choose binaural or isochronic and 1–60 minutes, and
press Play. Existing account listening limits apply. The raw tone interpretation
uses a 200 Hz carrier with the declared frequency difference (binaural) or pulse
rate (isochronic). Binaural playback requires separate stereo channels; begin at
low volume. This interpretation is not established as the internal preset,
ambient programme or brain entrainment. Pause/resume, Stop, seek, level and
balance use the existing procedural player. Pause and seek consume no new starts.
Parameters stay frozen during admission/playback. An uncertain admission retries
the same intent; Stop, navigation and account transition dispose owned resources.

Reports and recovery
~~~~~~~~~~~~~~~~~~~~

Playback records no automatic completion. Separately submit your reported duration
and completion as session metadata. A subjective rating starts unselected and can
be explicitly zero. Statistics separate user ratings, supplied session EVS and
legacy unknown scores; an absent mean is never zero. No clinical outcome is inferred.

A lost append acknowledgement may follow a committed write. Reload actual saved
data, review it and acknowledge explicitly before another write; the workspace
does not automatically repeat that append. A failed statistics refresh cannot undo
a confirmed report. Unavailable services never fabricate defaults or saved state.
