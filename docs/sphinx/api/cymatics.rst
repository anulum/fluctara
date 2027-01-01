.. SPDX-License-Identifier: AGPL-3.0-or-later
   Commercial license available
   © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
   © Code 2020–2027 Miroslav Šotek. All rights reserved.
   ORCID: 0009-0009-3560-0851
   Contact: www.anulum.li | protoscience@anulum.li
   Fluctara — Cymatics API and saved workspace contract

Cymatics studies
================

The authenticated ``/api/v1/cymatics`` routes return deterministic mathematical and artistic studies under ``model_version: fluctara.cymatics.v2``. They do not measure a plate, solve fluid dispersion, establish health effects, or qualify a display or exported stimulus. Field-pair rendering and delivery eligibility have separate contracts.

The REST routes and image schemas defer loading the numerical generator until
the first generation or image-rendering operation. Admitted controls, numerical
results and implementation provenance remain the same.

Requests and limits
-------------------

+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| Operation                                                 | Input                                                                                                                                                               | Result                                                                                |
+===========================================================+=====================================================================================================================================================================+=======================================================================================+
| ``POST /chladni``                                         | JSON ``m``, ``n`` (1–20), ``frequency`` (0–20000), ``resolution`` (8–256, default 64).                                                                              | Signed square ``data``, modes, annotation, ``nodal_fraction``.                        |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``POST /faraday``                                         | Query ``frequency`` (0–20000, default 80), ``amplitude`` (0–1, default 0.8), ``viscosity`` (0–100, default 0.1), ``resolution`` (8–256, default 128).               | Signed polar ``data`` with actual amplitude and damping.                              |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``POST /lissajous``                                       | JSON positive ``freq_x``, ``freq_y`` ≤20000; ``phase`` in radians within ±1000000; ``n_points`` 2–4096 (default 1000). ``phase_offset`` is an accepted input alias. | Inclusive-turn ``x``/``y`` point arrays; phase applied to x.                          |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``POST /oscilloscope``                                    | JSON ``frequencies``: 1–32 tones; optional equally sized ``amplitudes`` in −1…1; ``duration_ms`` >0 and ≤1000; integer ``sample_rate`` 2–192000.                    | Actual generated samples, sample rate/count, peak and RMS.                            |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``POST /spectrum``                                        | JSON exactly one ``signal`` (2–192000 samples in −32…32) or ``frequencies`` (1–32 tones); integer ``sample_rate`` 2–192000.                                         | Finite relative dB bins up to 20000 Hz, actual peak or null silence, explicit source. |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``GET /scpn/{layer}``                                     | Known layer 1–16; finite bounded ``phase`` annotation.                                                                                                              | Existing static mode mapping; ``phase_applied: false``.                               |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+
| ``GET /types``                                            | No generation input.                                                                                                                                                | Existing five pattern identifiers.                                                    |
+-----------------------------------------------------------+---------------------------------------------------------------------------------------------------------------------------------------------------------------------+---------------------------------------------------------------------------------------+

All real values must be finite. Integer body fields reject booleans, strings and fractional values. Unknown JSON fields refuse. Generated tone frequencies must be nonnegative, ≤20000 Hz and strictly below Nyquist (``sample_rate / 2``). The trace must contain at least two samples. Missing spectrum input, mismatched weights and out-of-budget requests return the application’s sanitised HTTP 422 validation response. These limits precede computation and grid allocation.

Numerical meaning
-----------------

Chladni uses inclusive unit x/y axes, rows y and columns x: ``cos(m*pi*x)*cos(n*pi*y) - cos(n*pi*x)*cos(m*pi*y)``. A nonzero field is normalised by its maximum absolute value. Equal modes remain exactly zero, with ``nodal_fraction: 1``. Frequency is retained annotation, not a material resonance.

The Faraday-named artistic study uses inclusive theta rows 0…2π and radius columns 0…1: ``amplitude * J0(2*pi*frequency*10*r/343) * cos(3*theta) * exp(-viscosity*r)``. Viscosity is dimensionless damping. Amplitude is not normalised away; zero amplitude returns an exactly zero field. The fixed radial scale is a model choice, not measured water-wave dispersion.

Lissajous samples t=0…2π inclusively with ``x=sin(freq_x*t+phase)`` and ``y=sin(freq_y*t)``. Frequencies are cycles per parameter turn. A 1:1 ratio with a quarter-turn phase produces a circle; zero phase produces a line.

