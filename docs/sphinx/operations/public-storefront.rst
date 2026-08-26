.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Direct-download public storefront operations

Direct-download Public Storefront
=================================

The public storefront sells an approved pre-generated audio asset without
requiring a Fluctara application account. Fluctara creates a guest Polar
checkout, processes only verified provider events, and delivers a passwordless
vault link from the purchase email. The authenticated app remains optional and
the paid entitlement can be claimed into an account later.

This runbook does not authorise a live product, price, file upload, provider
mutation, deployment, or public offer. Those actions require the owner's exact
commercial, legal, and release approvals.

Publication authority
---------------------

``docs/site/data/public_catalogue.json`` is the only publication manifest. An
approved programme is bound to the exact catalogue projection digest and source
content digest. A price block must additionally prove all of the following:

* the owner approved the offer and its current validity window;
* the Polar product and price exist;
* ``purchase_endpoint`` is the exact public Fluctara guest-purchase route;
* the SKU has a tested dynamic Polar checkout and verified paid webhook;
* the exact object exists in private S3-compatible custody with matching digest,
  byte length, and media type;
* purchase recovery has been tested without account registration;
* consumer terms, tax treatment, the proprietary media licence, and the
  statutory-rights notice have current reviewed versions; and
* ``downloadable_artifact_sha256`` equals a ``source_master`` or
  ``encoded_variant`` asset in that exact projected programme version.

The generator rejects an unrecognised provider, a durable provider link in place
of the guest endpoint, stale approval, public-object custody, missing legal or
recovery review, digest mismatch, or a price on a withdrawn or superseded
programme. The disabled manifest remains empty and produces no Product Offer or
purchase action.

The generated form posts directly to
``https://api.fluctara.com/api/v1/public-purchases/checkout``. This is a normal
top-level HTML form navigation, so it remains usable without JavaScript or a
static-host reverse proxy. The backend admits only the exact reviewed public
web origin, while the static-site CSP keeps ``connect-src 'none'`` and limits
``form-action`` to self plus ``https://api.fluctara.com``.

Public showcase boundary
------------------------

The landing page includes self-hosted static studies of phase geometry,
simulated cymatics, and visual-stimulus design. Each study is classified in its
caption and remains meaningful without JavaScript or motion. The showcase is an
explanatory and artistic surface; it is not measurement, efficacy evidence, a
physical cymatics record, or a calibrated visual dose.

A dedicated video channel is preparatory only until the owner separately
approves the channel and each release. Future platform-hosted videos are
transcoded previews for discovery and education. They must retain captions,
static alternatives, stimulus intent and safety context, and must never be
presented as the exact downloadable programme or calibrated delivery surface.

Activation sequence
-------------------

1. Complete the product definition, proprietary media licence, tax, refund,
   withdrawal, support, privacy, and customer-communication review. Do not state
   an absolute no-refund rule: record the immediate-delivery request and notice,
   preserve mandatory statutory rights, and have the final customer wording
   reviewed for every offered territory.
2. Verify the final file outside the provider: regular-file status, byte length,
   format, and SHA-256 must match the catalogue asset passport.
3. Upload the object to a private Hetzner S3-compatible bucket under the
   content-addressed key. Disable public access and bucket listing. Store the
   SHA-256 as object metadata and verify it together with byte length and media
   type through ``HEAD`` before any signed ``GET`` is issued.
4. Create the Polar product and fixed price under the approved merchant account.
   Map the reviewed local ``sku_id`` to that exact provider product. Do not add a
   provider-hosted downloadable benefit or durable Checkout Link.
5. Configure the server-only object credentials, endpoint, region, bucket,
   prefix, short URL lifetime, webhook secret, Polar token, product map, delivery
   asset map, access URL, and dedicated commerce custody key. Never place these
   values in the public manifest or generated site.
6. Add the complete v2 approval block to the public manifest and rebuild with
   ``python tools/public_catalogue_site.py build`` using the exact projection
   and review time.
7. Run the catalogue validator, public-site gate, and a browser journey through
   guest checkout, signed paid webhook, one-use email link, vault session,
   metadata-verified download, recovery, and optional account claim. Confirm
   that no app login is required and that raw email does not enter the provider
   event journal.
8. Publish only under separate deployment authority. Verify the exact deployed
   revision and complete one approved end-to-end delivery check.

Customer journey and recovery
-----------------------------

The customer enters an email on the public programme page. The backend creates a
one-time Polar checkout; the public site never handles card data. A verified
``order.paid`` webhook activates an encrypted-email, digest-token purchase
record and queues a one-use vault link. Exchanging that link creates a short
session. Each download request verifies exact private-object metadata and then
returns a short presigned URL. Recovery gives the same public response whether
or not an eligible purchase exists.

Private buckets, unlisted content-addressed keys, passwordless sessions, and
short presigned URLs keep crawlers and harvesters away from the origin. They do
not constitute DRM and cannot prevent an authorised buyer from copying a file
after delivery. The service must not claim otherwise.

If checkout or delivery is unhealthy, remove the price approval from the
manifest or set the publication state to ``disabled``, regenerate, validate,
and deploy under the normal authority boundary. Do not replace the durable link
with a temporary session, redirect customers through the Fluctara app, invent a
fallback price, expose the bucket, or upload a different file under the old
digest. Provider order records remain with the provider and must not be deleted
as an outage response.

References
----------

The provider contracts are documented in Polar's `Create checkout session
<https://polar.sh/docs/api-reference/checkouts/create-session>`_ and
`order.paid webhook
<https://polar.sh/docs/api-reference/webhooks/order.paid>`_ documentation.
Hetzner documents `private objects and presigned URLs
<https://docs.hetzner.com/storage/object-storage/faq/buckets-objects/>`_ and its
`S3-compatible library endpoints
<https://docs.hetzner.com/storage/object-storage/getting-started/using-libraries/>`_.
