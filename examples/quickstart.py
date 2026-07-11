# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Quickstart: generate a 30-second binaural WAV file.

Usage:
    pip install -e ".[dev]"
    cd fluctara-rs && maturin develop --release && cd ..
    python examples/quickstart.py
"""

from pathlib import Path

from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, stereo_to_wav_bytes

engine = AudioSynthesizer()
left, right = engine.binaural(BinauralParams(carrier_hz=400, beat_hz=10), duration_s=30.0)
wav = stereo_to_wav_bytes(left, right)

out = Path("quickstart_output.wav")
out.write_bytes(wav)
print(f"Wrote {len(wav):,} bytes to {out} (30s, 400 Hz carrier, 10 Hz alpha beat)")
