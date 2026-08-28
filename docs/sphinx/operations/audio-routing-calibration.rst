.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Physical Multichannel Audio Routing Calibration

Physical Multichannel Audio Routing Calibration
================================================

Fluctara measures the real playback-to-capture transfer graph under software
control. The operator connects either a digital loopback or a measurement
microphone path; Fluctara then generates, plays, records and analyses a bounded
probe through the selected hardware. A synthetic or in-memory replay can test
the algorithm, but cannot produce a physical-routing receipt.

Evidence boundary
-----------------

The receipt establishes only the observed route identity, round-trip latency,
channel skew, gain consistency, SNR, digital headroom, crosstalk, endpoint
continuity and whether fallback or downmixing occurred. It does not establish
sound-pressure level, hearing safety, comfort, tolerability or efficacy.
Every route observation also retains its complete capture-channel gain row, so
the receipt contains an auditable output-by-capture transfer matrix rather than
only the strongest route and an aggregate crosstalk number.

Gain spread is a channel-calibration result only when every analogue gain has
been level-matched or a measured per-channel correction is part of the frozen
setup. With approximately aligned controls, the same check is only a bounded
routing-consistency test; do not report it as matched analogue sensitivity.

The plan chooses one authority:

``digital_loopback``
   Each declared physical output is returned to a distinct capture input. This
   is the preferred authority for routing, conversion and electrical transfer.

``acoustic_microphone``
   Each declared output is observed by a named microphone position. This adds
   room and transducer response, so placement and gain must remain fixed across
   all route measurements.

Prepare the setup
-----------------

#. Disconnect or mute paths that must not receive the probe. Begin with the
   downstream amplifier or monitor gain at minimum.
#. Connect and name every physical output-to-capture route. Do not reuse one
   microphone or loopback identity for multiple simultaneous route claims.
#. Set the interface to the plan's sample rate and raw channel layout. Disable
   automatic gain control, effects, monitor remixing and operating-system
   spatialisation.
#. Use ``exclusive`` mode for qualification. The inventory command fails the
   probe when another active playback stream owns the endpoint.
#. Start with a probe level no higher than ``-48 dBFS``. Increase analogue gain
   only when the capture remains below the planned minimum route gain and the
   physical setup is known to be safe.

Plan contract
-------------

The versioned JSON Schema is
``schemas/fluctara.audio-routing.v1.schema.json``. A plan declares the complete
endpoint channel counts even when it qualifies only the first 2, 4 or 8 routes.
Route indices and physical identities must be unique. Implicit remixing is
forbidden; source downmixing is either rejected or supplied as an explicit
non-boosting matrix. A stereo fallback requires a separate calibration
reference, while the default ``stop_and_report`` fallback carries none.

Example eight-route plan:

.. code-block:: json

   {
     "schema_version": "fluctara.audio-routing-plan.v1",
     "plan_id": "studio-main-eight-route",
     "setup_id": "studio-main",
     "playback_node": "alsa_output.usb-interface.multichannel-output",
     "capture_node": "alsa_input.usb-interface.multichannel-input",
     "sample_rate": 48000,
     "playback_channels": 14,
     "capture_channels": 20,
     "routes": [
       {"output_channel": 0, "capture_channel": 0, "physical_output_id": "output-1", "physical_capture_id": "loopback-1"},
       {"output_channel": 1, "capture_channel": 1, "physical_output_id": "output-2", "physical_capture_id": "loopback-2"},
       {"output_channel": 2, "capture_channel": 2, "physical_output_id": "output-3", "physical_capture_id": "loopback-3"},
       {"output_channel": 3, "capture_channel": 3, "physical_output_id": "output-4", "physical_capture_id": "loopback-4"},
       {"output_channel": 4, "capture_channel": 4, "physical_output_id": "output-5", "physical_capture_id": "loopback-5"},
       {"output_channel": 5, "capture_channel": 5, "physical_output_id": "output-6", "physical_capture_id": "loopback-6"},
       {"output_channel": 6, "capture_channel": 6, "physical_output_id": "output-7", "physical_capture_id": "loopback-7"},
       {"output_channel": 7, "capture_channel": 7, "physical_output_id": "output-8", "physical_capture_id": "loopback-8"}
     ],
     "mode": "exclusive",
     "measurement_authority": "digital_loopback",
     "probe_level_dbfs": -48.0,
     "probe_frames": 4096,
     "gap_frames": 12288,
     "pre_roll_frames": 2048,
     "tail_frames": 2048,
     "launch_uncertainty_frames": 4096,
     "thresholds": {
       "maximum_round_trip_latency_ms": 100.0,
       "maximum_channel_skew_ms": 2.0,
       "maximum_gain_spread_db": 1.0,
       "minimum_route_gain_db": -40.0,
       "minimum_route_snr_db": 40.0,
       "minimum_crosstalk_rejection_db": 50.0,
       "minimum_headroom_db": 12.0
     },
     "downmix": {"mode": "reject", "source_channels": 0, "output_channels": 0, "matrix": []},
     "fallback": "stop_and_report",
     "fallback_calibration_ref": null,
     "master_source_sha256": null,
     "retain_raw_capture": false
   }

Run and verify
--------------

Inventory is read-only and should be the first command:

.. code-block:: bash

   fluctara ops audio-routing-inventory \
     --plan /var/lib/fluctara/calibration/studio-main-eight-route.json \
     --output /var/lib/fluctara/evidence/studio-main-eight-route-inventory.json

After checking the reported identities and channel counts, run one probe and
verify its plan binding:

.. code-block:: bash

   fluctara ops audio-routing-probe \
     --plan /var/lib/fluctara/calibration/studio-main-eight-route.json \
     --receipt /var/lib/fluctara/evidence/studio-main-eight-route-receipt.json

   fluctara ops audio-routing-verify \
     --plan /var/lib/fluctara/calibration/studio-main-eight-route.json \
     --receipt /var/lib/fluctara/evidence/studio-main-eight-route-receipt.json

Run separate plans for the 2-, 4- and 8-route reference layouts. Do not infer a
passing larger layout from a smaller receipt. A failed receipt is retained as
negative evidence; correct the physical setup or the prespecified plan and run
a new receipt rather than editing the old one.
