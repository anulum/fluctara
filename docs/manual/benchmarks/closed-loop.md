# Closed-Loop Control Performance

Every call in this crate sits on a per-update path, so each is measured on both of the branches it can take. Figures are Criterion medians with 95% confidence intervals, measured on an 11th Gen Intel Core i5-11600K @ 3.90 GHz, rustc 1.98.1, release profile with LTO.

## Per-update cost

| Operation                                | Median  | 95% CI       |
|------------------------------------------|---------|--------------|
| `PidController::update`, output in range | 4.61 ns | 4.56–4.67 ns |
| `PidController::update`, output clamped  | 4.42 ns | 4.38–4.47 ns |
| `BiometricToAudioMapper::map`            | 1.95 ns | 1.92–1.99 ns |
| `SessionStateMachine::tick`              | 2.25 ns | 2.23–2.28 ns |
| Rule evaluation, no rule fires           | 10.4 ns | 10.2–10.6 ns |
| Rule evaluation, every rule fires        | 103 ns  | 98.4–108 ns  |

A full closed-loop update — PID, mapping, rule evaluation and state advance — costs about **19 ns** while the rules are quiet and about **112 ns** on an update where they all fire. At a 50 Hz control rate that is roughly one part in a million of the available time; the loop is not a performance constraint.

Rule evaluation is the only call whose two branches differ materially: firing costs about ten times a quiet pass, because outcomes are collected into a vector while an empty result allocates nothing. Clamping the PID output is, if anything, marginally cheaper than not clamping.

## Real-time AudioWorklet quantum cost (`ClosedLoopAudioEngine`)

`ClosedLoopAudioEngine::render_quantum` synthesises a 128-frame stereo audio quantum (`2,666.7 µs` real-time budget at `48 kHz`) while co-evolving the internal 4-node conduction-delayed `CompiledKuramotoV1` oscillator twin (`dt = 1 ms`) and evaluating `ClosedLoopTrustGate` plus `40 ms` / Bluetooth `A2DP` route admission. Figures below were measured with Criterion (`rustc 1.98.1`, release LTO) on a shared non-isolated dual Intel Xeon E5-2640 @ 2.50 GHz server (`loadavg` recorded in the session evidence; non-isolated smoke/parity context):

| 128-frame `48 kHz` quantum (`2,666.7 µs` budget) | Native Criterion Median | 95% CI           | V8 WASM Worklet Median | Budget share (native / WASM) |
|--------------------------------------------------|-------------------------|------------------|------------------------|------------------------------|
| `SwsPlas` (`0.85 Hz` SO + pink-noise burst)      | `10.67 µs`              | `10.65–10.69 µs` | `28.50 µs`             | `0.40 %` / `1.07 %`          |
| `RsaBaroreflex` (`0.1 Hz` tonal + pink bed)      | `24.75 µs`              | `24.71–24.79 µs` | `42.79 µs`             | `0.93 %` / `1.60 %`          |
| `ThetaGammaPac` (`6→40 Hz` dichotic PAC)         | `39.12 µs`              | `39.05–39.20 µs` | `65.22 µs`             | `1.47 %` / `2.45 %`          |

In the V8 WebAssembly `AudioWorkletGlobalScope` SPSC `SharedArrayBuffer` harness (`fluctara-app/benchmarks/closedloop-worklet.mjs`, Node `v24.22.3`, non-isolated dual Xeon E5-2640 @ 2.50 GHz), measured packet-enqueue-to-quantum actuation latency on the `48 kHz` hardware sample clock is `2.667 ms` (`128 / 48,000 s`, below the `5 ms` ceiling).

## Scope and limits

These measure the controller's own arithmetic. They do not measure sensor acquisition, transport, or audio rendering, and — as the crate's documentation states — a controller state or mapped audio parameter is an algorithmic result, not a physiological safety determination.

The firing benchmark builds a fresh evaluator per iteration outside the timed closure. The shipped rules carry 30- to 60-second cooldowns, so reusing one evaluator would fire on the first iteration and then measure the cooldown path for every remaining one, under a name that says firing.
