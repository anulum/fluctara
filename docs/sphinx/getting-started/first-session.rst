Your First Scored Session
=========================

This walkthrough takes you from zero to a complete scored entrainment
session with EVS grading. You will:

1. Start the server
2. Set a target frequency
3. Run baseline calibration
4. Start an entrainment session
5. Feed EEG samples
6. Receive real-time EVS scores
7. Review the session grade

Prerequisites
--------------

- Fluctara installed (see :doc:`installation`)
- An EEG device (or use the synthetic data endpoint for testing)

Step 1 — Start the Server
---------------------------

.. code-block:: bash

   fluctara serve

Verify at ``http://localhost:8000/health``.

Step 2 — Set the Target Frequency
-----------------------------------

Choose a brainwave target. For alpha relaxation:

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/evs/target \
     -H "Content-Type: application/json" \
     -d '{"target_hz": 10.0, "target_band": "alpha"}'

Step 3 — Baseline Calibration
-------------------------------

Record 30 seconds of resting EEG to establish per-band power baselines:

.. code-block:: bash

   # Start baseline recording
   curl -X POST http://localhost:8000/api/v1/evs/baseline/start

   # Feed EEG samples (256 Hz × 30 s = 7680 samples)
   # Each sample is a multi-channel EEG reading
   curl -X POST http://localhost:8000/api/v1/evs/baseline/sample \
     -H "Content-Type: application/json" \
     -d '{"samples": [12.3, 11.8, 13.1, ...]}'

   # Finalise baseline
   curl -X POST http://localhost:8000/api/v1/evs/baseline/finalize

The finalised baseline stores per-band power values that EVS uses to
compute ``relative_increase`` — the percentage change from resting state.

Step 4 — Start the Session
----------------------------

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/evs/session/start \
     -H "Content-Type: application/json" \
     -d '{"target_hz": 10.0, "target_band": "alpha"}'

Step 5 — Stream EEG Samples
------------------------------

For real-time scoring, use the WebSocket endpoint:

.. code-block:: python

   import asyncio
   import websockets
   import json

   async def stream_session():
       async with websockets.connect("ws://localhost:8000/ws/evs") as ws:
           # Start EVS session
           await ws.send(json.dumps({
               "action": "start",
               "target_hz": 10.0,
               "sample_rate": 256
           }))

           # Stream EEG data
           for chunk in eeg_data_source():
               await ws.send(json.dumps({
                   "action": "sample",
                   "data": chunk.tolist()
               }))

               # Receive EVS snapshot
               response = await ws.recv()
               snapshot = json.loads(response)
               print(f"EVS: {snapshot['evs_score']:.1f} "
                     f"| {snapshot['target_band']}: {snapshot['band_dominance']:.2f} "
                     f"| verified: {snapshot['is_verified']}")

           # Stop session
           await ws.send(json.dumps({"action": "stop"}))
           summary = json.loads(await ws.recv())
           print(f"Session grade: {summary['grade']}")

   asyncio.run(stream_session())

Or via REST (polling):

.. code-block:: bash

   # Feed samples
   curl -X POST http://localhost:8000/api/v1/evs/sample \
     -H "Content-Type: application/json" \
     -d '{"data": [12.3, 11.8, 13.1, ...]}'

   # Check latest score
   curl http://localhost:8000/api/v1/evs/snapshot

Step 6 — Review the Session
-----------------------------

.. code-block:: bash

   # Get session summary
   curl http://localhost:8000/api/v1/evs/session-summary

Response includes the letter grade:

.. code-block:: json

   {
     "session_id": "a1b2c3d4e5f6",
     "duration_s": 300,
     "target_hz": 10.0,
     "target_band": "alpha",
     "evs_avg": 72.4,
     "verified_pct": 0.68,
     "grade": "B",
     "snapshots_count": 600
   }

Grading scale: A (≥80% verified), B (60–79%), C (40–59%),
D (20–39%), F (<20%). See :doc:`../theory/evs` for the full scoring
methodology.

Using the Synthetic Device
---------------------------

If you do not have an EEG device, the synthetic source generates test data:

.. code-block:: bash

   # Connect synthetic EEG
   curl -X POST http://localhost:8000/api/v1/devices/connect \
     -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"device_type": "synthetic_eeg", "eeg_frequency_hz": 10.0}'

   # Read the latest sample
   curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/devices/data

It produces, on eight channels at 256 Hz, a sine at ``eeg_frequency_hz`` with
added noise. That exercises the full pipeline without hardware, but a grade
earned on it describes the generator, not a person.
