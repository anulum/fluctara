Tutorial: Closed-Loop Feedback
================================

This tutorial demonstrates real-time closed-loop entrainment — the
system reads your biometrics and adapts the audio in response. This is
the core differentiator of Fluctara over static audio generators.

What You'll Learn
------------------

- How the closed-loop pipeline works
- Connecting a biometric device (or using synthetic data)
- Starting a closed-loop session
- Reading adaptation events
- Understanding the PID controller's decisions

Architecture Overview
----------------------

The closed-loop pipeline has four stages:

1. **Biometrics Engine** — processes raw EEG/HRV data into band powers,
   coherence metrics, and HRV indices.
2. **EVS Engine** — scores how well the target frequency is entrained
   in the EEG signal (0–100).
3. **Closed-Loop Engine** — evaluates adaptation rules against current
   metrics, decides whether to adjust frequency, switch protocol, or
   hold steady.
4. **Audio Engine** — applies the adaptation (e.g., shift carrier
   frequency, adjust modulation depth).

The full pipeline runs at the EVS update interval (default 500 ms).

Step 1 — Connect a Device
---------------------------

**With hardware** (a local installation; OpenBCI Cyton, Muse 2, Muse S or
Neurosity Crown, unqualified). Record the device's capability descriptor
first, then connect with its id — see :doc:`../userguide/devices`:

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/devices/connect \
     -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"device_type": "muse_2", "discovery_device_id": "<descriptor device id>", "allow_unqualified_device": true}'

**With synthetic data (for testing).** The source generates a sine at
``eeg_frequency_hz`` with noise, so scores describe the generator, not a
person:

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/devices/connect \
     -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"device_type": "synthetic_eeg", "eeg_frequency_hz": 10.0}'

Step 2 — Start Closed-Loop Session
-------------------------------------

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/closedloop/start

The system enters the **calibration** phase (30 seconds by default),
recording baseline metrics.

Step 3 — Monitor via WebSocket
---------------------------------

The ``/ws/closedloop`` endpoint streams adaptation events in real time:

.. code-block:: python

   import asyncio
   import websockets
   import json

   async def monitor_closedloop():
       async with websockets.connect("ws://localhost:8000/ws/closedloop") as ws:
           while True:
               message = json.loads(await ws.recv())

               if message["type"] == "state_change":
                   print(f"State: {message['state']}")
               elif message["type"] == "adaptation":
                   print(f"Adaptation: {message['action']} "
                         f"| reason: {message['reason']}")
               elif message["type"] == "metrics":
                   m = message["metrics"]
                   print(f"EVS: {m['evs_score']:.0f} "
                         f"| alpha: {m['alpha_power']:.2f} "
                         f"| HRV: {m.get('rmssd', 'N/A')}")

   asyncio.run(monitor_closedloop())

Step 4 — Understand Adaptation Events
---------------------------------------

The closed-loop engine emits three types of adaptation:

.. list-table::
   :header-rows: 1

   * - Action
     - Trigger
     - Effect
   * - ``adjust_frequency``
     - EVS score drifting; target band power below threshold
     - Shift carrier/beat frequency toward the spectral peak
   * - ``switch_protocol``
     - Sustained low EVS score despite frequency adjustment
     - Switch to a different protocol (e.g., alpha → theta)
   * - ``no_action``
     - Metrics within target ranges
     - Maintain current parameters

The PID controller computes the frequency adjustment magnitude:

.. math::

   u(t) = K_p \cdot e(t) + K_i \int e(\tau)\,d\tau + K_d \frac{de}{dt}

where :math:`e(t)` is the error between target and actual spectral peak.
Anti-windup prevents integral buildup when the error is large.

Step 5 — Check Status
-----------------------

.. code-block:: bash

   curl http://localhost:8000/api/v1/closedloop/status

Response:

.. code-block:: json

   {
     "state": "active",
     "session_duration_s": 142.5,
     "adaptations_count": 3,
     "current_target_hz": 10.2,
     "evs_avg": 67.3,
     "last_adaptation": {
       "action": "adjust_frequency",
       "delta_hz": 0.2,
       "timestamp": "2026-03-25T12:34:56Z"
     }
   }

Step 6 — Stop the Session
---------------------------

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/closedloop/stop

The system enters the **cooldown** phase (10 seconds), then returns a
session summary with EVS grade and adaptation log.

Step 7 — Review History
-------------------------

.. code-block:: bash

   curl http://localhost:8000/api/v1/closedloop/history

Returns the full timeline of state changes, metric snapshots, and
adaptation events for the most recent session.

Session State Machine
----------------------

::

   calibration (30s) → active → cooldown (10s) → ended
                        ↕
                      paused

- **Calibration:** Baseline recording, no audio adaptation.
- **Active:** Full closed-loop operation. PID controller enabled.
- **Paused:** Audio continues but adaptation is frozen. Resume to
  re-enable.
- **Cooldown:** Gradual audio fade-out. Final metrics collected.
- **Ended:** Session complete. Summary available.

Next Steps
-----------

- :doc:`clinical-protocol` — use clinical protocols with closed-loop
- :doc:`../theory/evs` — understand EVS scoring
- :doc:`../api/closedloop` — full API reference
