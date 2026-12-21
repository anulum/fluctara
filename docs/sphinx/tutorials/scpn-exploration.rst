Tutorial: SCPN Exploration
===========================

This tutorial guides you through interacting with the 16-layer SCPN
(Self-Consistent Phenomenological Network) physics engine — the
theoretical core of Fluctara.

What You'll Learn
------------------

- Initialising the SCPN system
- Stepping the UPDE integrator
- Reading phase states and coherence
- Computing the SEC functional
- Mapping SCPN state to audio parameters
- Streaming real-time state evolution via WebSocket

Step 1 — Initialise the SCPN System
--------------------------------------

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/scpn/init

This creates a 16-layer coupled oscillator system with:

- Random initial phases :math:`\theta_n \in [0, 2\pi)`
- Natural frequencies :math:`\Omega_n` from the canonical parameter set
- Coupling matrix :math:`K_{nm}` with exponential decay + calibration
  anchors + cross-hierarchy bridges
- Default field pressure :math:`F = 0.1` and noise amplitude 0.05

Step 2 — Step the Integrator
------------------------------

.. code-block:: bash

   curl -X POST http://localhost:8000/api/v1/scpn/step

Each step advances the Euler–Maruyama integrator by :math:`dt = 0.01`
seconds:

.. math::

   \theta_n(t + dt) = \theta_n(t) + \left[\Omega_n
     + \sum_m K_{nm} \sin(\theta_m - \theta_n) + F\cos(\theta_n)
     + \eta_n \right] \cdot dt

Step 100 times to observe the system evolving:

.. code-block:: python

   import httpx

   client = httpx.Client(base_url="http://localhost:8000")
   client.post("/api/v1/scpn/init")

   for i in range(100):
       client.post("/api/v1/scpn/step")

   state = client.get("/api/v1/scpn/state").json()
   print(f"Coherence R: {state['r_global']:.4f}")
   print(f"Phases: {state['phases']}")

Step 3 — Read the State
-------------------------

.. code-block:: bash

   curl http://localhost:8000/api/v1/scpn/state

Response:

.. code-block:: text

   {
     "phases": [0.42, 3.14, 1.57, ...],
     "frequencies": [1.329, 251.327, 0.628, ...],
     "r_global": 0.234,
     "mean_phase": 2.81
   }

- ``r_global`` — Kuramoto order parameter :math:`R \in [0, 1]`.
  Values near 0 indicate incoherent phases; near 1 indicates full
  synchronisation.
- ``phases`` — 16-element vector of current phases (radians).

Step 4 — Compute the SEC Functional
--------------------------------------

The Sustainable Ethical Coherence functional measures system stability:

.. code-block:: bash

   curl http://localhost:8000/api/v1/scpn/sec

Response:

.. code-block:: json

   {
     "v_total": 12.34,
     "v_coupling": 8.21,
     "v_frequency": 3.45,
     "v_entropy": 0.68,
     "v_normalised": 0.42,
     "coherence_score": 0.58,
     "dv_dt": -0.012
   }

- ``coherence_score`` = :math:`1 - V_{\text{norm}}` — higher is more
  coherent.
- ``dv_dt`` < 0 means that the functional fell since the previous evaluation. It
  does not show that the system converges.

Step 5 — Map to Audio Parameters
-----------------------------------

.. code-block:: bash

   curl http://localhost:8000/api/v1/scpn/audio

Returns audio synthesis parameters derived from the current SCPN state:

.. code-block:: json

   {
     "beat_hz": 12.4,
     "band": "alpha",
     "spatial_angle_deg": 145.2,
     "theurgic_mode": false,
     "r_global": 0.234
   }

- ``beat_hz`` — derived from L2 (Neurochemical) phase velocity:
  :math:`\text{clamp}(|\dot\theta_2| \times 10, 0.5, 40.0)`
- ``spatial_angle_deg`` — L7 (Geometrical-Symbolic) phase mapped to
  degrees
- ``theurgic_mode`` — activated when :math:`R > 0.95`

Step 6 — Real-Time Streaming
------------------------------

The ``/ws/scpn`` WebSocket streams phase evolution at interactive rates:

.. code-block:: python

   import asyncio
   import websockets
   import json

   async def stream_scpn():
       async with websockets.connect("ws://localhost:8000/ws/scpn") as ws:
           # Initialise
           await ws.send(json.dumps({"action": "init"}))
           print(json.loads(await ws.recv()))

           # Run 500 steps, receiving state after each
           for _ in range(500):
               await ws.send(json.dumps({"action": "step"}))
               state = json.loads(await ws.recv())
               r = state["r_global"]
               bar = "█" * int(r * 40) + "░" * (40 - int(r * 40))
               print(f"R={r:.3f} [{bar}]")

   asyncio.run(stream_scpn())

This visualises the system's journey from incoherence (R ≈ 0) toward
synchronisation in your terminal.

Experimenting with Parameters
-------------------------------

You can modify the SCPN dynamics by adjusting:

- **Field pressure F** — higher values push phases toward alignment
  faster. Too high causes artificial coherence.
- **Noise amplitude** — higher values introduce more stochastic
  perturbation, making coherence harder to achieve but more robust.
- **Coupling overrides** — strengthen/weaken specific layer
  interactions.

These are set during initialisation via the API request body.

What to Look For
-----------------

1. **Coherence buildup:** Over many steps, :math:`R` should gradually
   increase as the Kuramoto coupling drives synchronisation.
2. **Stability:** ``dv_dt`` should be consistently negative or near
   zero.
3. **Theurgic mode:** If :math:`R` exceeds 0.95, the system enters a
   special high-coherence regime. This is rare and indicates exceptional
   synchronisation.

Next Steps
-----------

- :doc:`../theory/scpn` — full SCPN theory reference
- :doc:`../theory/ssgf` — SSGF spectral engine
- :doc:`../theory/consciousness-gates` — TCBO and PGBO gates
