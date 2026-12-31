<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Verified ONNX model loading
-->

# Fixed (2026-12-31 — Verified ONNX model loading)

- Both `GenerativeEngine` and `ArcaneSapienceEngine` now load ONNX models
  exclusively through `fluctara_onnx::load_verified_session`, verifying
  bounded file size, constant-time SHA-256 digest, and protobuf wire structure
  in memory before constructing a single-threaded session.
- Added `FLUCTARA_GENERATIVE_MODEL_SHA256` and `FLUCTARA_ARCANE_MODEL_SHA256`
  server settings; missing or mismatched digests fail closed without loading
  weights.
- Workspace Clippy policy now denies `SessionBuilder::commit_from_file`.
