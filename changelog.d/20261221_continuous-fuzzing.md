<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Continuous fuzzing
-->

# Added (2026-12-21 — Continuous fuzzing)

- The weekly defensive tests fuzz the compiled program decoder with
  ClusterFuzzLite for twenty minutes under AddressSanitizer, seeded with the
  existing corpus. The decoder fuzzer's lock file now includes the DSP core
  crate the physics crate depends on, so its locked build works again.
