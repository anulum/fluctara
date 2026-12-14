<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Session persistence and recording contracts
-->

# Fixed (2026-12-13 — Session persistence and recording contracts)

- Typed `/api/v1/sessions` request models now enforce strict JSON types and
  reject blank `protocol_id` or `phase_name` strings, unknown `evs_grade`
  values outside `A`, `B`, `C`, `D`, and `F`, out-of-range `0–100` EVS scores,
  negative durations or telemetry readings, out-of-range `0–1` intensity
  values, and empty recording batches with HTTP 422.
- Updated both `/api/v1/sessions` API guides to list all four recording
  endpoints, use the `0–100` EVS scale in `UpdateSessionRequest`, and document
  `RecordingBatchRequest` and the validation contract.
