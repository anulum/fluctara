.. _ssgf--spectral-sampling-gradient-field:

SSGF — Spectral Sampling Gradient Field
=======================================

SSGF is an experimental compiled 16-layer numerical model linking fast
phase updates to slower coupling topology updates. Its observables and
audio intent are simulation results; they do not establish consciousness
detection, neural entrainment, a clinical benefit or a physical change
to the listener.

The kernel lives in ``fluctara-rs/crates/fluctara-ssgf/src/``; Python
wraps the real ``RustSSGFEngine``. Without that extension, execution is
unavailable. There is no Python SSGF substitute behind these transports.

Native computation
------------------

``NodeSpace`` holds phase, latent coupling, matrix and spectral state.
Fixed-size state and scratch arrays are allocated at initialisation;
gradients, returned logs and the native retained log still allocate
during execution.

The default decoder is named ``gram_softplus``: each latent pair
coefficient maps to ``softplus(z_ij)``, mirrored across the weight
matrix, with a zero diagonal. It does not compute ``softplus(z z^T)``.
The native crate also exposes an RBF pair-distance decoder; the current
Python initialisation does not select it.

The micro engine advances phases using baseline coupling, decoded
geometry, optional PGBO coupling, field pressure and seeded noise. It
wraps phases into ``[0, 2 pi)``. The transport permits 1–100 native
micro iterations per outer cycle, with 10 as the default; it does not
change the native update formula.

``SpectralBridge`` computes the normalised Laplacian
``I - D^(-1/2) W D^(-1/2)`` and Jacobi eigenpairs. ``fiedler_value``
reads the second ordered eigenvalue. The native field named
``spectral_gap`` is the ratio of the second to the third ordered
eigenvalue, or zero when the third is too small; it is not a ratio to
the largest eigenvalue.

The eight weighted cost terms are ``c_micro = 1 - R``, Fiedler-vector
symbolic alignment (``c7_symbolic``), layer-eight phase deviation
(``c8_phase``), layer-nine connectivity/probe error (``c9_memory``),
protected-boundary coupling (``c10_boundary``), graph regularisation
(``r_graph``), TCBO deficit (``c4_tcbo``) and PGBO tensor norm
(``c_pgbo``). ``u_total`` is their weighted sum. The native log keeps
the full breakdown; the transport retains its existing
``c_micro``/``u_total`` projection.

Each outer cycle decodes and verifies weights, computes PGBO when
enabled, runs micro updates, computes and verifies spectral values,
reads the external TCBO observable, evaluates costs, updates latent
coordinates, applies L16 model closure and adapts PGBO scaling before
appending its log. PGBO is the Phase–Geometry Bridge Operator. The
geometry endpoints do not supply an EEG observer; TCBO retains the
native external-input/default behaviour.

Parameters and work limits
--------------------------

================ ======= ==============================
Parameter        Default Accepted transport range
================ ======= ==============================
``n``            16      Integer 16 only
``lr_z``         0.01    Finite number, 0–1 inclusive
``n_micro``      10      Integer 1–100
``noise_amp``    0.02    Finite number, 0–1 inclusive
``pgbo_enabled`` true    Boolean
``seed``         42      Integer 0–18446744073709551615
``n_outer``      1       Integer 1–100 per request
================ ======= ==============================

WebSocket JSON types are strict: booleans do not stand for counts and
numeric strings do not stand for numbers. REST retains query parameters
and documented FastAPI parsing. A geometry session permits **200
cumulative outer cycles**; a request exceeding the remaining allowance
is refused in full before any steps run. The cap bounds the native
retained log as well as per-call work. The native configuration's
``max_outer_steps`` value alone does not enforce this transport limit.
Reinitialising or resetting releases the old geometry.

REST ownership and lifetime
---------------------------

``POST /api/v1/ssgf/init`` initialises the authenticated caller's
geometry from query parameters and returns
``{"status":"initialized","has_rust":true}``. ``POST /step?n_outer=5``
returns ``logs`` and ``audio_mapping`` from the same atomic advancement.
``GET /state`` returns ``r_global`` and ``step_count``; ``GET /audio``
returns the mapping below. ``POST /reset`` returns
``{"status":"reset"}`` and forgets only that account. Reads and steps
lazily initialise a default geometry after reset or before explicit
initialisation.

The existing account container holds at most 1024 accounts, evicts the
least recently used beyond that count, and expires entries after more
than 1800 idle seconds when the container is next accessed. Each
geometry serialises its operations. Reset/reinit detaches an older
in-flight operation; its response may finish, but it cannot put the
detached geometry back into the account container. State is transient
and process-local. Restart loses it; multiple workers need sticky
routing for session continuity. There is no geometry database migration.

WebSocket and legacy panel
--------------------------

The authenticated app's Geometry lab exposes both independent native lifetimes,
complete controls, observed history and private JSON downloads. See
:doc:`../userguide/ssgf-workspace`. Durable preferences never serialise native
geometry or emit mapped audio.

``/ws/ssgf`` owns an independent geometry per authenticated connection,
including multiple connections belonging to one account. It does not
share REST state. ``init``, ``step``, ``audio`` and ``reset`` retain
their existing success frame shapes; see `WebSocket actions and
examples <../api/websockets.md#wsssgf>`__. ``step`` and ``audio``
require initialisation. Reset, disconnect and reconnect leave no
initialised connection geometry. Access expiry is checked at upgrade;
the existing account epoch guard also checks input/output after an
identity change.

The legacy SSGF panel binds all four controls in external JavaScript
under the existing CSP, shows pending/error/session status, limits nodes
to 16 and clears metrics/audio after reset or reconnect. Its dashboard
remains a separate REST consumer. The ``/api/v3/ssgf`` compatibility
shim remains mounted independently; it is not the compiled kernel
described here.

Query validation gives documented framework 422 responses. Authored
cumulative work refusals use stable code/message; an absent extension
gives REST 503 or a WebSocket ``native_unavailable`` error. Invalid
socket commands give a fixed ``invalid_request`` frame and preserve
valid geometry. Unexpected exceptions are handled generically by the
HTTP/WebSocket framework; exception text is not put into the socket
protocol. Invalid initialisation never replaces prior state.

Audio intent and units
----------------------

The actual mapping has seventeen fields. ``beat_hz`` is
``0.5 + 39.5 * abs(cos(theta[1]))``; ``pulse_hz`` is
``1 + 19 * abs(cos(theta[3]))``. ``spatial_angle_deg`` converts wrapped
``theta[6]`` from radians to degrees. These values are not derived from
a Fiedler eigenvector. ``brainwave_band`` labels the simulated
beat-frequency range, not a measured EEG state. ``r_global``,
``entrainment_intensity``, ``fiedler_stability``, ``spectral_gap``,
``geometry_density``, ``tcbo_p_h1``, ``pgbo_u_norm`` and ``pgbo_h_frob``
are dimensionless model observables. ``l16_gate_open``, ``l16_refusal``,
``tcbo_gate_open`` and ``high_coherence_mode`` are model flags.
``coherence_boost_factor`` is 1.75 only when the TCBO flag is open and
coherence exceeds 0.95, otherwise 1.0. The transport returns the native
values without conversion or a physical-effect assertion.

Local runtime comparison, 2 October 2026
----------------------------------------

These are observed wall times on a shared Samsung workstation with
Python 3.12.14 and the real compiled extension. The pre-change Python
wrapper is read from commit
``50822e7c901268ad5be8e2c4d0945d605a5f3555``; the current wrapper adds
parameter validation, a session budget and synchronisation while
preserving native computation. They are interleaved with direct
``RustSSGFEngine`` calls, rotating call order, with ten discarded warmup
samples for each case. Seed and configuration remain at the defaults.
Step cases use a fresh engine outside the timed region; audio reads an
engine that has completed five steps.

The committed harness is ``benchmarks/benchmark_ssgf.py``. The observed
Python receipt is ``benchmarks/results/ssgf_runtime.json``; raw native
control estimates are in ``benchmarks/results/ssgf_native_control.json``.
Reproduce the Python comparison from the repository root:

.. code:: bash

   .venv/bin/python benchmarks/benchmark_ssgf.py \
     --baseline-revision 50822e7c901268ad5be8e2c4d0945d605a5f3555 \
     --output benchmarks/results/ssgf_runtime.json

