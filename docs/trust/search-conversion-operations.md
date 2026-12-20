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

The `purchase-programme` event is present on active download checkout controls.
It records activation of the control, not a completed payment or file delivery;
those require the provider and fulfilment records. Measurement remains disabled.

The footer's recommendation controls use the rendered canonical page URL, excluding
query strings and fragments. Copy link writes to the clipboard only after activation;
if access is unavailable, a selected text field supports manual copying. Share opens
the device's native sharing interface where supported. Email a link opens a draft
without a preset recipient and remains available without JavaScript. These controls
do not record conversion events or embed social-network widgets. Cancelling native
sharing does not trigger another action.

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
python -m tools.public_seo_site validate --site docs/site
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

## Structured data

Every indexable route carries exactly one `application/ld+json` block, built by
`tools/public_structured_data.py` and enforced byte-for-byte in meaning (not in
formatting) by `tools/public_seo_site.py`. The graph states only the publisher,
the site, and the page itself, and it restates the page's own title, description,
and canonical URL rather than asserting anything additional.

The following are forbidden and are covered by fail-closed negative controls:
`Offer`, `Product`, `AggregateRating`, `Review`, `SoftwareApplication`,
`HealthApplication`, `MedicalEntity`, and `SearchAction`. A `SearchAction` would
advertise a site search that does not exist; the rest would assert commercial,
clinical, or reputational evidence that the product does not have. Draft
`noindex` pages and the custom 404 carry no structured data at all.

The block is a data element, not an executable script, so it neither requires
nor received any Content-Security-Policy relaxation. `script-src 'self'` is
unchanged and every other inline script stays forbidden.

## IndexNow

The site publishes an IndexNow ownership key at `/<key>.txt`. The key is public
by construction — the protocol proves host control by serving it back — so it
lives in the governed projection, not the credential vault. Rotation means
changing the constant in `tools/public_seo_site.py`, rebuilding, redeploying,
removing the superseded key file, and only then submitting under the new key.
Validation fails closed when the key file is missing, altered, or when a
superseded key file is left behind.

Submission is an outbound publication to third-party endpoints and stays
owner-gated. Submit only canonical URLs that are already live and indexable, and
never a `noindex` route.

## Text and data mining reservation

The site reserves text and data mining under Article 4(3) of Directive (EU) 2019/790
(owner orders of 2026-10-19 and 2026-10-20) in three machine-readable places, all
written and checked by `tools/public_seo_site.py`: `robots.txt` gives every
training or dataset crawler in `AI_TRAINING_CRAWLERS` its own `Disallow: /` group
and adds the IETF AI Preferences usage group `User-agent: __usage_ai-training` with
`Disallow: /` (Microsoft honours it from 2027-02-01 in place of NoArchive/NoCache;
grounding has no robots.txt form and stays allowed),
`/.well-known/tdmrep.json` states the W3C TDM Reservation Protocol reservation for
the whole origin, and every page carries `<meta name="tdm-reservation" content="1">`.
Search crawlers and the agents that fetch a page for a person stay under `*`, so the
site remains findable in search and in AI search. The Pages workflow publishes the
dot-directory with `include-hidden-files: true`; without it the upload drops
`.well-known`. The reservation works from the day it is published and does not change
the licence of the repository's code.

## Application-surface exclusion

`app.fluctara.com` is the working application, not a public search surface. It is
excluded at three independent layers: `robots.txt` states the rule, the root
layout emits `noindex, nofollow`, and the host sends `X-Robots-Tag`. Crawling is
deliberately *permitted* there — a blanket `Disallow: /` would prevent a crawler
from ever reading the `noindex`, and the application is linked from
`fluctara.com`, so a blocked URL could still be indexed as a bare URL. Several of
its routes (`verify-email`, `reset-password`, `unsubscribe`, `mail/preferences`)
are addressed from transactional email and must never appear in a result page.

## Search-service ownership

The dated service entries in `operations/search/registry.toml` record the last verified
provider state. A local ownership file alone does not prove account access or indexing.
Google and Bing have existing verified properties; reuse those properties and the
canonical `https://fluctara.com/sitemap.xml` rather than creating duplicate registrations.
The `www` sitemap redirects to that canonical address.

After an authorised public release, validate the live sitemap and every submitted URL
before resubmitting it through Search Console and Bing Webmaster Tools. For Seznam,
publish the sitemap address in `robots.txt`; its Webmaster console provides crawl and
index observations. Submit changed public canonical URLs through one IndexNow endpoint:
participating engines share the notification, so per-engine duplicate submissions are
unnecessary. HTTP 200 confirms receipt; HTTP 202 means ownership validation is pending.
Neither response establishes indexing. Google indexing requests use Search Console,
not IndexNow. Never include application, account, order or token-bearing download URLs.

Retain dated submission receipts separately from discovered and indexed page counts.
Review those counts and exclusion reasons after the providers refresh their reports;
do not treat an intentional redirect or a waiting crawl as a failed submission.
Account login, property creation, verification, sitemap submission, API access, data
export and provider mutation require owner authority. The owner authorised the
2026-09-06 discovery refresh; this is not authority for unrelated accounts or analytics.
Store no credential or verification secret in this registry or dashboard.

Provider references: [Google sitemap submission](https://support.google.com/webmasters/answer/7451001),
[Bing sitemaps](https://www.bing.com/webmasters/help/sitemaps-3b5cf6ed),
[Seznam sitemap discovery](https://o-seznam.cz/napoveda/vyhledavani/seznambot/sitemap-xml/),
and [IndexNow receipt semantics](https://www.indexnow.org/documentation).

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
