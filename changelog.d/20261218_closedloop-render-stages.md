<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The closed-loop engine renders each quantum in named stages
-->

# Changed (2026-12-18 — the closed-loop engine renders each quantum in named stages)

- The Rust closed-loop engine's render step is divided into one method per stage: the sensor
  readout, the route refusal, one renderer per mode, the phase advance, the oscillator twin
  and the safety scale. The rendered audio and telemetry are unchanged bit for bit.
- The shipped WebAssembly engines are rebuilt from these sources: the worklet engine is
  118,523 bytes, under its 120,000-byte budget. The worklet quantum benchmarks are re-measured
  as base/head pairs in the closed-loop benchmark page.
