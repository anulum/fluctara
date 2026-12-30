.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Measure Qualification Documentation

Measure and Setup Qualification
===============================

The measure-qualification pipeline records what has actually been established
for one exact device, firmware, operating system, application, protocol,
measure, actuator, population context, and context of use. It is anchored to an
immutable base qualification claim and never reduces the result to a composite
``validated`` flag.

Three Independent Responsibilities
----------------------------------

The vocabulary follows the V3 framework described by Goldsack et al.:

* ``verification`` asks whether sample-level sensor capture and transfer meet
  their engineering specifications;
* ``analytical_validation`` asks whether an algorithm-derived measure agrees
  with its prespecified reference and performs reliably; and
* ``clinical_validation`` asks whether the measure is relevant in one defined
  population and context of use.

Each responsibility has its own state, evidence references, review references,
limitations, and expiry. Passing verification therefore says nothing about
analytical performance or clinical relevance. Passing analytical validation
does not make FLUCTARA, a programme, or an intervention clinically valid.

Primary references:

* `Goldsack et al., Verification, analytical validation, and clinical validation (V3) <https://www.nature.com/articles/s41746-020-0260-4>`_
* `FDA Digital Health Technologies guidance <https://www.fda.gov/regulatory-information/search-fda-guidance-documents/digital-health-technologies-remote-data-acquisition-clinical-investigations>`_

Evidence and Decision Policy
----------------------------

The verification template requires objective accuracy and precision criteria.
Analytical validation requires agreement, reliability, bias, missingness, and
change-detection criteria. Clinical validation reserves construct validity and
responsiveness for separately authorised evidence; it requires both study and
ethics or regulatory references plus distinct eligible clinical and
statistical reviewers.

An operator can mark a stage ``passed`` or ``limited`` only with a current
prerequisite stage, supporting review and a future stage deadline. A
``limited`` decision also requires explicit limitations.

Only the positive observations cited for that decision can supply required
metrics. Together they must cover every required metric, and every current
criterion must meet its bounds. One passing estimate cannot hide another that
failed. An observation with no expiry continues to count. An observation
stops counting at its exact deadline. A stage can remain active if other
current citations still meet all requirements.

Negative and inconclusive results continue to block a stage after their own
deadlines. A positive correction must identify the exact result in the same
stage and cannot predate it. When a correction expires, the result blocks the
stage again unless another current correction covers it. A newly recorded
adverse result immediately suspends the active stage and its active
dependants.

What a later request sees
-------------------------

Reading a measurement or the filtered list checks the deadlines again. So
does an evidence append or a transition, before checking the caller's
revision. Loss of required support changes the stage and its active
dependants to ``suspended``. A stage that reaches its own deadline becomes
``expired``, even if it loses support at the same instant. Operators cannot
set ``expired`` directly.

The service records all changes to one measurement at that instant in one
immutable revision under ``system.expiry``. It keeps the evidence and review
references. Repeating the read without another change returns the same
revision. History and integrity requests only inspect stored revisions. If a
write returns ``409`` after a deadline, read the current revision and review
the evidence before submitting a new decision.

External Data Custody and Partner Verification
-----------------------------------------------

Raw participant or partner data are not embedded in the registry. Each
external dataset record carries a dataset digest, manifest digest, custody
class, durable reference, access conditions, retention policy, and withdrawal
or deletion policy. The complete revision is canonical JSON with its own
SHA-256 digest and predecessor digest.

``schemas/fluctara.measure-qualification.v1.schema.json`` is the published
Draft 2020-12 structural contract. A partner can validate the JSON offline,
recompute the canonical revision digest, and verify the predecessor chain
without access to FLUCTARA's database. Pydantic validation and the transition
service add cross-record scientific constraints beyond the structural schema.

HTTP API
--------

Reads require authentication and derive owner identity from the verified
token. Mutations additionally require the operator role:

* ``GET /api/v1/measure-qualifications/templates``
* ``POST /api/v1/measure-qualifications``
* ``GET /api/v1/measure-qualifications``
* ``GET /api/v1/measure-qualifications/{measure_qualification_id}``
* ``GET /api/v1/measure-qualifications/{measure_qualification_id}/history``
* ``GET /api/v1/measure-qualifications/{measure_qualification_id}/integrity``
* ``POST /api/v1/measure-qualifications/{measure_qualification_id}/evidence``
* ``POST /api/v1/measure-qualifications/{measure_qualification_id}/transitions``

Foreign and missing identifiers are indistinguishable. Stale revisions return
``409``; policy violations return ``422``; persisted digest, sequence, or
predecessor damage fails closed with ``503``.

Persistence
-----------

``measure_qualification_revisions`` stores complete owner-scoped immutable
snapshots. Alembic revision ``d6e7f8a9b0c1`` creates the table and its exact
owner, base-claim, context, and revision indexes; downgrade removes only this
table.

Python API
----------

.. automodule:: fluctara.contracts.measure_qualification
   :members:

.. automodule:: fluctara.qualification.measure_pipeline
   :members:

.. automodule:: fluctara.api.v1.measure_qualification
   :members:

Open local thermal, EGG and sweat microfluidics: ``/api/v1/measure-qualifications/thermal-biochem``
---------------------------------------------------------------------------------------------------

**Module:** ``src/fluctara/api/v1/measure_qualification_thermal_biochem.py``
(library packages ``fluctara.devices.thermal`` and ``fluctara.devices.biochemical``)

.. list-table::
   :header-rows: 1
   :widths: 10 42 18 30

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/api/v1/measure-qualifications/thermal-biochem/profiles``
     - —
     - Return open BLE GATT thermal profiles (``ADAPTER_IMPLEMENTED_UNQUALIFIED``)
       and analysis-only epigastric EGG and sweat microfluidic contracts
       (``NOT_INTEGRATED``).
   * - POST
     - ``/api/v1/measure-qualifications/thermal-biochem/egg``
     - ``EggRequest``
     - Extract dominant 0.05 Hz (3 cpm) gastric slow-wave frequency and regime
       over ``>= 240 s`` (4-minute) recordings. Requires ``PUR-BIOMETRIC``.
   * - POST
     - ``/api/v1/measure-qualifications/thermal-biochem/sweat``
     - ``SweatRequest``
     - Validate microfluidic sweat rate, sodium loss, and electrolyte state.
       Requires ``PUR-BIOMETRIC``.

.. automodule:: fluctara.devices.thermal.core_temp
   :members:

.. automodule:: fluctara.devices.thermal.cosinuss
   :members:

.. automodule:: fluctara.devices.biochemical.egg
   :members:

.. automodule:: fluctara.devices.biochemical.sweat
   :members:

.. automodule:: fluctara.api.v1.measure_qualification_thermal_biochem
   :members:
