.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Public reliability and correction ledger

Public reliability and correction ledger
========================================

The static ``/reliability/`` route is generated only from
``docs/site/data/public_reliability.json``. Its tracked state is disabled and
empty. Private incident records, logs, security findings, user data, source
paths, operational identifiers, and test fixtures are not publication input.

Publication contract
--------------------

An approved projection must bind the exact source and disclosure-policy
digests. Both owner and security reviewers approve the exact redacted object.
The public delay must elapse before generation, and every record carries a
review expiry plus a last status-check time. A status older than the policy's
freshness window remains visible with an explicit stale warning; it is never
silently presented as current.

Records cover only aggregate release quality, known issues, corrections,
withdrawals, compatibility, incident recovery, and evidence changes. Incident
detail is constrained to ``aggregate_redacted_only`` and the public data class
to ``aggregate_redacted_non_exploit``. The generator rejects private locators
and does not expose an endpoint that can query the operational evidence store.

Correction custody
------------------

Revision one has no predecessor. Every later revision supplies the previous
revision digest and a complete, ascending correction history. The most recent
history digest must match that predecessor. This preserves the public history
instead of replacing an inconvenient earlier statement.

Local verification
------------------

Build and validate the exact static output with::

   python tools/public_reliability_site.py build \
     --publication docs/site/data/public_reliability.json --site docs/site
   python tools/public_reliability_site.py validate \
     --publication docs/site/data/public_reliability.json --site docs/site
   python tools/public_site_gate.py --site docs/site

Schema validation uses
``schemas/fluctara.public-reliability-publication.v1.schema.json``. Enabling a
projection, publishing incident content, deploying the site, or changing the
repository's visibility remains a separate owner-authorised action.
