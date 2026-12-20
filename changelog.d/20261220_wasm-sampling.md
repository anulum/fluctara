<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — WebAssembly engine refresh
-->

# Changed (2026-12-20 — deterministic browser sampling)

- Rebuilt the browser and audio worklet WebAssembly modules with the shared
  random number generator. The JavaScript bindings, TypeScript declarations
  and exported interfaces are unchanged. The worklet now uses 118,926 bytes.