Trace samples use exact ``t=i/sample_rate``, excluding the duration endpoint; count is ``floor(sample_rate*duration_ms/1000)``. Default tone weights are equal. Generated spectrum examples contain exactly one second of those sample times. Spectra are relative to the maximum magnitude, with a −240 dB floor. Explicit silence has every bin at −240 dB, ``peak_frequency: null`` and ``peak_magnitude_db: -240``; it never acquires an invented tone or noise floor. Sources are ``generated_tones`` or ``supplied_signal``.

Geometry reports ``implementation: rust`` only when the compiled extension advertises the same model version; otherwise it reports ``python-reference``. Trace and spectrum always report ``python-numpy``. Raw geometric output does not change consent, rendering qualification or delivery rights.

WebSocket
---------

``/ws/cymatics`` accepts text JSON objects up to 8 MiB after shared access-cookie or query-token authentication. A longer message ends the connection with code 1009. Actions are ``configure`` and the five generation names above. Configuration defaults to resolution 128 and stays local to the connection. Grid actions may override resolution for one request; this does not change subsequent configuration. A missing oscilloscope frequency list is a declared 10 Hz generated example. Spectrum always requires an explicit source.

.. code:: json

   {"action": "configure", "resolution": 32}

.. code:: json

   {"action": "lissajous", "freq_x": 1.0, "freq_y": 1.0, "phase": 1.5707963267948966, "n_points": 5}

.. code:: json

   {"action": "spectrum", "signal": [0.0, 0.0], "sample_rate": 16}

Malformed/invalid requests return ``{"type":"error","msg":"Invalid cymatics request"}``; unknown actions return ``{"type":"error","msg":"Unknown cymatics action"}``. Refusals preserve the last valid configuration and usable connection. Unexpected kernel faults return the fixed ``Cymatics generation failed`` message and are logged internally. Expired access closes with 4401 when the next message arrives, and with 1008 when it ends during a study. A revoked session closes with 1008. CPU work runs off the event loop and native kernels release the GIL.

Still images and retained choices
---------------------------------

``GET /catalogue`` returns ``fluctara.cymatics-catalogue.v1``: six study kinds,
six palettes with exact RGB stops, eleven retained frequency presets and five
legacy medium labels. Frequency examples, cultural selections and a nominal
reference are labelled separately. Names do not establish benefit or select
physical modes. The nominal Schumann selection is not a live geophysical reading.
Membrane rendering belongs to the separate gallery; sand transport and 3D
standing-wave solvers are unavailable.

``POST /images`` requires ``schema_version: fluctara.cymatics-image.v1``, a
discriminated ``study``, ``colour_scheme`` and integer ``width``/``height`` from
8 to 1024 pixels. Study controls inherit the numerical admission above. The
SCPN kind takes ``layer``, optional ``phase`` and ``resolution``; Faraday's
controls are JSON fields within its study here. Unsupported versions/kinds/styles
and malformed controls receive the existing sanitised framework 422 response.

.. code:: json

   {
     "schema_version": "fluctara.cymatics-image.v1",
     "study": {"kind": "chladni", "m": 2, "n": 3, "frequency": 440.0, "resolution": 64},
     "colour_scheme": "water",
     "width": 512,
     "height": 512
   }

The authenticated response contains actual opaque RGB PNG ``image_base64``,
exact dimensions, admitted study controls, palette, model version and actual
implementation. PNG metadata retains the frozen controls for replay. No settings
are persisted and no public file is hosted by this operation.

Geometric studies retain equal axis scale, centre in the requested rectangle
and leave background outside their domain. Signed fields map -1...1 to the
palette endpoints; zero uses the midpoint.
Square-grid interpolation retains row-y/column-x axes. Polar Faraday fields
project into a unit disc, with background outside and theta zero at its centre;
the angular cosine is retained. Lissajous connects actual points with image y
downwards. Generated traces retain minimum/maximum per column with a symmetric
vertical scale of at least -1...1. Spectra retain the strongest bin per column
over -240...0 dB; small-bin spectra may leave empty columns between bins.
No smoothing invents numerical samples.

``qualified_visual_output`` is false: motionless studies do not start playback,
qualify emitted-light timing, authorise a visual dose or grant sale rights.
The separate v3 placeholder family and legacy panel remain until a separately
authorised deployed replacement exists.

Saved workspace controls
------------------------

``GET /workspace``, ``PUT /workspace`` and ``DELETE /workspace`` use the
authenticated account and the existing SQL ``GenericStore``. PUT requires
``schema_version: fluctara.cymatics-workspace.v1`` and an ``image`` containing
a complete ``fluctara.cymatics-image.v1`` request. GET/PUT return mathematical
provenance and ``preferences``, null only when the account has no row. DELETE
returns whether the caller's row existed. Invalid requests cannot replace valid
controls; the body cannot name an account.

