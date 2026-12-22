# Granular Ambience

Fluctara's environmental beds come in two forms. The **procedural** source computes every sample from a seed with no recorded material at all. The **granular** source builds ambience by overlapping short fragments cut from real field recordings, and keeps the procedural source's determinism by making *which* fragment plays *when* a pure function of the seed and the absolute frame index.

The reason for the second form is narrow and worth stating plainly: timbre cannot be derived. A weighted sum of value noise can be made to develop over a session, to never repeat, and to satisfy every statistical description of a natural soundscape, and it will still not sound like rain. What rain sounds like is a property of rain, and the only way into a generator is a recording of it.

What the granular source does **not** give up is the set of guarantees the transport already rests on. A span renders identically whether requested whole or in pieces, a seek to any frame costs what a seek to frame zero costs, and `pcm_sha256` remains a function of `(start_frame, frame_count)` rather than of where a producer happened to cut. Those properties are the subject of the rest of this page.

## The grain lattice

Grains are laid on a fixed lattice. Grain `k` begins at `k · hop`, every grain is `grain_frames` long, and `hop = grain_frames / overlap`. The grains covering an output frame are therefore an arithmetic range computed from that frame alone — no scan from the beginning of a session, no accumulator, no sequentially advanced generator.

This is why the lattice is fixed rather than jittered. Randomised onsets are the conventional way to make a granular texture sound less mechanical, and they would cost bit-exact seek, bounded streaming and the digest contract. The variety comes from the material instead: each grain reads a different place in a different recording.

`grain_frames` must be a whole number of hops, so `GrainSchedule` rejects a schedule that cannot tile before any audio is rendered.

## The window and why it is a sine

Grains cut from unrelated places in a library are mutually incoherent, so their **powers** add rather than their amplitudes. The condition that must hold is therefore on the squared window, not on the window:

```text
Σ_k w²(x − k/D) = D/2      for every integer D ≥ 2 and every x
```

For `w(x) = sin(πx)` this is exact, because the cosine terms of the double-angle expansion sum to zero over a full cycle. Scaling the sum by `√(2/D)` consequently leaves the material's level unchanged and leaves no residual ripple at the grain rate. That ripple, when a granular bed has one, is heard as breathing in time with the machinery, and it is the commonest defect in the technique.

The window is evaluated at `sin(π(p + ½)/L)` for integer `p` in `[0, L)`. The half-frame offset keeps the envelope symmetric, wastes no sample at either end, and is what makes the identity hold at every output frame rather than only away from the boundaries.

### The boundary the identity does not cover

Power complementarity holds for incoherent material. Material that is coherent across the whole library — a constant, or a tone well below the hop rate — has its amplitudes added instead, and those do ripple at the grain rate, by the factor the geometric sum of the window phases predicts. This is the reason a grain library holds field recordings rather than synthesised tones.

`ROUGHNESS_BAND_HZ` records the rates at which such a residue would be audible as roughness rather than as movement, and `GrainSchedule.grain_rate_hz` reports where a schedule sits relative to it. Neither is enforced: whether any residue exists depends on the material, not on the schedule alone.

## Choosing the grains

Two draws are made per grain, on separate lanes so the answers are uncorrelated: which clip, and where within it. Reusing a lane would tie the two together and the material would visibly repeat.

Clips are weighted by **how many distinct grains each can supply** — its frame count less the grain length — rather than counted equally. A two-minute recording therefore contributes twice the grains of a one-minute one, and the material is sampled evenly across its length rather than evenly across files.

No grain crosses from one recording into the next. A clip shorter than the grain length supplies nothing at all rather than being read across its own end, which would splice two unrelated places together at full level.

## The library format

A grain library is one immutable directory:

```text
manifest.json   schema, identity, sample rate, clip table
samples.f32     every clip's audio, mono, little-endian float32, back to back
```

The material is pinned because the render's checkability depends on it. The transport binds `pcm_sha256` to a request so a listener can verify that the audio delivered is the audio the receipt describes; that survives the move to recorded material only if the recordings are pinned too. The payload digest belongs to the source's identity, and changing a recording changes the library version.

Three checks run on load, because they catch three different failures:

| Check | Catches |
|---|---|
| Payload SHA-256 against the manifest | Substituted or corrupted material |
| Clip table tiles the payload exactly | A manifest describing a layout the payload does not have |
| Per-clip peak against the payload | A manifest edited by hand without a rebuild |

The peak is a maximum rather than a sum, so it is exact and independent of summation order and can be compared for equality. Nothing whose value depends on summation order is persisted in the manifest.

### Level and crest factor

Every clip is normalised to a common RMS as it enters a library, so a bed's dynamics come from the render rather than from an accident of which decade a recording was gain-staged in. Recordings that are one loud event and otherwise near silence are refused rather than limited into shape: a one-shot does not granulate into a bed.

`TARGET_CLIP_RMS` and `MAX_CLIP_PEAK` together fix the largest crest factor a clip may have and still be admitted, at about 33.8 dB. Natural ambience measures roughly 13 dB of crest for steady rain and 30 dB for a creek with splashes, so the ceiling admits the range with room while still refusing a single impulse in a second of silence, which reaches about 46 dB.

The consequence is that a granular library stores at a considerably lower RMS than the procedural generator produces. Ambience carrying thirty decibels of crest cannot also carry a high RMS without clipping; a low common level is what level-matching such material means.

Both `GrainLibrary` (Rust and Python) and the mixer's interval receipts publish source crest explicitly:

- `GrainLibrary.crest()` reports the deterministic manifest crest (`max(clip.peak) / target_clip_rms`) alongside the measured payload RMS crest, tagged with `material_crest_statistic_not_session_peak_bound`.
- `observe_source_crest()` and `EnvironmentalMixReceipt.source_crest` report the exact rendered bed interval's RMS, sample peak, and crest factor, tagged with `observed_interval_crest_not_session_peak_bound`.

Neither crest statistic is a worst-case session peak bound for arbitrary future spans, and neither replaces `BED_SAMPLE_PEAK_BOUND` in `admit_bed`.

## Mixing a granular bed and bed-to-carrier balance

`mix_environmental_soundscape_with_material` (and `AudioSynthesizer.granular_environmental_mix`) mixes a verified in-memory `GrainLibrary` through the same fail-closed carrier-preserving mixer, ultrasonic low-pass bed guard, equal-power crossfade, integrity probes, true-peak ceiling, and canonical receipt verifier used by procedural beds. Granular requests bind `library_id`, `library_version`, `library_samples_sha256`, `grain_frames`, and `overlap` inside `EnvironmentalSource.granular` (`source_version = "fluctara-granular-environment-v1"`), and the mixer re-verifies the in-memory library's payload digest, finiteness, clip tiling, sample rate, and per-clip peaks before rendering.

Because a granular library sits near −34 dBFS RMS, reaching an audible balance under a carrier requires positive gain on the bed rather than attenuation alone. `EnvironmentalMixConfig` adds an optional `bed_to_carrier_ratio_db` field (`[-60, 0]` dB):

- Leaving `bed_to_carrier_ratio_db` unset preserves byte-identical v1 attenuation semantics (`carrier_gain_db == 0.0`, `bed_gain_db in [-120, 0]`).
- Setting `bed_to_carrier_ratio_db` permits carrier attenuation (`carrier_gain_db in [-60, 0]`) and derives the constant bed gain required to place the routed bed stem at the requested RMS ratio relative to the scaled carrier while recording `derived_bed_gain_db`, `observed_bed_to_carrier_ratio_db`, and `source_crest` in the verified receipt and enforcing every carrier probe and true-peak ceiling fail-closed.

Ahead of a render, `solve_bed_carrier_balance` (mirrored identically in Rust and `fluctara.audio.ambient_headroom`) derives carrier scaling and bed gain from a source's published reference RMS and crest across the reference ladder (`−22` to `−7` dB in `3` dB steps around `−13` dB), supporting both `derive_carrier_scale` (attenuate carrier to hold the ratio) and `fixed_carrier` (hold carrier at 0 dB and clamp the ratio) without modifying `BED_SAMPLE_PEAK_BOUND` (`1.0`).

## Granular catalogue entries

The soundscape catalogue defines seven `2.0.0` granular source entries (`granular-gentle-{rain,forest,stream,ocean,wind,fire,night}`, `source_class = "granular_recorded"`) with overlap `16` and per-texture grain lengths (`1.2 s` for rain and stream at `13.3 Hz`; `1.5 s` for forest, ocean, wind, fire, and night at `10.7 Hz`, all below `ROUGHNESS_BAND_HZ`), leaving procedural `0.9.0`, `1.0.0`, and `1.1.0` records untouched. Granular entries start in `pending_material` lifecycle so production asset builders and chunk transport fail closed until licensed, auditioned grain libraries are bound and promoted. `bind_granular_catalogue_source` binds an in-memory verified library to a granular record copy for offline mixing and crest publication without mutating the catalogue or its lifecycle.

## Bed level in a mix

The peak policy constrains the **sum** of the carrier's peak and the bed's peak against a fixed ceiling. `formal/lean/MixPeak.lean` contains proofs, checked by Lean in CI, that this sum bounds every sample of the mix, that it is enough to evaluate the carrier at the knots of its gain curves, and that a bed within the remaining headroom keeps the mix within the ceiling. The proofs are about samples; the peak between two samples and the rounding of floating-point numbers are outside them.

Two consequences follow for a granular source and neither is obvious from the contract alone.

First, a bed gain expressed as attenuation is relative to the source's own stored level, and the two source forms do not store at the same level. A gain that gives an audible procedural bed gives a considerably quieter granular one.

Second, `admit_bed` computes the admissible bed level from `BED_SAMPLE_PEAK_BOUND`, which is the worst case a bed may peak at. A granular render's actual peak is well below that worst case, so the admitted level is correspondingly conservative. A source that declared its own peak would recover the difference, and doing so would move a limit that exists for hearing safety — a declared bound that was ever wrong would defeat the ceiling. The per-interval qualification path measures the real peak sum and refuses on `peak_sum_exceeded`, so such a bound is verifiable after the fact as well as declared before it.

## Boundaries

Determinism, exact seeking and a matching digest are properties of the render. They are not evidence that a bed is audible at a physical transducer, that it resembles the environment it is named after, or that it has any effect on a listener. Whether recorded material sounds like the thing it was recorded from is a listening judgement and no measurement on this page substitutes for one.

A library asserts no right to the material it holds. Licensing is settled outside the format, and a library built from unlicensed recordings is development material whatever its manifest says.

## API

::: fluctara.audio.ambient_grains

::: fluctara.audio.ambient_granular

::: fluctara.audio.ambient_draw

::: fluctara.audio.ambient_grain_build
