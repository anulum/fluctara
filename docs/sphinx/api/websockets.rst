WebSocket Endpoints
===================

Fluctara exposes 7 WebSocket endpoints for real-time streaming. All
endpoints follow the same connection pattern:

1. Client opens a WebSocket connection to the endpoint path.
2. Server calls ``accept()`` on the connection.
3. Client and server exchange JSON messages. The client sends a JSON
   object with an ``"action"`` field; the server responds with a JSON
   object containing a ``"type"`` field.
4. Connection remains open until the client disconnects or an error
   occurs.

All endpoints return ``{"type": "error", "msg": "..."}`` for unknown
actions.

**Module directory:** ``src/fluctara/ws/``

.. list-table:: WebSocket Endpoints
   :header-rows: 1
   :widths: 30 35 35

   * - Path
     - Module
     - Purpose
   * - ``/ws/closedloop``
     - ``closedloop.py``
     - Closed-loop adaptation events
   * - ``/ws/devices``
     - ``devices.py``
     - Device control and EEG/HR streaming
   * - ``/ws/entrainment``
     - ``entrainment.py``
     - Real-time protocol phase streaming
   * - ``/ws/evs``
     - ``evs.py``
     - Real-time EVS scoring
   * - ``/ws/orchestrator``
     - ``orchestrator.py``
     - Autonomous session orchestrator
   * - ``/ws/scpn``
     - ``scpn.py``
     - Real-time UPDE phase evolution
   * - ``/ws/ssgf``
     - ``ssgf.py``
     - Real-time SSGF geometry evolution

/ws/closedloop
--------------

Streams closed-loop adaptation events from the ``ClosedLoopCoordinator``.
The coordinator manages a ``ClosedLoopEngine`` (Rust-backed) that
adjusts entrainment parameters in real time based on biometric feedback.

Actions
~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 15 35 50

   * - Action
     - Client sends
     - Server responds
   * - ``start``
     - ``{"action": "start"}``
     - ``{"type": "started"}`` on success, or
       ``{"type": "error", "msg": "Rust engine not available"}``
       if the native closed-loop engine cannot be loaded.
   * - ``stop``
     - ``{"action": "stop"}``
     - ``{"type": "stopped"}``
   * - ``status``
     - ``{"action": "status"}``
     - ``{"type": "status", ...}`` with coordinator state fields
       (running, iteration count, current parameters).
   * - ``history``
     - ``{"action": "history", "n": 20}``
     - ``{"type": "history", "events": [...]}`` with the last *n*
       adaptation events (default 20).

/ws/devices
-----------

Controls device connections (EEG headbands, HR monitors) and streams
real-time data via the ``DeviceManager``. Once a device is connected,
the server pushes ``eeg_data`` frames continuously as they arrive from
the device adapter.

Actions
~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 15 35 50

   * - Action
     - Client sends
     - Server responds
   * - ``connect``
     - .. code-block:: json

          {
            "action": "connect",
            "device_type": "synthetic_eeg",
            "serial_port": null,
            "mac_address": null,
            "eeg_frequency_hz": 10.0,
            "hr_bpm": 72
          }
     - ``{"type": "connected", ...}`` with device ID and adapter
       info. After connection, the server begins pushing
       ``{"type": "eeg_data", ...}`` frames automatically. Returns
       ``{"type": "error", "msg": "..."}`` if the device type is
       unknown or connection fails.
   * - ``disconnect``
     - ``{"action": "disconnect", "device_id": "dev_abc"}``
     - ``{"type": "disconnected", "device_id": "dev_abc"}``.
       Returns ``{"type": "error", "msg": "Not found: dev_abc"}``
       if the device is not connected.
   * - ``status``
     - ``{"action": "status"}``
     - ``{"type": "status", ...}`` with connected device list,
       adapter states, and queue depth.

The ``device_type`` value must be a valid ``DeviceType`` enum member
(e.g., ``synthetic_eeg``, ``muse_2``, ``neurosity_crown``,
``polar_h10``). The ``eeg_frequency_hz`` and ``hr_bpm`` fields are
only used with synthetic device types for test/demo purposes.

Server-pushed frames
~~~~~~~~~~~~~~~~~~~~

Once a device is connected, the server continuously pushes data frames:

.. code-block:: json

   {
     "type": "eeg_data",
     "device_id": "dev_abc",
     "timestamp": 1711382400.123,
     "channels": [0.12, -0.34, 0.56, 0.78],
     "sample_rate": 256
   }

/ws/entrainment
---------------

Streams real-time protocol phase updates from the ``EntrainmentEngine``.
Used to drive the session player UI with live phase transitions,
progress, and audio parameter snapshots.

