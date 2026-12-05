<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Committed device bench evidence
-->

# Device bench evidence

This directory holds the committed evidence behind the device qualification
ladder. `fluctara device-bench ladder` reads it by default, and the ladder is
derived from these files alone; no rung is ever set by hand.

## Layout

One JSON file per sealed contract from `schemas/fluctara.device-bench.v1.schema.json`:

- **Unit inventory entries** (`fluctara.device-unit-inventory.v1`): one per physical unit received for the bench, written by `fluctara device-bench inventory`. Name them `inventory-<device>-<entry>.json`.
- **Bench records** (`fluctara.device-bench-record.v1`): one per evaluated live session, written by `fluctara device-bench evaluate`. Name them `record-<device>-<transport>-<record>.json`.

## Rules

- **No raw captures. Digests and records only.** A session capture holds raw signal data. It stays in the operator's private custody, and only the record citing its digest is committed. The loader refuses a capture placed here.
- **Unit serials appear only as digests.** `--unit-serial` is hashed before anything is written, so the raw serial never reaches this directory.
- **Every file is re-validated on load, seal included.** A hand-edited file fails to load.
- **Synthetic records cannot be published.** A record from BrainFlow's synthetic board, or from any synthetic fixture, is refused, and so is a record whose unit has no inventory entry here.
- **No on-body evidence.** On-body evidence is reserved until the owner decides custody and retention of on-body raw captures.

`operations/evidence/claims/` beside this directory holds the public scientific-claim source records. It is a separate contract with its own projection tool, and neither tool reads the other's directory.
