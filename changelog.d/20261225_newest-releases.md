<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Newest releases of libraries and tools
-->

# Changed (2026-12-25 — newest releases of libraries and tools)

- Every Python lock was resolved again without a date limit. The runtime moves
  to FastAPI 0.168.5, Uvicorn 0.58.0, WebAuthn 3.1.0, boto3 1.45.8,
  Prometheus client 0.27.0, OpenTelemetry 1.46.2 and psycopg 3.3.11. The checks
  move to mypy 2.5.0, Ruff 0.17.8, ShellCheck 0.12.0 and PyMarkdown 0.9.43, the
  engine build to maturin 1.17.1.
- Registration with a passkey now offers ES384 before the algorithms offered
  until now. Keys that are already registered stay valid.
- Both Cargo locks moved to the newest compatible crates, and the browser engine
  was built again with wasm-bindgen 0.2.131 and wasm-pack 0.15.2. Both builds
  leave out reference types, so the engine of the audio thread still needs no
  import.
- Semgrep 1.190.0, Kani 0.69.0, Lean 4.37.1, the Codecov action 7.2.0 and three
  rebuilt base images replace their predecessors in the workflows.
- `stripe` stays at 15.6.1 in the typing lock: release 16 removed the parameter
  `payment_method_types` that the checkout call sends.
