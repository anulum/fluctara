.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Clinical protocol session tutorial

Tutorial: Clinical Protocol Session
===================================

Trace a synthetic gamma example from the catalogue to an outcome and its
FHIR export. Use a local test account with access to audio rendering and
send authenticated requests throughout. The exercise creates test records.
Keep them out of participant data and clinical systems.

Step 1 — Inspect the catalogue
------------------------------

Call ``GET /api/v1/protocols/info/gamma``. The response includes ``name``,
``duration_minutes``, ``frequency``, ``references`` and ``contraindications``.
The 60 minutes on this catalogue card describe the reference schedule.
You can test the file format with one second of generated sound.

Step 2 — Generate a test file
-----------------------------

Send the following request once. Choose a fresh ``Idempotency-Key`` for a
new render and reuse it with the same payload for a retry. Include the
test account's authentication header in addition to the headers shown here.

.. code-block:: text

   POST /api/v1/protocols/gamma/generate
   Content-Type: application/json
   Idempotency-Key: gamma-example-01

   {"duration_s": 1, "carrier_frequency": 250, "modulation_depth": 0.8, "include_binaural": true}

On success, check for HTTP 200, ``Content-Type: audio/wav`` and the
``X-Fluctara-Operation-Id`` response header. This file has two channels
and 44,100 frames. You can verify the header without playing the sound.
See :doc:`Audio operations <../api/audio>` for retries and receipts.

Step 3 — Track a session
------------------------

Send this body to ``POST /api/v1/protocols/sessions/start``.

.. code-block:: json

   {"protocol_type": "gamma"}

Use the returned ``session_id`` in
``POST /api/v1/protocols/sessions/{session_id}/stop``.
Look for ``ended_at`` in the response. The session record tracks time.
It cannot establish whether anyone played the WAV.

Step 4 — Record an example outcome
----------------------------------

Use ``POST /api/v1/clinical/record`` with the synthetic body below.
The required fields are a protocol identifier and a positive duration in
seconds. The authenticated account determines who owns the record.

.. code-block:: json

   {"protocol_id": "manual-gamma-example", "duration_s": 1}

Save the **outcome's own** ``session_id`` from this response for the export.
It is independent of the audio operation ID and the session ID in step 3.

The example supplies no readings. The API fills in defaults, including
grade F and an average EVS of zero. They represent missing input here.
Sending an EVS grade or score, band powers or heart rate variability data
requires the explicit ``PUR-BIOMETRIC`` choice. This endpoint records a
session outcome and has no questionnaire scoring fields.

Step 5 — Check the account history
----------------------------------

Use ``GET /api/v1/clinical/outcomes`` to find the outcome.
``GET /api/v1/clinical/compliance`` summarises the account's recorded
outcomes. For this example expect ``total_sessions``, ``avg_duration``,
``avg_evs`` and ``grade_distribution``. Existing records and default scores
can affect these aggregates. A session count alone cannot tell you how
many planned sessions were missed.

Step 6 — Inspect the FHIR R4 export
-----------------------------------

Replace the path parameter in ``GET /api/v1/clinical/fhir/{session_id}``
with the **outcome ID from step 4**. Check that ``resourceType`` is
``Observation`` and ``id`` matches the outcome. The export describes a
single score and carries the default values in this example.
A missing outcome or another account's outcome returns HTTP 404.

Reference material
------------------

The certification API exposes stored reference lists at
``GET /api/v1/clinicalcert/regulatory/510k/checklist`` and
``GET /api/v1/clinicalcert/regulatory/ce/requirements``.
``GET /api/v1/clinicalcert/insurance/codes/neurostimulation`` filters the
stored code directory. These lists cannot establish approval, eligibility
for reimbursement or the suitability of a protocol for an individual.

Other Clinical Protocols
------------------------

The other three WAV generators accept the same duration field and
require a separate key per render. These are example request bodies
for testing the files.

.. list-table::
   :header-rows: 1

   * - Operation
     - JSON body
   * - ``POST /api/v1/protocols/vagus/generate``
     - ``{"duration_s":1,"mode":"low_frequency"}``
   * - ``POST /api/v1/protocols/hrv/generate``
     - ``{"duration_s":1,"breathing_rate":6}``
   * - ``POST /api/v1/protocols/tinnitus/generate``
     - ``{"duration_s":1,"protocol":"masking"}``

Next Steps
----------

- :doc:`Clinical Protocols <../theory/clinical-protocols>` explains the signals and evidence.
- :doc:`Protocol Reference <../userguide/protocols>` covers guided sessions and calibration.
- :doc:`Clinical Outcomes, Certification & Validation <../api/clinical>` lists the clinical routes.
- :doc:`Protocol API <../api/protocols>` describes the generator request fields.
- :doc:`Tutorial: SCPN Exploration <scpn-exploration>` explores the SCPN physics layer.