These operations do not render, start playback or retain live-motion consent.
Supplied PCM is an explicitly saved bounded numerical snapshot, not a local
audio file or browser object URL. Settings use existing AES-GCM sealing when
the dedicated key is configured, development/test plaintext without it, and
fail-closed production writes without the key. Existing generic privacy export
and erasure include the saved controls. Corrupt JSON, unsupported stored
versions, sealing faults and database failures return fixed HTTP 503 text:
``Saved cymatic settings are unavailable``. Owner deletion or valid replacement
can recover corrupt controls. No database migration is required.

Numerical compatibility and recovery
-------------------------------------

Version 2 replaces the historically different native geometry, applies the previously ignored damping/amplitude, puts phase on x, corrects sample times and refuses formerly fabricated/random defaults. Existing route names and response keys remain; provenance and explicit silent-peak semantics are added. Consumers must accept the silent null peak and input refusals. The separate v3 compatibility image family is not implemented or retired by this model correction.

For a source rollback, restore Python contracts/reference/generator, Rust kernels, bindings and transport schemas together, then rebuild the matching native extension. A mismatched version is ineligible for the native path. No database migration is required for these stateless calculations.

Python API
----------

.. autoclass:: fluctara.cymatics.generator.CymaticsGenerator
   :members:

.. automodule:: fluctara.cymatics.contracts
   :members:

.. automodule:: fluctara.cymatics.reference
   :members:

.. automodule:: fluctara.cymatics.signals
   :members:

.. automodule:: fluctara.cymatics.studies
   :members:

.. automodule:: fluctara.cymatics.catalogue
   :members:

.. automodule:: fluctara.cymatics.images
   :members:

.. automodule:: fluctara.cymatics.workspace
   :members:

.. automodule:: fluctara.cymatics.store
   :members:

.. automodule:: fluctara.api.v1.cymatics_workspace
   :members:

Signed Cymatic Resonance Cards
------------------------------

``GET /api/v1/cymatics/cards/keys`` (public anonymous GET — zero account data,
zero tracking) returns the versioned Ed25519 verification key set (``keys``) and
explicit ``revoked_key_ids`` list under ``fluctara.resonance-card-keys.v1``.

``POST /api/v1/cymatics/cards`` (authenticated) renders a high-resolution PNG
card combining the mathematical wavefield with an ISO/IEC 18004 ECC-M QR footer
and dual ``tEXt``/``iTXt`` PNG chunks signed with Ed25519 under
``fluctara.resonance-card.v1``. A recursive private-data and biometric leak
scanner refuses account identifiers, email addresses, IP addresses, telephone
numbers, and HRV/EEG/biometric fields with HTTP 422.

.. automodule:: fluctara.cymatics.cards
   :members:

.. automodule:: fluctara.cymatics.card_models
   :members:

.. automodule:: fluctara.cymatics.card_keys
   :members:

.. automodule:: fluctara.cymatics.card_privacy
   :members:

.. automodule:: fluctara.cymatics.card_render
   :members:

.. automodule:: fluctara.cymatics.qr
   :members:

.. automodule:: fluctara.api.v1.cymatics_cards
   :members:

- **Encoded byte contract & visible footer:** ``programme_title`` is bounded to 64 characters / 80 JSON-encoded UTF-8 bytes and ``summary`` to 80 characters / 100 JSON-encoded UTF-8 bytes using compact UTF-8 canonical JSON so every accepted localised card fits QR Version 1–20 ECC-M; each downloadable PNG paints the programme title, formatted duration, evidence tier, study kind, card/key ID, and complete case-exact verification code beside the footer QR tile.

Colour-vision deficiency isoluminant palettes
---------------------------------------------

``fluctara.visualization.isoluminant`` defines colour-vision-deficiency (CVD)
isoluminant palettes and 256-entry sRGB look-up tables for default,
Protanopia, Deuteranopia, and Tritanopia modes, paired with Viénot (1999) /
Brettel (1997) dichromat contrast screening. Static palette checks verify
constant relative luminance (``Y = 0.18`` within tolerance) and saturated red
share ``<= 0.72`` aligned with ITU-R BT.1702-3 static chromaticity guidance;
temporal flash-rate and spatial-pattern constraints are evaluated separately
by ``fluctara.visualization.photosensitivity``.

.. automodule:: fluctara.visualization.isoluminant
   :members:
