# Building and Auditioning Ambient Grain Libraries

This runbook covers the whole path from a folder of field recordings to a bed a listener can judge: curating the material, building a pinned library, choosing a grain schedule, rendering an audition, and verifying that what was produced is what the records say.

For what the format guarantees and why, see [Granular Ambience](../architecture/granular-ambience.md). Use the project virtual environment for every command below.

## 1. Write a curation document

Which recordings belong to a texture is a judgement, not a computation, and nothing in the build searches a directory or infers a texture from a filename. The judgement is written down instead, in one reviewable JSON file:

```json
{
  "schema_version": "fluctara.ambient-grain-curation.v1",
  "library_id": "rain",
  "library_version": "2026.09.07",
  "sample_rate_hz": 48000,
  "clips": [
    { "path": "/path/to/rain on leaves.wav" },
    { "path": "/path/to/long storm.wav", "start_seconds": 12.0, "end_seconds": 74.0 }
  ]
}
```

`start_seconds` defaults to zero and `end_seconds` to the end of the recording, so a whole file needs only its path. An end beyond the recording is truncated; a start beyond it is refused.

Three rules the builder enforces, and one it cannot:

- **The rate must be one the transport serves** — 44,100 or 48,000 Hz. Sources at another rate are converted with a polyphase filter, which makes the material addressable at the rate the render needs and adds no detail that was not recorded.
- **Each chosen span must exceed `MIN_CLIP_SECONDS`.** A fragment too short to offer more than one grain becomes a loop at the grain rate.
- **Each span must survive level-matching.** A recording that is one loud event and otherwise near silence is refused rather than limited.
- **Licensing is not checked and cannot be.** A curation document may name any file on the machine. The resulting library is exactly as licensed as its sources are.

Keep the document. It is the record of what was picked, and rebuilding a library means editing one file rather than reconstructing a command line from memory.

## 2. Build the library

```bash
.venv/bin/python tools/build_ambient_grain_library.py \
    --curation curations/rain.json \
    --output libraries/rain
```

The command prints the library identity, its clip count, its duration and its payload digest. Record the digest: it identifies the material a render read, and it is the value the loader checks on every subsequent use.

A library is immutable. The command refuses to write into a directory that exists, because a digest already names what is there.

## 3. Choose a grain schedule

Two numbers, both per texture, and the differences are audible.

**Grain length** decides how much of a recording each fragment quotes. Droplets need a short grain to stay droplets; a swell needs a long one to keep its shape; a bird call cut at a tenth of a second stops being a bird call. Useful starting points are around 1.2 s for rain and running water and around 1.5 s for wind, forest, ocean and night material.

**Overlap** decides how many grains sound at once, and it is the control over how eventful the result is. Few long grains leave each fragment audible as a separate event, which a listener tracks and finds distracting. More grains bury each fragment under simultaneous material. Raising the overlap from three or four to sixteen roughly halves the variation in spectral centroid across a render, measured over half-second windows.

**Check the grain rate** with `GrainSchedule.grain_rate_hz`. It is `overlap / grain_seconds`, and it is the rate at which any residual coherence between overlapping grains would appear. Keeping it below `ROUGHNESS_BAND_HZ` — that is, below about 15 Hz — costs nothing and removes a class of defect. At overlap 16, a grain of 1.2 s gives 13.3 Hz and a grain of 1.5 s gives 10.7 Hz.

## 4. Render an audition

```bash
.venv/bin/python tools/render_ambient_grains.py \
    --library libraries/rain \
    --output auditions/rain.wav \
    --seed 20260907 \
    --duration-seconds 60 \
    --grain-seconds 1.2 \
    --overlap 16
```

The command composes any span from bounded blocks through the same division the transport uses, so an audition of an hour holds one block at a time. It prints the peak and RMS measured over what it wrote, never assumed, and it refuses to overwrite an existing render.

When auditioning several textures together, apply **one common gain** to the set rather than normalising each file, so the textures keep the level relationship the libraries give them.

## 5. Verify

- **The library is the one the record names.** `load_library` checks the payload digest, the clip table's tiling and every clip's peak; any of the three failing refuses the load rather than rendering material nobody can trace.
- **The render is reproducible.** The same library digest, seed and frame range give the same samples on any machine. Rendering a span in pieces and rendering it whole give identical audio.
- **The character is measurable.** `tools/characterise_ambient_source.py` reports how much a source's level and timbre move over the length of a session, which makes "livelier" a figure rather than an impression.

None of this says the result sounds like the environment it is named after. That is a listening judgement, it is the judgement that matters most, and a measurement that a source develops is not a substitute for it.

## Adding a texture

When new material arrives, the code does not change. The whole procedure is:

1. Write a curation document naming the recordings and the spans chosen from them.
2. Build the library and record the digest.
3. Pick a grain length and an overlap, checking the grain rate against the roughness band.
4. Render sixty seconds and listen.
5. If the texture is too eventful, raise the overlap before changing anything else. If it is the wrong sound, the curation is wrong, not the schedule.

Replacing the material behind an existing texture follows the same path under a new `library_version`. The previous library stays where it is; nothing renders differently under an unchanged name.
