<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Rust unsafe code policy
-->

# Security (2026-12-21 — Rust unsafe code policy)

- Every Rust library now forbids unsafe code except the C ABI crate, where
  Clippy refuses an unsafe block without a SAFETY comment and an unsafe
  function without a Safety section. Allocation-counting tests that need
  unsafe code follow the same rule.
