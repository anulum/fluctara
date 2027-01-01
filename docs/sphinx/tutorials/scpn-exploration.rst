.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Read the phases, coherence and audio mapping of an SCPN simulation

Tutorial: SCPN Exploration
==========================

Follow the same 16 simulated oscillators from the first step to the
phase ring and sound controls. You will read the phase of one layer,
compare it with the group and see how the audio mapping changes.

Use a signed-in account with access to SCPN (Pro or higher) and a
server with the native ``fluctara_engine`` extension. The dashboard
uses its own WebSocket. HTTP requests use a separate simulation
for the account. Initialising either one replaces the active
simulation on that connection or account. Use a fresh session
for the exercise.

Step 1 — Initialise the SCPN System
-----------------------------------

In the built-in dashboard, open **SCPN Bridge** under **Physics**.
Leave DT at 0.01 and select **Init**. Wait for the invitation to
step or run. If the panel reports a plan or engine problem, it leaves
the chart empty. Once access is available, reopen the panel.

For HTTP, send ``POST /api/v1/scpn/init``. Check for
``status`` equal to ``initialized`` and ``has_rust`` equal to true.
A configured Python solver can also serve HTTP. The native solver
and its SEC result are the subject of this exercise.

The native solver starts with random angles, the 16 catalogue
rates and their coupling matrix. The default field pressure is
0.1 and the noise amplitude is 0.05.

Step 2 — Step the Integrator
----------------------------

Set **Steps** to 1 and select **Step** twice. The step counter
should show 2 and the simulated time should show 0.020 seconds.
HTTP clients can send ``POST /api/v1/scpn/step?n_steps=1`` twice.
Each HTTP reply contains ``snapshot`` and ``audio_mapping``.

The native solver uses Heun's method. For a layer n, the drift
combines its catalogue rate, the coupling to other layers and the
field term.

.. math::

   a_n(\theta)=\Omega_n+\sum_m K_{nm}\sin(\theta_m-\theta_n)+F\cos(\theta_n)

For step length h, the solver predicts the next phase with one
noise increment per layer. It reuses that increment in the
correction and wraps the resulting angle into one turn.

.. math::

   \begin{aligned}
   \Delta W &= \sigma\sqrt{h}\,Z,\quad Z_n \sim \mathcal{N}(0,1)\\
   \tilde{\theta} &= \theta + h\,a(\theta)+\Delta W\\
   \theta' &= \left(\theta+\tfrac{h}{2}\left[a(\theta)+a(\tilde{\theta})\right]+\Delta W\right)\bmod 2\pi
   \end{aligned}

Step 3 — Read the State
-----------------------

Read ``GET /api/v1/scpn/state`` to inspect the simulation without
advancing it. The classic bridge returns three fields.

- ``theta`` holds 16 angles in radians. L1 uses index 0 and L16 uses index 15.
- ``step_count`` counts all integration steps since initialisation or reset.
- ``r_global`` is the magnitude of the average unit phasor. It ranges from
  zero for a balanced sum to one for aligned phases. Opposite groups
  of equal size can also give zero.

In the phase ring, tap a layer or use the arrow keys. The centre
shows its angle in degrees and radians. Each needle starts at the
right for zero and turns counterclockwise as the angle increases.
Select **Step** again. The selected layer stays the same while its
angle and the R Global gauge update.

Step 4 — Compute the SEC Functional
-----------------------------------

Select **SEC** or request ``GET /api/v1/scpn/sec``. The native
solver combines a coupling potential, a frequency penalty and
an entropy term into ``v``. The response also contains
``v_normalised``, ``coherence_score``, ``r_global`` and ``dv_dt``.

The score is one minus the normalised value. The first derivative
estimate is zero because there is no previous evaluation. To
compare successive estimates, evaluate once per step and pass
the step length as ``dt``. A negative value describes a drop
between two evaluations. Later values can rise again.

Step 5 — Map to Audio Parameters
--------------------------------

Choose **Audio Map** or call ``GET /api/v1/scpn/audio`` to read
the parameters for the current state.

- ``beat_hz`` starts at 10. After an advance, the bridge takes the
  shorter angular distance of L2 between the two snapshots in
  radians, multiplies it by 10 and limits the result to 0.5–40 Hz.
  The distance spans the whole advance. Changing the number of
  steps between snapshots can change the result.
- ``brainwave_band`` labels that beat frequency.
- ``spatial_angle_deg`` reports the L7 angle in degrees modulo 360.
- ``entrainment_intensity`` equals ``r_global``.
- ``theurgic_mode`` is a flag set when ``r_global`` exceeds 0.95.

To inspect all three HTTP responses together, pass an authenticated
``httpx.Client`` for the API origin to ``inspect_scpn(client)``. The
example starts a new simulation, advances 99 steps in one request
and requests the final step separately. This takes two calls to
``/step`` and keeps the last two angles one step apart for
the sound and SEC calculations. Request each step separately when
you need the intermediate readings or their topology history.

.. code-block:: python

   def inspect_scpn(client):
       """Advance a fresh native REST simulation by 100 steps."""
       base = "/api/v1/scpn"
       init = client.post(base + "/init", params={"dt": 0.01})
       init.raise_for_status()
       if not init.json()["has_rust"]:
           raise RuntimeError("This example needs the native SCPN engine.")

       for count in (99, 1):
           step = client.post(base + "/step", params={"n_steps": count})
           step.raise_for_status()

       result = {}
       for key in ("state", "sec", "audio"):
           response = client.get(base + "/" + key)
           response.raise_for_status()
           result[key] = response.json()
       state = result["state"]
       print(state["step_count"], state["r_global"], state["theta"])
       return result

Step 6 — Real-Time Streaming
----------------------------

Set **Run Steps** to 100 and select **Run**. The panel sends
``run`` and reads snapshots until ``run_complete``. The line shows
successive samples of R. Choose **Reset** to clear the readings.
The panel asks you to initialise again.

For a terminal plot, open an authenticated ``websockets``
connection to ``/ws/scpn`` and call ``await stream_scpn(ws)``. A single
``step`` sends two frames by default. Read the phase snapshot and
the audio mapping in order before requesting another step.
If the server lacks the native engine, ``init`` returns an error
with code ``scpn_engine_unavailable``. The example stops at that
message.

.. code-block:: python

   import json


   async def stream_scpn(ws, steps=500):
       """Plot one symbol per fortieth of the order parameter."""

       async def receive(kind):
           frame = json.loads(await ws.recv())
           if frame["type"] != kind:
               raise RuntimeError(frame.get("msg", frame["type"]))
           return frame

       await ws.send(json.dumps({"action": "init", "dt": 0.01}))
       await receive("initialized")
       for _ in range(steps):
           await ws.send(json.dumps({"action": "step"}))
           state = (await receive("upde_snapshot"))["data"]
           sound = (await receive("audio_mapping"))["data"]
           r = state["r_global"]
           width = round(40 * r)
           bar = "█" * width + "░" * (40 - width)
           print(f"{state['step_count']}  R={r:.3f} [{bar}]  {sound['beat_hz']:.2f} Hz")

Experimenting with Parameters
-----------------------------

Use query parameters for HTTP and fields of the ``init`` command
for WebSocket. Try ``dt=0.005``, ``field_pressure=0.2`` or
``noise_amplitude=0`` one at a time. Classic ``init`` uses the
catalogue coupling matrix. To repeat a WebSocket comparison,
supply the same 16 finite angles as ``initial_theta`` and set
``noise_amplitude`` to zero in both runs.

What to Look For
----------------

Compare a pair of opposite needles with the group gauge. Watch
how both move over several steps. R may rise or fall. The layer
angles, SEC and audio mapping describe the model. They provide
no physiological measurement.

Next Steps
----------

- :doc:`SCPN commands and responses <../api/scpn>`
- :doc:`SCPN theory <../theory/scpn>`
- :doc:`SSGF spectral engine <../theory/ssgf>`
- :doc:`TCBO and PGBO <../theory/consciousness-gates>`
