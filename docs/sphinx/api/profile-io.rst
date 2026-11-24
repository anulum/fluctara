.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Profile export and import API

Profile Export and Import
=========================

The Profile Export and Import API exports and imports portable JSON snapshots
of an authenticated account's portable profile, persists imported sections to
the caller's stored portable profile, and lets the caller inspect or delete
that stored record.

**Modules:** ``src/fluctara/api/v1/profileio.py`` (prefix ``/api/v1/profile``,
tag ``profile``) and ``src/fluctara/api/v1/profilesexport.py`` (legacy plural
alias ``/api/v1/profiles``, tag ``profiles``). Both prefixes serve the exact
same contract; the plural router defers importing
``fluctara.platform.profile_io`` and ``fluctara.platform.profile_io_store``
until the first request.

Endpoints
---------

.. list-table::
   :header-rows: 1

   * - Method
     - Path
     - Request model
     - Description
   * - POST
     - ``/export``
     - ``ExportRequest``
     - Export a client-supplied ``profile_data`` document in ``json`` (default)
       or ``portable`` format and return
       ``{"format", "data", "checksum", "sections"}`` (16-hex-digit SHA-256
       checksum of the sorted JSON). Nothing is read from or written to
       storage. Documents nested deeper than 32 levels or holding non-finite
       floats (``NaN``, ``Infinity``) return ``422`` with a fixed detail
       message; a body nested beyond the JSON decoder's limit (about 990
       levels on Python 3.11, 10000 on 3.12+) is refused with a fixed ``400``
       before validation.
   * - GET
     - ``/export``
     - ---
     - Export every section of the authenticated caller's stored portable
       profile as the same ``{"format", "data", "checksum", "sections"}``
       envelope in ``json`` format (``data: "{}"``, ``sections: []`` before the
       first import). Requires authentication; requires no privacy choice
       (owner inspection).
   * - POST
     - ``/import``
     - ``ImportRequest``
     - Parse ``data`` (``json`` or ``portable``), merge into (``merge``,
       default) or replace (``replace``) the authenticated caller's stored
       portable profile, persist the result, and return
       ``{"success", "mode", "sections_imported", "warnings", "profile"}``.
       Requires an active ``PUR-PERSONALISE`` choice
       (``403 privacy_choice_required`` otherwise); documents containing
       ``biometric_baseline`` also require an active ``PUR-BIOMETRIC`` choice
       before anything is stored. Unknown request fields (including the
       pre-2026-11-24 ``existing`` field) return ``422`` (``extra="forbid"``).
   * - DELETE
     - (bare prefix)
     - ---
     - Delete the authenticated caller's stored portable profile
       (``DELETE /api/v1/profile`` or ``DELETE /api/v1/profiles``). Returns
       ``{"deleted": true}`` when a stored profile was removed and
       ``{"deleted": false}`` when none existed. Requires no privacy choice.
   * - GET
     - ``/sections``
     - ---
     - Return ``{"sections": [...]}`` listing the six recognised profile
       sections.

Recognised sections
-------------------

``GET /sections`` returns ``SECTIONS``:

* ``identity``
* ``preferences``
* ``biometric_baseline`` (gated on ``PUR-BIOMETRIC``)
* ``session_history``
* ``contraindications``
* ``goals``

On ``POST /export``, omitting ``sections`` (or supplying an empty list) exports
any keys present in ``SECTIONS``; passing a non-empty ``sections`` list
replaces ``SECTIONS`` rather than intersecting it, so explicitly requested keys
are exported. On ``POST /import``, unknown top-level sections are omitted and
reported in ``warnings``.

Formats, limits and validation
------------------------------

* **``json``:** plain UTF-8 JSON object, bounded at ``MAX_PROFILE_BYTES``
  (``1,048,576`` bytes / 1 MiB). Over HTTP ``POST /import``, a plain document
  exceeding the 1 MiB request-body limit is rejected with HTTP ``413`` before
  the route runs; direct callers of ``parse_profile_document`` hit the parser's
  ``MAX_PROFILE_BYTES`` check.
* **``portable``:** URL-safe base64-encoded single gzip stream of the sorted
  JSON payload. Decompression is strictly bounded at ``MAX_PROFILE_BYTES``
  (``1,048,576`` bytes) before allocation; oversized streams, truncated gzip
  streams, and trailing bytes after the gzip member are refused.
* **Nesting depth:** ``MAX_PROFILE_DEPTH`` (``32`` levels, outermost object at
  level 1), checked iteratively with an explicit stack (``document_problem``)
  so deeply nested payloads cannot trigger recursion errors.
* **Finite numbers only:** ``NaN``, ``Infinity``, ``-Infinity``, and
  out-of-range numeric literals (such as ``1e999``) are refused during JSON
  parsing and depth checking.
* **Error reporting by route:** ``POST /export`` rejects depth or non-finite
  violations in ``profile_data`` with HTTP ``422``. On ``POST /import``, a
  plain ``json`` document exceeding the 1 MiB request-body limit returns HTTP
  ``413`` before the route runs; unreadable payloads, non-object JSON,
  too-deep or non-finite documents, and ``portable`` payloads that inflate
  beyond ``MAX_PROFILE_BYTES`` (or are truncated or have trailing gzip bytes)
  return HTTP ``200`` with
  ``{"success": false, "mode": ..., "sections_imported": [],
  "warnings": [<reason>], "profile": <unchanged stored profile>}`` and write
  nothing.

Merge and replace semantics
---------------------------

* **``merge`` (default):** deep-copies the caller's stored profile (including
  an empty profile). When both stored and imported values for a section are
  JSON objects, keys are merged into the stored section; otherwise the imported
  value replaces that section. A ``merge`` document containing no recognised
  sections writes nothing and leaves the stored profile unchanged.
* **``replace``:** replaces the stored profile with only the recognised
  sections present in the imported document (so a ``replace`` document with no
  recognised sections stores ``{}``).
* **Concurrency:** stored updates run atomically inside
  ``PortableProfileStore`` (``GenericStore`` engine ``profile_io``, keyed and
  owner-scoped by the authenticated account id) under a per-key mutation lock
  so concurrent imports cannot lose updates.

Privacy, biometric retention and erasure
----------------------------------------

* ``POST /import`` enforces ``PUR-PERSONALISE`` (``ProcessingAction.COLLECT``)
  via the cross-store privacy gate. If the parsed document carries
  ``biometric_baseline``, ``POST /import`` also enforces ``PUR-BIOMETRIC``
  before writing anything, so a refusal leaves stored data unchanged.
* Withdrawing ``PUR-BIOMETRIC``
  (``POST /api/v1/privacy/consent/withdraw/PUR-BIOMETRIC``) invokes
  ``fluctara.platform.profile_io_store:forget_biometric_baseline`` via
  ``BIOMETRIC_FORGETTERS`` (``RET-BIOMETRIC``), removing only the
  ``biometric_baseline`` key from the stored profile (returning ``1`` when
  removed, else ``0``, and keeping all other sections intact).
* Personal-data export (``GET /api/v1/privacy/export``) includes the stored
  ``profile_io`` row via ``CMP-GENERIC``.
* Account erasure (``DELETE /api/v1/privacy/data``) runs ``CMP-BIOMETRIC``
  first (clearing ``biometric_baseline``) and then ``CMP-GENERIC``, removing
  the caller's entire stored portable profile row.

Relationship to other profile surfaces
--------------------------------------

The stored portable profile (``profile_io``) is separate from the encrypted
immutable :doc:`body-profiles`, :doc:`context-profiles`, and
:doc:`calibration-passport`. It is exposed as a backend REST API with no
dedicated screen in the web application.

Python API
----------

.. automodule:: fluctara.platform.profile_io
   :members:

.. automodule:: fluctara.platform.profile_io_store
   :members:

.. automodule:: fluctara.api.v1.profile_io_schema
   :members:
