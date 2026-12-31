<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Privacy summary
-->

# Privacy Policy — Fluctara

**Effective date:** 2026-04-04
**Last updated:** 2026-12-30

The [published policy](https://fluctara.com/privacy-policy.html) gives the details, among them the
retention of each kind of record. This file is a short form for readers of the repository. Where the
two differ, the published policy applies.

## Controller

Miroslav Šotek / ANULUM, Fortis Studio
Marbach SG, Switzerland
protoscience@anulum.li

## What we collect

| Data category | Examples | Purpose | Retention |
|--------------|---------|---------|-----------|
| **Account** | Email, display name | Authentication, communication | Until account deletion |
| **Session telemetry** | EVS scores, protocol parameters, timestamps | Entrainment optimisation, recommendations | Until account deletion |
| **Biometric** | Heart rate (BPM), HRV (RMSSD), EEG band power | Closed-loop entrainment, research analytics | Until account deletion or consent withdrawal |
| **Device identifiers** | Device type; the address or serial number you enter for a connection | Device connection | Until account deletion |

## Saved readings from linked accounts

You can link Google Health, Oura, WHOOP, Withings or Polar to the tracker.
You choose what to import and sign in at the provider. The provider learns
that you use Fluctara. We request your chosen data from the provider without
sending it your readings. Polar offers one permission for the whole account. We request sleep
and exercise records and keep only the readings you selected.

You can withdraw permission to stop imports. Disconnecting removes local
access. If you use Withings, also unlink the app in your Withings account.
Earlier readings stay in your tracker until you delete them or erase your
account. When you delete an imported reading, an encrypted digest of its
source key prevents the next sync from restoring it. Account erasure removes
that record too. See [tracker controls](docs/manual/api/wellness-tracker.md).

## How we process biometric data

Biometric data is classified as **special category data** under GDPR Art. 9 and Swiss FADP.

- Processing is based on **explicit consent** (GDPR Art. 9(2)(a)).
- Consent is granular: users choose which biometric streams to enable.
- Consent can be withdrawn at any time via `/api/v1/privacy/consent/withdraw/{purpose}` or the app settings.
- Stored readings stay linked to your account so that you can see, export and erase them. They are **not pseudonymised** in the database. Research records replace the account identifier with a keyed HMAC-SHA256 reference.
- Raw biometric streams are processed in memory during sessions and are **not persisted** unless the user explicitly enables session recording.

## Data storage and security

- All server-side data is stored on a server in Germany (EU), hosted by netcup GmbH (Karlsruhe, Germany) under an Art. 28 GDPR data processing agreement.
- Data at rest: the application encrypts the records of its health, clinical, sleep and session-analysis stores with AES-256-GCM before it writes them to the database. The key is kept outside the database. Other records, such as the account and mail preferences, are not encrypted by the application, and we do not claim that the disk of the server is encrypted.
- Data in transit: TLS 1.2+ for all API and WebSocket connections.
- Passwords: PBKDF2-HMAC-SHA256 with 600,000 iterations and per-user salt.
- API authentication: HMAC-signed bearer tokens with expiry.
- Rate limiting on all authentication endpoints.

## Your rights

Under GDPR and Swiss FADP, you have the right to:

- **Access** your data — `GET /api/v1/privacy/export` or `GET /api/v1/data/export`
- **Rectify** inaccurate data — `PATCH /api/v1/personalization/profile`
- **Erase** your data — `DELETE /api/v1/privacy/data` or `DELETE /api/v1/data/user`
- **Withdraw consent** — `POST /api/v1/privacy/consent/withdraw/{purpose}`
- **Port** your data — export available in JSON format
- **Object** to processing — contact protoscience@anulum.li

Requests are processed within 30 days.

## Third-party services

Fluctara does **not** share biometric data with third parties. Linked
providers receive requests for the readings you choose. These services
support hosting, email, sales and development.

| Service | Data | Purpose |
|---------|------|---------|
| netcup GmbH (Germany) | All server-side data | Infrastructure hosting |
| WebHouse, s.r.o. (Slovakia) | Address and content of the email that we send and receive | Email delivery and mailboxes, under an Art. 28 GDPR data processing agreement |
| Polar Software, Inc. (USA) | What you enter at its checkout; from us the order and the identifier of your account or, for a purchase without an account, the email address that you gave us | Seller of programmes and memberships, under its own privacy policy |
| Let's Encrypt | Domain name | TLS certificates |
| GitHub | Source code, CI logs | Development, deployment |

## Research use

Anonymised, aggregate data may be used for research purposes. Individual-level data is never shared without explicit, informed consent and ethics board approval.

## Children

Fluctara is not intended for users under 16. We do not knowingly collect data from minors.

## Changes

Material changes to this policy will be communicated via email and in-app notification at least 14 days before taking effect.

## Contact

For privacy enquiries: protoscience@anulum.li
Data Protection: Miroslav Šotek, Marbach SG, Switzerland
