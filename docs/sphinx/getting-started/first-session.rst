.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Your first scored session

Your First Scored Session
=========================

Try the Entrainment Verification Score (EVS) with a synthetic signal.
The demo keeps its own baseline, history and clock. Its scores describe
the generator and say nothing about a person.

Prerequisites
-------------

Install the API server and the matching ``fluctara_engine`` extension as
described in :doc:`Installation <installation>`. Start the server locally.

.. code-block:: bash

   fluctara serve

Wait for ``GET /ready`` to succeed. In another Bash shell, sign in to a test
account and use its access token as ``TOKEN`` for the examples below.
See :doc:`Authentication <../api/authentication>` for the sign-in flow.
Keep the same server process and account throughout this exercise.

Step 1 — Start the demo
-----------------------

This example sets a 10 Hz target. The server supplies a synthetic baseline.
The reply contains ``source`` set to ``synthetic``, the target, the baseline and
a status of ``running``.

.. code-block:: bash

   curl -fsS -X POST http://localhost:8000/api/v1/evs/demo/start \
     -H @- -H 'Content-Type: application/json' \
     -d '{"target_hz":10.0}' <<< "Authorization: Bearer $TOKEN"

Step 2 — Score eight seconds of generated samples
-------------------------------------------------

Send the steps in order, starting at one. Each request generates one second
of signal at 256 Hz. With the default five-second setting the scorer
rounds the requested 1,280 samples up to a 2,048-sample FFT window.
The first seven steps return a null ``snapshot``. Step eight supplies
the last sample needed for the first score. Read ``evs_score`` and
``is_verified`` in that snapshot. A step number controls the waveform
offset, so repeating a step repeats the same piece of signal.

.. code-block:: bash

   for step in 1 2 3 4 5 6 7 8; do
     curl -fsS -X POST http://localhost:8000/api/v1/evs/demo/step \
       -H @- -H 'Content-Type: application/json' \
       -d "{\"actual_hz\":10.0,\"step\":$step}" <<< "Authorization: Bearer $TOKEN" || break
     printf '\n'
   done

Step 3 — Read the result
------------------------

.. code-block:: bash

   curl -fsS -X POST http://localhost:8000/api/v1/evs/demo/stop \
     -H @- <<< "Authorization: Bearer $TOKEN"

Check ``summary.total_snapshots`` before interpreting ``summary.verification_grade``.
With no completed snapshots, the grade defaults to F. The result also
includes ``avg_evs_score``, ``peak_evs_score`` and ``time_verified_pct``.
The elapsed time is the time between requests to start and stop.
Running the loop quickly can process eight seconds of data in less wall time.

Scoring an EEG stream
---------------------

Actual EEG samples require the account's explicit ``PUR-BIOMETRIC`` choice.
Choose one transport for the whole session. A REST baseline belongs to
the account's REST scorer. A WebSocket has its own scorer.

REST
~~~~

1. Set the target with ``POST /api/v1/evs/target`` and ``{"hz":10.0}``.
2. Call ``POST /api/v1/evs/baseline/start``. Send ordered batches of voltages
   to ``POST /api/v1/evs/baseline/sample``. The body below illustrates the
   shape of one small batch. Keep the sample rate fixed throughout.
3. Call ``POST /api/v1/evs/baseline/finalize`` and inspect ``baseline_report``
   for accepted and rejected windows.
4. Call ``POST /api/v1/evs/session/start`` with ``{"hz":10.0}``. Send the
   session batches to ``POST /api/v1/evs/samples`` in the same format as
   the baseline. Each reply gives the number of samples processed and
   the last snapshot produced by that batch, or null.
5. Read ``GET /api/v1/evs/session/summary`` while the session runs.
   Finish with ``POST /api/v1/evs/session/stop`` and keep the returned
   ``summary`` with its final elapsed time.

.. code-block:: json

   {"sample_rate": 256.0, "voltages": [12.3, 11.8, 13.1, 10.7]}

WebSocket
~~~~~~~~~

Open an authenticated connection to ``/ws/evs`` and follow the
:doc:`configuration example <../userguide/configuration>`. Wait for
``configured``, then use ``baseline_start``, ``baseline_data`` and
``baseline_finalize`` for the baseline. Send ``start`` to begin scoring.
Send each batch as a ``samples`` message with a ``voltages`` array.
Read zero or more ``evs_snapshot`` messages followed by ``batch_complete``
for each accepted batch. Send ``stop`` and read the summary from ``data``
in the ``session_summary`` message.

The :doc:`EVS API <../api/evs>` lists all the frames and limits.
:doc:`Entrainment Verification Score <../theory/evs>` explains the calculation.

Using the Synthetic Device
--------------------------

To test the device adapter separately, use ``POST /api/v1/devices/connect``
with the body below. Save the returned ``device_id``, read the stream
with ``GET /api/v1/devices/data`` and send that ID in the JSON body of
``POST /api/v1/devices/disconnect`` as ``device_id`` when finished.

.. code-block:: json

   {"device_type": "synthetic_eeg", "eeg_frequency_hz": 10.0}

The adapter produces eight channels at 256 Hz with a sine component
and added noise. The three demo operations above need no connected device.
