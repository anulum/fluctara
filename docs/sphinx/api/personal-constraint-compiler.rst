.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Personal Constraint Compiler API

Personal Constraint Compiler
============================

``POST /api/v1/personalization/constraint-compile`` compiles one exact Body
and Sensory Profile revision, live Context Profile revision, active programme
version, discovered device descriptor, candidate-specific qualification claims, and bounded
protocol-package candidate set. It returns one deterministic selection and the
existing ``InterventionIR``; it does not deliver physical output.

Authority and freshness
-----------------------

The endpoint requires authentication and active ``PUR-PERSONALISE`` use
authority before decrypting the profile. It applies every purpose gate present
in the live context stream before decrypting context. The caller supplies
expected profile and context revisions. A concurrent profile or context change
returns ``409`` instead of silently compiling stale values. Expired profile
and context fields are omitted by their source services and disclosed as
warnings or missing inputs.

Decision order
--------------

Safety-dominant readiness is evaluated first. User stop, contraindication, a
not-ready self-report, or insufficient required context prevents any IR from
being emitted. Candidate filtering then applies programme binding, explicit
profile choices, transient environment and activity, accessibility preference,
required fields, device-channel availability, and current calibration. Each
surviving package is still compiled by the protocol-package compiler against
the exact capability descriptor and qualification claim.

Each candidate's exact ``package_sha256`` must appear as
``package-sha256:<digest>`` in the persisted active programme version's
compatibility set. This prevents request-carried content from being exchanged
under an otherwise matching package ID and version. Selection is stable:
accessibility match, declared numeric priority, then candidate identifier.
Excluded options carry machine-readable reason codes.
Each candidate also names an owner-scoped qualification claim loaded by the
server. A substitution using another protocol or modality therefore has to
pass its own exact target, site, actuator and evidence state; one claim is
never reused as authority for a different candidate package.

Accessibility substitution is opt-in and atlas-bound. A candidate names exact
reviewed recipe identities, while the profile supplies the requested target
presentation. The compiler checks recipe review freshness, source and target
modalities, required tags, contraindications and the package safety-policy
digest before selection. The result discloses sensory load, uncertainty,
required setup, provenance, a plain-language explanation and an explicit
``outcome_equivalence: false`` boundary. See
:doc:`accessibility-substitution-atlas` for the complete contract.

The result records every exact profile, context, capability, qualification and
programme revision, versioned explanations, plus digests of the programme,
profile, context, complete decision input, protocol compiler inputs, and final
IR.

Boundaries
----------

Personalization can narrow or choose only within package-declared scalar
adaptations. It cannot add a route, modality, site, actuator, measure, or
physical bound. Conservative profile preference or caution context selects a
candidate-declared conservative value that was validated inside the package
envelope. The downstream protocol compiler independently enforces capability,
qualification, and package safety limits.

Environmental backgrounds are off by default. A background is eligible only
after an explicit request names a package asset and a mix value no greater than
both its comfort envelope and the package adaptation bound. This is a comfort
selection, not an equivalence or efficacy claim.

The compiler is bounded control-plane decision logic. A separate Rust path is
not warranted: the final IR contract and resource/safety validation already
remain Rust-owned and Python-mirrored, while the decision table is small and
does not appear in a real-time loop.

Failure responses
-----------------

``401`` rejects missing authentication, ``403`` rejects withdrawn or absent
processing authority, ``404`` covers absent or foreign owner-scoped records,
``409`` reports revision conflicts, and ``422`` reports a deterministic
fail-closed decision such as blocked readiness or no safe candidate.
