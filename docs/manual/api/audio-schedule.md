# Personal audio schedule — `/api/v1/schedule`

The authenticated account holder can save local-time preferences and inspect a seven-day, optional listening plan. This is a transparent planning aid, not a diagnosis, treatment or claim that listening improves an outcome. Nothing plays automatically.

| Method | Path | Purpose |
|---|---|---|
| GET | `/preferences` | Read the caller's saved preferences, or `null`. |
| PUT | `/preferences` | Replace the caller's preferences. Unknown fields, invalid IANA zones, unsupported or duplicate goals, incomplete rule maps and reminder intervals outside 0–60 minutes are refused. |
| DELETE | `/preferences` | Delete the caller's preferences. |
| GET | `/week?week_start=YYYY-MM-DD` | Build the week beginning on that Monday, at most one year away. Omit the query for the current local week. A saved preference record is required. |

The weekly plan uses manually entered HRV, resting heart rate and step counts
only while `PUR-BIOMETRIC` permits processing. Other permitted sources can
still contribute. On withdrawal the open schedule drops its old export and
rebuilds the requested week. Previously downloaded calendar files and reminders
already imported into a calendar remain under your control.

Times are local wall times in `time_zone`. Set `wake_time`, `sleep_time`, `quiet_start` and `quiet_end` as `HH:MM`; the response serialises them as `HH:MM:SS`. `goals` may include `focus` and `wind_down`, with at least one selected. `meq_score` is optional (16–86) and only shifts the focus slot's placement. Every rule is named in `rules`: `quiet_hours`, `focus`, `wind_down`, `hrv_caution`, `rhr_caution`, and `activity_caution`. The last three default off. When opted in, six recent HRV or resting-heart-rate readings, or a recent step count, can shorten slots; missing data never creates a health judgment. Resting heart rate has its own tracker observation type (`resting_hr`), separate from ordinary heart-rate readings. Every slot names its timing basis, while the response names which rules had sufficient data. Quiet-hour conflicts omit a slot instead of silently moving it. A nonexistent local time during a daylight-saving transition is skipped.

The app exports the returned week as an iCalendar file with `VALARM` entries. The user's calendar app delivers reminders **only after the user imports that file**. Re-export after changing the schedule; there is no Fluctara background-delivery promise. The page links to `/experiments` so the person can separately create an n-of-1 study, subject to that system's own safety and eligibility checks; creating a plan does not start or analyse a study.

Preferences live in owner-scoped, sealed `GenericStore` rows. The generic rights adapter exports and erases them with the account's other records. Tracker readings are read from that same caller only and are not copied into the schedule store.

## Solar day timing & Kleitman 90-minute BRAC ultradian blocks

`SchedulePreferences` accepts optional paired geographic coordinates (`latitude` in `[-90, 90]`, `longitude` in `[-180, 180]`; supplying only one is rejected with `422`). `GET /api/v1/schedule/week` accepts optional `include_brac` (default `true`; `false` returns `ultradian_days: []`) and optional paired `latitude`/`longitude` query overrides (unpaired rejected with `422`). When enabled, `ultradian_days` spans seven local-timezone days with deterministic Kleitman 90-minute Basic Rest-Activity Cycle (`70 min` focus / `20 min` recovery / `60 min` pre-sleep wind-down) blocks and, when coordinates are provided, apparent sunrise, solar noon, sunset, and daylight windows computed by `fluctara.cosmic.solar_day` (Meeus/NOAA `90.833°` apparent zenith; civil twilight is not emitted). Both ordinary listening slots and BRAC blocks follow the same DST rule: nonexistent spring-forward wall times are skipped rather than silently shifted, while autumn fall-back transitions preserve exact elapsed durations.
