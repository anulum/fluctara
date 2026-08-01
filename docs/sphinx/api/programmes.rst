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
