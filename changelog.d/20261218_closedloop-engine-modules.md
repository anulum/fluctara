<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The closed-loop engine's trust gate, RR baseline and slow-wave state get their own modules
-->

# Changed (2026-12-18 — the closed-loop engine's trust gate, RR baseline and slow-wave state get their own modules)

- Inside the Rust closed-loop engine, four parts move into modules of their own: the trust
  gate, the adaptive RR baseline, the slow-wave sleep stimulation state and the default
  oscillator programme. Behaviour does not change.
- The shipped WebAssembly engines are rebuilt from the reorganised sources with the recorded
  toolchain: the worklet engine is 118,490 bytes, still under its 120,000-byte budget. A
  clean rebuild reproduces both byte for byte.
