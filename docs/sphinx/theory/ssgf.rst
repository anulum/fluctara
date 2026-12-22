.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — SSGF native computation and transport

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

For unchecked Rust call-site shapes, model units, update staging and compile-time
documentation enforcement, see :doc:`../architecture/ssgf-contracts`.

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

C9 derivative
~~~~~~~~~~~~~

The default C9 objective is ``(sum_j W[8,j] / n - 1)^2``, weighted by
``cost_weights.c9``; it is zero when the ninth node is absent. It reads one
matrix row. Its matrix derivative contributes only to that row; the Gram
and RBF decoders then combine the two independent matrix partials for each
symmetric edge. Adding the row derivative again to its transpose would
count C9 twice. The optional explicit-probe loss in ``cost_c9_memory`` is a
separate public operation; the engine uses the default row objective.

The default analytic mode differentiates C9, C10 and the Frobenius term
through the decoder. Eigenpair-dependent terms retain their existing
stop-gradient approximation; analytic mode is not the exact derivative of
the complete eigensolver-dependent objective. The correction preserves
cost weights and learning rates, but changes subsequent latent updates and
native trajectories. Saved controls remain compatible; numerical replay
requires the same kernel.

The native RBF Jacobian uses the decoder's actual ``sigma^2``, including
positive bandwidths below ``1e-6``; it does not silently replace that square
with ``1e-12``. Native callers must provide a positive finite bandwidth with
a finite nonzero square and reciprocal. Regression checks shrink coordinates
and bandwidth together and compare dimensionless scaled derivatives. Python
still exposes the Gram decoder, so its transport parameters are unchanged.

The public Rust regressions compare components with central differences of
the actual cost, cover both decoders at 8, 9 and 16 nodes, and exercise
repeated outer steps through both gradient modes. Run from ``fluctara-rs/``:

.. code-block:: bash

   cargo test --locked -p fluctara-ssgf --test c9_gradient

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
their existing success frame shapes; see :ref:`WebSocket actions and
examples <ssgf-websocket>`. ``step`` and ``audio``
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

V3 compatibility preview
------------------------

Use ``/api/v3/ssgf`` for a deterministic preview. Each account has its own
state in the current process. Restarting clears that state. The preview
derives phases and costs from the seed, step count, node count and switches.
It accepts decoder and optimiser settings for compatibility only. Use V1
for compiled geometry.

Send JSON to ``POST /init`` to reset. Supply ``seed`` as an integer from 0
through 18446744073709551615 and ``N`` from 2 to 64. The decoder name must
contain 1 to 64 characters after trimming. Use ``POST /step`` with an integer
``n_steps`` from 1 to 1000. An empty object selects defaults. Unknown fields,
quoted numbers and incorrect JSON types return 422 and leave the previous
snapshot intact. Read it with ``GET /state`` and ``GET /costs``.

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

Local runtime comparison, 3 October 2026
----------------------------------------

These are local wall-time observations from 3 October on a shared Samsung
workstation, Python 3.12.14 and the corrected compiled native kernel. The
recorded Python wrapper comes from commit
50822e7c901268ad5be8e2c4d0945d605a5f3555. It is compared with the current
bridge and direct RustSSGFEngine calls. All three use the same updated kernel;
the recorded wrapper does not preserve the old native mathematics. Calls
rotate in order, discard ten warmup samples and include returned allocations.
Default seed and configuration are retained. Step samples construct fresh
engines outside the timed region; audio reads an engine that has completed
five steps.

The committed harness is benchmarks/benchmark_ssgf.py; source/artifact hashes
and observed results are in benchmarks/results/ssgf_runtime.json and
benchmarks/results/ssgf_native_control.json. Reproduce the Python comparison
from the repository root:

.. code:: bash

   .venv/bin/python -m benchmarks.benchmark_ssgf \
     --baseline-revision 50822e7c901268ad5be8e2c4d0945d605a5f3555 \
     --output benchmarks/results/ssgf_runtime.json

.. list-table:: Observed wrapper and native medians
   :header-rows: 1

   * - Python entry point
     - Samples
     - Recorded wrapper median, us
     - Current bridge median, us
     - Direct native median, us
   * - Initialise
     - 250
     - 103.21
     - 113.71
     - 99.79
   * - One outer step
     - 120
     - 128.13
     - 137.89
     - 124.53
   * - Five outer steps
     - 120
     - 653.24
     - 683.54
     - 639.24
   * - One hundred outer steps
     - 40
     - 15559.97
     - 14609.90
     - 14622.26
   * - Audio mapping
     - 500
     - 3.41
     - 4.87
     - 3.23
   * - Five steps plus audio
     - 120
     - 664.23
     - 699.96
     - 645.12

The paired step/audio case compares the recorded separate calls with the
current atomic advance. These Python observations predate the uncertainty
that the benchmark now records, and exclude ASGI, networking and rendering. They do not establish
service capacity or latency guarantees.

The native comparison measures the old kernel at 3317169 and the corrected
kernel, with the same nonconstant decoded RBF fixture in both runs. It covers
both analytic gradients, finite differences and all seven engine/deadline
cases. Each run uses an optimised offline locked build, one Cargo worker and
Rayon thread, CPU 11, nice 19, ten Criterion samples, a 0.1-second warmup and
0.1-second measurement target. Criterion can extend the target for slow cases;
mean confidence intervals and sample hashes are retained in the native JSON.

.. list-table:: Observed native kernel comparison
   :header-rows: 1

   * - Native Criterion case
     - Old kernel mean, us
     - Corrected mean, us
     - Observed mean change
   * - ``DEADLINE_outer_step_analytic_warmed``
     - 92.681
     - 94.151
     - +1.59%
   * - ``DEADLINE_outer_step_warmed``
     - 96.134
     - 94.016
     - -2.20%
   * - ``engine_5_outer_steps``
     - 537.285
     - 573.965
     - +6.83%
   * - ``engine_audio_mapping``
     - 0.377
     - 0.394
     - +4.35%
   * - ``engine_init_16``
     - 104.214
     - 91.706
     - -12.00%
   * - ``engine_outer_step``
     - 75.091
     - 87.087
     - +15.98%
   * - ``engine_outer_step_analytic``
     - 79.108
     - 103.328
     - +30.62%
   * - ``gradient_analytic_gram_120dim``
     - 1.682
     - 1.689
     - +0.41%
   * - ``gradient_analytic_rbf_128dim``
     - 4.006
     - 1.800
     - -55.07%
   * - ``gradient_fd_120dim``
     - 14832.390
     - 17351.427
     - +16.98%

Observed changes are mixed: even the finite-difference control increases by
16.98%, and the analytic outer-step mean increases by 30.62%. The shared host
and changing engine trajectories prevent a causal speed or regression claim.
The existing native engine benchmarks advance one engine across samples and
retain its logs; they are not fixed-size fresh sessions and do not enforce
the Python session cap. Labels beginning DEADLINE do not establish a service
deadline.

Run the corrected native cases from fluctara-rs/ with the command below.
To repeat the historical comparison, retain the old kernel at the recorded
parent and the same updated benchmark fixture; use the Criterion
save-baseline/baseline options with that pair. Running the corrected kernel
twice would only measure control variation.

.. code:: bash

   CARGO_BUILD_JOBS=1 RAYON_NUM_THREADS=1 taskset -c 11 nice -n 19 \
     cargo bench --offline --locked -p fluctara-ssgf --bench ssgf_bench -- \
     "(gradient_|engine_|DEADLINE_)" --warm-up-time 0.1 --measurement-time 0.1 \
     --sample-size 10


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

For an offline build, set ORT_LIB_PATH to an existing ONNX Runtime library
directory before invoking the builder. Verify that the resulting module imports
and exposes RustSSGFEngine before restarting the application.

To rebuild the extension locally:
``maturin develop --release -m fluctara-rs/crates/fluctara-python/Cargo.toml``.
Stop new geometry work before restarting or rolling back the complete
application revision; existing transient sessions are lost. Do not mix
old and new workers when maintaining one session.
