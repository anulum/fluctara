<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Cymatics API and saved workspace contract
-->

# Cymatics studies

The authenticated `/api/v1/cymatics` routes return deterministic mathematical
and artistic studies under `model_version: fluctara.cymatics.v2`. They do not
measure a plate, solve fluid dispersion, establish health effects, or qualify a
display or exported stimulus. Field-pair rendering and delivery eligibility have
separate contracts.

Importing the REST routes and image schemas does not load the numerical
generator. The first generation or image-rendering operation loads it; requests
retain the same admitted controls, numerical results and implementation provenance.

## Requests and limits

| Operation | Input | Result |
|---|---|---|
| `POST /chladni` | JSON `m`, `n` (1–20), `frequency` (0–20000), `resolution` (8–256, default 64). | Signed square `data`, modes, annotation, `nodal_fraction`. |
| `POST /faraday` | Query `frequency` (0–20000, default 80), `amplitude` (0–1, default 0.8), `viscosity` (0–100, default 0.1), `resolution` (8–256, default 128). | Signed polar `data` with actual amplitude and damping. |
| `POST /lissajous` | JSON positive `freq_x`, `freq_y` ≤20000; `phase` in radians within ±1000000; `n_points` 2–4096 (default 1000). `phase_offset` is an accepted input alias. | Inclusive-turn `x`/`y` point arrays; phase applied to x. |
| `POST /oscilloscope` | JSON `frequencies`: 1–32 tones; optional equally sized `amplitudes` in −1…1; `duration_ms` >0 and ≤1000; integer `sample_rate` 2–192000. | Actual generated samples, sample rate/count, peak and RMS. |
| `POST /spectrum` | JSON exactly one `signal` (2–192000 samples in −32…32) or `frequencies` (1–32 tones); integer `sample_rate` 2–192000. | Finite relative dB bins up to 20000 Hz, actual peak or null silence, explicit source. |
| `GET /scpn/{layer}` | Known layer 1–16; finite bounded `phase` annotation. | Existing static mode mapping; `phase_applied: false`. |
| `GET /types` | No generation input. | Existing five pattern identifiers. |

All real values must be finite. Integer body fields reject booleans, strings and
fractional values. Unknown JSON fields refuse. Generated tone frequencies must
be nonnegative, ≤20000 Hz and strictly below Nyquist (`sample_rate / 2`). The
trace must contain at least two samples. Missing spectrum input, mismatched
weights and out-of-budget requests return the application's sanitised HTTP 422
validation response. These limits precede computation and grid allocation.

## Numerical meaning

Chladni uses inclusive unit x/y axes, rows y and columns x:
`cos(m*pi*x)*cos(n*pi*y) - cos(n*pi*x)*cos(m*pi*y)`. A nonzero field is normalised
by its maximum absolute value. Equal modes remain exactly zero, with
`nodal_fraction: 1`. Frequency is retained annotation, not a material resonance.

The Faraday-named artistic study uses inclusive theta rows 0…2π and radius
columns 0…1:
`amplitude * J0(2*pi*frequency*10*r/343) * cos(3*theta) * exp(-viscosity*r)`.
Viscosity is dimensionless damping. Amplitude is not normalised away; zero
amplitude returns an exactly zero field. The fixed radial scale is a model
choice, not measured water-wave dispersion.

Lissajous samples t=0…2π inclusively with `x=sin(freq_x*t+phase)` and
`y=sin(freq_y*t)`. Frequencies are cycles per parameter turn. A 1:1 ratio with a
quarter-turn phase produces a circle; zero phase produces a line.

Trace samples use exact `t=i/sample_rate`, excluding the duration endpoint;
count is `floor(sample_rate*duration_ms/1000)`. Default tone weights are equal.
Generated spectrum examples contain exactly one second of those sample times.
Spectra are relative to the maximum magnitude, with a −240 dB floor. Explicit
silence has every bin at −240 dB, `peak_frequency: null` and
`peak_magnitude_db: -240`; it never acquires an invented tone or noise floor.
Sources are `generated_tones` or `supplied_signal`.

Geometry reports `implementation: rust` only when the compiled extension
advertises the same model version; otherwise it reports `python-reference`.
Trace and spectrum always report `python-numpy`. Raw geometric output does not
change consent, rendering qualification or delivery rights.

## WebSocket

`/ws/cymatics` accepts text JSON objects up to 8 MiB after shared access-cookie
or query-token authentication. A longer message ends the connection with code 1009.
Actions are `configure` and the five generation
names above. Configuration defaults to resolution 128 and stays local to the
connection. Grid actions may override resolution for one request; this does not
change subsequent configuration. A missing oscilloscope frequency list is a
declared 10 Hz generated example. Spectrum always requires an explicit source.

```json
{"action": "configure", "resolution": 32}
```

```json
{"action": "lissajous", "freq_x": 1.0, "freq_y": 1.0, "phase": 1.5707963267948966, "n_points": 5}
```

```json
{"action": "spectrum", "signal": [0.0, 0.0], "sample_rate": 16}
```