.. list-table:: Observed wrapper and native medians
   :header-rows: 1

   * - Python entry point
     - Samples
     - Before median, us
     - Current median, us
     - Direct native median, us
   * - Initialise
     - 250
     - 61.42
     - 64.79
     - 60.74
   * - One outer step
     - 120
     - 82.81
     - 84.72
     - 74.66
   * - Five outer steps
     - 120
     - 415.37
     - 424.29
     - 427.32
   * - One hundred outer steps
     - 40
     - 10275.35
     - 9881.85
     - 9815.29
   * - Audio mapping
     - 500
     - 2.85
     - 3.81
     - 2.80
   * - Five steps plus audio
     - 120
     - 407.94
     - 430.51
     - 397.04

The last row compares the previous separate ``step``/``audio_mapping``
calls with the current atomic ``advance``. Returned allocations are
included. The measured audio-read overhead is about 0.96 us; these
measurements do not include ASGI, network transport or browser rendering
and do not establish a service capacity or latency guarantee. No
confidence interval was estimated for these Python samples.

The unchanged Rust crate was also run twice with its actual Criterion
engine benchmarks, two Cargo build workers, one Rayon thread, ten
samples, a 0.2-second warmup and 0.3-second measurement target. Both
runs use the same native source; the differences below are control
variation on a shared machine.

============================== ============== ===============
Native Criterion case          First mean, us Second mean, us
============================== ============== ===============
``engine_init_16``             77.61          79.95
``engine_outer_step``          102.48         97.29
``engine_outer_step_analytic`` 93.25          104.94
``engine_5_outer_steps``       453.99         438.92
``engine_audio_mapping``       0.285          0.336
============================== ============== ===============

The existing native step benchmarks advance one engine across iterations
and retain its logs; they do not represent fixed-size fresh sessions or
impose the Python transport's cumulative cap. Reproduce the Rust
comparison from ``fluctara-rs/``:

.. code:: bash

   CARGO_BUILD_JOBS=2 RAYON_NUM_THREADS=1 cargo bench -p fluctara-ssgf --locked \
     --bench ssgf_bench -- engine_ --warm-up-time 0.2 --measurement-time 0.3 \
     --sample-size 10 --save-baseline ssgf-runtime-before-limited-20261002
   CARGO_BUILD_JOBS=2 RAYON_NUM_THREADS=1 cargo bench -p fluctara-ssgf --locked \
     --bench ssgf_bench -- engine_ --warm-up-time 0.2 --measurement-time 0.3 \
     --sample-size 10 --baseline ssgf-runtime-before-limited-20261002

Sources
-------

+-----------------------------+---------------------------------------+
| Component                   | Source                                |
+=============================+=======================================+
| Native orchestration/audio  | ``fluctara-rs                         |
|                             | /crates/fluctara-ssgf/src/engine.rs`` |
+-----------------------------+---------------------------------------+
| Decoder                     | ``fluctara-rs/                        |
|                             | crates/fluctara-ssgf/src/decoder.rs`` |
+-----------------------------+---------------------------------------+
| Micro update                | ``fluctara-r                          |
|                             | s/crates/fluctara-ssgf/src/micro.rs`` |
+-----------------------------+---------------------------------------+
| Spectral bridge             | ``fluctara-rs/c                       |
|                             | rates/fluctara-ssgf/src/spectral.rs`` |
+-----------------------------+---------------------------------------+
| Costs                       | ``fluctara-r                          |
|                             | s/crates/fluctara-ssgf/src/costs.rs`` |
+-----------------------------+---------------------------------------+
| PyO3 export                 | ``fluctara-rs/crates/fluc             |
|                             | tara-python/src/bindings/physics.rs`` |
+-----------------------------+---------------------------------------+
| Typed parameters/projection | ``                                    |
|                             | src/fluctara/scpn/ssgf_contract.py``, |
|                             | ``ssgf_types.py``                     |
+-----------------------------+---------------------------------------+
| REST/socket                 | ``src/fluctara/api/v1/ssgf.py``,      |
|                             | ``src/fluctara/ws/ssgf.py``           |
+-----------------------------+---------------------------------------+

To rebuild the extension locally:
``maturin develop --release -m fluctara-rs/crates/fluctara-python/Cargo.toml``.
Stop new geometry work before restarting or rolling back the complete
application revision; existing transient sessions are lost. Do not mix
old and new workers when maintaining one session.
