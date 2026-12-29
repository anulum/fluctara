.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Device Bench Qualification API

Device Bench Qualification
==========================

The device bench records a session from a physical unit through the production
adapter, replays it, evaluates it against a versioned procedure whose every
limit cites a primary document, and derives each device path's qualification
rung from committed evidence alone. A bench record is verification evidence for
a qualification claim (see :doc:`qualification`). It never changes a catalogue
path's integration status by itself, and no rung is set by hand.

The bench qualifies the **signal path** only: what the adapter receives from a
unit on the bench, measured against the unit's own documented test signal and
clock. It says nothing about a person, an electrode placement, a measure's
physiological meaning or a clinical use. On-body evidence is reserved until the
owner decides custody and retention of on-body raw captures; until then no
on-body procedure exists and on-body records are refused.

Wire Contracts
--------------

Python produces the records in ``fluctara.contracts.device_bench``. Rust mirrors
and validates them in ``fluctara-types::device_bench``, and both reproduce the
same digests from shared fixtures. The Draft 2020-12 wire schema is
``schemas/fluctara.device-bench.v1.schema.json``.

``fluctara.device-session-capture.v1``
   One recorded session: the target (device, transport, adapter, unit serial
   digest, firmware, host, runtime and site), tier, capture authority,
   procedure, payload encoding, every transport payload in canonical base64
   with its host receive time and device counter, connection lifecycle events,
   and the decoded-content digest of every frame the live adapter built. Times
   are host-monotonic nanoseconds from the capture start.

``fluctara.device-bench-record.v1``
   The evaluation of one capture: one check per procedure check, the replay
   receipt digest and whether replay passed, the acceptance policy, the derived
   verdict, at least one stated limitation, the operator and an optional
   Ed25519 signature over the record digest.

``fluctara.device-unit-inventory.v1``
   One physical unit received for the bench: the unit serial digest, the
   receipt date (a real calendar date), how it was obtained and from whom.

Every record is sealed by a ``sha256:`` digest of its canonical JSON (sorted
keys, compact separators, UTF-8) with its own digest field set to the zero
digest; a record's signature is outside its digest. All digested numbers are
integers no larger than 2^53 − 1, so every runtime reads them exactly. A unit
serial is never recorded, only the SHA-256 of its exact text.

Outcomes and Verdicts
---------------------

Outcomes and verdicts are derived; a record whose stated outcome or verdict
disagrees with its own evidence is refused.

.. list-table::
   :header-rows: 1
   :widths: 24 76

   * - Check outcome
     - When
   * - ``pass`` / ``fail``
     - A measured value compared against a cited limit.
   * - ``measured_only``
     - A measured value with no cited limit; it can never pass.
   * - ``not_measured``
     - The evidence could not supply the value; the cited limit, if any, is
       kept.
   * - ``not_applicable``
     - The check does not apply; never a required check.

The verdict is ``fail`` when replay failed or any required check fails. It is
``incomplete`` when replay is unavailable, the capture is a synthetic fixture,
the procedure has no required check, or any required check is
``measured_only`` or ``not_measured``. Only a live-hardware capture whose replay
passed and whose every required check passed earns ``pass``.

Procedures and Sources
----------------------

Records carry acceptance policy ``fluctara.bench.acceptance`` version 1.
``fluctara device-bench procedures`` prints every procedure with its checks,
limits and the document, section and line each limit cites.

.. list-table::
   :header-rows: 1
   :widths: 30 26 44

   * - Procedure
     - Paths
     - Required checks
   * - ``bench.eeg.cyton.test_signal`` v1
     - OpenBCI Cyton over BrainFlow
     - declared rate 250 Hz; sample-rate error ≤ 2.5 %; test-signal frequency
       error ≤ 2.5 % against fCLK/2^21; no flat channel
   * - ``bench.eeg.cyton_daisy.test_signal`` v1
     - OpenBCI Cyton+Daisy over BrainFlow
     - declared rate 125 Hz; the same three limits
   * - ``bench.cloud.import`` v1
     - Fitbit through Google Health, Oura Ring, WHOOP Band, Withings, Polar H10 and Polar Verity Sense over cloud OAuth
     - ``signal_path_reference`` stays unmeasured. Run the
       :doc:`provider replay <wellness-tracker>` listed by
       ``fluctara device-bench procedures --json`` to check the import.
       Saved records cannot qualify live hardware.
   * - ``bench.signal_path.unreferenced`` v1
     - every other implemented path
     - ``signal_path_reference``, which has no source yet, so these paths stay
       ``incomplete``

Run ``python -m fluctara.devices.bench.polar --replay`` to compare a
synthetic AccessLink sleep duration with a reference. The wellness tracker
guide describes the separate owner-authorised comparison. The two Polar
Web Bluetooth paths retain their own signal checks.

The Cyton procedures switch on the ADS1299 internal test signal. The 2.5 %
limits are the ADS1299 internal oscillator tolerance over −40 to +85 °C (Texas
Instruments SBAS499C, section 7.5); the test-signal frequency is fCLK/2^21
(CONFIG2, table 14); the rates come from the OpenBCI documentation; and
BrainFlow's Cyton parsers supply the per-sample package counter that loss is
measured from. On a Cyton it wraps every 256 samples. A Cyton+Daisy pairs two
packets into each output sample, so its counter advances by two and wraps every
128 samples.

Informational checks are measured and recorded but cannot pass: test-signal
amplitude, lost samples, arrival-jitter p99 and reconnect recoveries. Policy
version 1 decides:

- Zero lost samples over ten minutes is a pass/fail requirement only for a
  wired serial or USB link. No version 1 path is wired: the Cyton reaches its
  dongle over a radio link, so its loss is measured only.
- Radio and Bluetooth loss, gaps and jitter are measured only until real
  captures support a limit.
- Test-signal amplitude is measured only. The ADS1299 datasheet's test-signal
  amplitude table and its register description disagree, and the OpenBCI GUI's
  expected band uses its own RMS method.
- Ganglion, Muse, Crown and EmotiBit rate accuracy is measured only until a
  primary source is cited.

Running the Bench
-----------------

Record the unit once in the inventory, then capture, replay, evaluate and
verify:

.. code-block:: bash

   fluctara device-bench inventory \
     --entry-id bench.inventory.cyton.0001 --device openbci_cyton \
     --unit-serial "<serial on the unit>" --received-on 2026-12-04 \
     --acquisition loan --supplier "Lending lab" \
     --output operations/evidence/device_bench/inventory-openbci_cyton-0001.json

   fluctara device-bench capture \
     --device openbci_cyton --serial-port /dev/ttyUSB0 \
     --capture-id bench.capture.cyton.0001 --duration-s 600 \
     --unit-serial "<serial on the unit>" --firmware-version v3.1.2 \
     --site-id bench.lab-1 --output /private/bench/capture-cyton-0001.json

   fluctara device-bench replay --capture /private/bench/capture-cyton-0001.json

   fluctara device-bench evaluate \
     --capture /private/bench/capture-cyton-0001.json \
     --record-id bench.record.cyton.0001 --operator-id bench.operator \
     --limitation "Single unit, one session, bench temperature only." \
     --output operations/evidence/device_bench/record-openbci_cyton-brainflow_local-0001.json

   fluctara device-bench verify operations/evidence/device_bench/*.json
   fluctara device-bench ladder

Every command writes a new file and refuses to overwrite one. A capture holds
raw signal data: it is written readable by its owner only and stays in private
custody; only the record that cites its digest is committed. ``replay`` exits
non-zero when any rebuilt frame differs from the recorded one or the
conformance receipt fails; ``evaluate`` exits non-zero unless the verdict is
``pass``; ``verify`` exits non-zero when any file fails validation, seal or
signature.

``--synthetic-board`` records from BrainFlow's synthetic board instead of a
unit, to rehearse the bench without hardware. Such a capture is always labelled
``synthetic_fixture`` under the runtime ``brainflow.synthetic_board``: it can
never pass and can never be published. The synthetic board does not emit the
ADS1299 test signal, so its Cyton records fail the test-signal frequency check.

Replay
------

BrainFlow captures replay through ``BrainFlowAdapter.build_frame``, and Lab
Streaming Layer (``lsl_chunk_f64le``) captures replay through the shared
``build_lsl_chunk_frame`` path using the recorded ``lsl_stream`` identity
(including per-channel ``unit_warning_code`` values for undeclared
``lsl_unit_not_declared`` or unrecognised ``lsl_unit_unrecognised`` units
retained unscaled as UCUM ``1``) and per-chunk clock-correction state. Each
rebuilt frame's decoded-content digest, which excludes session identity and
host clock offset, must equal the recorded one, and the rebuilt frames run
through the adapter replay conformance pathologies (corruption, rate drift,
gaps, reordering and clock reset; see :doc:`device_conformance`).

Browser ``transport_bytes`` captures are evaluated without Python replay until
their browser harness supplies one, so their records stay ``incomplete``.
Unreferenced LSL paths still stay ``incomplete`` even with a passing replay
receipt until a cited signal-path reference procedure exists.

Qualification Ladder
--------------------

``fluctara device-bench ladder`` derives each implemented catalogue path's rung
from the committed files in ``operations/evidence/device_bench/``:

1. ``adapter_implemented``: the catalogue lists an implemented adapter path.
2. ``unit_received``: an inventory entry exists for a unit of the device.
3. ``record_published``: a live bench record for the exact path, made with a
   received unit.
4. ``signal_path_qualified``: such a record on the signal-path tier with
   verdict ``pass``.

``on_body_qualified`` is reserved and unreachable. Each file is re-validated,
seal included, on every load. Duplicate evidence, an unknown device or
transport, a path without an adapter, a synthetic record, an on-body record and
a record whose unit has no inventory entry are all refused.

Performance
-----------

``benchmarks/benchmark_device_bench.py`` times every stage an operator runs on a
deterministic ten-minute Cyton session: parse and validate the capture, replay,
conformance receipt, evaluation and record validation. It merges the Rust
``fluctara-types`` criterion estimates for validating the same capture file.
The recorded run, with its processor, load and isolation, is
``benchmarks/results/device_bench.json``. ``uncertainty_s`` gives each stage's
mean with its standard and expanded uncertainty (95 % coverage) from repetition
on that host; it does not cover other hosts.

Python API
----------

- ``fluctara.contracts.device_bench``: parse, canonicalise, digest and validate
  the three records.
- ``fluctara.devices.bench.session``: ``record_brainflow_session`` and
  ``record_lsl_session`` record live or synthetic rehearsal sessions.
- ``fluctara.devices.bench.replay``: ``replay_brainflow_capture``,
  ``replay_lsl_capture``, and ``replay_conformance_receipt``.
- ``fluctara.devices.bench.evaluate.evaluate_capture``: capture to sealed
  record.
- ``fluctara.devices.bench.procedures`` and ``fluctara.devices.bench.sources``:
  the procedure and source registries.
- ``fluctara.devices.bench.ladder.derive_ladder`` and
  ``fluctara.devices.bench.evidence.load_published_evidence``: the ladder.
- ``fluctara.devices.bench.registry_bridge.qualification_evidence``: a record
  as verification evidence for a qualification claim (``pass`` positive,
  ``fail`` negative, ``incomplete`` inconclusive).
- ``fluctara.devices.bench.measure``: the integer measurements, including
  counter loss, least-squares rate error, nearest-rank jitter and latency, and
  circular phase-error summaries.
