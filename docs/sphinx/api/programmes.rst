.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Programme Catalogue Documentation

Programme Catalogue
===================

The programme catalogue defines stable programme identity separately from
immutable programme versions, technical assets, local SKU metadata, and
ordered collections. It is a private product-domain authority, not a public
storefront and not a payment-provider integration.

Domain Model
------------

A programme identity has a stable ``programme_id`` and mutable aggregate
revision. Version content is immutable: name, description, locales,
compatibility, evidence ceiling, and optional supersession ancestry are stored
once with a canonical SHA-256 digest. Lifecycle changes append separate state
rows and never rewrite that content.

Versions begin as ``draft``. They may become ``active`` or ``withdrawn``.
Active versions may become ``withdrawn`` or ``superseded``; both terminal
states preserve exportable history. Supersession requires an already-active
replacement version.

Assets are independent digest-addressed technical objects. A
``source_master`` cannot carry encoded-variant codec metadata, while an
``encoded_variant`` must name its codec. Locale and media type remain explicit.

Local SKU Boundary
------------------

A SKU stores ISO-shaped currency, integer minor units, and explicit tax
behaviour. Every returned SKU asserts:

* ``local_only=true``
* ``provider_product_created=false``
* ``provider_price_created=false``

Creating this row does not create, approve, publish, or price a provider
product. It also creates no order, payment, entitlement, charge, or public
catalogue entry.

Collections
-----------

Collections have stable identity and append complete ordered membership
revisions. Every member identifies one exact programme/version pair. New
membership revisions may reference only active versions; historical revisions
remain intact if a member is later withdrawn or superseded.

Concurrency, Replay, and Audit
------------------------------

Mutations use an owner-scoped idempotency key. Repeating the same key, route
target, and request returns the durable original response, including after
restart. Reusing a key for another request or target fails with ``409``.
Changes to an existing programme or collection also require its expected
aggregate revision. A stale or concurrent writer fails with ``409``.

Every successful mutation appends a SHA-256 predecessor-linked audit event.
The deterministic export includes stable identities, all version states,
assets, local SKUs, latest collections, and the complete owner audit chain.

Authorization
-------------

All reads require authentication and are scoped to the caller. Foreign and
missing identifiers both return ``404``. Mutations additionally require the
out-of-band operator role and write only inside that operator's owner scope;
clients cannot supply another owner identifier.

HTTP API
--------

Read routes:

* ``GET /api/v1/programmes``
* ``GET /api/v1/programmes/{programme_id}``
* ``GET /api/v1/programmes/{programme_id}/versions``
* ``GET /api/v1/programmes/{programme_id}/versions/{version}``
* ``GET /api/v1/programmes/{programme_id}/assets``
* ``GET /api/v1/programmes/{programme_id}/skus``
* ``GET /api/v1/programmes/collections``
* ``GET /api/v1/programmes/collections/{collection_id}``
* ``GET /api/v1/programmes/audit``
* ``GET /api/v1/programmes/export``

Operator mutation routes:

* ``POST /api/v1/programmes``
* ``POST /api/v1/programmes/{programme_id}/versions``
* ``POST /api/v1/programmes/{programme_id}/versions/{version}/transitions``
* ``POST /api/v1/programmes/{programme_id}/assets``
* ``POST /api/v1/programmes/{programme_id}/skus``
* ``POST /api/v1/programmes/collections``
* ``PUT /api/v1/programmes/collections/{collection_id}/members``

Python API
----------

.. automodule:: fluctara.contracts.programme_catalogue
   :members:

.. automodule:: fluctara.programmes.store
   :members:

.. automodule:: fluctara.api.v1.programmes
   :members:

Programme Passport and Reproducible Candidate Build
---------------------------------------------------

The catalogue describes product identity and lifecycle. A programme passport
binds one exact catalogue version to its protocol compilation, build recipe,
source provenance, calibration assumptions, expected asset bytes, claim and
qualification snapshots, rights evidence, safety-policy evidence, and
limitations. Its ``passport_sha256`` authenticates that semantic body. The
schema and signature wrapper are deliberately outside that digest so the same
programme identity can be transported and signed without changing its content
address.

The offline builder then observes real files and creates a second immutable
envelope, ``fluctara.programme-build-manifest.v1``. Its
``build_manifest_sha256`` binds the passport, exact output inventory,
reproducibility receipt, commercial-audio release receipts, required gate
evidence, and derived public projection. This second digest avoids a circular
manifest hash. Every successful output remains
``candidate_not_published``: building does not publish, sell, deploy, upload,
or create provider products.

Reproducibility is stated in one of two truthful modes:

* ``deterministic_rebuild`` requires two independently supplied roots whose
  complete output inventories are byte-identical.
* ``retained_nondeterministic_source`` records the exact retained source IDs
  and a reason; it cannot claim a confirmation rebuild.

The builder rejects missing, changed, escaping, or symlinked inputs; mismatched
release evidence; missing or failed mandatory gates; unexpected candidate
files; and existing destinations. It writes into a temporary directory,
atomically renames the completed candidate, and immediately verifies every
byte and receipt.

Offline CLI
~~~~~~~~~~~

The command has no database or provider mutation route. Inputs are local
evidence files and directories only:

.. code-block:: bash

   PYTHONPATH=src python tools/programme_build.py build \
     --build-id build.alpha-focus.1 \
     --built-at 2026-08-26T00:00:00+00:00 \
     --passport evidence/programme-passport.json \
     --primary-root evidence/build-primary \
     --confirmation-root evidence/build-confirmation \
     --release-root evidence/audio-release-candidates \
     --gates evidence/build-gates.json \
     --output-root evidence/programme-candidates

Use ``verify --candidate PATH`` to revalidate a candidate and
``project-public --candidate PATH`` to emit only the derived public-safe
projection. The machine-readable Draft 2020-12 contract is
``schemas/fluctara.programme-passport.v1.schema.json``.

Audiovisual and YouTube Boundary
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A public video can identify a FLUCTARA visualization as decorative,
explanatory, cymatics, or rhythmic visual stimulus. YouTube is accepted only
as a ``platform_transcoded_preview`` target: platform output is not the exact
commercial master and must never be presented as authenticated product bytes.
The passport retains the hash of the exact upload master so the source remains
auditable even though the platform transcodes it.

Cymatics content must state whether imagery is a physical measurement, a
simulation, or an artistic render. A rhythmic visual stimulus additionally
requires a hash-bound visual-dose receipt and a static or non-flicker
alternative. Spoken audiovisual content requires both caption and transcript
assets. These records preserve provenance and accessibility boundaries; they
do not establish display calibration, photosafety, efficacy, publication
approval, or human-subject qualification.

Local YouTube Preview Package
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``package-youtube`` selects one passport asset already declared for the
``youtube`` target, revalidates the complete programme candidate, and writes a
self-verifying local package. The package copies the exact upload master plus
its linked captions, transcript and static alternative. Its manifest preserves
the source build/passport/public-projection digests, direct source-asset hashes,
visual intent, visual-dose receipt and cymatics provenance class. Commercial
audio lineage remains a hash reference and is not duplicated into the upload
package.

The directory and every packaged byte are independently checked before an
atomic rename. Existing destinations, symlinks, tampering, unexpected files,
wrong asset roles, missing accessibility companions and non-YouTube delivery
classes fail closed. A successful package remains ``not_uploaded`` and carries
the explicit boundary that later platform output is a transcode, not exact
product bytes or calibrated delivery.

.. code-block:: bash

   PYTHONPATH=src python tools/programme_build.py package-youtube \
     --package-id youtube.alpha-focus.1 \
     --candidate evidence/programme-candidates/build.alpha-focus.1 \
     --upload-asset-id asset.alpha-focus.youtube \
     --output-root evidence/youtube-packages

   PYTHONPATH=src python tools/programme_build.py verify-youtube-package \
     --package evidence/youtube-packages/youtube.alpha-focus.1

These commands have no network, provider, channel, upload or publication
operation. Editorial title, description and thumbnail approval remain separate
from exact technical packaging.

.. automodule:: fluctara.contracts.programme_passport
   :members:

.. automodule:: fluctara.programmes.build
   :members:

.. automodule:: fluctara.programmes.youtube_preview
   :members:
