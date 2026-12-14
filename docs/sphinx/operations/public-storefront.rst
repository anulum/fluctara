.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Direct-download public storefront operations

Direct-download Public Storefront
=================================

The public storefront sells approved pre-generated audio and audiovisual asset
sets without requiring a Fluctara application account. Each of the fifteen
programmes has an audio SKU containing WAV, FLAC, and MP3, and an audiovisual
SKU containing the same three files plus the 1080p30 H.264/AAC MP4. Fluctara
creates a guest Polar checkout, processes only verified provider events, and
delivers a passwordless vault link from the purchase email. The authenticated
app remains the primary product but is optional for a ready-made purchase; the
paid entitlement can be claimed into an account later.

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
* every purchased format exists in protected digest-addressed filesystem custody
  with matching digest, byte length, and media type;
* purchase recovery has been tested without account registration;
* consumer terms, tax treatment, the proprietary media licence, and the
  statutory-rights notice have current reviewed versions; and
* ``downloadable_artifact_sha256s`` equals the complete ordered set of
  ``source_master`` and ``encoded_variant`` assets sold for that exact projected
  programme version.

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

Channel film timelines
----------------------

Deterministic preview and mathematical-illustration timelines live in
:mod:`fluctara.audiovisual.film_timeline`.
:func:`~fluctara.audiovisual.film_timeline.four_oscillator_profile` defines the
180-second ``16:9`` oscillator study with six non-overlapping captions, and
:func:`~fluctara.audiovisual.film_timeline.app_trailer_profile` defines the
60-second ``16:9`` and 45-second ``9:16`` app-first trailer cuts. Every builder
and helper fails closed with
:exc:`~fluctara.audiovisual.film_timeline.TimelineError`:
:class:`~fluctara.audiovisual.film_timeline.CaptionCue` and
:class:`~fluctara.audiovisual.film_timeline.FilmProfile` reject booleans,
non-integers on frame dimensions and native frame rates (``24``, ``25``, ``30``,
``50``, ``60``), non-finite (``NaN``/``inf``) or non-positive durations,
mismatched ``vertical`` orientation flags, non-tuple or overlapping captions,
and blank text; :func:`~fluctara.audiovisual.film_timeline.coherence_control`,
:func:`~fluctara.audiovisual.film_timeline.order_parameter`,
:func:`~fluctara.audiovisual.film_timeline.oscillator_frame`, and
:func:`~fluctara.audiovisual.film_timeline.srt_timestamp` apply the same
finite-number and strict-integer guards while keeping
:func:`~fluctara.audiovisual.film_timeline.captions_as_srt` and
:func:`~fluctara.audiovisual.film_timeline.captions_as_transcript` independent
of the system clock.

Activation sequence
-------------------

1. Complete the product definition, proprietary media licence, tax, refund,
   withdrawal, support, privacy, and customer-communication review. Do not state
   an absolute no-refund rule: record the immediate-delivery request and notice,
   preserve mandatory statutory rights, and have the final customer wording
   reviewed for every offered territory.
2. Build or verify the fifteen audiovisual files with
   ``tools/build_offer_videos.py``. The video manifest binds every MP4 to its
   exact source audio, programme plan, renderer sources, codec contract, safety
   report, byte length, and SHA-256. Verify every final audio and video format
   outside the provider: regular-file status, byte length, media contract, and
   SHA-256 must match its catalogue asset passport. Run
   ``python tools/verify_offer_video_release.py`` as the final identity gate;
   it recomputes every build identity from the current plan, WAV digest, safety
   report, and renderer-source digests after the media checks pass.
3. Stage the complete set with ``tools/stage_release_custody.py`` into a
   service-readable, non-public filesystem root under the content-addressed
   path ``<root>/<sha256[0:2]>/<sha256>``. Verify the staged set with ``--check``
   and back it up independently from the application database. A complete shelf
   contains sixty assets: forty-five audio files and fifteen MP4 files.
4. Create the Polar product and fixed price under the approved merchant account.
   Map the reviewed local ``sku_id`` to that exact provider product. Do not add a
   provider-hosted downloadable benefit or durable Checkout Link.
5. Configure the server-only absolute asset root, webhook secret, Polar token,
   product map, complete SKU-to-asset-set map, access URL, download URL, and
   dedicated commerce custody key. Never place these values in the public
   manifest or generated site. The service account may read but not rewrite the
   asset root, and nginx must not expose it through an alias. The delivery map
   is derived without transcription from ``offer_skus.json``::

      jq -c '[.skus[] | {key: .sku_id, value: .entitles}] | from_entries' \
        operations/catalogue/offer_skus.json

   Store that exact output as ``FLUCTARA_COMMERCE_DELIVERY_ASSETS_JSON``.
   Import the exact reviewed programme, asset and SKU projections through the
   append-only domain store, then prove database parity before enabling checkout::

      python tools/import_offer_catalogue.py
      python tools/import_offer_catalogue.py --check

   The command reads ``FLUCTARA_DB_URL`` and ``FLUCTARA_COMMERCE_OWNER_ID``.
   It is replay-safe and refuses orphaned assets, incomplete SKU pairs, inactive
   versions, or any database drift from the reviewed source projections.
6. Add the complete v3 approval block to the public manifest and rebuild with
   ``python tools/public_catalogue_site.py build`` using the exact projection
   and review time.
7. Run the catalogue validator, public-site gate, and a browser journey through
   guest checkout, signed paid webhook, one-use email link, vault session,
   digest-verified full and range download, recovery, and optional account claim. Confirm
   that no app login is required and that raw email does not enter the provider
   event journal.
8. Set ``FLUCTARA_COMMERCE_PURCHASE_ACCESS_URL`` to the API-hosted one-use
   exchange directory
   ``https://api.fluctara.com/api/v1/public-purchases/access-link/`` (also the
   code default), and keep ``FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL`` on a page
   that exists — by default the API confirmation page
   ``https://api.fluctara.com/api/v1/public-purchases/confirmation``. Earlier
   defaults pointed both at website pages that were never built. The bearer
   is immediately exchanged for a 30-minute ``HttpOnly``, ``Secure``,
   ``SameSite=Lax`` vault cookie and removed from the browser URL. Lax rather
   than Strict, because the link is opened from a mail client: browsers
   withhold a Strict cookie from the redirect that follows a cross-site
   navigation, so the vault would find no session. Ensure both
   nginx and application access logs redact or suppress the bearer path.
9. Publish only under separate deployment authority. Verify the exact deployed
   revision and complete one approved end-to-end delivery check.

Customer journey and recovery
-----------------------------

The customer enters an email on the public programme page. The backend creates a
one-time Polar checkout; the public site never handles card data. A verified
``order.paid`` webhook activates an encrypted-email, digest-token purchase
record and queues a one-use vault link. Exchanging that link creates a short
session listing the complete immutable purchased set. Each authorisation verifies
that the requested asset belongs to that set. The first access to an unchanged
protected file in each process verifies its exact length and SHA-256; later
requests reuse that result only while the device, inode, length, modification
time, and change time remain identical. The returned guest URL lasts no more
than two hours and never beyond the ninety-day purchase-access window measured
from the signed paid event. Every request through that URL rechecks purchase,
the absolute access window, and entitlement revocation before streaming the
requested range. Recovery gives the same public response whether or not an
eligible purchase exists and never extends the absolute window.

A non-public root, unlisted content-addressed paths, passwordless sessions, and
short signed URLs keep crawlers and harvesters away from the origin. The URLs are
bearer credentials and access logs must redact their token path component. These
controls do not constitute DRM and cannot prevent an authorised buyer from
copying a file after delivery. The service must not claim otherwise.

If checkout or delivery is unhealthy, remove the price approval from the
manifest or set the publication state to ``disabled``, regenerate, validate,
and deploy under the normal authority boundary. Do not replace the durable link
with a temporary session, redirect customers through the Fluctara app, invent a
fallback price, expose the bucket, or upload a different file under the old
digest. Provider order records remain with the provider and must not be deleted
as an outage response.

Audiovisual timeline module reference
-------------------------------------

The section below renders the native Python API reference for deterministic
channel-film profiles, timeline guards, and companion caption formatting.

.. automodule:: fluctara.audiovisual.film_timeline
   :members:

References
----------

The provider contracts are documented in Polar's `Create checkout session
<https://polar.sh/docs/api-reference/checkouts/create-session>`_ and
`order.paid webhook
<https://polar.sh/docs/api-reference/webhooks/order.paid>`_ documentation.