Malformed/invalid requests return `{"type":"error","msg":"Invalid cymatics request"}`;
unknown actions return `{"type":"error","msg":"Unknown cymatics action"}`.
Refusals preserve the last valid configuration and usable connection. Unexpected
kernel faults return the fixed `Cymatics generation failed` message and are
logged internally. Expired access closes with 4401 when the next message arrives,
and with 1008 when it ends during a study. A revoked session closes with 1008. CPU
work runs off the event loop and native kernels release the GIL.

## Still images and retained choices

`GET /catalogue` returns `fluctara.cymatics-catalogue.v1`: six study kinds,
six implemented colour palettes with exact RGB stops, all eleven retained
frequency presets and five legacy medium labels. Presets explicitly distinguish
frequency examples, cultural traditions and a nominal reference. Names do not
establish benefit or select physical plate modes. The nominal Schumann selection
is not a live geophysical reading. The separate gallery owns membrane rendering;
sand transport and three-dimensional standing-wave solvers are unavailable.

`POST /images` accepts a required `schema_version: fluctara.cymatics-image.v1`,
a discriminated `study`, `colour_scheme` and integer `width`/`height` from 8 to
1024 pixels. Unknown versions, styles, kinds or fields return the existing
sanitised framework 422. Each study inherits the numerical bounds above.
`kind: scpn` takes `layer`, optional `phase` and `resolution`; other kinds use
their existing JSON control names, including Faraday's parameters in this body.

```json
{
  "schema_version": "fluctara.cymatics-image.v1",
  "study": {"kind": "chladni", "m": 2, "n": 3, "frequency": 440.0, "resolution": 64},
  "colour_scheme": "water",
  "width": 512,
  "height": 512
}
```

The authenticated response contains a real opaque RGB PNG as `image_base64`,
its exact dimensions, accepted study controls, palette, model version and actual
implementation. PNG metadata stores those frozen controls for replay. The API
does not persist settings or create a publicly hosted file. Downloaded files
remain the caller's private artefacts until they explicitly share them.

Geometric studies preserve equal axis scale, centre in the requested rectangle
and leave background outside their domain. Signed fields map −1…1 to the palette's
first…last stop, with zero at its midpoint. Square grids use bilinear
interpolation on the existing row-y/column-x axes. Faraday's theta/radius field
is projected into a unit disc with a background
outside; its centre uses theta zero. The angular `cos(3*theta)` remains intact.
Lissajous connects the actual inclusive-turn points with image y increasing
downwards. Generated traces retain minimum/maximum per column, with a symmetric
vertical scale of at least −1…1; spectra retain the strongest bin per column
on the fixed −240…0 dB scale. No smoothing invents new numerical samples.
Small-bin spectra can have empty pixel columns between bins.

These are motionless mathematical studies, independent of moving field-pair
delivery. `qualified_visual_output` is always false. Generating a still does not
start playback, authorise a visual dose, qualify emitted-light timing, or grant
sale rights.

## Standalone cymatic images

The authenticated Premium routes under `/api/v3/cymatics` return opaque
square stills. Use `GET /status`, `GET /media` and `GET /colors` to populate
the controls. The renderer uses indexed PNG and works without PIL.

Send this body to `POST /api/v3/cymatics/generate` for a base64 PNG in
`image_base64`, the resolved selections and the `pattern_info` estimates.

```json
{
  "frequency_hz": 7.83,
  "medium": "membrane",
  "color_scheme": "water",
  "resolution": 384
}
```

Use `GET /generate/image` or `GET /presets/{preset_name}/image` for the same
bytes as `image/png`. These two requests reproduce the example above.

```text
/api/v3/cymatics/generate/image?frequency_hz=7.83&medium=membrane&color_scheme=water&resolution=384
/api/v3/cymatics/presets/schumann/image?medium=membrane&resolution=384
```

Use `GET /presets` and `GET /presets/{preset_name}` to find a preset and
its assigned palette. An unknown name returns 404. The default medium is
`chladni` and the default palette is `classic`. Unknown choices fall back
to these defaults. The generator accepts 0.5 to 20,000 Hz and 64 to 2,048
pixels per side, inclusive. The default side is 512 pixels. Invalid sizes
or drive values return 422. The separate `GET /frequency/{frequency_hz}`
lookup returns 400 for non-finite or out-of-range numbers.

The drive selects a static mix on a logarithmic scale. The plate uses
the reported heuristic mode indices. The membrane uses the gallery's
circular modes. Water maps the drive onto a 10 to 160 Hz display range
for the Faraday field. Sand draws a mandala and `3d` shades a plate
height map. These are illustrations. They cannot predict material
motion, establish a brain state or qualify a visual stimulus.

The renderer averages four samples per pixel up to 256 pixels per side.
From 257 through 512 it samples the requested grid directly. Larger
images use bilinear enlargement of the 512 grid. Extra output pixels
add no physical detail.

## Saved workspace controls

`GET /workspace`, `PUT /workspace` and `DELETE /workspace` use the authenticated
account and the existing SQL `GenericStore`. The PUT body requires the exact
workspace version and a complete image request:

```json
{
  "schema_version": "fluctara.cymatics-workspace.v1",
  "image": {
    "schema_version": "fluctara.cymatics-image.v1",
    "study": {"kind": "chladni", "m": 2, "n": 3, "resolution": 64},
    "width": 512,
    "height": 512,
    "colour_scheme": "water"
  }
}
```

GET and PUT return mathematical provenance and `preferences`, null only when
the account has no saved row. Controls are readmitted before atomic replacement;
malformed input cannot replace a valid row. DELETE returns `deleted: true` when
the caller's row existed, false otherwise. The body cannot select an account.
These operations do not render an image, start playback or retain live-motion
consent. A supplied PCM study saves only its explicit bounded numerical snapshot;
no local audio file or browser object URL is uploaded or retained.

Settings opt into the existing at-rest sealing policy: AES-GCM when the dedicated
key is configured, plaintext only in development/test without that key, and
fail-closed writes in production without the key. Existing generic privacy
portability and erasure include the account's saved controls. Corrupt JSON,
unsupported stored versions, sealing faults and database failures return a fixed
HTTP 503 sentence, `Saved cymatic settings are unavailable`, with no SQL or
exception text in the response. Explicit owner deletion or valid replacement
can recover corrupt saved controls. No database migration is required.

## Numerical compatibility and recovery

Version 2 replaces the historically different native geometry, applies the
previously ignored damping/amplitude, puts phase on x, corrects sample times and
refuses formerly fabricated/random defaults. Existing route names and response
keys remain; provenance and explicit silent-peak semantics are added. Consumers
must accept the silent null peak and input refusals. The standalone stills use
their own selection rules and retain the v3 response fields.

For a source rollback, restore Python contracts/reference/generator, Rust kernels,
bindings and transport schemas together, then rebuild the matching native
extension. A mismatched version is ineligible for the native path. No database
migration is required for these stateless calculations.

## Python API

::: fluctara.cymatics.generator.CymaticsGenerator

::: fluctara.cymatics.contracts

::: fluctara.cymatics.reference

::: fluctara.cymatics.signals

::: fluctara.cymatics.studies

::: fluctara.cymatics.catalogue

::: fluctara.cymatics.images

::: fluctara.cymatics.workspace

::: fluctara.cymatics.store

::: fluctara.api.v1.cymatics_workspace

## Signed Cymatic Resonance Cards

- `GET /api/v1/cymatics/cards/keys` (public GET — zero account data, zero tracking): returns the versioned Ed25519 verification key set (`keys`) and explicit `revoked_key_ids` list (`fluctara.resonance-card-keys.v1`).
- `POST /api/v1/cymatics/cards` (authenticated): renders a high-resolution PNG card combining the mathematical wavefield with an ISO/IEC 18004 ECC-M QR footer and dual `tEXt`/`iTXt` PNG chunks signed with Ed25519 (`fluctara.resonance-card.v1`). A strict PII/biometric leak scanner refuses account IDs, emails, IP addresses, phone numbers, or HRV/EEG/biometric fields (`422`).

::: fluctara.cymatics.cards

::: fluctara.cymatics.card_models

::: fluctara.cymatics.card_keys

::: fluctara.cymatics.card_privacy

::: fluctara.cymatics.card_render

::: fluctara.cymatics.qr

::: fluctara.api.v1.cymatics_cards

- **Encoded byte contract & visible footer:** ``programme_title`` is bounded to 64 characters / 80 JSON-encoded UTF-8 bytes and ``summary`` to 80 characters / 100 JSON-encoded UTF-8 bytes using compact UTF-8 canonical JSON so every accepted localised card fits QR Version 1–20 ECC-M; each downloadable PNG paints the programme title, formatted duration, evidence tier, study kind, card/key ID, and complete case-exact verification code beside the footer QR tile.

## Colour-Vision Deficiency (CVD) Isoluminant Palettes

`fluctara.visualization.isoluminant` (re-exported via `fluctara.visualization.photosensitivity`) provides three dedicated isoluminant palettes (`CvdDeficiency.PROTANOPIA`, `CvdDeficiency.DEUTERANOPIA`, `CvdDeficiency.TRITANOPIA`) and their 256-entry 8-bit sRGB lookup tables (`cvd_isoluminant_lut_u8`, `render_cvd_isoluminant_field_srgb`). Each palette projects opponent stops orthogonal to its dichromatic confusion axis onto the constant Rec.709 relative-luminance plane (`Y = 0.18`, excursion `<= 0.02`) while enforcing `R / (R + G + B) <= 0.72` (strictly below the ITU-R BT.1702-3 §2.2 `0.80` saturated-red threshold). `simulate_cvd_linear_rgb` and `screen_cvd_palette_isoluminant` verify simulated perceptual contrast (`CIELAB ΔE76 >= 25.0`) using the Viénot, Brettel & Mollon (1999) protanopia/deuteranopia and Brettel, Viénot & Mollon (1997) two-half-plane tritanopia models.
