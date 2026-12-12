.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Native interchange type contracts

Native interchange type contracts
=================================

``fluctara-types`` defines native records shared by compilers, acquisition,
delivery and evidence consumers. Rustdoc documents public fields, enum values,
methods, units and validation limits. The crate enforces ``deny(missing_docs)``,
including public enum members and fields.

Build the local reference from the backend checkout:

.. code-block:: sh

   cd fluctara-rs
   cargo doc -p fluctara-types --no-deps
   cargo test -p fluctara-types
   cargo test --doc -p fluctara-types

Open ``target/doc/fluctara_types/index.html``. Generation does not publish the
reference. See :doc:`native-documentation` for custody and :doc:`rust-crates`
for crate relationships.

Choose the record by its responsibility
---------------------------------------

.. list-table:: Module responsibilities
   :header-rows: 1
   :widths: 25 75

   * - Module
     - Responsibility and boundary
   * - ``config``
     - Legacy text-engine settings; parsing and validation are separate.
   * - ``error``
     - Common failures and ``FluctaraResult``; timeout payloads use milliseconds.
   * - ``score``
     - Legacy coherence/streaming records; constructors clamp, direct records do not.
   * - ``time``
     - Explicit domains, epochs, roles, origins, uncertainty and transformation provenance.
   * - ``frame``
     - Signal/event/feature envelopes with bounded payloads, missingness and extensions.
   * - ``actuation``
     - Intent and intervention IR with explicit routes, TTLs, limits and coupling.
   * - ``capability``
     - Declared device snapshots and deterministic requirement negotiation; no device I/O.
   * - ``qualification``
     - Exact-target claim/evidence snapshots; structural validity does not confer qualification.
   * - ``delivery``
     - Declared/observed/unavailable checkpoints; parsing implies no physical delivery.
   * - ``active_sensing``
     - Composition of emission plans, admission and acquisition/delivery references.
   * - ``conformance``
     - Simulated adapter replay; replay cannot become hardware qualification.
   * - ``device_bench``
     - Bench captures, derived records and unit inventory; synthetic captures never pass.
   * - ``edge_sync``
     - Documented platform constraints/replay; provider access and current behaviour need separate evidence.
   * - ``edge_runtime``
     - Update/disclosure envelopes; clients resolve policy, consent, attestation and cryptographic trust.
   * - ``protocol_package``
     - Packages, bounded adaptations and migration; compilation/execution are separate.
   * - ``programme_passport``
     - Candidate builds, output metadata and projections; no publication or safety approval.

``lib`` declares these modules and reexports legacy text-engine types.

Deserialize, validate, then resolve external authority
------------------------------------------------------

Serde reconstructs records without calling ``validate``. Concrete validators
check their documented subset of invariants and return module-specific errors.
Some nested snapshots and result containers have no standalone validator; read
their field contracts and the enclosing validator before trusting the record.

.. code-block:: rust

   use fluctara_types::FluctaraConfig;

   let json = serde_json::to_string(&FluctaraConfig::default())?;
   let config = FluctaraConfig::from_json(&json)?;
   config.validate()?;

Configuration validation checks thresholds, weight sum, selected windows, trend
comparison and deadline, not every numeric field's finiteness/range. Native
method docs state these limits. ``CoherenceScore::new`` clamps numeric components
while preserving caller-supplied ``approved``. Direct construction and
deserialization do not clamp. Halted ``StreamSession::output`` panics if its halt
index exceeds the token vector.

Governing consumers resolve device/profile/licence/consent/source/evidence
references. Signature metadata can bind a digest without verifying signature
bytes or key trust. Qualification status and gate ``Pass`` are recorded
assertions whose external evidence still needs verification.

Preserve time and layout
------------------------

Keep raw ticks with domain, epoch, role, origin and uncertainty. Check
``TimePoint::validate_shape``, then ``TimePoint::validate`` with the resolved
``ClockDomain``. Synthetic time cannot become measured device time. Epoch changes
are resets; declared wraps remain distinct.

``TickPeriod`` uses ``numerator_ns / denominator`` nanoseconds per tick, checked
integer multiplication and truncation toward zero. Elapsed correction computes
``source_ns + source_ns * drift_ppb / 1_000_000_000`` without adding the anchor
offset or validating the fit. UTC instants use signed Unix nanoseconds without
daylight-saving labels.

Signal length equals ``sample_count * channels.len()``. ``SampleMajor`` groups
each sample's channels; ``ChannelMajor`` groups each channel's samples. Validation
checks shape, finiteness, unique indices and missing-span bounds, without
reordering data or verifying physical meaning. Unit-label equality is not UCUM
dimensional analysis.

Keep digest conventions distinct
--------------------------------

.. list-table:: Digest conventions
   :header-rows: 1
   :widths: 45 55

   * - Family
     - Convention
   * - Active sensing, evidence graph, conformance, device-bench, edge-sync helpers
     - ``sha256:`` prefix and lowercase hexadecimal.
   * - Protocol packages, programme passports, edge-runtime envelopes
     - Lowercase hexadecimal without a prefix.
   * - Conformance and edge-sync receipts
     - Replace the receipt digest with the zero digest before hashing.
   * - Device-bench captures, records, inventory entries
     - Replace the record's own digest with the zero digest; exclude a record's detached signature.
   * - Programme-passport helpers
     - Omit documented schema/digest/signature wrapper keys.
   * - Edge-runtime envelopes
     - Omit the envelope's own digest field.

Object keys are canonicalized; array order is retained. Ascending unique lists
must already be ordered. Validators do not repair them. Active-sensing/package
digest helpers, receipt digest helpers and ``project_public_passport`` do not
automatically validate their inputs. Follow each native function contract.

V0 migration validates and preserves the body, computes V1 identity and leaves
the package unsigned. Rollback validates V1 and projects the unsigned legacy
body. Neither operation compiles or executes an intervention.

Retain explicit absence and compatibility
-----------------------------------------

``None``, empty lists and ``Unavailable`` have field-specific meanings.
Unavailable delivery evidence requires a reason and forbids observed quantities.
Missing graph objects omit their digest; withdrawn objects retain it. Unknown
clock mappings preserve maximal uncertainty without invented offsets. Public
passport projection omits internal-evidence assets and sets build-facts-only
authority.

Frame/actuation extensions retain bounded unknown JSON fields. Records with
``deny_unknown_fields`` reject unknown keys. Preserve wire discriminators, units,
source time and provenance during adaptation.

Native tests use retained cross-runtime wire fixtures. Python mirrors cover the
versioned families; TypeScript validates actuation and consumes scientific-time
and delivery API records.
Native examples exercise public parsing, validation, conversion, round trips,
package migration and passport projection. These checks establish software
compatibility within tested contracts; device, clinical, efficacy and provider
qualifications remain separate.
