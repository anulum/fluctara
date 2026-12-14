<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Dependency and toolchain refresh
-->

# Changed (2026-12-13 — dependency and toolchain refresh)

- Every hash-locked Python profile is regenerated at the newest releases older
  than one day: 33 packages move, among them FastAPI 0.168.0, cryptography
  51.0.1, SQLAlchemy 2.1.10, uvicorn 0.56.0 and the OpenTelemetry 1.46 line.
  The exact pins move to mypy 2.4.1, maturin 1.16.0, ruff 0.17.7, Playwright
  1.66.0, Hypothesis 6.173.2, mutmut 3.10.0, pip 26.3.1 and reuse 6.3.0.
- The Rust lock takes 46 compatible crate updates, and the shipped WebAssembly
  engine and the per-crate SBOMs are rebuilt from it with cargo-cyclonedx
  0.5.10.
- CI installs uv 0.13.15 through setup-uv 10.4.2, and cargo-audit 0.23.0; the
  CodeQL and Rust toolchain actions move to their current revisions.
- The wasm-bindgen family stays at 0.2.129 and the Stripe SDK used for type
  checking at 15.6.1.
