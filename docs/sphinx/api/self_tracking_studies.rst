.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — N-of-1 Experiment Studio Documentation

N-of-1 Experiment Studio
==========================

Experiment Studio records a structured comparison of two exact FLUCTARA
programme versions for one authenticated owner. It is a general self-tracking
workspace, not a clinical study platform. The protocol is frozen before the
first assignment and the output remains a within-person descriptive
comparison.

Method and Claim Boundary
-------------------------

The design uses paired, balanced ``AB`` or ``BA`` intervention periods. A
deterministic seed is bound to the complete input protocol, while the generated
schedule is stored in that protocol and authenticated by SHA-256. The protocol
also fixes:

* one prespecified primary outcome from an exact immutable registry revision;
* baseline duration, intervention-period duration and the number of paired
  cycles;
* washout and the number of early intervention days excluded from analysis;
* minimum adherence, explicit missingness and automatic stop rules; and
* the exact active programme and current qualification versions.

This follows the reporting concerns in the CENT and SPENT extensions and the
practical design guidance in the AHRQ N-of-1 guide. Those sources do not make
an open-label self-administered comparison causal. Experiment Studio therefore
does not claim diagnosis, efficacy, treatment benefit, generalisability,
blinding, or removal of expectancy and time-trend effects.

Primary references:

* `CENT 2015 statement <https://pubmed.ncbi.nlm.nih.gov/26272792/>`_
* `CENT 2015 explanation and elaboration <https://doi.org/10.1136/bmj.h1793>`_
* `SPENT 2019 extension <https://www.bmj.com/content/368/bmj.m122>`_
* `AHRQ Design and Implementation of N-of-1 Trials <https://effectivehealthcare.ahrq.gov/sites/default/files/pdf/n-1-trials_research-2014-5.pdf>`_

Eligibility and Safety
----------------------

Creation resolves each selected programme to its exact current ``active``
version and an exact current ``qualified`` claim. The primary outcome must be
marked ``primary`` by the selected outcome registry analysis. Integrity errors
fail closed.

Eligibility is checked again before revealing the next assignment and before
accepting an observation. Withdrawal, supersession, loss of qualification, a
manual stop, a qualifying adverse event, or the consecutive-missingness rule
stops further assignment. Safety-veto events are system-authored; a client
cannot forge them.

Observations and Analysis
-------------------------

Every measurable period accepts one immutable record containing either a
finite outcome value or an explicit missingness reason, never both. Each record
is bound to the frozen protocol digest. Deviations, adverse events and manual
stops are append-only events.

Analysis uses only complete, adherence-eligible intervention periods after the
prespecified early-period exclusion. It reports condition summaries, the
descriptive mean difference ``B - A``, the number of analyzable paired cycles
and an exact sign-flip randomisation p-value when the data support it. Missing
periods are not imputed. The response names washout handling and residual
carryover uncertainty explicitly.

The deterministic AR(1) null simulation is an implementation calibration for
the exact sign-flip calculation. It is not evidence that an individual result
is unbiased or that the programmes caused an observed difference.

Persistence and Ownership
-------------------------

Studies, schedule periods and events are relational records. Every read and
mutation is owner-scoped; a foreign identifier is indistinguishable from a
missing identifier. Protocol content is immutable after creation. Exports
contain the full frozen snapshot and descriptive analysis and have their own
canonical SHA-256 digest.

Biometric Choice
----------------

Observations, deviations, and what the account holder writes about an adverse
event or a stop are typed health self-reports. They are kept only while
``PUR-BIOMETRIC`` allows collection, as in the tracker.

* Without the choice, recording an observation, a deviation, or an adverse
  event below the study's stop threshold answers ``403``
  ``privacy_choice_required`` and stores nothing.
* A manual stop, or an adverse event at or above the stop threshold, always
  stops the study. Without the choice only a fixed sentence is kept: a manual
  stop stays a manual stop, and an adverse event becomes a service-recorded
  safety stop with no description and no severity.
* Without the choice, listing, reading, analysing, and exporting a study leave
  its observations, deviations, and reported text out. Stops keep their fixed
  sentences.
* Withdrawing or refusing ``PUR-BIOMETRIC`` deletes those health records and
  reduces stops to their fixed sentences. The protocol, schedule, status, and
  safety vetoes stay, so the study can continue after a new grant.
* A write reserves the account before checking the choice, so a record
  admitted under the choice cannot land after a withdrawal has erased the
  account's records.

HTTP API
--------

All routes require authentication:

* ``POST /api/v1/self-tracking-studies``
* ``GET /api/v1/self-tracking-studies``
* ``GET /api/v1/self-tracking-studies/{study_id}``
* ``GET /api/v1/self-tracking-studies/{study_id}/next-assignment``
* ``POST /api/v1/self-tracking-studies/{study_id}/periods/{period_index}/observation``
* ``POST /api/v1/self-tracking-studies/{study_id}/events``
* ``GET /api/v1/self-tracking-studies/{study_id}/analysis``
* ``GET /api/v1/self-tracking-studies/{study_id}/export``
* ``GET /api/v1/self-tracking-studies/lsl-profiles``
* ``POST /api/v1/self-tracking-studies/lsl-profiles/auto-map``

LSL Research Stream Descriptor Auto-Mapping
-------------------------------------------

``GET /api/v1/self-tracking-studies/lsl-profiles`` lists fifteen unqualified
research Lab Streaming Layer (LSL) hardware profiles across EEG caps, ear-EEG,
and multimodal ExG systems. ``POST /api/v1/self-tracking-studies/lsl-profiles/auto-map``
validates bounded LSL ``<info>`` or ``<desc>`` XML headers (rejecting ``DOCTYPE``
and ``ENTITY`` declarations fail closed), resolves UCUM unit symbols
case-sensitively (distinguishing ``ms`` from ``mS`` and refusing miscased
symbols such as ``MV``) while accepting spelled-out XDF unit names, validates
channel ``<type>`` against physical unit dimension, converts 3D electrode
coordinates to millimetres using a fail-closed location unit table (accepting
empty/omitted, case-sensitive ``mm`` ×1, ``cm`` ×10, and ``m`` ×1000, plus
case-insensitive spelled-out ``millimetre(s)``/``millimeter(s)``,
``centimetre(s)``/``centimeter(s)``, and ``metre(s)``/``meter(s)``, while
refusing miscased symbols such as ``M`` or unsupported units such as ``in``
with HTTP 422), and matches the hardware profile without ingesting
biometric readings. Device modules and ``pylsl`` are imported lazily on demand.

Python API
----------

.. automodule:: fluctara.contracts.self_tracking_study
   :members:

.. automodule:: fluctara.contracts.self_tracking_results
   :members:

.. automodule:: fluctara.experiments.assignment
   :members:

.. automodule:: fluctara.experiments.analysis
   :members:

.. automodule:: fluctara.experiments.eligibility
   :members:

.. automodule:: fluctara.experiments.store
   :members:

.. automodule:: fluctara.api.v1.experiment_studio
   :members:

.. automodule:: fluctara.api.v1.experiment_studio_lsl_profiles
   :members:

.. automodule:: fluctara.devices.neuro.lsl_profiles
   :members:
