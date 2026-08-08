<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Search and conversion operations runbook
-->

# Search and conversion operations

This runbook governs the public-site registry, aggregate conversion observations,
search-service ownership boundaries, experiments, indexability checks, and editorial
review. It does not promise ranking, indexing, traffic, sales, or programme outcomes.

## Operating boundary

The public JavaScript emits one ephemeral first-party `fluctara:conversion` browser
event. It writes no cookie or browser storage and makes no network request. The tracked
measurement state is `disabled`. A collector may be added only after separate owner
authority, a named lawful purpose, consent-before-load proof where required, a registered
destination, retention and deletion rules, and a real-browser rejected-consent network
test.

Only daily counts by registered page and event may enter the observation file. Do not
write raw search queries, URLs with query strings, IP addresses, user or session IDs,
device identifiers, contact details, account/profile attributes, payment/support data,
audio history, health/clinical facts, physiology, or sensor signals. Do not join search,
conversion, or experiment data to any such source.

## Routine commands

Run these commands from the repository root:

```bash
python -m tools.public_search_operations validate
python -m tools.public_search_operations dashboard --as-of "$(date -u +%F)" --output /tmp/fluctara-search-dashboard.json
python -m tools.public_search_operations self-test
python tools/public_seo_site.py validate --site docs/site
python tools/public_site_gate.py --site docs/site
```

The generated dashboard keeps `observed_conversions` and `inferred_conversions` in
separate objects. `zero_data` is an expected mode. Never copy an inferred value into an
observed row, replace missing data with an estimate, or interpret a click as a purchase.

## Observation intake

An observed row is an aggregate count for one day, registered page, and registered event.
Its source must be the registered `approved_first_party_daily_aggregate` export. An
inferred row must name its method, interval, and caveat. Any unregistered field fails
validation. Keep the tracked file in `zero_data` until an approved collection path
produces real aggregate evidence.

## Experiments

The experiment registry is empty. Adding a draft does not authorise fielding. Activation
requires a frozen variant, owner, start/stop rules, consent and privacy review, sample and
bias controls, and separate owner authority for public mutation or external processors.
Observed and inferred results remain separate, including after an experiment ends.

## Search-service ownership

The local Google verification file is a repository fact only; it does not prove live
property ownership, verification, indexing, or access. Bing is not configured. Account
login, property creation, verification, sitemap submission, API access, data export, and
provider mutation require separate owner authority. Store no credential or verification
secret in this registry or dashboard.

<a id="alert-crawl-failure"></a>
## Alert: crawl failure

Owner: FLUCTARA web owner. Stop publication, reproduce with `public_site_gate.py`, repair
the exact broken route/resource contract, and rerun SEO plus site validation.

<a id="alert-indexability-drift"></a>
## Alert: indexability drift

Owner: FLUCTARA web owner. Compare the built HTML inventory with the generated sitemap,
robots rules, canonical URLs, and noindex set. Do not submit an unverified sitemap.

<a id="alert-not-found-drift"></a>
## Alert: not-found drift

Owner: FLUCTARA web owner. Confirm the custom 404 remains noindex, absent from the
sitemap, free of canonical/structured data, and served with the intended status by the
authorised host.

<a id="alert-structured-data-drift"></a>
## Alert: structured-data drift

Owner: FLUCTARA evidence owner. Stop publication when structured data differs from visible
content, claims an unavailable offer, or adds review/rating evidence that does not exist.

<a id="alert-content-review-due"></a>
## Alert: content review due

Owner: FLUCTARA editorial owner. Review the named page against current product, evidence,
privacy, legal, accessibility, and support truth. Update `last_reviewed` only after the
content itself is checked; never silence the alert by changing the date alone.

<a id="alert-external-data-unavailable"></a>
## Alert: external data unavailable

Owner: FLUCTARA owner. Treat unavailable Search Console or Bing data as unknown. Do not
infer indexing, ranking, impressions, clicks, or conversions from the local artifact.
Account access or provider mutation remains a separately authorised operation.

## Editorial review and decay

The registry assigns each page an owner, query group, last-reviewed date, and bounded
review interval. The routine command supplies the current UTC date, and the dashboard marks
a page due when `as_of` reaches that interval. A due alert is an editorial work item, not
evidence that the content is false. Material claim,
offer, privacy, safety, accessibility, or legal changes reopen review immediately even if
the interval has not elapsed.
