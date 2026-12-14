<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Software safety chaos harness changelog fragment
-->

# Added (2026-12-13 — Software safety chaos harness and replay timing qualification drills)

- Added `tools/hil_metrology/chaos_harness.py` executing six real-surface software fault-injection drills (BrainFlow synthetic disconnect, in-process LSL stall loss, `SharedArrayBuffer` lock-free ring overflow into the AudioWorklet WebAssembly engine, audio output route hot-swap refusal across Bluetooth A2DP and unmeasured sinks, physiological safety supervisor immediate `0 ms` optical cutoff with `3.0 s` grounding ramp and verified SHA-256 flight chain, and replay `TimingQualificationReport` timing all five software stages with observed host monotonic ticks and live fault-detection receipts) and emitting SHA-256-digested `fluctara.safety-chaos-report.v1` evidence bundles.
- Added integration tests in `tests/integration/test_safety_chaos_harness.py`, aligned `docs/manual/api/timing_qualification.md` and `docs/sphinx/api/timing_qualification.rst`, and documented the software chaos boundary alongside physical instrumentation separation.
