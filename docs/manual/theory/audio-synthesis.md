# Audio Synthesis

Fluctara's audio pipeline generates binaural beats, isochronic tones, noise layers, and spatial audio in real time. The compute core is Rust (`fluctara-rs/crates/fluctara-audio/`); the Python layer (`src/fluctara/audio/synthesizer.py`) provides a facade for the API and CLI.

## Binaural Beats

Binaural beats exploit the auditory system's frequency-following response: presenting slightly different frequencies to each ear produces a perceived beat at the difference frequency.

**Generation formula:**

$$\begin{aligned}
\text{left}[i]  &= A \cdot \sin(2\pi \, f_c \, t_i + \phi_0) \\
\text{right}[i] &= A \cdot \sin\!\bigl(2\pi \, (f_c + f_{\text{beat}}) \, t_i + \phi_0\bigr)
\end{aligned}$$

where:

|                   |                                                                                                                        |
|-------------------|------------------------------------------------------------------------------------------------------------------------|
| $A$               | Amplitude (normalised, typically 0.0–1.0)                                                                              |
| $f_c$             | Carrier frequency (Hz). Default: 400 Hz.                                                                               |
| $f_{\text{beat}}$ | Target beat frequency (Hz). Determines the brainwave band: delta \< 4, theta 4–8, alpha 8–13, beta 13–30, gamma \> 30. |
| $\phi_0$          | Initial phase offset (radians). Default: 0.                                                                            |
| $t_i$             | Sample time $= i / f_s$ where $f_s = 44100$ Hz.                                                                        |

The Rust implementation (`fluctara-audio::binaural.rs`) operates on pre-allocated sample buffers and produces interleaved stereo PCM.

## Isochronic Tones

Isochronic tones use amplitude modulation rather than binaural interference. A carrier tone is multiplied by a pulsed envelope at the target frequency, producing rhythmic on/off bursts.

**Envelope construction:**

1.  Compute the pulse period: $T = 1 / f_{\text{pulse}}$.
2.  The "on" fraction is the duty cycle $d \in [0, 1]$.
3.  During the "on" phase, the envelope ramps up with a raised cosine over `edge_samples`, holds at 1.0, then ramps down.
4.  During the "off" phase, the envelope is 0.

**Parameters:**

| Parameter      | Default | Description                                        |
|----------------|---------|----------------------------------------------------|
| `carrier_hz`   | 340 Hz  | Base tone frequency                                |
| `pulse_hz`     | 10 Hz   | Modulation / beat rate                             |
| `duty_cycle`   | 0.5     | Fraction of each period the tone is active         |
| `edge_samples` | 44      | Raised cosine transition width (~1 ms at 44.1 kHz) |
| `amplitude`    | 0.8     | Peak amplitude (all samples capped to ±amplitude)  |

The raised cosine edges prevent spectral splatter and audible clicks that would occur with hard on/off transitions.

## Noise Generation

Five noise colours are available, each with distinct spectral characteristics:

| Colour | Spectral shape                    | Use case                                           |
|--------|-----------------------------------|----------------------------------------------------|
| White  | Flat power spectral density       | Broadband masking, tinnitus relief                 |
| Pink   | $1/f$ — power drops 3 dB/octave   | Relaxation, sleep, natural-sounding background     |
| Brown  | $1/f^2$ — power drops 6 dB/octave | Deep relaxation, bass-heavy environments           |
| Blue   | $f$ — power rises 3 dB/octave     | Cognitive focus, counteracts low-frequency fatigue |
| Violet | $f^2$ — power rises 6 dB/octave   | Tinnitus masking at higher frequencies             |

Noise layers are mixed with entrainment tones at configurable amplitude (default `noise_amp = 0.15`).

## Spatial Audio

HRTF-based 3D positioning places audio sources in a virtual sound field around the listener's head.

**Position model (\`\`fluctara-audio::spatial.rs\`\`):**

$$\text{Position3D} = (\text{azimuth},\; \text{elevation},\; \text{distance})$$

- **Azimuth:** 0–360° (0° = front, 90° = right, 180° = behind).
- **Elevation:** -90° to +90° (negative = below, positive = above).
- **Distance:** Metres (inverse-square attenuation, air absorption).

Pre-computed HRTF convolution filters are applied per-ear. The SCPN L7 (Geometrical-Symbolic) layer's phase drives the azimuth parameter, creating a slowly rotating sound field synchronised with symbolic processing rhythms.

## Audio Mixing Pipeline

The final audio output combines multiple layers:

1.  **Carrier tone** (binaural or isochronic)
2.  **Noise layer** (selected colour, mixed at `noise_amp`)
3.  **Spatial processing** (HRTF convolution)
4.  **Ramp envelope** (fade-in at session start, fade-out at end)

All mixing is done in floating-point PCM, normalised to \[-1, 1\], and exported as stereo WAV at 8–192 kHz in 16-bit or 24-bit PCM or 32-bit float. The `/api/v1/audio` generators render and encode one block of 65 536 frames at a time, so their memory does not grow with the duration; a render whose data would exceed the 4 GiB size field of a WAV file is refused before admission.

## Cymatics Visualisation

The cymatics generator (`src/fluctara/cymatics/generator.py`) returns deterministic mathematical studies under ``fluctara.cymatics.v2``; these
are not measured plates, fluid dispersion or automatic live-audio synchronisation:

**Chladni plate patterns:**

$$Z(x, y) = \cos(m\pi x) \cos(n\pi y) - \cos(n\pi x) \cos(m\pi y)$$

Nodal lines (where $Z = 0$) form the characteristic geometric patterns. Each SCPN layer maps to a Chladni mode:

| Layer | Mode (m, n)  |
|-------|--------------|
| L1    | (2, 3)       |
| L2    | (3, 4)       |
| L3    | (4, 5)       |
| L16   | (10, 18)     |

**Faraday-named artistic study:** Polar rows theta and columns radius, with
J0 radial factor, threefold angular factor and dimensionless exponential damping.
Amplitude multiplies the field and is not normalised away.

**Lissajous curves:**

$$x(t) = \sin(f_x \cdot t + \varphi), \qquad
y(t) = \sin(f_y \cdot t)$$

Sampling includes t=0 and t=2π, with phase on x. A 1:1 ratio and π/2 phase
produce a circle; zero phase gives a line. Ratios are cycles per parameter turn.

## API Endpoints

| Method | Path                       | Description                                      |
|--------|----------------------------|--------------------------------------------------|
| POST   | `/api/v1/audio/binaural`   | Generate binaural beat audio                     |
| POST   | `/api/v1/audio/isochronic` | Generate isochronic tone audio                   |
| POST   | `/api/v1/audio/noise`      | Generate noise audio                             |
| POST   | `/api/v1/audio/mix`        | Sum up to 32 binaural and isochronic carriers    |

## Source Files

| Component                    | Location                                              |
|------------------------------|-------------------------------------------------------|
| Binaural generator (Rust)    | `fluctara-rs/crates/fluctara-audio/src/binaural.rs`   |
| Isochronic generator (Rust)  | `fluctara-rs/crates/fluctara-audio/src/isochronic.rs` |
| Spatial processing (Rust)    | `fluctara-rs/crates/fluctara-audio/src/spatial.rs`    |
| Audio engine (Python facade) | `src/fluctara/audio/synthesizer.py`                   |
| Cymatics engine              | `src/fluctara/cymatics/generator.py`                  |
| Audio API routes             | `src/fluctara/api/v1/audio.py`                        |
| Block-by-block route renders | `src/fluctara/audio/generator_streams.py`             |
