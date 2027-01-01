Closed-Loop Coordinator
=======================

**Module:** ``src/fluctara/api/v1/closedloop.py``
**WebSocket:** ``src/fluctara/ws/closedloop.py``
**Prefix:** ``/api/v1/closedloop``

The closed-loop coordinator orchestrates real-time feedback between
biometric signal processing and entrainment parameter adaptation. It
wraps the Rust-backed ``ClosedLoopController`` and manages the control
loop lifecycle: start, monitor, and stop. Adaptation events — parameter
changes triggered by incoming biometrics — are recorded in an event
history for post-session analysis.

Each account has its own coordinator; the REST routes, the WebSocket and that
account's session orchestrator drive the same loop. Withdrawing
``PUR-BIOMETRIC`` stops and drops the account's coordinator with its ingested
frames and adaptation history; the REST routes and the WebSocket look the
coordinator up for every request and message, so a socket opened before the
withdrawal continues from a new, stopped loop.

Stopping a loop preserves its adaptation history. Withdrawing biometric
consent also clears the account’s history, buffered samples and last
command acknowledgement. A retained coordinator returns to its configured
base frequency. Other accounts and the demo loop keep their own state.

Other workers discard stale adjustments when they next read the shared
state. If a worker missed multiple session transitions, it discards its
local adjustments because a withdrawal may have occurred between sessions.
A restart loads history from the shared store. Direct callers must
configure fresh processing engines after withdrawal.

If a database restore removes an active account’s loop, a late stop leaves
the record absent. The original coordinator discards local adjustments and
starts its next session above the last command generation it observed. This
protection depends on the live coordinator. After a restore, close old
connections before routing commands to a replacement worker.

The coordinator weights available EVS scores by usable channel count.
A headset still warming up contributes no score. Unplugging a headset
removes it from the pool. Restarting clears the used primary scorer’s
samples and baseline while preserving a newly attached calibration.
Supply a fresh scorer on restart if the old one lacks ``reset()``.

A proposed change can appear in shared history before the worker applies
it. If a restore rolls the running session back to an earlier revision
during that interval, the worker cancels the change and stops the session.
Start a new session to resume. Replies for the stopped generation are
rejected.

The coordinator retains the 200 most recent adaptations in chronological
order. A stop preserves them. When binding a used coordinator to a new
account or store, attach fresh processing engines after binding. Only the
destination account’s stored history is available. Python callers can edit
returned events without changing the retained records.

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
     - ``/start``
     - —
     - Start the closed-loop coordinator. Initializes the Rust
       ``ClosedLoopController`` via PyO3, configures it, and begins the
       feedback loop. Returns HTTP 503 if the Rust engine is
       unavailable.
   * - POST
     - ``/stop``
     - —
     - Stop the closed-loop coordinator and freeze the control loop.
   * - GET
     - ``/status``
     - —
     - Return the coordinator's current status: running state, attached
       engine flags, adaptation count, current target beat frequency, and
       frequency adjustment count.
   * - GET
     - ``/history``
     - —
     - Return recent adaptation events. Accepts optional ``n`` query
       parameter (1–200, default 20) to limit the number of events returned.

WebSocket
---------

**Path:** ``/ws/closedloop``

The WebSocket interface mirrors the REST endpoints but enables
persistent, bidirectional communication for continuous closed-loop
operation. The client sends JSON messages with an ``action`` field and
receives JSON responses with a ``type`` field.

Online Artifact Conditioning
----------------------------

Callers may opt in to attaching a real-time multi-channel artifact pipeline
(``fluctara_signal::ArtifactPipeline``, ``fluctara_closedloop::ClosedLoopArtifactGate``,
PyO3 ``fluctara_engine.RustArtifactPipeline``, a ``(sample_rate_hz) -> pipeline`` factory
callable, or WebAssembly ``WasmArtifactPipeline``)
via ``ClosedLoopCoordinator.attach_artifact_pipeline`` (honoured by both
``ClosedLoopCoordinator.on_data`` and ``SessionOrchestrator``; live device adapters
do not attach a pipeline or emit ``imu_channels`` by default yet). Each EEG stream
follows its own declared ``sample_rate`` via ``RustArtifactPipeline.sibling(sample_rate_hz)``
or the attached factory (bounded per-stream LRU cache ``MAX_EEG_RING_STREAMS``, cleared on
``start()``, stream unplug, and biometric erasure); unusable rates, rates outside
``100–4,000 Hz``, fixed-rate pipelines without ``sibling()``, and rate or stream mismatches
against an ASR-calibrated ``>= 8``-channel pipeline fail closed as ``error_veto`` while
preserving cardiac RR intervals. Blocks run causally
through an adaptive 50/60 Hz (+ sub-Nyquist harmonics) notch bank (``Q = 35`` DF2T
biquads, ``< 0.05 rad`` worst-case ``1–35 Hz`` skew, ``>= 0.5 s`` ring-accumulated
symmetric Goertzel auto-lock across ``25``-sample and larger packets), a causally
DC-blocked (``0.05 Hz``) gravity-normalised dimensionless constant-trace IMU-referenced
RLS/NLMS motion canceller (``1–6`` axes, ``>= 10 dB`` on ``0.02 g`` and ``>= 19 dB`` on
``0.05–0.50 g`` over ``0.3–1.5 Hz`` in ``g`` or ``m/s²``) with motionless stillness output gate,
bounded-memory Online Artifact
Subspace Reconstruction (ASR, default ``k = 20.0`` SD, strictly active when
``n_channels >= 8`` and calibrated on a mains-notched clean resting baseline; ``< 8``
channels refuse ASR and stay in deterministic ``channel_micro_veto_fallback`` mode),
and per-channel amplitude, excess-kurtosis, and ``32–44 Hz / 2–24 Hz`` EMG power-ratio
micro-veto. Vetoed blocks and non-finite refusals preserve cardiac RR intervals,
propagate ``RealtimeQualityFlag::Invalid`` to ``ClosedLoopAudioEngine``, and hold EEG,
EVS, and rule adaptation (exposed via ``last_artifact_report``). Outputs are
signal-conditioning estimates and artefact flags, not clinical EEG interpretations.

Frequency Adaptation
--------------------

Rule-engine outcomes that target ``param_index = 0`` are applied through
``FrequencyController`` rather than an inline clamp in the coordinator. The
shared controller clamps every requested delta to the supported 0.5–40 Hz beat
band, records the accepted adjustment, and resets to the configured base
frequency when a new closed-loop session starts. REST status exposes both
``target_frequency`` and ``frequency_adjustment_count`` so API and WebSocket
clients can confirm that closed-loop frequency adaptation is active. Once
``ControlTrustGate`` latches ``OFF`` (persistent stream discontinuity, lock-free
ring overflow reported via ``report_ring_overflow``, or staleness), commands are
held until an explicit reset. In the browser ``AudioWorklet`` closed-loop engine
(``fluctara-closedloop`` / ``fluctara-wasm``), Tier-1 cortical phase-locking
modes (``SWS PLAS``, ``Theta-Gamma PAC``) fail closed with
``RouteRefusalCode::RouteLatencyUnmeasured`` (``route_latency_unmeasured``, code
``4``) whenever audio output latency is not positively measured by the host and
no calibrated ``< 40 ms`` acoustic loopback receipt is supplied (since
2026-11-25), while ``0.1 Hz`` RSA baroreflex pacing remains admissible. Any
positive overflow delta in the SPSC ``SharedArrayBuffer`` ring counter
(``header[2]``) latches ``ClosedLoopTrustGate`` to ``Off`` and emits a
``trust_fault`` (``ring_overflow``) notice until an explicit operator trust
reset; a zero-delta report carries no frame and delegates to silence staleness
enforcement (never admitting on its own). Both the Rust and Python trust-gate
twins are verified against ``tests/fixtures/closedloop_trust_vectors.json``.
Closed-loop rhythm coupling resolves its Kuramoto oscillator indices from the
loaded program's declared ``node_roles`` metadata (``OscillatorRole``:
``slow_oscillation``, ``theta``, ``gamma``, ``respiratory``, emitted on
compiled 16-node connectomes by ``KuramotoProtocolCompiler`` and validated for
uniqueness in both Rust and ``ReferenceCompiledKuramotoV1``) rather than fixed
array positions: ``Theta-Gamma PAC`` binds to the ``theta`` node and ``0.1 Hz``
RSA binds to the ``respiratory`` node. Requesting a mode whose role is absent
in the loaded network is refused with a caller-safe error
(``ClosedLoopEngineError::MissingOscillatorRole`` / ``mode_refused``) and held
silent at render time (``RouteRefusalCode::MissingOscillatorRole``, code
``5``). Cardiac IBI coupling in RSA mode measures deviations against a per-slot
artefact-gated RR interval baseline (5-beat median warm-up, ±25% successive
beat-to-beat missed-peak/ectopic gating against the preceding normal RR
interval per Malik et al. 1996 / Clifford 2002 / Lipponen & Tarvainen 2019 with
5-beat sustained-shift re-seeding, keeping the 60-beat moving mean strictly as
the deviation reference so large-amplitude ±35% RSA passes unclipped) rather
than a fixed 1000 ms constant. Narrowband cortical slots (``SWS PLAS``,
``Theta-Gamma PAC``) also support causal State-Space Phase Estimator (``SSPE``)
harmonic-oscillator Kalman forecasting (``fluctara_signal::SspePhaseForecaster``,
Matsuda & Komaki 2017 / Wodeyar et al. 2021 *eLife* 10:e68803, Joseph-form
covariance updates with projected-normal circular phase variance
``phase_variance_rad2`` — exact for isotropic Gaussian covariance and a
tangential-projection approximation for anisotropic Kalman posteriors — and
companion causal Burg AR(p) predictor ``fluctara_signal::BurgArPredictor`` with
``|k_m| < 1``). By default (``SspeScaleMode::AdaptiveRms``), incoming samples
are causally normalised by a 2-second running RMS estimate so
``process_noise_var`` (``1e-3``) and ``observation_noise_var`` (``2.0``) act as
dimensionless variance ratios and the ``Hold`` gate is strictly unit-independent
across volt and microvolt streams; callers supplying EM-fitted physical
variances may opt into ``SspeScaleMode::FixedUnits`` (noting calibration is
sensitive to misspecified ``observation_noise_var``). Whenever predicted phase
variance breaches the configured radian-squared ceiling, both Rust
``ClosedLoopTrustGate`` and Python ``ControlTrustGate`` transition to ``Hold``
rather than firing an inaccurate pulse, and the latest slot variance is exposed
via ``sspe_last_variance_rad2``.

