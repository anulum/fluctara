Personal audio schedule — ``/api/v1/schedule``
================================================

The account holder saves local-time preferences and gets an optional weekly listening
plan. This is a planning aid, not a diagnosis, treatment or efficacy claim. No audio
plays automatically.

``GET /preferences`` reads the account's preferences; ``PUT /preferences`` replaces
them; ``DELETE /preferences`` erases them. ``GET /week`` builds the current local
week, or the Monday supplied as ``week_start=YYYY-MM-DD`` within one year.
All routes require authentication and act on the caller's account only.

The weekly plan uses manually entered HRV, resting heart rate and step counts
only while ``PUR-BIOMETRIC`` permits processing. Other permitted sources can
still contribute. On withdrawal the open schedule drops its old export and
rebuilds the requested week. Previously downloaded calendar files and reminders
already imported into a calendar remain under your control.

The preference record names an IANA time zone, usual wake and sleep times, quiet
hours, selected goals (focus and/or wind-down), optional MEQ score, reminder lead
time, and every named switchable rule. The weekly response includes each slot's
timing basis, the enabled rules and signal availability. HRV, resting-heart-rate
and step-count caution rules default off and can only shorten slots when the
caller's recent observations support them. Resting heart rate is a separate
``resting_hr`` tracker type, not inferred from arbitrary heart-rate readings.
Quiet-hour conflicts omit a slot. Nonexistent local times during a
daylight-saving jump are skipped.

The app exports iCalendar ``VALARM`` entries; reminders are delivered by the user's
calendar only after the user imports the file. Re-export after changes. The page
offers a link to the separate personal-study workflow; the schedule never starts
or analyses a study automatically.

Preferences are sealed at rest in owner-scoped GenericStore rows and covered by the
generic account export and erasure adapter. Readings are not copied into that store.


Solar day timing and 90-minute BRAC ultradian blocks
----------------------------------------------------

``SchedulePreferences`` accepts optional paired ``latitude`` and ``longitude`` coordinates
(a single unpaired coordinate is rejected with 422). ``GET /api/v1/schedule/week`` accepts
optional ``include_brac`` (default ``true``; ``false`` returns an empty ``ultradian_days``
list) and optional paired ``latitude``/``longitude`` query overrides (422 when unpaired).
When enabled, ``ultradian_days`` contains seven local-timezone days of deterministic
Kleitman 90-minute BRAC focus, recovery, and pre-sleep wind-down blocks together with
Meeus/NOAA apparent sunrise, solar noon, and sunset windows (``90.833°`` apparent zenith;
civil twilight is not emitted) from :mod:`fluctara.cosmic.solar_day`. Both listening slots
and BRAC blocks skip nonexistent spring-forward DST wall times rather than silently
shifting them, and preserve exact elapsed durations across autumn fall-back transitions.
