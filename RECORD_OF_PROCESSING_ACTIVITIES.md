<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Record of processing activities
-->

# Verzeichnis der Bearbeitungstätigkeiten / Record of Processing Activities

**Controller:** Miroslav Šotek, ANULUM / Fortis Studio, Marbach SG, Switzerland
**Contact:** protoscience@anulum.li
**Platform:** Fluctara (app.fluctara.com / api.fluctara.com)
**Created:** 2026-04-04
**Last Updated:** 2026-12-31

Required under Art. 12 nDSG (Swiss Federal Act on Data Protection).

---

## 1. User Account Management

| Field | Value |
|-------|-------|
| **Purpose** | Account registration, authentication, user profile |
| **Data categories** | Email, display name, password hash, preferences, account status |
| **Data subjects** | Registered users |
| **Legal basis** | Contract performance (Art. 31(2)(a) nDSG) |
| **Retention** | Duration of account + 30 days after deletion request |
| **Recipients** | None (processed internally) |
| **Transfer abroad** | None |
| **Technical measures** | PBKDF2-SHA256 (600k iterations), HMAC tokens, HTTPS |

## 2. Health and Biometric Data Processing

| Field | Value |
|-------|-------|
| **Purpose** | Personalised audio entrainment protocols, biometric feedback |
| **Data categories** | Health conditions (epilepsy, pacemaker, heart, pregnancy, psychiatric), EEG bands, heart rate, HRV, birth data, chronotype, IAF, clinical assessment scores |
| **Data subjects** | Users who grant explicit consent |
| **Legal basis** | Explicit consent (Art. 6(6) + Art. 5 lit. c nDSG) |
| **Retention** | Duration of account or until consent withdrawal |
| **Recipients** | None (processed internally on the netcup-hosted server) |
| **Transfer abroad** | None (data stays in the EU — Germany) |
| **Technical measures** | HMAC pseudonymisation, audit logging, consent tracking with hash |
| **Sensitive data** | YES — besonders schützenswerte Personendaten |

## 3. Wearable Device Integration

This entry covers the [tracker’s saved readings](docs/manual/api/wellness-tracker.md).
Live feedback uses a separate input path. The [privacy policy](docs/site/privacy-policy.html)
describes the choices available to people who link a health account.

| Field | Value |
| --- | --- |
| **Purpose** | Import selected readings from a linked account for personal tracking and trends. |
| **Data categories** | Linked account identifier, access credentials, import permission and selected observations, such as heart rate, heart rate variability, sleep, steps, exercise, breathing rate or weight. |
| **Data subjects** | People who link Google Health, Oura, WHOOP, Withings or Polar to their tracker. |
| **Legal basis** | Explicit consent. The user selects the source and observation types in Fluctara and separately authorises access at the provider. |
| **Retention** | Withdrawal stops imports under that permission. Disconnect removes local access. Earlier readings remain until the user deletes them or erases the account. The tracker keeps a sealed digest of each deleted reading’s source key until account erasure to prevent reimport. |
| **Recipients** | The selected provider receives the credentials it issued, the requested data types and any supported date range. Withings receives the callback address and Polar a random member identifier. The tracker sends no readings back. |
| **Transfer abroad** | Processing locations depend on the provider. This record does not establish a transfer mechanism for any particular recipient. See the [FDPIC guidance on international transfers](https://www.edoeb.admin.ch/en/cross-border-transfer-of-personal-data). |
| **Technical measures** | HTTPS, account-bound authorisation, a separate check of the import permission and encrypted storage of account credentials and readings. |

Polar offers one permission for the whole account. The tracker requests
sleep and exercise records and retains the selected readings. Withings
users also need to unlink the app at Withings to revoke remote access.
See the [data flow](docs/trust/data-flow.md) for notices and deletion.

## 4. Entrainment Sessions

| Field | Value |
|-------|-------|
| **Purpose** | Record session history for personalisation and progress tracking |
| **Data categories** | Protocol ID, duration, EVS grade, state data, timestamps |
| **Data subjects** | All users who run sessions |
| **Legal basis** | Contract performance |
| **Retention** | Duration of account |
| **Recipients** | None |
| **Transfer abroad** | None |
| **Technical measures** | Database on the netcup-hosted server (Germany), HTTPS |

## 5. Clinical Assessments

| Field | Value |
|-------|-------|
| **Purpose** | Pre/post session wellness assessments, clinical outcome tracking |
| **Data categories** | Questionnaire responses, instrument scores, severity ratings |
| **Data subjects** | Users who complete assessments (voluntary) |
| **Legal basis** | Explicit consent (health-related data) |
| **Retention** | Duration of account or until consent withdrawal |
| **Recipients** | None |
| **Transfer abroad** | None |
| **Technical measures** | Stored as encrypted JSON, audit logged |
| **Sensitive data** | YES |

## 6. Usage Analytics

| Field | Value |
|-------|-------|
| **Purpose** | Product improvement, feature usage analysis |
| **Data categories** | Event type, value, metadata, timestamp |
| **Data subjects** | All users |
| **Legal basis** | Legitimate interest (Art. 31(1) nDSG) |
| **Retention** | 24 months |
| **Recipients** | None (internal analytics only, no third-party services) |
| **Transfer abroad** | None |
| **Technical measures** | Aggregated analysis, no individual targeting |

## 7. Security and Audit Logging

| Field | Value |
|-------|-------|
| **Purpose** | Security monitoring, abuse prevention, incident investigation |
| **Data categories** | User ID, action, resource type, IP address, timestamp, details |
| **Data subjects** | All users |
| **Legal basis** | Legitimate interest (security) |
| **Retention** | 12 months |
| **Recipients** | None |
| **Transfer abroad** | None |
| **Technical measures** | Append-only log, indexed for investigation |

## 8. Payment Processing

| Field | Value |
|-------|-------|
| **Purpose** | Sale of memberships and programmes, access to what was bought |
| **Data categories** | Order, payment and refund state, plan and billing dates, email address of a buyer without an account (encrypted). The buyer enters payment details at Polar; we store no card or bank data. |
| **Data subjects** | Members and buyers |
| **Legal basis** | Contract performance |
| **Retention** | 10 years (Art. 958f OR — Swiss commercial law) |
| **Recipients** | Polar Software, Inc., the seller. It receives from us the order and the identifier of the account or, for a purchase without an account, the email address of the buyer. The buyer enters the other contact and payment details there. |
| **Transfer abroad** | USA (Polar) — EU standard contractual clauses, module 2, in its data processing addendum of 9 June 2026 |
| **Technical measures** | Signed provider notices, sealed email addresses, no payment details on our server |

## 9. Email Communications

| Field | Value |
|-------|-------|
| **Purpose** | Account notifications, security alerts, service updates |
| **Data categories** | Email address, notification type, timestamp |
| **Data subjects** | All registered users |
| **Legal basis** | Contract performance (transactional) / Consent (marketing) |
| **Retention** | Duration of account |
| **Recipients** | WebHouse, s.r.o. (mail server and mailboxes) |
| **Transfer abroad** | Slovakia (EU) |

---

## Sub-Processors

| Processor | Purpose | Location | DPA Status |
|-----------|---------|----------|------------|
| netcup GmbH | Server hosting | Germany (EU) | Concluded 2026-11-16 (Art. 28 GDPR agreement) |
| WebHouse, s.r.o. | Email delivery and mailboxes | Slovakia (EU) | In force as part of the hosting contract (Art. 28 GDPR terms, version of 8 August 2026) |
| Polar Software, Inc. | Order data that it handles for us; it is an independent seller for the payment | USA | In force as part of its service terms (addendum of 9 June 2026) |
| GitHub, Inc. | Landing page hosting | USA | N/A (static site, no user data) |

---

## Data Protection Impact Assessment (DPIA)

A DPIA is recommended under Art. 22 nDSG due to:

- Large-scale processing of health data (besonders schützenswerte Personendaten)
- Biometric data processing (EEG, heart rate, HRV)
- Profiling for personalisation (chronotype, IAF calibration)

**Status:** NOT YET COMPLETED — scheduled for next review.

---

## Review Schedule

This record is reviewed and updated:

- When new data categories are introduced
- When new sub-processors are added
- At minimum every 12 months
- Next review: 2027-04-04
