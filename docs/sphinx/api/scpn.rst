.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — SCPN HTTP and WebSocket reference

SCPN — Live Physics Bridge
===========================

**Module:** ``src/fluctara/api/v1/scpn.py``
**Prefix:** ``/api/v1/scpn``

The SCPN API exposes real-time access to the 16-layer Self-Consistent
Phenomenological Network and data-compiled conduction-delayed
Kuramoto-Sakaguchi-PRC programs. Every REST solver instance is isolated
per authenticated account (``MAX_ACCOUNT_BRIDGES = 256``, 1-hour idle
expiry, wiped on account erasure). A compiled program can carry the
calibration passport's measured anchors and connectivity weights from
recordings, so withdrawing ``PUR-BIOMETRIC`` drops the account's compiled
program at once (since 2026-11-21); a UPDE simulation bridge carries no
reading and stays.

For the underlying physics, coupling matrix construction, and layer
definitions, see :doc:`../theory/scpn`.

Calibration and consent
-----------------------

Supplying frequency anchors, ear gains, HTTP empirical weights or non-empty
socket observations requires ``PUR-BIOMETRIC``. Refusal produces HTTP 403 or
a ``privacy_choice_required`` socket error. Leave optional anchors absent or
null to use defaults or eligible passport components.

Both transports require ``PUR-PERSONALISE`` to read the passport and
``PUR-BIOMETRIC`` to use any stored IAF or measured breathing rate.
Personalisation alone permits bilateral hearing gains and a manually
entered breathing rate. The remaining anchors use defaults and the server
omits their values from the calculation. The passport digest and source
identifiers are null.

The server rechecks consent before installation. A withdrawal followed by
a new grant during compilation invalidates the earlier request. Retry after
HTTP 409 or a socket error naming the purpose with ``reason=choice_changed``.

Workers sharing a consent journal recheck the programme's permissions
before using a compiled solver and before returning its results. Withdrawal
on another worker discards the stale solver on the next check. A subsequent
grant cannot restore it. A solver operation interrupted by a decision
change returns HTTP 409. The compiled layer catalogue falls back to the
standard layers when the programme is gone. UPDE simulations remain available.

An open socket stops a running stream at the next check and sends
``privacy_choice_required`` with the affected purpose and reason. The
connection stays open. Compile again to start a fresh programme. Adding
sensor observations after compilation binds the programme to the biometric
grant too. Setting a slot's quality to zero stops that input but does not
undo earlier steps. An empty observation list leaves existing slots alone.

REST Endpoints
--------------

.. list-table::
   :header-rows: 1
   :widths: 10 25 20 45

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/init``
     - Query params
     - Initialise (or re-initialise) the caller's SCPN UPDE bridge. Accepts
       optional ``dt`` (timestep, default 0.01 s), ``field_pressure``
       (external field :math:`F`, default 0.1), and ``noise_amplitude``
       (stochastic perturbation :math:`\eta`, default 0.05). Returns
       ``{"status": "initialized", "has_rust": bool, "backend": str}``.
   * - POST
     - ``/compile``
     - ``CompileKuramotoRequest``
     - Compile and activate an account-scoped SHA-256-attested
       ``fluctara.compiled-kuramoto-program.v1`` program. Accepts optional
       ``seed_decimal`` (lossless uint64 string) and user-entered frequency
       anchors; ``calibrated`` is derived exclusively on the server from
       account-owned ``CalibrationPassport`` records.
   * - POST
     - ``/step``
     - Query params
     - Advance the UPDE integrator by ``n_steps`` (1..100000, default 1;
       at most 10000 without the compiled engine). Returns the
       current ``snapshot`` (phases, order parameter, step count) and the
       derived ``audio_mapping`` (beat frequency, brainwave band, spatial
       angle, theurgic flag).
   * - GET
     - ``/state``
     - ---
     - Read current SCPN state without advancing the solver. Returns
       ``theta`` (16-element phase vector in radians), ``r_global``
       (Kuramoto order parameter :math:`R`), and ``step_count``.
   * - GET
     - ``/audio``
     - ---
     - Return the current audio-parameter mapping derived from SCPN phases.
       Fields include ``beat_hz``, ``band``, ``spatial_angle``, and
       ``theurgic`` (true when :math:`R > 0.95`).
   * - GET
     - ``/sec``
     - Query params
     - Evaluate the SEC (Sustainable Ethical Coherence) functional
       at the current state. Accepts optional ``dt`` (default 0.01). Returns
       coupling potential, frequency deviation, phase entropy, normalised
       potential, and coherence score.
   * - GET
     - ``/topology``
     - Query params
     - Compute a time-budgeted (default ``5.0 ms``, ``subsample_max`` in
       ``2..100`` uniform strided subsampling, default ``24``) Vietoris-Rips
       :math:`H_0/H_1` persistence barcode and scale-invariant ``phi_e``
       topological summary from the caller's rolling circular ``(cos theta, sin theta)``
       delay-embedded phase trajectory (one vector pushed per ``step`` call;
       H1-derived metrics are withheld as ``null`` when ``truncated_by_budget``
       is true; tagged ``mathematics`` and ``contested_research``; not
       consciousness detection).
   * - POST
     - ``/reset``
     - ---
     - Reset the bridge to initial conditions (random phases, step count 0).
       Returns ``{"status": "reset"}``.

