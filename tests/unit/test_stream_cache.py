# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stream cache tests
"""Tests for the on-disk rendered-WAV cache."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from fluctara.protocols import stream_cache


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("FLUCTARA_STREAM_CACHE_DIR", str(tmp_path))
    return tmp_path


def _render(**overrides: object) -> Path:
    params: dict[str, Any] = {
        "duration_s": 1.0,
        "sample_rate": 44100,
        "bit_depth": 16,
        "amplitude_scale": 1.0,
    }
    params.update(overrides)
    return stream_cache.render_to_cache("power_nap", **params)


class TestRender:
    def test_renders_a_valid_wav_file(self, _isolated_cache: Path) -> None:
        path = _render()
        assert path.parent == _isolated_cache
        assert path.read_bytes()[:4] == b"RIFF"
        assert path.stat().st_size > 44

    def test_cache_hit_reuses_file_without_re_rendering(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = {"n": 0}
        real = vars(stream_cache)["protocol_template_stream"]

        def counting(*args: object, **kwargs: object) -> object:
            calls["n"] += 1
            return real(*args, **kwargs)

        monkeypatch.setattr(stream_cache, "protocol_template_stream", counting)
        first = _render()
        second = _render()
        assert first == second
        assert calls["n"] == 1  # second call served from cache

    def test_cached_file_equals_the_one_shot_render(self) -> None:
        """The file written block by block equals the template's WAV bytes."""
        from fluctara.protocols.templates import render_protocol_template_wav

        path = _render(duration_s=2.0, bit_depth=24)
        expected = render_protocol_template_wav(
            "power_nap", duration_s=2.0, sample_rate=44100, bit_depth=24, amplitude_scale=1.0
        )
        assert path.read_bytes() == expected

    def test_concurrent_requests_render_one_file_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Requests for the same key that arrive together wait for one render."""
        calls = {"n": 0}
        real = vars(stream_cache)["protocol_template_stream"]
        release = threading.Event()

        def slow(*args: object, **kwargs: object) -> object:
            calls["n"] += 1
            release.wait(120)
            return real(*args, **kwargs)

        monkeypatch.setattr(stream_cache, "protocol_template_stream", slow)
        paths: list[Path] = []
        threads = [threading.Thread(target=lambda: paths.append(_render())) for _ in range(3)]
        for thread in threads:
            thread.start()
        time.sleep(0.2)
        release.set()
        for thread in threads:
            thread.join()
        assert calls["n"] == 1
        assert len(set(paths)) == 1

    def test_distinct_params_render_distinct_files(self) -> None:
        assert _render(duration_s=1.0) != _render(duration_s=2.0)

    def test_unknown_protocol_raises_key_error(self) -> None:
        with pytest.raises(KeyError):
            stream_cache.render_to_cache(
                "does_not_exist",
                duration_s=1.0,
                sample_rate=44100,
                bit_depth=16,
                amplitude_scale=1.0,
            )

    def test_cleans_up_temp_file_when_rendering_fails(
        self, _isolated_cache: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A failure while the render is being written leaves no partial file."""

        class Broken:
            """A stream whose bytes fail after the header."""

            content_length = 8

            def iter_bytes(self) -> object:
                """Yield a header, then fail."""
                yield b"RIFF"
                raise RuntimeError("renderer failed")

        monkeypatch.setattr(stream_cache, "protocol_template_stream", lambda *a, **k: Broken())
        with pytest.raises(RuntimeError, match="renderer failed"):
            _render()
        assert list(_isolated_cache.iterdir()) == []

    def test_cleans_up_temp_file_on_publish_failure(
        self, _isolated_cache: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(*_args: object, **_kwargs: object) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(os, "replace", boom)
        with pytest.raises(OSError, match="disk full"):
            _render()
        assert list(_isolated_cache.glob("*.tmp")) == []


class TestPrune:
    def test_prune_removes_stale_and_keeps_fresh(self, _isolated_cache: Path) -> None:
        path = _render()
        stale = _isolated_cache / "00stale.wav"
        stale.write_bytes(b"RIFFxxxx")
        old = time.time() - 10_000
        os.utime(stale, (old, old))

        removed = stream_cache.prune_cache(max_age_s=5_000)
        assert removed == 1
        assert not stale.exists()
        assert path.exists()

    def test_prune_on_empty_cache_returns_zero(self) -> None:
        assert stream_cache.prune_cache(max_age_s=1.0) == 0

    def test_prune_skips_entries_that_fail_to_remove(
        self, _isolated_cache: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stale = _isolated_cache / "00stale.wav"
        stale.write_bytes(b"RIFFxxxx")
        old = time.time() - 10_000
        os.utime(stale, (old, old))
        real_unlink = Path.unlink

        def maybe_boom(self: Path, missing_ok: bool = False) -> None:
            if self.name == "00stale.wav":
                raise OSError("locked")
            real_unlink(self, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", maybe_boom)
        assert stream_cache.prune_cache(max_age_s=5_000) == 0
        assert stale.exists()


def test_cache_dir_is_created(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "nested" / "cache"
    monkeypatch.setenv("FLUCTARA_STREAM_CACHE_DIR", str(target))
    assert stream_cache.cache_dir() == target
    assert target.is_dir()
