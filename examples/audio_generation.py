# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Audio generation examples: binaural, isochronic, noise, mixing.

Usage:
    pip install -e ".[dev]"
    cd fluctara-rs && maturin develop --release && cd ..
    python examples/audio_generation.py
"""

from fluctara.audio.synthesizer import (
    AudioSynthesizer,
    BinauralParams,
    IsochronicParams,
    MixerParams,
    NoiseParams,
    SpatialParams,
    stereo_to_wav_bytes,
)

engine = AudioSynthesizer(sample_rate=44100)
duration = 10.0

# --- Binaural beats ---
left, right = engine.binaural(
    BinauralParams(carrier_hz=200, beat_hz=4.0, amplitude=0.7),
    duration,
)
print(f"Binaural: {len(left)} samples/ch, range [{left.min():.3f}, {left.max():.3f}]")

# --- Isochronic tones ---
mono = engine.isochronic(
    IsochronicParams(carrier_hz=340, pulse_hz=40.0, duty_cycle=0.5),
    duration,
)
print(f"Isochronic: {len(mono)} samples, range [{mono.min():.3f}, {mono.max():.3f}]")

# --- Colored noise ---
pink = engine.noise(NoiseParams(color="pink", amplitude=0.2), duration)
print(f"Pink noise: {len(pink)} samples, range [{pink.min():.3f}, {pink.max():.3f}]")

# --- Spatial audio ---
sl, sr = engine.spatialize(mono, SpatialParams(azimuth=45.0, distance=1.5, frequency_hz=340.0))
print(f"Spatialized: {len(sl)} samples/ch")

# --- Multi-carrier mix ---
carriers = [
    {"carrier_hz": 200.0, "beat_hz": 4.0, "amplitude": 0.5},
    {"carrier_hz": 400.0, "beat_hz": 10.0, "amplitude": 0.3},
]
ml, mr = engine.mix(MixerParams(carriers=carriers, master_amplitude=0.8), duration)
wav = stereo_to_wav_bytes(ml, mr)
print(f"Mix: {len(wav):,} bytes WAV ({duration:.0f}s, 2 carriers)")
