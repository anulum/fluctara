<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Encrypted Edge Runtime Store
-->

# Fixed (2026-12-13 — Encrypted edge runtime store custody)

- Hardened `EdgeRuntimeStore` constructor and query contracts: `runtime_id` now validates against the closed `Identifier` grammar (`1–128` lowercase ASCII characters), `max_pending_events` and `pending_events(..., limit)` reject boolean arguments, `redact_with_deletion_receipt()` validates a 64-character lowercase SHA-256 `receipt_sha256` digest, and constructor validation executes before directory creation or SQLite file initialisation.
- Hardened `EdgeRuntimeStore.verify_integrity()` and record decryption to authenticate every stored package row with its monotonic `1..N` predecessor chain and metadata bindings, enforce contiguous `1..N` event sequence integrity and valid header/state flags, reject unacknowledged deletion tombstones and non-bytes ciphertext envelopes with `EdgeStoreError`, complete docstrings and full statement/branch coverage across `fluctara.edge_runtime.store` and its unit suite, and update the manual and Sphinx edge runtime guides in parity.
