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
requiring a Fluctara application account. Polar hosts checkout and the personal
download benefit. The authenticated Fluctara app remains a separate, optional
experience for supported adaptive playback and account continuity.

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
* ``purchase_url`` is a durable Polar Checkout Link, not a temporary checkout
  session or an authenticated Fluctara route;
* a Polar downloadable-file benefit exists; and
* ``downloadable_artifact_sha256`` equals a ``source_master`` or
  ``encoded_variant`` asset in that exact projected programme version.

The generator rejects an unrecognised provider, app-hosted purchase route,
temporary session URL, stale approval, missing benefit, digest mismatch, or
price on a withdrawn or superseded programme. The disabled manifest must remain
empty and produces no Product Offer or purchase action. In that state, both
landing-page primary actions become a first-release email link and the catalogue
indexes present the same availability path. They must not lead with a direct-
download label until at least one exact programme has a current approved price
and delivery benefit.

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

1. Complete the product definition, licence, tax, refund, withdrawal, support,
   privacy, and customer-communication review.
2. Verify the final file outside the provider: regular-file status, byte length,
   format, and SHA-256 must match the catalogue asset passport.
3. Create the Polar product and fixed price under the approved merchant account.
4. Upload that exact file as a downloadable benefit. Confirm its provider-side
   review and exercise delivery to a controlled purchase email.
5. Create a durable Checkout Link for the exact product. Record only its public
   ``https://polar.sh/api/v1/checkout-links/polar_cl_.../redirect`` URL; never
   record credentials, payment details, or a customer's personal download URL.
6. Add the complete approval block to the public manifest and rebuild with
   ``python tools/public_catalogue_site.py build`` using the exact projection
   and review time.
7. Run the catalogue validator, public-site gate, and a browser journey from the
   landing shelf through the programme page to provider checkout. Confirm that
   no Fluctara login is encountered. Also confirm that the landing primary CTA
   changes from availability email to direct programme discovery only for the
   approved-offer build.
8. Publish only under separate deployment authority. Verify the exact deployed
   revision and complete one approved end-to-end delivery check.

Customer journey and recovery
-----------------------------

The customer opens the public programme page, follows the durable Checkout
Link, pays through Polar, and receives access to the personal download through
the purchase email and Polar customer portal. The public site never handles card
data or personal download URLs. The file's published SHA-256 lets the customer
or support identify the delivered asset.

If checkout or delivery is unhealthy, remove the price approval from the
manifest or set the publication state to ``disabled``, regenerate, validate,
and deploy under the normal authority boundary. Do not replace the durable link
with a temporary session, redirect customers through the Fluctara app, invent a
fallback price, or upload a different file under the old digest. Provider order
records remain with the provider and must not be deleted as an outage response.

References
----------

The provider contracts are documented in Polar's `Checkout Links
<https://polar.sh/docs/features/checkout/links>`_, `file downloads
<https://polar.sh/docs/features/benefits/file-downloads>`_, and `Customer Portal
<https://polar.sh/docs/features/customer-portal/introduction>`_ documentation.