Sleep Gate of the Slow-Wave Mode
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``SwsPlas`` renders no cue without a ``SleepCueGate``. A host may configure one;
otherwise the engine attaches the default gate with the first slot ``0`` packet:
``60 s`` of sustained N2/N3 activity before the first cue and a ``30 s`` veto at
each sign of waking. The default gate runs at the rate of the packets
(``64`` to ``2048 Hz``), and a new rate begins the entry again. A pause of
more than ``2 s`` between packets, unplugging slot ``0`` or clearing a latched
trust gate begins it again too. While the gate is shut, the refusal code in the telemetry is
``SleepGateVetoed`` (``6``). These are deterministic checks of a signal, not
clinical sleep staging.

Reproducible WebAssembly Build
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Fluctara ships two WebAssembly binaries compiled from ``fluctara-rs/``:

- ``fluctara_worklet_wasm_bg.wasm`` (``crates/fluctara-worklet-wasm``, strictly
  ``< 120 KB``, zero JavaScript imports): real-time ``AudioWorklet`` closed-loop
  engine (``closedloop_worklet_*`` numeric ABI) and tactile vibration-dose limiter
  (``tactile_dose_*``), compiled with ``opt-level = "z"``, ``panic = "abort"``, and
  ``wasm-opt -Oz``.
- ``fluctara_wasm_bg.wasm`` (``crates/fluctara-wasm``, plus ``fluctara_wasm.js``,
  ``fluctara_wasm.d.ts``, and ``fluctara_wasm_bg.wasm.d.ts``): main-thread
  browser engine for loopback qualification, synthesis, Kuramoto twins, artifact
  conditioning, and partitioned-FFT convolution.

Rebuild both binaries reproducibly (stripping local ``rust-src`` sysroot paths)
from ``fluctara-rs/``, on the toolchain the manifest records (the bytes depend
on the rustc version):

.. code-block:: bash

   export RUSTUP_TOOLCHAIN=1.101.0  # before the remap below reads the sysroot
   export CARGO_PROFILE_RELEASE_OPT_LEVEL=z
   export CARGO_PROFILE_RELEASE_PANIC=abort
   RUSTFLAGS="-Ctarget-feature=-reference-types --remap-path-prefix=$(rustc --print sysroot)/lib/rustlib/src/rust=/rustc/$(rustc -vV | awk '/commit-hash/{print $2}') --remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}/registry/src=/cargo/registry/src" \
     wasm-pack build crates/fluctara-wasm --target web --release
   RUSTFLAGS="-Ctarget-feature=-reference-types --remap-path-prefix=$(rustc --print sysroot)/lib/rustlib/src/rust=/rustc/$(rustc -vV | awk '/commit-hash/{print $2}') --remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}/registry/src=/cargo/registry/src" \
     wasm-pack build crates/fluctara-worklet-wasm --target web --release

Copy the resulting artefacts into ``src/fluctara/static/wasm/`` and the
byte-identical ``fluctara_wasm_bg.wasm`` and ``fluctara_worklet_wasm_bg.wasm``
into ``fluctara-app/public/``.

The shipped binaries are tied to the Rust sources they compile by
``src/fluctara/static/wasm/PROVENANCE.json``: the digest of each artefact, the
toolchain that built them, and a fingerprint of every input of ``fluctara-wasm``
and ``fluctara-worklet-wasm`` (both crates and their non-dev path dependencies,
the workspace manifest, and the ``Cargo.lock`` entries they can reach). After a
rebuild, record it from the repository root, writing the app's copy too:

.. code-block:: bash

   python tools/wasm_provenance.py record --rustc 1.101.0 --wasm-pack 0.15.2 --app ../fluctara-app

``python tools/wasm_provenance.py check`` fails when an artefact differs from its
record, when ``fluctara_worklet_wasm_bg.wasm`` exceeds its ``120,000``-byte
budget, or when any input changed since the binaries were built; it runs in
``tests/unit/test_wasm_provenance.py``. ``python tools/wasm_provenance.py rebuild``
runs the recipe with the recorded toolchain in a fresh target directory and fails
unless every artefact it produces is byte-identical to the shipped one
(``--workdir`` keeps that copy and target off ``TMPDIR``). A manifest that
leaves out any artefact, its inputs or its toolchain is refused rather than
compared partially.

**Client messages:**

.. list-table::
   :header-rows: 1
   :widths: 20 40 40

   * - Action
     - Payload
     - Description
   * - ``start``
     - —
     - Initialize the Rust engine and start the closed-loop
       coordinator.
   * - ``stop``
     - —
     - Stop the closed-loop coordinator.
   * - ``status``
     - —
     - Request current coordinator status.
   * - ``history``
     - ``{"n": 20}``
     - Request the last *n* adaptation events.

**Server responses:**

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Type
     - Description
   * - ``started``
     - Confirms the coordinator has started.
   * - ``stopped``
     - Confirms the coordinator has stopped.
   * - ``status``
     - Contains coordinator status fields (running state, iteration
       count, etc.).
   * - ``history``
     - Contains an ``events`` array of recent adaptation events.
   * - ``error``
     - Contains a ``msg`` field describing the error (e.g. unknown
       action, Rust engine unavailable).

**Example exchange:**

.. code-block:: json

   {"action": "start"}

.. code-block:: json

   {"type": "started"}

.. code-block:: json

   {"action": "status"}

.. code-block:: json

   {"type": "status", "running": true, "iterations": 42, "last_adapt_ts": 1711300000.0}

.. code-block:: json

   {"action": "history", "n": 5}

.. code-block:: json

   {"type": "history", "events": ["..."]}


Native Host Core
----------------

``fluctara-rs/crates/fluctara-host-core`` exposes Fluctara's DSP (``fluctara-dsp-core`` and
``fluctara-audio`` with default optional features disabled), closed-loop
(``fluctara-closedloop``), and signal-conditioning (``fluctara-signal``) engines behind a
stable versioned C99 ABI (``include/fluctara_host.h``, ``FLUCTARA_HOST_ABI_VERSION = 1``,
34 exported ``fluctara_host_*`` symbols guarded by ``catch_unwind`` and runtime
``FluctaraHostAbiInfo`` struct-size checks) alongside UniFFI bindings
(``fluctara-uniffi-bindgen`` generating deterministic Swift, Kotlin, and Python bindings).
``tests/unit/test_host_core_wasm_parity.py`` verifies ``0``-ULP IEEE-754 bit-exact parity
across the compiled C99 binary, live UniFFI bindings, and the shipped
``fluctara_wasm_bg.wasm`` engine on shared fixtures.

Ocular pupillometry and periocular EOG: ``/api/v1/closedloop/ocular``
---------------------------------------------------------------------

**Module:** ``src/fluctara/api/v1/closedloop_ocular.py``
(library package ``fluctara.devices.ocular``)

.. list-table::
   :header-rows: 1
   :widths: 10 34 20 36

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/api/v1/closedloop/ocular/profiles``
     - —
     - Return ocular hardware reference profiles (numerical only; honest
       ``ADAPTER_IMPLEMENTED_UNQUALIFIED`` vs ``NOT_INTEGRATED`` status).
   * - POST
     - ``/api/v1/closedloop/ocular/pupillometry``
     - ``PupillometryRequest``
     - Blink-condition pupil diameter (mm) with short-gap linear interpolation
       and compute bounded ``tonic_pupil_dilation_index`` in ``(0, 1)``
       (luminance-confounded). Requires ``PUR-BIOMETRIC``.
   * - POST
     - ``/api/v1/closedloop/ocular/eog``
     - ``EogRequest``
     - Extract VEOG blink rate, blink-masked (``±200 ms`` default) saccade
       rate, and 1-second ``saccade_active_bin_fraction`` from periocular EOG.
       Requires ``PUR-BIOMETRIC``.

.. automodule:: fluctara.devices.ocular.pupil_lsl
   :members:

.. automodule:: fluctara.devices.ocular.gazepoint_tcp
   :members:

.. automodule:: fluctara.devices.ocular.eog_extractor
   :members:

.. automodule:: fluctara.api.v1.closedloop_ocular
   :members:
