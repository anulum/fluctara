# Audio Synthesis

Fluctara's audio pipeline generates binaural beats, isochronic tones, noise layers and analytic spatial cues. The Rust core (`fluctara-rs/crates/fluctara-audio/`) and the Python facade (`src/fluctara/audio/synthesizer.py`) have distinct buffer and validation contracts. See [Native audio contracts](../architecture/audio-contracts.md) for units, continuation, feature boundaries and quality observations.

## Binaural Beats

Binaural synthesis presents slightly different frequencies to the two channels. Their difference defines the requested beat frequency; generating the pair does not establish a listener's neural response.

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
| $f_{\text{beat}}$ | Requested channel-frequency difference (Hz); it does not measure a brainwave band. |
| $\phi_0$          | Initial phase offset (radians). Default: 0.                                                                            |
| $t_i$             | Sample time $= i / f_s$ where $f_s = 44100$ Hz.                                                                        |

The Rust implementation (`fluctara_audio::binaural`) adds to separate pre-allocated left/right buffers. Its allocating method and the Python facade return planar channels. The WASM wrapper explicitly interleaves those channels for JavaScript.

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
| `amplitude`    | 0.8     | Linear multiplier; finite valid inputs keep the envelope at most unity  |

Raised-cosine edges smooth the pulse envelope. The effective edge is capped at half the on-time; zero edge length gives a hard gate.

## Noise Generation

Five noise colours are available, each with distinct spectral characteristics:

| Colour | Spectral shape                    | Use case                                           |
|--------|-----------------------------------|----------------------------------------------------|
| White  | Flat power spectral density       | Broadband sound texture                 |
| Pink   | $1/f$ — power drops 3 dB/octave (rate-scaled Paul Kellet 3-pole IIR) | Low-frequency-weighted texture     |
| Brown  | $1/f^2$ — power drops 6 dB/octave above 16 Hz leaky high-pass pole   | Bass-heavy texture           |
| Blue   | Half-scaled first difference     | High-frequency-weighted texture |
| Violet | Quarter-scaled second difference   | Differenced high-frequency texture             |

Noise layers are mixed with entrainment tones at configurable amplitude (default `noise_amp = 0.15`).

## Spatial Audio

The native spatial processor applies analytic interaural level cues and a Woodworth spherical-head fractional interaural delay to mono input. It does not convolve a measured HRTF dataset.

**Position model (\`\`fluctara-audio::spatial.rs\`\`):**

$$\text{Position3D} = (\text{azimuth},\; \text{elevation},\; \text{distance})$$

- **Azimuth:** degrees, wrapped canonically into $[-180^\circ, 180^\circ]$ ($0^\circ$ is front, positive is right; e.g. $270^\circ$ wraps to $-90^\circ$ so ITD and ILD always agree on the delayed and attenuated ear; non-finite inputs fall back to $0^\circ$).
- **Elevation:** retained degrees; ignored by the current processor.
- **Distance:** metres; gain is `min(1, 1 / max(distance, 0.1))` (`NaN` falls back to `1.0`).

**Woodworth spherical diffraction ITD** (Woodworth, 1938, *Experimental Psychology*; Woodworth & Schlosberg, 1954): with head radius $a = 0.0875\;\text{m}$, speed of sound $c = 343.0\;\text{m/s}$, and lateral angle $\alpha = \min(|\theta_{\text{wrapped}}|,\; \pi - |\theta_{\text{wrapped}}|) \in [0, \pi/2]$ (preserving front/back cone-of-confusion symmetry across $\pm 90^\circ$):

$$\text{ITD}(\theta) = \operatorname{sign}(\theta_{\text{wrapped}})\,\frac{a}{c}\bigl(\alpha + \sin\alpha\bigr)$$

This reaches $\pm 655.82\;\mu\text{s}$ at $\theta = \pm 90^\circ$ and $0\;\mu\text{s}$ at $0^\circ$ and $\pm 180^\circ$.

**Stateful fractional-delay ring:** Streaming calls (`SpatialProcessor::process`, `spatialize_stream`, and Python `SpatialStream`) write sanitised mono samples into a bounded circular delay ring and read the far ear by linear sub-sample interpolation, carrying history continuously across chunk boundaries without leading-zero clicks even when a chunk is shorter than the interaural delay. One-shot `spatialize` applies the same fractional-delay kernel from a zeroed delay history without mutating the streaming ring. Position records do not establish physical speaker locations or device delivery.

## Audio Mixing Pipeline

The final audio output combines multiple layers:

1.  **Carrier tone** (binaural or isochronic)
2.  **Noise layer** (selected colour, mixed at `noise_amp`)
3.  **Optional spatial processing** (Woodworth spherical ITD fractional-delay ring and frequency-dependent ILD)
4.  **Ramp envelope** (fade-in at session start, fade-out at end)

Mixing produces floating-point PCM; master gain and relative loudness compensation are not peak limiters. The route layer validates and encodes supported output as WAV at 8–192 kHz in 16-bit or 24-bit PCM or 32-bit float. The `/api/v1/audio` generators render and encode one block of 65 536 frames at a time, so their memory does not grow with the duration; a render whose data would exceed the 4 GiB size field of a WAV file is refused before admission.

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
