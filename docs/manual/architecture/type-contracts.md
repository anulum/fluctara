<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Native interchange type contracts
-->

# Native interchange type contracts

`fluctara-types` defines the native records shared by compilers, acquisition,
delivery and evidence consumers. Its Rustdoc documents public fields, enum
values, methods, units and validation limits. The crate enforces
`deny(missing_docs)`, including public enum members and fields.

Build the local reference from the backend checkout:

```sh
cd fluctara-rs
cargo doc -p fluctara-types --no-deps
cargo test -p fluctara-types
cargo test --doc -p fluctara-types
```

Open `target/doc/fluctara_types/index.html`. Generating a reference does not
publish it. See the [native documentation contract](native-documentation.md)
for custody and the [Rust workspace](rust-crates.md) for crate relationships.

## Choose the record by its responsibility

| Module | Responsibility and boundary |
|---|---|
| `config` | Legacy text-engine hot-path settings; parsing and validation are separate. |
| `error` | Common text-engine failures and `FluctaraResult`; the timeout payload is milliseconds. |
| `score` | Legacy coherence and streaming records; constructors clamp scores, direct records do not. |
| `time` | Explicit clock domains, epochs, roles, origins, uncertainty and transformation provenance. |
| `frame` | Signal, event and feature envelopes with bounded payloads, missingness and extensions. |
| `actuation` | Requested intent and deterministic intervention IR; routes, TTLs, limits and coupling remain explicit. |
| `capability` | Declared device snapshots and deterministic requirement negotiation; no device I/O. |
| `qualification` | Exact-target claim and evidence snapshots; structural validation does not confer qualification. |
| `delivery` | Declared, observed and unavailable checkpoint evidence; no physical-delivery inference from parsing. |
| `active_sensing` | Composition of emission plans, admission results and acquisition/delivery references. |
| `conformance` | Simulated adapter replay expectations and receipts; replay authority cannot become hardware qualification. |
| `device_bench` | Bench session captures, evaluated records and unit inventory; verdicts are derived, synthetic captures never pass, and a record is evidence for a claim rather than a qualification. |
| `edge_sync` | Documented platform constraints and deterministic replay; provider access and current platform behaviour require separate evidence. |
| `edge_runtime` | Package-update and disclosure envelopes; clients resolve policy, consent, attestation and cryptographic trust. |
| `protocol_package` | Content-addressed packages, bounded adaptation inputs and migration; compilation and execution are separate. |
| `programme_passport` | Candidate build identities, exact output metadata and public projections; build evidence grants no publication or safety approval. |

`lib` declares these modules and reexports the legacy text-engine types.

## Deserialize, validate, then resolve external authority

Serde reconstructs records. A successful JSON parse does not call `validate`.
The concrete validator checks its documented subset of invariants and returns
the module's error type on failure. Some nested snapshots and result containers
have no standalone validator. Read their field contracts and the enclosing
validator before trusting a record.

```rust
use fluctara_types::FluctaraConfig;

let json = serde_json::to_string(&FluctaraConfig::default())?;
let config = FluctaraConfig::from_json(&json)?;
config.validate()?;
```

The configuration validator checks thresholds, the weight sum, selected window
sizes, the trend comparison and the deadline. It does not check every numeric
field for finiteness or range. The native method documentation identifies those
limits. `CoherenceScore::new` clamps numeric components but preserves the
caller-supplied `approved` flag. Direct construction and deserialization do not
apply that clamp. A halted `StreamSession::output` also requires a halt index
within the token vector; otherwise it panics.

References to devices, profiles, licences, consent, measurements, source bytes
and evidence are resolved by their governing consumers. Signature metadata may
bind a declared digest without verifying signature bytes or key trust. A
qualification status or gate `Pass` label is a recorded assertion whose external
evidence still needs verification.

## Preserve time and layout

Keep raw ticks with their `domain_id`, `epoch_id`, role, origin and uncertainty.
Call `TimePoint::validate_shape` to check record shape, then
`TimePoint::validate` with the resolved `ClockDomain` to check domain
compatibility. A synthetic timestamp cannot become measured device time.
Epoch changes classify as resets; declared counter wraps are distinct.

`TickPeriod` represents `numerator_ns / denominator` nanoseconds per tick.
Its conversion uses checked integer multiplication and truncates fractional
nanoseconds toward zero. `ClockCorrection::corrected_elapsed_ns` computes
`source_ns + source_ns * drift_ppb / 1_000_000_000`; it does not add the anchor
offset or validate the fit. UTC instants use signed Unix nanoseconds without
local daylight-saving labels.

Signal payload length must equal `sample_count * channels.len()`. For
`SampleMajor`, a producer stores each sample's channels together; for
`ChannelMajor`, it stores each channel's samples together. Validation checks
shape, finite values, unique indices and missing-span bounds. It does not
reorder the payload or verify a measure's physical meaning. Unit labels remain
explicit; matching strings are not a UCUM dimensional analysis.

## Keep digest conventions distinct

| Family | Digest convention |
|---|---|
| Active sensing, evidence graph, conformance, device-bench and edge-sync helpers | `sha256:` prefix followed by lowercase hexadecimal. |
| Protocol-package, programme-passport and edge-runtime envelopes | Lowercase hexadecimal without a prefix. |
| Conformance and edge-sync receipt helpers | Hash the record with its receipt digest replaced by the zero digest. |
| Device-bench captures, records and inventory entries | Hash the record with its own digest replaced by the zero digest; a record's detached signature is excluded. |
| Programme-passport helpers | Omit the documented schema/digest/signature wrapper keys before hashing. |
| Edge-runtime envelopes | Omit the envelope's own digest field before hashing. |

Object keys are canonicalized while array order is retained. Identifier lists
requiring ascending uniqueness must already be ordered; validators do not sort
or repair them. Digest helpers are not universally validating helpers:
`active_sensing_digest`, package digest helpers, receipt digest helpers and
`project_public_passport` do not validate their input automatically. Follow
each function's native contract rather than assuming one rule for every family.

Package v0 migration validates and preserves the body, computes the v1 digest
and leaves the package unsigned. Rollback validates v1 and projects its unsigned
legacy body. Neither operation compiles or executes an intervention.

## Retain explicit absence and compatibility

`None`, empty collections and `Unavailable` have field-specific meanings.
Delivery evidence marked unavailable requires a reason and forbids observed
quantities. A missing graph object omits its digest; a withdrawn object retains
one. Unknown clock mappings retain maximal uncertainty rather than an invented
offset. Public passport projection omits internal-evidence assets and sets a
build-facts-only authority boundary.

Frame and actuation extension maps retain bounded unknown JSON fields. Other
records using `deny_unknown_fields` reject unknown keys; do not assume every
schema has the same extension policy. Preserve wire discriminators, units,
source time and provenance during adaptation.

Native tests use retained cross-runtime wire fixtures. Python mirrors cover the
versioned contract families; TypeScript validates actuation and consumes
scientific-time and delivery API records. Native examples exercise parsing, validation, unit conversion,
round trips, package migration and passport projection through public APIs.
These checks establish software compatibility within their tested contracts;
device, clinical, efficacy and provider qualifications remain separate.
