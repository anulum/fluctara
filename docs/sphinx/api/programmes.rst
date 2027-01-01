.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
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

A public video can identify a FLUCTARA visualisation as decorative,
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

Offline Authenticity Reference and Verifier
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

An authenticity reference is issued only after the complete local programme
candidate, passport, build manifest, release evidence, and asset inventory
have passed their existing verification. It binds those digests to the exact
commercial-audio SHA-256 and to a versioned decoded-PCM fingerprint. The
reference is deterministic and self-hashed; that self-hash detects accidental
or malicious record changes but is not an issuer signature. Obtain references
through an authenticated FLUCTARA publication channel before relying on an
exact result.

The verifier has four closed results:

* ``exact_candidate_match`` means the local bytes have the asset SHA-256 from
  the verified candidate reference.
* ``perceptual_candidate`` means a non-identical decoded WAVE crossed the
  frozen similarity threshold. It is triage only, never proof of authorship,
  integrity, purchase, or entitlement.
* ``no_match`` means the bounded comparison stayed below that threshold.
* ``inactive_reference`` supersedes every match when the referenced programme
  lifecycle is draft, withdrawn, or superseded, or when an authenticated
  revocation list names the reference digest.

Version one analyses decoded mono PCM at 8 kHz using 32 time anchors, a
2,048-frame Hann window, and the strongest two of 96 log-spaced spectral probes
per anchor. The resulting 64-feature signature is gain-invariant and bounded
independently of programme duration. The threshold is 58/64 (``0.90625``), the
first discrete step above the midpoint between the four codec-like positives
(minimum 64/64) and 14 unrelated, locally substituted, and near-tone negatives
(maximum 50/64) in ``tests/fixtures/programme_fingerprint_v1.json``. The
observed 0/4 false negatives and 0/14 false positives describe only this named
synthetic corpus; they are not population error-rate estimates.

.. code-block:: bash

   PYTHONPATH=src python tools/programme_build.py issue-authenticity-reference \
     --candidate evidence/programme-candidates/build.alpha-focus.1 \
     --asset-id asset.alpha-focus.master \
     > evidence/alpha-focus-authenticity.json

   PYTHONPATH=src python tools/programme_build.py verify-authenticity \
     --reference evidence/alpha-focus-authenticity.json \
     --revocations evidence/authenticity-revocations.json \
     --audio downloads/alpha-focus.wav

Both commands are local-only: no audio, fingerprint, report, counterfeit
notice, or user identifier is uploaded. Unsupported, malformed, empty, short,
non-finite, out-of-range, symlinked, or oversized media fails closed. Public
service activation, reference or revocation-list publication, user uploads,
counterfeit reports, and enforcement remain separate owner, security, and
legal decisions. Both reference and revocation list must come through an
authenticated publication channel; their self-hashes do not establish issuer
identity. The wire contract is
``schemas/fluctara.programme-authenticity-report.v1.schema.json``.

Curated Creator and Studio Pipeline
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The creator pipeline is invitation-bound product tooling, not an open
marketplace. A submission inventories each local source and rights-evidence
file by normalized relative path, byte length, media type, and SHA-256. The
intake root permits at most 256 regular non-symlink files, one GiB per file and
two GiB in aggregate. Missing, unexpected, traversing, unreadable, changed, or
symlinked content fails closed. The submission's invitation digest must resolve
to an exact supporting-evidence file; the invitation issuer and custody channel
still require external authentication.

The pipeline does not build a programme independently. It first invokes the
existing complete candidate verifier and then requires exact agreement on the
programme/version, passport digest, build-manifest digest, source-asset bytes,
licence evidence, concluded commercial-use rights, expiry, and permitted use.
This preserves the programme passport and build manifest as the build and
release-evidence authorities.

Two self-hashed reviews are mandatory. The rights reviewer and programme
reviewer must be different people or service identities, and neither may be
the creator or studio. Both approvals produce ``accepted_local``; either
rejection produces ``correction_required``. A corrected review may follow only
the same correction-required submission identity. Withdrawal appends another
receipt and never deletes its predecessor. Every receipt remains
``candidate_not_published`` and sets both ``publication_authorized`` and
``payment_executed`` to false.

Royalty shares are agreement-digest-bound basis points totalling exactly
10,000, and each agreement digest must resolve to an inventoried evidence file.
``reconcile`` distributes an owner-supplied integer-minor-unit pool by
the deterministic largest-remainder method and conserves it exactly. The
result is an accounting preview, not contract interpretation, an invoice, tax
or withholding advice, a transfer, or payment execution.

Offline CLI
^^^^^^^^^^^

.. code-block:: bash

   PYTHONPATH=src python tools/creator_programme_pipeline.py review \
     --receipt-id receipt.alpha-focus.1 \
     --recorded-at 2026-08-26T03:22:00+00:00 \
     --submission evidence/creator/submission.json \
     --intake-root evidence/creator/intake \
     --candidate evidence/programme-candidates/build.alpha-focus.1 \
     --rights-review evidence/creator/rights-review.json \
     --programme-review evidence/creator/programme-review.json \
     --output evidence/creator/receipt.json

Use ``verify`` to revalidate a receipt, ``withdraw`` to append an independent
withdrawal, and ``reconcile`` to produce a no-payment accounting preview. None
of the commands has a network, invitation, contract, provider, upload, publish,
sale, or payment path. Creator onboarding, legal acceptance, monetary terms,
live publication, and payments remain owner-gated external operations. The
closed Draft 2020-12 wire contract is
``schemas/fluctara.creator-programme-pipeline.v1.schema.json``.

Audiovisual Media Subprocess Transport
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The channel-film renderer gives each FFmpeg command up to 15 minutes to
combine the master, encode an upload or write a PNG. An FFprobe inspection has
its own 15 minutes. Callers of ``encode_platform_derivative`` and
``probe_media`` can set a shorter positive ``timeout_seconds``. On expiry the
renderer stops the program and raises ``FilmRenderError``. Discard any partial
output before retrying.

Streaming uses separate processes. The renderer feeds raw RGB24 frames to
FFmpeg and reads decoded frames to check the visual envelope. It closes the
pipes and waits for each child to exit. The 15-minute limit above does not
cover these streams.

The paid programme renderer has a separate timeout for each phase. After
sending the final frame and closing the input pipe, it waits up to 15
minutes by default for FFmpeg to exit. It stops the encoder if that wait
expires.

.. automodule:: fluctara.contracts.programme_passport
   :members:

.. automodule:: fluctara.programmes.build
   :members:

.. automodule:: fluctara.programmes.youtube_preview
   :members:

.. automodule:: fluctara.programmes.authenticity
   :members:

.. automodule:: fluctara.programmes.creator_pipeline
   :members:

.. automodule:: fluctara.audiovisual.film_media
   :members:

.. automodule:: fluctara.audiovisual.programme_video_media
   :members:
