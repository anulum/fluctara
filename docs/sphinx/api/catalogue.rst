.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — catalogue documentation

Public Catalogue Projection
===========================

The catalogue projection is an anonymous, read-only view over one explicitly
configured programme-catalogue owner. Set ``FLUCTARA_CATALOGUE_OWNER_ID`` to
that owner identity. If it is absent or blank, the API returns an empty
projection and does not fall back to another tenant.

This surface does not mutate programme records or a payment provider. It does
not activate a pricing experiment, approve a price, create a provider product
or price, personalise pricing, issue an entitlement, or charge a customer.

Projection Rules
----------------

Every product binds one exact ``programme_id`` and immutable ``version``. The
projection reports draft, partial, available, withdrawn, and superseded states
separately. An active version is available only when it has a
``source_master`` or ``encoded_variant`` deliverable; artwork and documents
remain visible metadata but cannot make a product eligible.

Locale resolution uses the requested locale when the version declares it.
Otherwise it returns the first locale from the source contract's sorted locale
tuple and sets ``locale_fallback=true``. Currency selection is exact and never
converts an amount.

Local Price Boundary
--------------------

An exact-currency local SKU is projected as ``experimental_unapproved`` with a
fixed, non-personalised assignment basis. Every price response keeps these
literal boundaries:

* ``owner_approved=false``
* ``local_only=true``
* ``provider_product_created=false``
* ``provider_price_created=false``

When no exact-currency local SKU exists, price state is ``absent``. Structured
data is a closed Schema.org ``Product`` record and cannot contain ``Offer`` or
price fields.

Collections and Evidence
------------------------

Collections retain ordered exact-version member keys. Empty collections are
``empty``. A collection becomes ``unavailable_partial`` when a referenced
product is missing or not available; historical withdrawn and superseded
members are not silently removed.

Evidence state is capped by immutable source metadata and remains explicitly
unqualified. ``evidence_qualified`` is always false and app unlock state is
``not_configured``.

Caching and Invalidation
------------------------

The bounded in-process cache keys the complete source catalogue digest,
requested locale, requested currency, and projection policy version. Any
source mutation produces a different key, so an old projection is not reused.
Responses carry a full projection-digest ``ETag`` and
``Cache-Control: public, no-cache``. A matching ``If-None-Match`` returns
``304 Not Modified`` with no body.

HTTP API
--------

Only ``GET`` is public:

* ``GET /api/v1/catalogue``
* ``GET /api/v1/catalogue/products/{programme_id}/{version}``
* ``GET /api/v1/catalogue/collections/{collection_id}``

The optional ``locale`` and ``currency`` query parameters default to
``en-US`` and ``CHF`` and require their exact contract shapes. Missing exact
products or collections return ``404``.

Python API
----------

.. automodule:: fluctara.contracts.catalogue_projection
   :members:

.. automodule:: fluctara.catalogue.projection
   :members:

.. automodule:: fluctara.api.v1.catalogue
   :members:
