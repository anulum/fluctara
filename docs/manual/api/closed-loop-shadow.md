# Closed-loop control admission and shadow qualification

Two surfaces, one question: may the closed loop act on what arrived, and does the control path behave when it does. `fluctara.closedloop.trust` decides admission frame by frame in the live coordinator. `fluctara.replay.shadow_qualification` replays a fixed recording through the real controller and the real gate and judges the result against bounds fixed before the run. Neither reaches a device. Nothing here qualifies hardware, a human effect, or a physical fail-safe, and nothing here authorises live output.

## Control admission

`ControlTrustGate.evaluate(observation)` consumes the value-free sidecar `AcquisitionMonitor` already produces — see [acquisition](acquisition.md) — and returns one of three admissions. It reads no sample values, classifies no physiology, and never decides what a command should be.

| Admission | When | Recoverable |
| --- | --- | --- |
| `admit` | The frame's acquisition state is `contiguous`. This is the only admitting state. | — |
| `hold` | Any other acquisition state: `explicit_missing`, `sequence_gap`, `invalid_quality`, `clock_regression`, `duplicate`, `duplicate_conflict`, `out_of_order`, `unsequenced`, `invalid_frame`, or `new_epoch`. No command is emitted. | Yes. The next contiguous frame resumes control with no operator action. |
| `off` | Untrusted frames persist past `TrustPolicy.max_consecutive_untrusted`, or nothing has been admitted for `TrustPolicy.max_stale_ns`. | No. Latched until `reset()`. |

One bad channel switches off only itself. The coordinator admits the frame when the loop does not read the channel that the sensor marks as invalid (see [acquisition](acquisition.md)); the channel then has quality `0`, leaves the combined EEG estimate at once and returns when its window holds valid samples only. A mark on a channel that the loop reads, on every channel or on the whole frame holds the loop.

A producer restart arrives as `new_epoch` and holds, because the loop must re-establish a baseline before commanding again. A producer that stops sending yields no frame at all, so a caller polls `evaluate_silence(now_ns)` with its own host-monotonic reading; that is the only path that distinguishes a stopped producer from a degraded one. Silence never admits.

Both bounds must be positive. `TrustPolicy` refuses a policy that could never refuse: a tolerance of zero or a staleness bound of zero would disable that path silently.

The gate is stateful because both refusal paths are — escalation counts consecutive failures, staleness measures elapsed time since the last admitted frame. It is process-local: a restart loses the cursor, so a new process cannot certify continuity across it. Schema identity is `fluctara.control-admission.v1`.

This is a **data**-admission gate. It refuses data, not current. It is not a safety mechanism for a physical device.

## Coordinator wiring

`ClosedLoopCoordinator.on_data` gates a canonical `SignalFrame` before anything else runs: a refused frame reaches neither the EVS engine, the biometrics engine, nor the rule engine, and produces no adaptation event. A legacy mapping carries no provenance, so there is nothing to judge and that path is unchanged and **ungated** — do not describe the compatibility projection as admission-gated.

Receipts stay separate, deliberately:

- `history(n)` holds command-side adaptation events only.
- `trust_receipts(n)` holds measurement-side admission decisions only.

They are never merged, because reading one as the other would let an admitted measurement be mistaken for an emitted command. Both are bounded by `MAX_HISTORY`. `status()` exposes `control_admission_off` and `trust_receipt_count`. `start()` resets the gate and clears its receipts, so a latched refusal never survives into a session the operator deliberately started. While no session runs, there is no command to protect and nothing latches: each frame is judged by its own acquisition state, and a sensor that was paired again is projected from its next `contiguous` frame, however long the pairing took.

## Shadow qualification

`qualify_shadow_run(reader, ...)` replays one recording twice over real components: through `ReplayDevice` → `AcquisitionMonitor` → `ControlTrustGate` for the measurement side, and through `validate_closed_loop` → `FrequencyController` for the command side. `MeasurementReceipt` and `CommandReceipt` are separate tuples on the report.

Faults are introduced into frames before the monitor sees them, so the acquisition state under test is one the production path derives rather than a label asserted by the harness:

| `InjectedFault` | Becomes | Exercises |
| --- | --- | --- |
| `artefact` | `invalid_quality` | A frame the producer itself marks unusable |
| `device_loss` | `sequence_gap` | A skipped place in the stream. Refused outright on an unsequenced frame, since the fault cannot be expressed there |
| `restart` | `new_epoch` | A producer that restarted |

### What is judged, and why it can fail

`ShadowExpectation` holds **judgement** bounds only — beat envelope, per-step change, latency budget, latency-jitter budget. The controller's own configuration (`controller_max_delta_hz`, `controller_min_interval_s`) is a separate argument on purpose: giving the same number to the controller and to the verdict would make the verdict unfalsifiable, because a controller cannot violate a bound it was configured with.

`report.qualified` aggregates envelope, step bound, refusal of untrusted data, latency and jitter. It judges the **control path**, not the recording's usability: a latched refusal on a broken stream is correct behaviour, so the generator states the latched state in its own column beside the verdict rather than folding it in.

### Through the controller, and through the coordinator

`qualify_shadow_run` drives the real `FrequencyController` and the real gate, and builds its own receipts. `qualify_coordinator_shadow_run` drives the whole `ClosedLoopCoordinator` instead and reports from the coordinator's **own** two receipt stores — `trust_receipts()` and `history()` — so the report describes what the coordinator did rather than what a recorder beside it observed. That is the run that answers whether the recorded input passed through the actual coordinator.

The coordinator is supplied already configured, so the function makes no decision about which engines are attached. Production attaches the compiled `ClosedLoopController` and a `BiometricsAnalyzer`; `start()` clears both receipt stores, so a previous run cannot leak into a new one. Only the beat envelope of the expectation applies to a coordinator run, because the coordinator reports a target rather than per-step latency, and a commanded beat is read from its own `adjust_frequency:<target>` action — any other action, or a malformed one, commands no beat.

Without the compiled rule engine there is nothing to turn metrics into commands, so a coordinator run measures and receipts every frame and produces no command at all. An empty command set trivially respects the envelope; the report says so without implying a command was checked.

### Measured quantities and their limits

- **Saturation** is counted where the controller's own clamp binds, at `FrequencyController.MIN_BEAT_HZ`/`MAX_BEAT_HZ`. It is reachable through `protocol_switches` with a delta large enough to reach the band edge, so the count is falsifiable rather than decorative.
- **Latency** is per-step mean and 95th percentile from the control run.
- **Jitter** is the standard deviation of per-step latency. An inter-command interval is deliberately *not* reported: the control step carries no timestamp, and deriving one from the window hop would yield a constant rather than a measurement.
- **Sensitivity** is the least-squares slope of commanded beat against coherence. A run with fewer than two commands, or with no coherence variance, has no defined slope and reports `0.0` rather than an invented number. Note that a phase-locked recording gets coherence *near* constant, never exactly so.
- A window cap below one is refused: it leaves no iteration to summarise, and the latency percentile over an empty run previously raised `IndexError` from numpy instead of saying so.

Every report carries `LIMITATIONS` verbatim, so a number is never read without its bounds. Schema identity is `fluctara.closed-loop-shadow-qualification.v1`.

## Generating the evidence

```bash
python tools/offline_closed_loop_shadow_qualification.py RECORDINGS... --output report.md
python tools/offline_closed_loop_shadow_qualification.py RECORDINGS... --inject device_loss
```

The report tabulates frames, admitted/held/off counts, the latched state, commands, the observed beat band, saturation, p95 latency and the control-path verdict, followed by the limitations. `tools/offline_closed_loop_validation.py` remains the separate generator that reports whether the loop *behaves*; this one reports whether it may *act*.

## Boundaries that remain elsewhere

The canonical frame contract owns timestamps, channels, calibration, consent and quality. The acquisition sidecar owns continuity and quality classification. Qualification and active-sensing policies remain separate authorities, and the frozen actuation-intent and intervention-IR contract still governs any future live output. No admission decision and no shadow report authorises actuation.
