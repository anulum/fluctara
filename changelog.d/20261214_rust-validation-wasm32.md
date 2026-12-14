<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — WebAssembly target build and unit tests in Rust validation CI
-->

# Added (2026-12-14 — WebAssembly target build and tests in Rust validation CI)

- Added a `wasm32` mode to `tools/run_rust_validation.sh` that runs the `fluctara-wasm` and `fluctara-worklet-wasm` library unit tests, builds both crates for `wasm32-unknown-unknown --release --locked`, checks their WebAssembly v1 binary headers and writes a verified `wasm32-validation.json` summary.
- Enrolled `wasm32` in the `native-checks` matrix of `.github/workflows/rust-validation.yml` with the pinned Rust 1.100.1 `wasm32-unknown-unknown` target, backed by unit tests in `tests/unit/test_run_rust_validation.py`.
