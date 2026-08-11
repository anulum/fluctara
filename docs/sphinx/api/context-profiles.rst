.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Context profile API

Time-varying Context Profiles
=============================

The Context Profile service stores short-lived observations needed to describe
the conditions of one requested session. It covers coarse environment bands,
device and setup state, UTC offset and local-time band, posture, activity,
self-report, recent exposure, sensor quality and explicit accessibility modes.
It does not retain microphone audio, precise location or timezone history,
device advertising identifiers, free-form narratives, diagnoses, raw biometric
signals or hidden feature vectors.

This service supplies transparent context inputs. It does **not** calculate a
health, emotion, personality, efficacy or opaque readiness score. Its
``readiness-inputs`` response always contains ``score: null`` and cannot
authorise actuation, widen a qualified envelope or override a user stop,
contraindication, programme constraint, device limit or safety policy.

Event and snapshot model
------------------------

``POST /api/v1/context-profile/events`` appends one immutable encrypted event.
Every request carries the current schema/privacy-notice versions, an idempotency
key and ``expected_revision``. Exact retry returns the original event. Reusing a
key with changed data, writing from a stale revision, or attempting to replace a
field with an equally old or older observation returns ``409``. These rules make
offline conflicts explicit instead of silently accepting last-writer-wins data.

Each field has exactly one state: ``value``, ``unknown``, ``unavailable``,
``prefer_not_to_say`` or ``cleared``. Value fields use a closed non-narrative
allowlist or a narrow numeric/digest shape. Every observation carries source,
quality, offset-aware observation time and bounded expiry; every value also
requires explicit normalized uncertainty. Device-import and calibration
observations require a method and a ``fluctara.frame.v1`` frame reference. The
reference records provenance; it does not convert an unqualified frame into a
validated measure.

``GET /api/v1/context-profile/events`` returns the owner's still-live event
stream. ``GET /api/v1/context-profile/snapshot`` projects the newest live value
for each field and separately reports missing and newly expired identifiers.
Cleared fields are absent. Expired events are physically removed before the
projection, so a stale value cannot silently reappear after a restart.

Retention, encryption and owner control
---------------------------------------

All context payloads require ``FLUCTARA_PHI_ENCRYPTION_KEY`` and are AES-GCM
sealed before commit. Database indexes retain only owner/event identifiers,
revisions, field identifiers, expiry and integrity metadata outside ciphertext.
No field may outlive its policy ceiling: ordinary session inputs expire within
60 minutes and accessibility presentation modes within 24 hours. A multi-field
event adopts its earliest field expiry, preventing a longer-lived field from
retaining shorter-lived neighbours inside the same encrypted record.

``DELETE /api/v1/context-profile`` immediately deletes the authenticated
owner's context identity and events. It remains available after optional-purpose
withdrawal, while reads and new processing fail closed. Backups are outside this
online-table operation and must follow the documented retention/restore policy;
the endpoint therefore makes no claim that every historical backup copy was
instantaneously erased.

Purpose and authentication boundary
-----------------------------------

Owner identity comes only from the verified bearer token. Session-request
fields require ``PUR-SESSION`` processing authority. Connected-device and
sensor-quality fields additionally require an active ``PUR-DEVICE`` decision.
A mixed event is rejected unless every represented purpose passes. Schema
discovery is authenticated and value-free; it is not processing authority.
Read and history routes derive their complete purpose set from indexed field
identifiers and reject withdrawn purposes before decrypting any event payload.

Readiness inputs and safety dominance
-------------------------------------

``POST /api/v1/context-profile/readiness-inputs`` binds evaluation to an exact
context revision. The response distinguishes ``available``, ``caution``,
``insufficient`` and ``blocked`` with machine-readable reasons and the exact
live fields. Missing or unusable required inputs yield ``insufficient``;
activity or degraded quality can yield ``caution``. An active user stop,
contraindication reference or explicit ``not_ready``/``prefer_rest`` self-report
always yields ``blocked`` before any favourable context is considered.

This endpoint is separate from the legacy stateless
``POST /api/v1/discovery/readiness`` heuristic. The legacy numerical score is
not a Context Profile authority and must not be substituted for this explicit,
revision-bound safety input projection.

Migration and compatibility
---------------------------

Alembic revision ``d5e6f7a8b9c0`` creates ``context_profiles`` and
``context_events`` after the Body and Sensory Profile revision. Downgrade removes
only those two tables. No legacy session/readiness data is copied because it
lacks the required purpose, provenance, missingness, expiry and conflict
evidence.

Python API
----------

.. automodule:: fluctara.context.contracts
   :members:

.. automodule:: fluctara.context.policy
   :members:

.. automodule:: fluctara.context.store
   :members:
