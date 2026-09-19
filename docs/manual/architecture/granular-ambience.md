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

```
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

```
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

The consequence is that a granular library stores at a considerably lower RMS than the procedural generator produces. Ambience carrying thirty decibels of crest cannot also carry a high RMS without clipping; a low common level is what level-matching such material means. This matters when a bed level is chosen — see below.

## Bed level in a mix

The peak policy constrains the **sum** of the carrier's peak and the bed's peak against a fixed ceiling. Two consequences follow for a granular source and neither is obvious from the contract alone.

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
