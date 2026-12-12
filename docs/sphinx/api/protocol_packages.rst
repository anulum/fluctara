.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — protocol packages documentation

Protocol Packages
=================

``fluctara.contracts.protocol_package`` mirrors the Rust-owned versioned
package and compilation records. ``fluctara.protocol_compiler`` is a pure,
fail-closed compiler: a complete package, profile digest, context digest,
compile time, capability descriptor, qualification claim, and bounded proposal
set produce the same canonical intervention IR for identical inputs.

Package boundary
----------------

A v1 package content-addresses:

* goals, required inputs, and measures;
* one already validated :class:`~fluctara.contracts.actuation.InterventionIR`
  template;
* scalar adaptation rules tied to exact channel, segment, quantity, unit, and
  safety-limit bounds;
* mandatory fallback and stop behaviour;
* immutable asset digests and sizes;
* an evidence-claim ceiling;
* exact device, revision, firmware, application, operating-system,
  qualification, and capability-channel compatibility;
* compiler identity, canonicalization, and resource ceilings.

``package_sha256`` is mandatory. An optional detached Ed25519 signature must
authenticate that exact digest. The API does not create or read private signing
keys.

Compiler safety
---------------

Only a target scalar named by ``AdaptationRule`` can change. Proposal
provenance may be profile, context, operator, or generative, but provenance
does not widen authority. The compiler never accepts a proposal that adds or
removes a channel, segment, route, limit, policy, coupling group, fallback, stop
rule, asset, or compatibility requirement.

Compilation fails without an untampered package, current qualified claim, exact
protocol/device/software tuple, present known capability revision, qualified
actuator channels, covered sites/measures/actuators, or in-bound proposals.
No partial runnable IR is returned.

Non-actuating artifacts
-----------------------

A package containing only ``non_actuating_artifact`` channels declares no
capability bindings because it has no live actuator route. The package still
requires an authenticated body, a matching qualification tuple, explicit stop
and fallback behaviour, and normal compiler validation. Personal accessibility
recipes use this boundary for non-stimulatory text presentations; compiled
route and live-modality outputs remain empty.

Migration
---------

The v0-to-v1 migration validates the complete legacy body and computes the
canonical content digest. Rollback projects v1 back to the same unsigned v0
body; signature and digest wrappers are intentionally not represented in v0.
These are wire-package migrations, not persistence migrations.

Routes
------

All routes require bearer authentication and are pure:

``POST /api/v1/protocol-packages/compile``
   Validate all exact inputs and return deterministic IR plus package, input,
   and IR SHA-256 digests.

``POST /api/v1/protocol-packages/migrate/v0-to-v1``
   Upgrade one validated unsigned legacy package.

``POST /api/v1/protocol-packages/rollback/v1-to-v0``
   Return the semantically equivalent unsigned legacy body.

Boundary
--------

A valid or signed package is not successful compilation, device qualification,
physical delivery, human safety, effect, efficacy, clinical evidence,
regulatory clearance, deployment, publication, sale, or release.

Python API
----------

.. automodule:: fluctara.contracts.protocol_package
   :members:

.. automodule:: fluctara.protocol_compiler
   :members:

.. automodule:: fluctara.api.v1.protocol_packages
   :members:

Myography, IMU and baropodometry: ``/api/v1/protocol-packages/myography``
-------------------------------------------------------------------------

**Module:** ``src/fluctara/api/v1/protocol_packages_myography.py``
(library package ``fluctara.devices.myography``)

.. list-table::
   :header-rows: 1
   :widths: 10 38 20 32

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/api/v1/protocol-packages/myography/profiles``
     - —
     - Return Movella DOT 9-DoF IMU (``ADAPTER_IMPLEMENTED_UNQUALIFIED``) plus
       analysis-only sEMG and baropodometry profiles (``NOT_INTEGRATED``).
   * - POST
     - ``/api/v1/protocol-packages/myography/semg``
     - ``SemgRequest``
     - Compute 500–4000 Hz sEMG RMS envelope, median frequency (``MDF``) and
       mean frequency (``MNF``), whose downward shift indicates muscle fatigue,
       and an advisory jaw-clench contamination flag (not wired into the
       closed-loop EEG controller). Requires ``PUR-BIOMETRIC``.
   * - POST
     - ``/api/v1/protocol-packages/myography/baropodometry``
     - ``BaropodometryRequest``
     - Compute plantar CoP sway trajectory, mean velocity, and exact 95 %
       confidence ellipse area. Requires ``PUR-BIOMETRIC``.

.. automodule:: fluctara.devices.myography.semg_processor
   :members:

.. automodule:: fluctara.devices.myography.movella_dot
   :members:

.. automodule:: fluctara.devices.myography.baropodometry
   :members:

.. automodule:: fluctara.api.v1.protocol_packages_myography
   :members:
