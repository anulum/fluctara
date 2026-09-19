.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Audio Render Capacity and Result Storage

Audio render capacity and result storage
========================================

Audio generation requests are admitted into a durable queue in the billing
database, rendered by a bounded set of worker threads in each server process,
and retained as encrypted results that owners can download again without
another render. This runbook covers the settings, storage, monitoring and
routine operations for that path. The request and status contract is in the
:doc:`audio API reference <../api/audio>`.

What is stored and where
------------------------

Everything lives in the database named by ``FLUCTARA_BILLING_DB_PATH``:

* operations and the account capacity windows they count against;
* the queued request of each admitted render, sealed with
  ``FLUCTARA_PHI_ENCRYPTION_KEY`` and erased when its render starts;
* the recorded failure reason of a render that ended without a result;
* retained results as encrypted receipts and encrypted chunks.

A lock file named ``.resource-workers.lock`` sits beside the database. Running
renders hold it shared; explicit recovery of interrupted work takes it
exclusively. It must stay on a local POSIX filesystem and must never be removed
or replaced while any server process uses the database.

Without ``FLUCTARA_PHI_ENCRYPTION_KEY``, new render admissions return 503 and
nothing is queued. Results and queued requests cannot be read with a different
key: they are reported unavailable, never rendered again or refunded.

Settings
--------

.. list-table::
   :header-rows: 1
   :widths: 30 17 15 38

   * - Variable
     - Accepted values
     - Default
     - Effect
   * - ``FLUCTARA_AUDIO_RENDER_WORKERS``
     - integer 1–8
     - 1
     - Simultaneous native renders per server process. A malformed or
       out-of-range value returns 503 before admission.
   * - ``FLUCTARA_AUDIO_RENDER_WAIT_SECONDS``
     - integer 0–25
     - 20
     - How long a render request waits for completion before answering 202
       with its queue state. A malformed value returns 503 before admission.
   * - ``FLUCTARA_AUDIO_RENDER_SHUTDOWN_SECONDS``
     - integer 0–3600
     - 30
     - How long shutdown waits for running renders. A malformed value falls
       back to 30 seconds at shutdown.
   * - ``FLUCTARA_RESOURCE_STORAGE_BYTES``
     - positive integer
     - 1073741824
     - Shared budget for retained ciphertext in this database. A malformed
       value makes the audio resource routes return 503.

Configure every process that uses the same database with the same values, and
restart them together after a change. The worker count bounds concurrency; it is
not a memory or CPU limit.

Sizing
------

Size from measurements on the actual host, not from the defaults:

#. Measure peak memory and duration of the longest and largest renders you
   allow, for each generator you expose, with the worker count you intend to
   run. One render's memory is not bounded by the worker count. A generator
   that streams its output holds one block of samples; a generator that
   returns its complete body holds that body while it is sealed. Publication
   never reads a result back.
#. Give the filesystem that holds the billing database room for the retained
   ciphertext budget, the SQLite journal, one transient sealing spool per
   running render and one transient encrypted spool per concurrent result
   download. Each spool is about the size of the retained ciphertext of its
   result and is created beside the database; a sealing spool is removed when
   publication commits or fails, and sealing stops as soon as the spool alone
   exceeds the remaining budget.
#. Keep monitoring filesystem capacity independently; the storage budget counts
   encrypted receipts and chunks, not the total database file.

Local measurements recorded during development are engineering evidence for one
workstation and are not a production capacity qualification.

Monitoring
----------

.. list-table::
   :header-rows: 1
   :widths: 34 33 33

   * - Signal
     - Meaning
     - Action
   * - 429 on a render request, with Retry-After
     - The account's technical window is exhausted
     - None; the window reopens at its end
   * - 503 with ``X-Fluctara-Operation-State: released`` and detail "Audio
       result storage capacity is exhausted"
     - The retained ciphertext budget is full; the render was refunded
     - Raise the budget after checking filesystem capacity, or keep refusing
       new work
   * - 503 "Audio result custody is unavailable"
     - A queued request, result, receipt or recorded reason cannot be read or
       verified
     - Check the encryption key and the database; the reservation remains
       charged. Never delete or edit rows to force a refund
   * - 503 "Audio render queue configuration is invalid"
     - A render setting is malformed
     - Correct the setting and restart
   * - Log ``render_queue_resume_failed``
     - Startup could not open queued work
     - Other routes keep serving; inspect the database and schema versions
   * - Log ``render_queue_entry_unreadable``
     - A queued request cannot be decrypted or no longer matches its admission
     - It stays queued and charged; restore the original key or investigate
   * - Log ``render_queue_outcome_unresolved``
     - A render failed but its outcome could not be confirmed, so it stays
       charged
     - Use explicit recovery after investigation
   * - Log ``render_queue_read_failed``, ``render_queue_dispatch_failed``
     - A worker could not read the queue or start a claimed render
     - Workers keep running; inspect the database
   * - Log ``render_queue_shutdown_with_running_renders``
     - Shutdown ended its wait while renders were still running
     - Those renders finish on their own; queued work resumes at the next start

Routine operations
------------------

* **Restart.** Queued work resumes automatically when the application starts. A
  render interrupted by a crash stays charged until explicit recovery confirms
  that no worker is running.
* **Lowering the budget.** New renders that do not fit are refused; existing
  results stay downloadable and are never deleted.
* **Retention.** Nothing expires or is deleted automatically. The retained
  results grow until the budget is reached. Any retention or deletion policy is
  a separate owner decision.
* **Backup and restore.** Stop all resource writers, use the SQLite backup and
  restore commands described in the audio API reference, and keep the
  encryption key in protected configuration. Restore into an isolated
  destination first.
* **Several processes.** Processes may share one database on one host. Each
  renders at most its own worker count, and an operation is never rendered
  twice.
