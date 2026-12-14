.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Timing Truth Qualification Documentation

End-to-End Timing Truth Qualification
=====================================

Timing qualification records what was observed between sensor capture and the
delivery receipt for one exact hardware, firmware, operating-system,
application, protocol, actuator, and instrument setup. It does not infer a
physical effect from software timing and does not create a clinical claim.

Complete Timing Path
--------------------

Every report accounts for the same ordered boundaries:

* sensor-to-frame capture;
* clock correction;
* controller execution;
* protocol compilation;
* scheduler dispatch;
* actuator delivery;
* physical output; and
* delivery receipt.

Each trace-stage interval declares its timestamp authority as ``measured``,
``inferred``, or ``unavailable``. Inferred intervals require corrected-estimate
time points and an explicit correction reference. Available intervals cannot
cross clock domains or epochs. Each interval declares an exact rational
tick-period conversion; analysis rounds fractional nanoseconds conservatively
up instead of silently treating device ticks as nanoseconds. Missing intervals
remain visible in the stage census and loss fraction.

Evidence Phases
---------------

``replay`` can exercise the software path through scheduler dispatch, but it
cannot qualify actuator, physical-output, or receipt timing. ``loopback`` adds
actuator-path authority but still cannot establish physical-output timing.
Only ``instrumented`` evidence can cover the complete path. Even then, a
positive registry artifact requires every interval to be directly measured;
inferred or unavailable intervals produce an inconclusive artifact.

These phase boundaries are structural. Supplying plausible synthetic values
for a later boundary does not promote replay or loopback authority.

Prespecified Error Budget
-------------------------

The request binds one exact setup to an immutable base measure-qualification
revision and declares per-stage limits for latency, interval uncertainty,
absolute clock drift, stalls, buffering, loss, and minimum observations. It
also declares conservative total latency and uncertainty limits.

Analysis derives maximum and nearest-rank p95 latency, maximum uncertainty,
drift, stalls, buffering, missing observations, and detected or undetected
faults. The conservative total is the sum of the stage maxima; it is not an
optimistic pairing of unrelated trace percentiles. Results distinguish
``within_budget``, ``exceeds_budget``, and ``insufficient_evidence``.

Failure Injection
-----------------

A complete campaign covers drift, stall, loss, buffering, and clock-reset
injections. Magnitude and unit are explicit because those faults do not share a
physical dimension. Every detected injection carries a receipt reference. Any
undetected injection fails closed; an incomplete fault roster keeps the total
result inconclusive. This proves detection behaviour only for the declared
setup and campaign.

Registry Composition and Custody
--------------------------------

``append_timing_report`` checks the report's exact revision number and digest
against the current measure-qualification revision, then retains the report as
verification evidence. The adapter never promotes a verification stage by
itself. Review and stage-transition policy remain the responsibility of the
independent V3 qualification pipeline.

Raw traces remain in owner- or partner-controlled storage. The registry stores
the report digest, budget digest, analysis and environment digests, dataset and
manifest digests, custody terms, expiry, limitations, and objective timing
metrics. Negative and inconclusive results are retained rather than discarded.
Timing-path reliability and uncertainty do not satisfy the V3 verification
template's separate measurement-accuracy responsibility, so this evidence
cannot pass that stage on its own.

``schemas/fluctara.timing-qualification.v1.schema.json`` is the Draft 2020-12
partner schema for canonical reports. Cross-record authority, digest, census,
and phase rules are additionally enforced by the Python contracts and
deterministic analyzer.

User-Attested Acoustic Loopback Upper Bounds
--------------------------------------------

``build_loopback_upper_bound_report`` (and the byte-identical Rust/WASM
``fluctara_signal::build_loopback_timing_report_json``) constructs a canonical
``fluctara.timing-qualification.v1`` report in ``EvidencePhase.LOOPBACK`` with
budget ``loopback-round-trip-upper-bound.v1`` (``maximum_latency_ns = 39_999_999``,
``maximum_uncertainty_ns = 5_000_000``). Only ``TimingStage.ACTUATOR`` records
directly measured round-trip intervals when peak-to-sidelobe SNR is ``>= 18.0 dB``;
upstream stages and downstream physical delivery stages remain explicitly
``UNAVAILABLE``, so ``total.state`` never promotes a loopback report to
``within_budget``.

Software Safety Chaos Harness
-----------------------------

``tools/hil_metrology/chaos_harness.py`` executes six deterministic software
fault-injection drills against the live local runtime stack without test doubles:

* BrainFlow synthetic stream disconnect and staleness ``OFF`` latch via
  ``BrainFlowAdapter``, ``AcquisitionMonitor``, and ``ControlTrustGate``;
* in-process ``pylsl`` outlet stall loss (``STREAM_LOST_STALLED``) and
  ``ControlTrustGate`` ``OFF`` latch via ``LslAdapter``;
* real 64-slot ``SharedArrayBuffer`` SPSC lock-free ring overflow into the
  compiled ``fluctara_worklet_wasm_bg.wasm`` AudioWorklet engine alongside
  Python ``ControlTrustGate``, verifying silent latched ``Off`` output without
  auto-restart until explicit atomic trust reset;
* mid-session audio output route hot-swap across calibrated wired, Bluetooth
  A2DP, and unmeasured sinks through ``fluctara_worklet_wasm_bg.wasm``,
  ``build_loopback_upper_bound_report``, and ``CalibrationPassportService``;
* physiological safety supervisor sustained rail fault, immediate ``0 ms``
  optical cutoff, monotonic ``3.0 s`` audio and haptic grounding ramp,
  clock-regression refusal, latched idle non-auto-restart, confirmed resume,
  and ``verify_flight_record_bundle`` SHA-256 chain validation; and
* end-to-end replay ``TimingQualificationReport`` generation timing all five
  production software stages (``sensor_to_frame``, ``clock_correction``,
  ``controller``, ``protocol_compile``, and ``scheduler``) with observed host
  monotonic clock ticks and live fault-detection receipts while keeping
  actuator, physical-output, and delivery-receipt boundaries explicitly
  ``unavailable``.

Physical hardware-in-the-loop bench loopback and acoustic or optical metrology
require dedicated physical instrumentation and remain strictly separated from
software replay evidence.

Current Hardware Boundary
-------------------------

The repository includes representative replay/failure evidence and executable
contracts. No loopback or instrumented hardware pass is claimed until the
owner supplies an exact setup, clock references, loopback path, output
instrument, and retained trace custody. A local software test cannot satisfy
that hardware gate.

Python API
----------

.. automodule:: fluctara.contracts.timing_qualification
   :members:

.. automodule:: fluctara.timing.analysis
   :members:

.. automodule:: fluctara.timing.registry
   :members:
