Privacy & Notifications
=======================

This page covers the GDPR/privacy compliance API and the notification
delivery system.

Privacy & Consent Management
-----------------------------

**Module:** ``src/fluctara/api/v1/privacy.py``
**Prefix:** ``/api/v1/privacy``

The privacy API implements GDPR-style consent management, data export
(right of access), data deletion (right to erasure), record
anonymization, and a per-user audit log. All endpoints are ORM-backed
via ``ORMPrivacyEngine``.

.. list-table::
   :header-rows: 1
   :widths: 10 35 20 35

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/consent``
     - ``ConsentRequest``
     - Record a consent decision. Accepts user ID, purpose string,
       granted boolean, and optional consent text. Creates a
       timestamped, immutable consent record.
   * - GET
     - ``/consent/{user_id}``
     - ---
     - Retrieve all consent records for a user, ordered by timestamp.
       Returns an array of consent objects.
   * - POST
     - ``/consent/{user_id}/withdraw/{purpose}``
     - ---
     - Withdraw consent for a specific purpose. The original grant
       record is preserved; a new withdrawal record is appended.
       Returns ``{"withdrawn": true}`` on success or
       ``{"withdrawn": false}`` if no matching consent was found.
   * - GET
     - ``/export/{user_id}``
     - ---
     - Export all user data as a structured JSON bundle (right of
       access). Includes profile, session history, biometric data,
       preferences, and consent records.
   * - DELETE
     - ``/data/{user_id}``
     - ---
     - Delete all personally identifiable data for a user (right to
       erasure). Anonymizes or removes records across all tables.
       Returns a summary of affected record counts.
   * - POST
     - ``/anonymize``
     - ``AnonymizeRequest``
     - Anonymize a data record at a specified level. Supports
       ``pseudonymized`` (replace identifiers with tokens) and
       ``anonymized`` (irreversible removal of all identifiers).
   * - GET
     - ``/audit/{user_id}``
     - ---
     - Retrieve the privacy audit log for a user. Lists all
       privacy-relevant operations (consent changes, exports,
       deletions, access events). Accepts optional ``limit`` query
       parameter (default 100).

Privacy Request Models
~~~~~~~~~~~~~~~~~~~~~~

**ConsentRequest:**

.. code-block:: json

   {
     "user_id": "usr_abc123",
     "purpose": "biometric_processing",
     "granted": true,
     "consent_text": "I agree to the processing of my EEG data for personalized entrainment."
   }

Typical ``purpose`` values: ``biometric_processing``, ``research_use``,
``analytics``, ``marketing``, ``third_party_sharing``.

**AnonymizeRequest:**

.. code-block:: json

   {
     "record": {
       "user_id": "usr_abc123",
       "name": "Alice",
       "email": "alice@example.com",
       "eeg_alpha_power": 12.5
     },
     "level": "pseudonymized"
   }

Supported ``level`` values:

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Level
     - Behaviour
   * - ``pseudonymized``
     - Replace direct identifiers (name, email, user_id) with
       deterministic pseudonyms. Data remains linkable via a
       separate mapping table.
   * - ``anonymized``
     - Irreversibly remove all direct and quasi-identifiers.
       Numeric fields are retained for aggregate analysis.

Notifications
-------------

**Module:** ``src/fluctara/api/v1/notifications.py``
**Prefix:** ``/api/v1/notifications``

The notification API manages template-driven legacy in-app notifications,
push/SMS-style channel metadata, rule-based alerting, escalation policies, and
per-user preferences. It does not send email. Any request that explicitly asks
for the legacy ``email`` channel is rejected with
``legacy_notification_email_disabled`` because real email must go through the
durable, consent-aware mail outbox documented under the mail API.

Templates
~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/templates``
     - ---
     - List all notification templates. Templates define the message
       structure, supported non-email legacy channels, and variable
       placeholders.
   * - GET
     - ``/templates/{template_id}``
     - ---
     - Retrieve a template by ID. Returns 404 if not found.

Sending & Managing Notifications
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/send``
     - ``SendRequest``
     - Send a non-email legacy notification to a user. Renders the specified
       template with the provided context variables. Delivers to the specified
       non-email channels or the template defaults. Accepts an optional
       priority and category.
   * - GET
     - ``/{user_id}``
     - ---
     - List notifications for a user. Accepts optional ``limit``
       (default 50) and ``status`` (``unread``, ``read``,
       ``dismissed``) query parameters.
   * - GET
     - ``/{user_id}/unread_count``
     - ---
     - Return the count of unread notifications for a user.
   * - GET
     - ``/{user_id}/stats``
     - ---
     - Return notification statistics for a user (total sent, read
       rate, average response time, by-category breakdown).
   * - POST
     - ``/{notification_id}/read``
     - ---
     - Mark a notification as read. Returns 404 if not found.
   * - POST
     - ``/{notification_id}/dismiss``
     - ---
     - Dismiss a notification (hides it from the default list).
       Returns 404 if not found.
   * - POST
     - ``/{user_id}/read_all``
     - ---
     - Mark all unread notifications for a user as read. Returns
       the count of notifications marked.

Rules & Alerting
~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/rules``
     - ``RuleRequest``
     - Create an alert rule. When the rule's conditions are satisfied
       during evaluation, a notification is sent using the specified
       template. Supports cooldown to prevent alert fatigue.
   * - GET
     - ``/rules/{user_id}``
     - ---
     - List all alert rules for a user.
   * - DELETE
     - ``/rules/{rule_id}``
     - ---
     - Delete an alert rule. Returns 404 if not found.
   * - POST
     - ``/rules/evaluate``
     - ``EvaluateRequest``
     - Evaluate all rules for a user against a set of metrics.
       Returns an array of notifications that were fired by
       matching rules.

Escalation Policies
~~~~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/escalation``
     - ``EscalationRequest``
     - Create an escalation policy with ordered stages. Each stage
       defines a delay, channels, and recipients for progressively
       urgent notification delivery.
   * - GET
     - ``/escalation``
     - ---
     - List all escalation policies.

User Preferences
~~~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/preferences/{user_id}``
     - ---
     - Retrieve notification preferences for a user (enabled
       channels, digest frequency, quiet hours, muted categories).
   * - PUT
     - ``/preferences/{user_id}``
     - ``PreferencesRequest``
     - Update notification preferences. All fields are optional; only
       provided fields are changed. ``email`` is rejected on this legacy
       surface.

Notification Request Models
~~~~~~~~~~~~~~~~~~~~~~~~~~~

**SendRequest:**

.. code-block:: json

   {
     "user_id": "usr_abc123",
     "template_id": "session_complete",
     "context": {
       "session_duration": 600,
       "evs_score": 0.87,
       "protocol": "gamma_40hz"
     },
     "channels": ["in_app", "push"],
     "priority": "normal",
     "category": "session"
   }

**RuleRequest:**

.. code-block:: json

   {
     "name": "High HRV alert",
     "user_id": "usr_abc123",
     "conditions": [
       {"metric": "hrv_rmssd", "operator": "gt", "threshold": 120.0}
     ],
     "template_id": "biometric_alert",
     "channels": ["push"],
     "priority": "high",
     "cooldown_seconds": 300
   }

Each condition object contains:

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Field
     - Description
   * - ``metric``
     - The metric name to evaluate (must match a key in the
       ``EvaluateRequest.metrics`` dict).
   * - ``operator``
     - Comparison operator: ``gt``, ``lt``, ``gte``, ``lte``, ``eq``.
   * - ``threshold``
     - Numeric threshold for the comparison.

**EvaluateRequest:**

.. code-block:: json

   {
     "user_id": "usr_abc123",
     "metrics": {
       "hrv_rmssd": 135.2,
       "alpha_power": 14.8,
       "session_count_today": 3
     }
   }

**EscalationRequest:**

.. code-block:: json

   {
     "name": "Critical biometric deviation",
     "stages": [
       {
         "delay_seconds": 0,
         "channels": ["push"],
         "recipients": ["user"]
       },
       {
         "delay_seconds": 300,
         "channels": ["sms"],
         "recipients": ["user", "provider"]
       }
     ]
   }

**PreferencesRequest:**

.. code-block:: json

   {
     "enabled_channels": ["in_app", "push"],
     "digest_frequency": "daily",
     "quiet_hours_start": 22,
     "quiet_hours_end": 7,
     "muted_categories": ["marketing"]
   }

All fields are optional. ``quiet_hours_start`` and ``quiet_hours_end``
are integers representing hours in 24-hour format. Supported
``digest_frequency`` values: ``realtime``, ``hourly``, ``daily``,
``weekly``.

``email`` is intentionally not a supported legacy notification channel. Use
``/api/v1/mail/preferences`` and the durable mail outbox for transactional,
security, billing, product-notice, digest, research, or marketing email.