Actions
~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 15 35 50

   * - Action
     - Client sends
     - Server responds
   * - ``start``
     - ``{"action": "start", "protocol_id": "instant_calm"}``
     - .. code-block:: json

          {
            "type": "started",
            "protocol_id": "instant_calm",
            "name": "Instant Calm",
            "duration_s": 600,
            "snapshot": {...}
          }
   * - ``tick``
     - ``{"action": "tick", "dt_s": 0.5}``
     - .. code-block:: json

          {
            "type": "phase_update",
            "state": "running",
            "progress": 0.42,
            "phase_name": "theta_descent",
            "snapshot": {...}
          }
   * - ``pause``
     - ``{"action": "pause"}``
     - ``{"type": "paused"}``
   * - ``resume``
     - ``{"action": "resume"}``
     - ``{"type": "resumed"}``
   * - ``stop``
     - ``{"action": "stop"}``
     - ``{"type": "stopped", "state": "idle"}``
   * - ``snapshot``
     - ``{"action": "snapshot"}``
     - Same as ``tick`` response (``phase_update``) but without
       advancing the clock. Returns the current state and audio
       parameters.

All actions except ``start`` return
``{"type": "error", "msg": "no active session"}`` if no protocol is
running.

/ws/evs
-------

Real-time Entrainment Verification Scoring. The client streams EEG
voltage samples; the server computes running EVS metrics (spectral power
ratio, phase-locking value, temporal stability) and emits periodic
snapshots.

For the theory behind EVS, see :doc:`../theory/evs`.

Actions
~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 15 35 50

   * - Action
     - Client sends
     - Server responds
   * - ``configure``
     - .. code-block:: json

          {
            "action": "configure",
            "sample_rate": 256.0,
            "window_seconds": 5.0,
            "update_interval_ms": 500,
            "target_hz": 10.0
          }
     - ``{"type": "configured", "target_hz": 10.0}``
   * - ``baseline_start``
     - ``{"action": "baseline_start"}``
     - ``{"type": "baseline_started"}``
   * - ``baseline_data``
     - ``{"action": "baseline_data", "voltages": [0.1, -0.2, ...]}``
     - ``{"type": "baseline_data_received", "count": 256}``
   * - ``baseline_finalize``
     - ``{"action": "baseline_finalize"}``
     - ``{"type": "baseline_finalized", "baseline": {...}}``
       with the computed baseline power spectrum.
   * - ``start``
     - ``{"action": "start", "target_hz": 10.0}``
     - ``{"type": "session_started"}``
   * - ``samples``
     - ``{"action": "samples", "voltages": [0.1, -0.2, ...]}``
     - One or more ``{"type": "evs_snapshot", "data": {...}}``
       followed by
       ``{"type": "batch_complete", "snapshots": N, "samples": M}``
   * - ``stop``
     - ``{"action": "stop"}``
     - ``{"type": "session_summary", "data": {...}}``
       with aggregate EVS metrics for the completed session.
   * - ``reset``
     - ``{"action": "reset"}``
     - ``{"type": "reset"}``

EVS snapshot data
~~~~~~~~~~~~~~~~~

Each ``evs_snapshot`` contains the metrics computed over the most recent
analysis window:

.. code-block:: json

   {
     "type": "evs_snapshot",
     "data": {
       "evs_score": 0.73,
       "spectral_ratio": 0.81,
       "plv": 0.65,
       "temporal_stability": 0.74,
       "target_hz": 10.0,
       "dominant_hz": 10.2,
       "window_start": 45.0,
       "window_end": 50.0
     }
   }

/ws/orchestrator
----------------

The autonomous session orchestrator manages the full lifecycle of an
entrainment session: baseline measurement, protocol execution with
closed-loop adaptation, and cooldown. It coordinates the entrainment
engine, device manager, and closed-loop controller.

Actions
~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 15 35 50

   * - Action
     - Client sends
     - Server responds
   * - ``start``
     - .. code-block:: json

          {
            "action": "start",
            "goal": "focus",
            "protocol_id": "gamma_40hz",
            "device_type": "synthetic_eeg",
            "baseline_duration_s": 30.0,
            "target_duration_s": 600.0,
            "cooldown_s": 30.0
          }
     - ``{"type": "session_started", ...}`` with session ID, resolved
       protocol, and initial state. Returns
       ``{"type": "error", "msg": "..."}`` if configuration is invalid.
   * - ``abort``
     - ``{"action": "abort"}``
     - ``{"type": "session_aborted", ...}`` with partial session
       summary.
   * - ``status``
     - ``{"action": "status"}``
     - ``{"type": "status", ...}`` with current orchestrator state
       (``idle``, ``baseline``, ``running``, ``cooldown``,
       ``complete``), progress, and active phase.
   * - ``telemetry``
     - ``{"action": "telemetry", "n": 50}``
     - ``{"type": "telemetry", "events": [...]}`` with the last *n*
       orchestrator events (phase transitions, adaptation events,
       biometric summaries).
   * - ``tick``
     - ``{"action": "tick", "data": {...}}``
     - ``{"type": "tick_result", ...}`` with the event produced by
       advancing the orchestrator one step. The ``data`` field carries
       biometric readings for closed-loop processing. If no event is
       produced, returns
       ``{"type": "tick_result", "state": "<current_state>"}``.

Supported ``goal`` values: ``relax``, ``focus``, ``sleep``, ``meditate``,
``create``, ``flow``.

/ws/scpn
--------

Real-time UPDE (Universal Phase Dynamics Equation) evolution streaming.
The client initializes an SCPN bridge, then steps the simulation forward
and receives phase snapshots and audio parameter mappings.

For the theory behind SCPN, see :doc:`../theory/scpn`.

Actions
~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 15 35 50

   * - Action
     - Client sends
     - Server responds
   * - ``init``
     - .. code-block:: json

          {
            "action": "init",
            "dt": 0.01,
            "field_pressure": 0.1,
            "noise_amplitude": 0.05
          }
     - ``{"type": "initialized"}``
   * - ``step``
     - ``{"action": "step", "n_steps": 10}``
     - ``{"type": "upde_snapshot", "data": {...}}`` with the 16-layer
       phase vector and coupling matrix, followed by
       ``{"type": "audio_mapping", "data": {...}}`` with the
       derived audio parameters (carrier frequencies, beat
       frequencies, amplitude envelope).
   * - ``run``
     - ``{"action": "run", "n_steps": 100, "emit_every": 10}``
     - Multiple ``{"type": "upde_snapshot", "data": {...}}`` messages
       emitted every ``emit_every`` steps, followed by a final
       ``{"type": "run_complete", "total_steps": 100, "audio_mapping": {...}}``.
   * - ``sec``
     - ``{"action": "sec", "dt": 0.01}``
     - ``{"type": "sec_snapshot", "data": {...}}`` with the Spectral
       Entropy of Coherence evaluation.
   * - ``audio``
     - ``{"action": "audio"}``
     - ``{"type": "audio_mapping", "data": {...}}`` with the current
       SCPN-to-audio parameter mapping.
   * - ``reset``
     - ``{"action": "reset"}``
     - ``{"type": "reset"}``

All actions except ``init`` and ``reset`` return
``{"type": "error", "msg": "not initialized"}`` if ``init`` has not
been called.

UPDE snapshot data
~~~~~~~~~~~~~~~~~~

.. code-block:: json

   {
     "type": "upde_snapshot",
     "data": {
       "t": 1.0,
       "phases": [0.12, 1.57, 3.14, ...],
       "frequencies": [4.0, 8.0, 10.0, ...],
       "order_parameter": 0.73,
       "mean_field": 0.45
     }
   }

/ws/ssgf
--------

Real-time SSGF (Symmetry-Selected Geometry Flow) evolution streaming.
The client initializes an SSGF bridge with geometry parameters, then
steps the simulation and receives step logs with Ricci curvature,
geodesic data, and PGBO (Physics-Guided Bayesian Optimization) updates.

For the theory behind SSGF, see :doc:`../theory/ssgf`.

Actions
~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 15 35 50

   * - Action
     - Client sends
     - Server responds
   * - ``init``
     - .. code-block:: json

          {
            "action": "init",
            "n": 16,
            "lr_z": 0.01,
            "n_micro": 10,
            "noise_amp": 0.02,
            "pgbo_enabled": true,
            "seed": 42
          }
     - .. code-block:: json

          {
            "type": "initialized",
            "r_global": 0.0,
            "step_count": 0
          }
   * - ``step``
     - ``{"action": "step", "n_outer": 5}``
     - One ``{"type": "ssgf_step_log", "data": {...}}`` per outer
       step, followed by
       ``{"type": "step_complete", "steps": 5, "audio_mapping": {...}}``.
   * - ``audio``
     - ``{"action": "audio"}``
     - ``{"type": "audio_mapping", "data": {...}}`` with the current
       SSGF-to-audio parameter mapping.
   * - ``reset``
     - ``{"action": "reset"}``
     - ``{"type": "reset"}``. Destroys the bridge; ``init`` must be
       called again before further steps.

All actions except ``init`` and ``reset`` return
``{"type": "error", "msg": "not initialized"}`` if ``init`` has not
been called.

SSGF step log data
~~~~~~~~~~~~~~~~~~~

.. code-block:: json

   {
     "type": "ssgf_step_log",
     "data": {
       "step": 5,
       "r_global": 0.127,
       "r_layers": [0.11, 0.13, ...],
       "z_norm": 0.042,
       "pgbo_suggested": true,
       "pgbo_params": {"lr_z": 0.009}
     }
   }

Connection Example
------------------

A minimal Python client using the ``websockets`` library:

.. code-block:: python

   import asyncio
   import json
   import websockets

   async def main():
       async with websockets.connect("ws://localhost:8000/ws/scpn") as ws:
           # Initialize
           await ws.send(json.dumps({"action": "init", "dt": 0.01}))
           print(await ws.recv())

           # Run 100 steps, emit every 10
           await ws.send(json.dumps({
               "action": "run",
               "n_steps": 100,
               "emit_every": 10,
           }))
           while True:
               msg = json.loads(await ws.recv())
               print(msg["type"], end=" ")
               if msg["type"] == "run_complete":
                   break

   asyncio.run(main())
