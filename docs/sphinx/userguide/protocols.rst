.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Protocol reference

Protocol Reference
==================

Choose the operation for the result you need. Recording a session, rendering
audio and selecting a protocol are separate requests. Start with an
authenticated test account. The examples use synthetic inputs.

Protocol Overview
-----------------

Use ``GET /api/v1/protocols/types`` to list built-in names. Inspect one with
``GET /api/v1/protocols/info/gamma``. The catalogue describes a protocol.
The length of a generated WAV comes from ``duration_s`` in the render request.

.. list-table::
   :header-rows: 1

   * - Goal
     - Operation
     - Result
   * - Track a built-in protocol
     - ``POST /api/v1/protocols/sessions/start``
     - Session record
   * - Follow a template
     - ``POST /api/v1/protocols/templates/{protocol_id}/session/start``
     - Guided session with steps
   * - Create a gamma, vagus, HRV or tinnitus sound
     - ``POST /api/v1/protocols/{gamma,vagus,hrv,tinnitus}/generate``
     - WAV audio
   * - Select from autonomic nervous system (ANS) protocols
     - ``POST /api/v1/protocols/ans/select``
     - Selection based on heart rate variability
   * - Start a breathing pattern
     - ``POST /api/v1/protocols/breath/start``
     - Breath pacer session
   * - Estimate individual alpha frequency (IAF)
     - ``POST /api/v1/protocols/iaf/estimate``
     - Estimate from a profile
   * - Analyse an EEG recording
     - ``POST /api/v1/protocols/iaf/from-eeg``
     - Estimate from a signal with confidence

For chronotype, cross-modal timing and the evidence behind these protocols,
see :doc:`Clinical Protocols <../theory/clinical-protocols>`.

Starting a Protocol
-------------------

Send this JSON body to ``POST /api/v1/protocols/sessions/start``. Save the
returned ``session_id``. This records the start time and any optional
``config`` object. Playback is a separate step.

.. code-block:: json

   {"protocol_type": "gamma"}

Managing Sessions
-----------------

For a built-in protocol, use ``GET /api/v1/protocols/sessions`` to list
your sessions, including stopped ones. Substitute the ID from the start
response in ``POST /api/v1/protocols/sessions/{session_id}/stop`` to set
``ended_at``.

For a guided session, choose a template ID from
``GET /api/v1/protocols/templates`` and start it using the template path
in the table. Use the resulting session ID with these singular paths.

- ``GET /api/v1/protocols/session/{session_id}`` reads the current step.
- ``POST /api/v1/protocols/session/{session_id}/next`` advances the session.
- ``POST /api/v1/protocols/session/{session_id}/stop`` stops it.

Keep the two kinds of session ID separate. A missing session or a session
owned by another account returns HTTP 404.

Protocol-Specific Configuration
-------------------------------

Generating WAV audio
~~~~~~~~~~~~~~~~~~~~

Choose one of the four generator names in the table. Set ``Content-Type``
to ``application/json``. Send a fresh ``Idempotency-Key`` for each new render.
Keep the same key and identical request body when retrying the same render.
The :doc:`audio API <../api/audio>` explains admission, retries and receipts.

For example, send the following body to
``POST /api/v1/protocols/tinnitus/generate`` to render a one-second test file.
The two frequency fields are in hertz.

.. code-block:: json

   {"duration_s": 1, "protocol": "notched_music", "tinnitus_frequency": 6000, "notch_width": 500}

The available sounds are ``notched_music``, ``residual_inhibition`` and
``masking``. The withdrawn ``neuromodulation`` option returns HTTP 422.
See the :doc:`protocol API <../api/protocols>` for the fields of each generator.

ANS selection
~~~~~~~~~~~~~

``GET /api/v1/protocols/ans/protocols`` lists the available modes.
``POST /api/v1/protocols/ans/select`` requires the account's explicit
``PUR-BIOMETRIC`` choice even for a single calculation. It uses four
heart rate variability measurements. The example values below are
synthetic. The selection does not start a session.

.. code-block:: json

   {"rmssd_ms": 42, "sdnn_ms": 55, "lf_power": 240, "hf_power": 200}

Breath pacer
~~~~~~~~~~~~

Choose a pattern from ``GET /api/v1/protocols/breath/patterns``.
To start that pattern send its identifier to
``POST /api/v1/protocols/breath/start``. The catalogue defines the phase lengths.

.. code-block:: json

   {"pattern": "coherence"}

Individual alpha frequency
~~~~~~~~~~~~~~~~~~~~~~~~~~

For a profile estimate, send the following example to
``POST /api/v1/protocols/iaf/estimate``. The answer includes ``iaf_hz``,
``bands`` and ``recommendation``.

.. code-block:: json

   {"age": 35, "cognitive_state": "resting"}

To analyse a recording, use ``POST /api/v1/protocols/iaf/from-eeg``.
Supply an array of numeric samples as ``signal`` and its rate in hertz as
``sample_rate``. This also requires ``PUR-BIOMETRIC``. Check ``confidence``
alongside ``iaf_hz`` and ``bands``.

Session Design Guide
--------------------

Test the steps separately. Inspect a protocol, render a short file,
then start and stop a session record. Check the receipt for the render
and the end time of the record. Neither one establishes whether someone
listened or what effect the sound had.

:doc:`Tutorial: Clinical Protocol Session <../tutorials/clinical-protocol>`
shows how to keep these records separate from a reported outcome.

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
