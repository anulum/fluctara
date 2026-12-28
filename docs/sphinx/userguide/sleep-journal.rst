Sleep and dream journal
=======================

Open **Sleep journal** from Practice/Discover and sign in. The page is available
in English and Slovak. It keeps your reported sleep stages, dream notes and
preferred civil times together. Your saved records belong to your signed-in
account. Changing account clears the private page and its unfinished local
drafts; another account cannot select your documents.

Open **Privacy & data** to review biometric consent. The upgrade preserves
earlier reports. Without consent the journal hides them. If you grant
consent, select **Read saved data** to see your saved reports.
You can still set clock preferences and manage learning plans without
granting consent.

Declining or withdrawing consent now removes your saved nights, dreams
and morning notes, including reported interruptions. This also applies
to reports saved before the upgrade. A later grant cannot restore them.
Clock settings and learning plans stay available. A downloaded copy stays
on your device until you delete it.

Create and finish a reported sleep record
-----------------------------------------

Choose a target label and select **Create sleep record**. The labels Awake,
N1, N2, N3 and REM describe what you report. They do not represent detection.
The recording timestamps mark when you save a report, rather than when a
device observed sleep.

Choose a saved record in **Select a sleep record**. An open record accepts a
stage and **Reported minutes (0–1440)**. Zero is a valid explicit declaration;
fractions are allowed. Select **Add stage report** once to append it. The full
history shows the supplied label, minutes, recording time and source. Reported
N3 and REM totals sum only the minutes supplied for those labels. A record
holds at most 1024 reports. **Finish sleep record** closes it and prevents
additional stage reports. Reopening the page restores saved records; select
a record to inspect its complete history.

A validated sleep score is **Unavailable**. It is never displayed as a zero
score. The expandable tone catalogue lists editorial frequency ranges in Hz.
These are unvalidated tone choices and do not start audio playback.

Keep a dream narrative
----------------------

Choose a journal intent and select **Create dream record**. The historical
identifiers behind these labels retain their old names: lucid induction,
dream recall, nightmare relief and creative incubation. The page presents
them as personal reflection intents, without an efficacy promise.

**Record cue intent** records a request only. Its receipt shows the recorded
intention count, zero emitted cues and the reason no output was emitted.
No audio, light or haptic output is attached. Detected REM is **Unavailable**.

Write your own narrative, then select **Save and finish dream record**.
The limit is 8000 Unicode characters, including characters outside the basic
multilingual plane. Finishing freezes the complete saved narrative and its
completion timestamp. You can select and read a completed record, but cannot
replace its narrative or append more cue intents. Open drafts exist only in
the current page; save and finish before leaving if you want a persistent
narrative.

Save preferred civil times
--------------------------

Your self-description may be Early, Morning, Intermediate, Late or Evening.
It is not a questionnaire result. Choose two different preferred wake and
sleep times in HH:MM format and select **Save clock preferences**.
An absent saved profile is explicitly labelled; the displayed form defaults
do not become saved preferences until you submit them.

Supply **Civil-clock hour (0–23)** and select **Inspect clock rule**.
Zero explicitly means midnight. The result shows the exact selected hour,
saved or unsaved input source, civil times, elapsed minutes, declared awake
interval, editorial segment and rule identifier. Day wrap is supported.
The result is a clock rule, without a hormone measurement or executable
audio protocol. Measured hormone/light values remain **Unavailable**.

Read back an interrupted write
------------------------------

The page sends one operation at a time and waits at most 15 seconds for each
request. **Stop waiting** cancels the page's wait. A write already sent to the
server may still have been saved. Creating a record, appending a stage and
recording a cue intent are not automatically retried.

If a write cannot be confirmed, the page disables further writes. Select
**Read saved data**, inspect the current lists and selected records, and tick
the acknowledgement that the previous write may already exist. Only then
decide whether another write is needed. A failed read keeps this requirement
in place. This prevents a lost acknowledgement from inviting duplicate records
or reports.

A confirmed write followed by a failed or cancelled list refresh is labelled separately.
Its confirmed result remains visible, but the lists may be stale. Read saved
data again before relying on the list or downloading it. Missing or foreign
records are refused. A completed, full or concurrently changed record must
be read again; the page does not erase valid saved data to recover from a
conflict.

Download and account privacy
----------------------------

**Download loaded journal JSON** creates a private file from the currently
loaded, admitted data. Each list contains at most the newest 100 records.
The file includes those sleep and dream records, saved preferences, declared
catalogue, account identifier, schema version and record limit. The button
is available only with biometric consent. A pending request, failed read
or unresolved write also blocks the download.

Use the page's **Privacy & data** link for the existing account-wide export
or erasure workflow. These include any older records hidden from the journal.
Saved narrative fields use the existing sealed account
store. The journal creates no second browser database or private cache.
Older records retain their unknown fields and **Legacy data with unknown
origin** labels; new reports identify their own source without relabelling
older events.

The separate advanced-sleep audio and questionnaire tools are independent
of this recording page.

Operator recovery
-----------------

This page requires the existing authenticated recording API, its cookie/CSRF
transport and the existing account store. No recording schema migration is
required. If a recording request or decryption fails, restore the service and
read saved data; never substitute an empty successful response.

To disable the page during a local rollback, first prevent journal writes,
then roll back the page/navigation and its capability, surface classification,
consumption snapshot and documentation together. Preserve sealed sleep,
dream and clock rows and historical fields. Keep account privacy rights and
the retained recording API available. Verify the restored account's saved
reads before enabling writes. Rolling back the page does not require deleting
customer records.
