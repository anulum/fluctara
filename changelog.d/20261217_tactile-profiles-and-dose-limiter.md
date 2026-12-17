<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Tactile transducer profiles and the sample-accurate vibration-dose limiter
-->

# Added (2026-12-17 — tactile transducer profiles and the vibration-dose limiter)

- `fluctara-audio` gains `tactile_profiles`: primary-source calibration profiles for 17
  vibroacoustic transducers. They cover Woojer, SUBPAC, Dayton Audio, Clark Synthesis,
  ButtKicker, Sensiks, Razer and a generic bounded profile, plus Shokz air+bone phase routing.
- The profiles shape tactile output inside `[25, 80] Hz` and at or below `-12 dBFS`, ahead of
  a single physiological-safety scale point. Unpublished vendor figures stay explicitly
  `Unknown`.
- ISO 2631-1 (`W_k`, `W_d`) and ISO 5349-1 (`W_h`) vibration-dose tracking with a monotonic
  cosine taper. An uncalibrated transducer's dose carries a digital-proxy authority label.
- `fluctara.contracts.actuation` and the Python bindings expose the profiles, the shaper and the
  weighting.
- The worklet engine (`fluctara_worklet_wasm_bg.wasm`) gains a sample-accurate dose limiter
  (`tactile_dose_*`, 11 tests). It counts each sample with the level, the safety scale and the
  ceiling applied, then scales the sample by the taper. The taper never rises and reaches exact
  silence at the exposure limit value. Counting before the taper bounds the delivered dose from
  above, and counting stops once output is silent.
- The worklet binary stays under its `120,000`-byte budget (`118,443` bytes, no JavaScript
  imports).
- Both WebAssembly binaries were rebuilt with the recorded recipe on Rust 1.100.1. The
  provenance record matches the app's copy, and `wasm_provenance.py rebuild` reproduces every
  artefact byte for byte.
