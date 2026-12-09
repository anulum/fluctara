# Verzeichnis der Bearbeitungstätigkeiten / Record of Processing Activities

**Controller:** Miroslav Šotek, ANULUM / Fortis Studio, Marbach SG, Switzerland
**Contact:** protoscience@anulum.li
**Platform:** Fluctara (app.fluctara.com / api.fluctara.com)
**Created:** 2026-04-04
**Last Updated:** 2026-11-18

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

| Field | Value |
|-------|-------|
| **Purpose** | Receive biometric data from wearable devices for real-time feedback |
| **Data categories** | Heart rate, HRV, sleep data, activity data (varies by provider) |
| **Data subjects** | Users who connect wearable devices via OAuth |
| **Legal basis** | Explicit consent (OAuth authorisation) |
| **Retention** | Duration of account or until device disconnected |
| **Recipients** | Data received FROM providers (Fitbit/Google, Oura, Garmin, Polar, Withings, WHOOP, Huawei, Samsung, Terra). We do not send user data TO them. |
| **Transfer abroad** | Provider APIs may be in USA — covered by Swiss-US DPF |
| **Technical measures** | OAuth tokens, HTTPS, minimal data scope |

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
| **Purpose** | Subscription billing, invoicing |
| **Data categories** | Subscription status, plan, billing dates. Payment card details handled entirely by Stripe — we do not store card numbers. |
| **Data subjects** | Paid subscribers |
| **Legal basis** | Contract performance |
| **Retention** | 10 years (Art. 958f OR — Swiss commercial law) |
| **Recipients** | Stripe, Inc. (payment processor) |
| **Transfer abroad** | USA (Stripe) — Swiss-US Data Privacy Framework |
| **Technical measures** | Stripe PCI-DSS Level 1 certified |

## 9. Email Communications

| Field | Value |
|-------|-------|
| **Purpose** | Account notifications, security alerts, service updates |
| **Data categories** | Email address, notification type, timestamp |
| **Data subjects** | All registered users |
| **Legal basis** | Contract performance (transactional) / Consent (marketing) |
| **Retention** | Duration of account |
| **Recipients** | Email delivery via server-side (no third-party email service currently) |
| **Transfer abroad** | None |

---

## Sub-Processors

| Processor | Purpose | Location | DPA Status |
|-----------|---------|----------|------------|
| netcup GmbH | Server hosting | Germany (EU) | Concluded 2026-11-16 (Art. 28 GDPR agreement) |
| Stripe, Inc. | Payment processing | USA | REQUIRED — obtain |
| Google LLC | Font delivery (CSS) | USA | N/A (no PII transferred — CSS only) |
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