Request Examples
^^^^^^^^^^^^^^^^

**Initialise with custom parameters:**

.. code-block:: text

   POST /api/v1/scpn/init?dt=0.005&field_pressure=0.2&noise_amplitude=0.03

**Advance 100 steps:**

.. code-block:: text

   POST /api/v1/scpn/step?n_steps=100

WebSocket ``/ws/scpn``
-----------------------

**Module:** ``src/fluctara/ws/scpn.py``

Use an authenticated connection with Pro access. Send one JSON command
at a time. Each reply identifies its frame type. The connection has
its own solver, separate from the account's HTTP simulation.

The classic ``init`` command requires ``fluctara_engine`` on the server.
On success the server sends ``initialized``. Without the extension
it sends ``type`` equal to ``error``, ``code`` equal to
``scpn_engine_unavailable`` and an explanation in ``msg``. Display the
message and stop the simulation controls. The server keeps the socket
open and leaves any active compiled programme in place.

Connection
^^^^^^^^^^

.. code-block:: text

   ws://host:port/ws/scpn

Actions
^^^^^^^

.. list-table::
   :header-rows: 1
   :widths: 15 35 50

   * - Action
     - Parameters
     - Server Response
   * - ``init``
     - ``dt``, ``field_pressure``, ``noise_amplitude``, ``initial_theta`` (all optional)
     - ``{"type": "initialized"}``
   * - ``compile``
     - ``objective``, ``dt_s``, ``seed_decimal`` / ``seed``, optional
       user-entered frequency anchors
     - ``{"type": "compiled", "program_sha256": "...", "seed_decimal": "...", "calibrated": bool, ...}``
       (client-supplied ``calibrated_from_measurement`` is refused).
   * - ``observe``
     - ``observations``: list of ``{obs_idx, phase_rad, omega_rad_s, quality, latency_s}``
     - ``{"type": "observations_updated", "active_observations": K}``
   * - ``step``
     - ``n_steps`` (1..100000, default 1), optional ``include_topology`` (bool, default false)
     - Two frames: ``{"type": "upde_snapshot", "data": {...}}`` followed by
       ``{"type": "audio_mapping", "data": {...}}`` (plus a
       ``{"type": "topology_snapshot", "data": {...}}`` frame when
       ``include_topology: true``).
   * - ``run``
     - ``n_steps`` (default 100), ``emit_every`` (default 10)
     - One ``upde_snapshot`` frame per ``emit_every`` steps, then a
       ``{"type": "run_complete", "total_steps": N, "audio_mapping": {...}}``
       frame.
   * - ``sec``
     - ``dt`` (default 0.01)
     - ``{"type": "sec_snapshot", "data": {...}}``
   * - ``topology``
     - ``subsample_max`` (default 24), ``budget_ms`` (default 5.0)
     - ``{"type": "topology_snapshot", "data": {...}}`` carrying Vietoris-Rips
       :math:`H_0/H_1` bars, persistent entropy, scale-invariant ``phi_e``,
       and budget telemetry.
   * - ``audio``
     - ---
     - ``{"type": "audio_mapping", "data": {...}}``
   * - ``reset``
     - ---
     - ``{"type": "reset"}``

For repeatable native starts, pass a list of 16 finite angles in radians
as ``initial_theta`` and set ``noise_amplitude`` to zero. Without initial
angles, ``init`` chooses a random phase for each layer. A ``run`` takes
1 to 100,000 steps. A final partial batch still produces a snapshot.

For classic ``step`` requests, read ``upde_snapshot`` followed by
``audio_mapping``. Read the extra topology reply only when requested.
For ``run``, read snapshots until ``run_complete``. The final frame
contains ``audio_mapping``. A compiled programme sends
``compiled_snapshot`` in place of ``upde_snapshot``. If any operation
returns ``error``, handle ``msg`` before waiting for more frames.

Classic snapshots carry the angle vector in ``data.theta``, the order
parameter in ``data.r_global``, the elapsed seconds in ``data.t`` and
the cumulative step count in ``data.step_count``. A command that needs
a solver before it exists returns ``error`` with ``msg`` equal to
``not initialized``. Unknown commands also return ``error``.

Example Session
^^^^^^^^^^^^^^^

.. code-block:: text

   >>> {"action": "init", "dt": 0.01}
   <<< {"type": "initialized"}
   >>> {"action": "run", "n_steps": 200, "emit_every": 50}
   <<< {"type": "upde_snapshot", "data": {"theta": [...], "r_global": 0.42, "step_count": 50, "t": 0.5}}
   <<< {"type": "upde_snapshot", "data": {"theta": [...], "r_global": 0.61, "step_count": 100, "t": 1.0}}
   <<< {"type": "upde_snapshot", "data": {"theta": [...], "r_global": 0.78, "step_count": 150, "t": 1.5}}
   <<< {"type": "upde_snapshot", "data": {"theta": [...], "r_global": 0.89, "step_count": 200, "t": 2.0}}
   <<< {"type": "run_complete", "total_steps": 200, "audio_mapping": {...}}

Source Files
------------

.. list-table::
   :header-rows: 1

   * - Component
     - Location
   * - REST routes
     - ``src/fluctara/api/v1/scpn.py``
   * - WebSocket handler
     - ``src/fluctara/ws/scpn.py``
   * - SCPN bridge (Python)
     - ``src/fluctara/scpn/bridge.py``
   * - Ground-truth knowledge store (Python)
     - ``src/fluctara/scpn/knowledge.py``
   * - Stuart-Landau v2 compiler (Python)
     - ``src/fluctara/scpn/kuramoto_v2_compiler.py``
   * - Stuart-Landau v2 engine (Rust)
     - ``fluctara-rs/crates/fluctara-physics/src/kuramoto_v2.rs``
   * - UPDE integrator (Rust)
     - ``fluctara-rs/crates/fluctara-physics/src/upde.rs``
   * - Stochastic SCPN (Rust)
     - ``fluctara-rs/crates/fluctara-sc/src/{bipolar.rs,kuramoto.rs}`` (bipolar
       streams represent the closed interval ``[-1.0, 1.0]``; zero xorshift64
       seeds and non-finite ``phases``/``omegas``/``dt``/couplings are refused
       before mutating state; ``|K_ij| > 1.0`` couplings rescale explicitly by
       ``max |K_ij|`` with ``last_coupling_scale`` reported, and decoded
       coupling noise scales proportionally with ``coupling_scale``)
   * - SEC functional (Rust)
     - ``fluctara-rs/crates/fluctara-physics/src/sec_functional.rs``

Stuart-Landau Multi-Organ Engine (``CompiledKuramotoV2``)
---------------------------------------------------------

``CompiledKuramotoV2`` (``fluctara.compiled-kuramoto-stuart-landau`` v2.0.0,
schema ``fluctara.compiled-kuramoto-program.v2``) runs complex Stuart-Landau
oscillators :math:`z_i = x_i + \mathrm{i} y_i` (Landau 1944; Stuart 1960;
Kuramoto 1984) with stable limit-cycle radius :math:`\sqrt{\mu_i}`,
Lawson integrating-factor stochastic Heun integration (Lawson 1967),
:math:`n:m` frustrated harmonic phase coupling (Sakaguchi & Kuramoto 1986;
Tass et al. 1998), RSA phase-to-frequency modulation (Lehrer & Gevirtz 2014),
PAC phase-to-amplitude modulation, observable per-node guard counters
(``radius_clamp_counts``, ``nonfinite_reset_counts``), and dual fast
(``<= 1.0 s``) / decimated slow (``<= 20.0 s``, bounded to
:math:`\le 2\pi \cdot 0.05` rad/slow step, worst-case chord error
:math:`\le 1.23\%`) delay rings while preserving ``CompiledKuramotoV1``
bit-exact. ``KuramotoV2Compiler`` compiles the 20-node four-organ connectome
adding Gastric ICC (``0.05 Hz``, Rebollo et al. 2018), Pupil/LC-NE arousal
(illustrative default ``0.15 Hz``), Carotid baroreceptor afferent
(``0.10 Hz``), and Cortical Slow Oscillation (``0.85 Hz``, Steriade et al.
1993) with illustrative slow autonomic delay defaults (``4.5 s``, ``10.0 s``,
``1.5 s``). Pure-Rust ``libm``, ``Pcg64Mcg`` (O'Neill 2014), and Marsaglia
polar draws (Marsaglia & Bray 1964) guarantee bit-identical IEEE-754 state
trajectories across native Rust, PyO3 (``RustCompiledKuramotoV2``), and
WebAssembly (``WasmCompiledKuramotoV2``). Outputs are computational oscillator
hypotheses, not biological measurements or clinical claims.

Ground-Truth Knowledge Store
----------------------------

``GET /api/v1/scpn/knowledge/search?query=<text>`` queries the in-memory
``KnowledgeStore`` (``src/fluctara/scpn/knowledge.py``, mirroring Rust
``InMemoryKnowledge``) using case-insensitive whitespace-token matching across
stored fact keys while preserving stored display casing (``<key> is <value>``
joined by ``"; "``, or ``null`` when the query is blank or unmatched).
``POST /api/v1/scpn/knowledge/sync`` loads UTF-8 parameter records from
``parameter_catalogue.json`` and returns the loaded parameter count. Fact keys
and values must be non-blank strings free of ASCII control characters; blank
catalogue names fall back to their parameter IDs, and values without a
description omit empty parentheses.
