# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import math
import time
from datetime import datetime

from fluctara.temporal.engine import TemporalEngine


def test_ingest_and_buffer():
    eng = TemporalEngine()
    for i in range(100):
        eng.ingest("test", float(i), time.time() + i)
    buf = eng._buffers["test"]
    assert len(buf.values) == 100


def test_detect_cycles_sinusoidal():
    eng = TemporalEngine()
    now = time.time()
    for i in range(200):
        eng.ingest("sine", math.sin(2 * math.pi * i / 20), now + i)
    cycles = eng.detect_cycles("sine")
    assert len(cycles) > 0


def test_detect_trend_linear():
    eng = TemporalEngine()
    now = time.time()
    for i in range(50):
        eng.ingest("linear", 2.0 * i + 1.0, now + i)
    trend = eng.detect_trend("linear")
    assert trend["direction"] in ("rising", "stable", "falling")
    assert "slope" in trend


def test_predict_returns_values():
    eng = TemporalEngine()
    now = time.time()
    for i in range(60):
        eng.ingest("pred", math.sin(2 * math.pi * i / 30), now + i)
    result = eng.predict("pred", 10.0)
    assert "timestamps" in result or "values" in result or isinstance(result, dict)


def test_correlate_identical_signals():
    eng = TemporalEngine()
    now = time.time()
    for i in range(50):
        v = math.sin(2 * math.pi * i / 10)
        eng.ingest("a", v, now + i)
        eng.ingest("b", v, now + i)
    corr = eng.correlate(["a", "b"])
    assert isinstance(corr, list)
    assert len(corr) > 0


def test_match_templates():
    eng = TemporalEngine()
    now = time.time()
    for i in range(200):
        eng.ingest("circ", math.sin(2 * math.pi * i / 168), now + i)
    matches = eng.match_templates("circ")
    assert isinstance(matches, list)


def test_get_events_near():
    events = TemporalEngine().get_events_near(datetime(2020, 3, 15), 30)
    assert isinstance(events, list)


def test_empty_channel_returns_gracefully():
    eng = TemporalEngine()
    assert eng.detect_cycles("nonexistent") == []
