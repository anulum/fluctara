<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The Rust public API comparison checks every library crate
-->

# Fixed (2026-12-18 — the Rust public API comparison checks every library crate)

- The CI step that compares the public Rust APIs with their Git base checked
  nothing. `cargo semver-checks --workspace` skips every crate with
  `publish = false`, and every crate in the workspace is unpublished, so the
  step cloned the base and exited 0 without a single check. The new
  `tools/check_rust_semver.py` names each library crate explicitly. It reads
  the library crates of both revisions from `cargo metadata`, the base's from
  its own copy of the workspace taken from Git, so a member anywhere counts
  and a binary-only package counts on neither side. It fails unless the
  report shows every named crate checked, when the comparison fails, when
  nothing is left to compare, and when a library crate present at the base
  has gone. A crate added since the base is listed and not compared.
- The gate now fails on real breaks. Run against 2026-12-04, it reports 19
  crates checked, the new worklet crate listed, and several breaking
  changes, among them a removed function and enum variants added. Those
  changes landed while the step was empty. Against the main commit of
  2026-12-18 it checks 20 of 20 crates and passes. A deliberate breaking change
  to a crate's public API now needs a new version of that crate.
