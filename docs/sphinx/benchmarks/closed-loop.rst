Closed-Loop Control Performance
================================

Every call in this crate sits on a per-update path, so each is measured on both
of the branches it can take. Figures are Criterion medians with 95% confidence
intervals, measured on an 11th Gen Intel Core i5-11600K @ 3.90 GHz, rustc 1.98.1,
release profile with LTO.

Per-update cost
----------------

.. list-table::
   :header-rows: 1
   :widths: 45 25 30

   * - Operation
     - Median
     - 95% CI
   * - ``PidController::update``, output in range
     - 4.61 ns
     - 4.56–4.67 ns
   * - ``PidController::update``, output clamped
     - 4.42 ns
     - 4.38–4.47 ns
   * - ``BiometricToAudioMapper::map``
     - 1.95 ns
     - 1.92–1.99 ns
   * - ``SessionStateMachine::tick``
     - 2.25 ns
     - 2.23–2.28 ns
   * - Rule evaluation, no rule fires
     - 10.4 ns
     - 10.2–10.6 ns
   * - Rule evaluation, every rule fires
     - 103 ns
     - 98.4–108 ns

A full closed-loop update — PID, mapping, rule evaluation and state advance —
costs about **19 ns** while the rules are quiet and about **112 ns** on an update
where they all fire. At a 50 Hz control rate that is roughly one part in a
million of the available time; the loop is not a performance constraint.

Rule evaluation is the only call whose two branches differ materially: firing
costs about ten times a quiet pass, because outcomes are collected into a vector
while an empty result allocates nothing. Clamping the PID output is, if anything,
marginally cheaper than not clamping.

Real-time AudioWorklet quantum cost (``ClosedLoopAudioEngine``)
---------------------------------------------------------------

``ClosedLoopAudioEngine::render_quantum`` synthesises a 128-frame stereo audio
quantum (``2,666.7 µs`` real-time budget at ``48 kHz``) while co-evolving the
internal 4-node conduction-delayed ``CompiledKuramotoV1`` oscillator twin
(``dt = 1 ms``) and evaluating ``ClosedLoopTrustGate`` (including SPSC ring
overflow latching) plus ``40 ms`` / measured-route / Bluetooth ``A2DP`` route
admission. Figures below report five alternating ``base``/``head`` pairs
measured on 2026-12-18 on one non-isolated workstation (11th Gen Intel Core
i5-11600K @ 3.90 GHz, loadavg ``5.2–8.5``). ``base`` is the engine before its
split by responsibility, ``head`` the split engine with ``render_quantum``
divided by stage. Native Criterion runs with ``rustc 1.100.1``, release LTO.
The V8 WebAssembly ``AudioWorkletGlobalScope`` SPSC ``SharedArrayBuffer``
harness is ``fluctara-app/benchmarks/closedloop-worklet.mjs``, on Node
``v26.15.0``, loading each side's shipped ``fluctara_worklet_wasm_bg.wasm``:

.. list-table::
   :header-rows: 1
   :widths: 30 28 26 16

   * - 128-frame ``48 kHz`` quantum
     - Native Criterion (95% CI, delta)
     - V8 WASM Node ``v26.15.0`` (delta)
     - Budget share
   * - ``SwsPlas`` (``0.85 Hz`` SO + pink-noise burst)
     - ``3.26 µs`` (``3.23–3.31 µs``, ``+0.14 µs``)
     - ``8.60 µs`` (``-0.12 µs`` / ``-1.4 %``)
     - ``0.12 %`` / ``0.32 %``
   * - ``RsaBaroreflex`` (``0.1 Hz`` tonal + pink bed)
     - ``6.28 µs`` (``6.17–6.41 µs``, ``-0.04 µs``)
     - ``13.16 µs`` (``+0.81 µs`` / ``+6.5 %``)
     - ``0.24 %`` / ``0.49 %``
   * - ``ThetaGammaPac`` (``6→40 Hz`` dichotic PAC)
     - ``12.73 µs`` (``12.45–13.07 µs``, ``+0.34 µs``)
     - ``22.40 µs`` (``+1.39 µs`` / ``+6.5 %``)
     - ``0.48 %`` / ``0.84 %``

The paired deltas lie within the spread between pairs on this host: single V8
pairs of the same case differed by up to ``5.8 µs``. Measured
packet-enqueue-to-quantum actuation latency on the ``48 kHz`` hardware sample
clock is ``2.667 ms`` (``128 / 48,000 s``, below the ``5 ms`` ceiling). The PCM
digest of every V8 case is bit-identical between ``base`` and ``head``. Output
stays strictly silent for both Bluetooth ``A2DP`` (code ``1``, ``22.22 µs``,
``+1.37 µs``) and unmeasured-route (``route_latency_unmeasured``, code ``4``,
``21.77 µs``, ``+0.19 µs``) refusals.

Scope and limits
-----------------

These measure the controller's own arithmetic. They do not measure sensor
acquisition, transport, or audio rendering, and — as the crate's documentation
states — a controller state or mapped audio parameter is an algorithmic result,
not a physiological safety determination.

The firing benchmark builds a fresh evaluator per iteration outside the timed
closure. The shipped rules carry 30- to 60-second cooldowns, so reusing one
evaluator would fire on the first iteration and then measure the cooldown path
for every remaining one, under a name that says firing.
