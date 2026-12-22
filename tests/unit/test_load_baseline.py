# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test the load-baseline harness
"""The load-baseline harness: statistics, knee, configuration, accounts and its failure paths.

Network paths run against real local servers: a small threaded HTTP server for the route
outcomes and the refusals, and real subprocesses for the server lifecycle. The full run
against the API itself is ``tests/integration/test_load_baseline_smoke.py``.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import runpy
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import websockets
from tools import load_baseline as lb

from fluctara.platform.auth import verify_token
from fluctara.platform.store import UserStore

REPO = Path(__file__).resolve().parents[2]


def _level(
    concurrency: int, rps: float, p99: float, errors: int = 0, ops: int = 100
) -> lb.LevelResult:
    """A level with the given throughput, p99 and errors."""
    return lb.LevelResult(
        scenario="s",
        concurrency=concurrency,
        duration_s=1.0,
        operations=ops,
        errors=errors,
        throttled=0,
        throughput_per_s=rps,
        p50_ms=1.0,
        p95_ms=2.0,
        p99_ms=p99,
        max_ms=p99,
        cpu_percent=10.0,
        rss_mib_max=100.0,
        error_reasons={},
    )


class _Handler(BaseHTTPRequestHandler):
    """200 for /ok, 429 for /throttle, 404 for anything else."""

    def _answer(self) -> None:
        """Answer with the status the path selects."""
        code = {"/ok": 200, "/throttle": 429}.get(self.path.split("?")[0], 404)
        self.send_response(code)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    # http.server dispatches on these attribute names.
    do_GET = _answer
    do_PATCH = _answer

    def log_message(self, *args: Any, **kwargs: Any) -> None:
        """Stay quiet."""


@pytest.fixture
def plain_server() -> Iterator[str]:
    """A local HTTP server that is not the API (and speaks no WebSocket)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


class TestStatistics:
    """Percentiles, level summaries and failure."""

    def test_percentile_is_nearest_rank(self) -> None:
        """p50/p95/p99 by nearest rank; nothing gives NaN; q outside 0..100 is refused."""
        values = [float(v) for v in range(1, 101)]
        assert lb.percentile(values, 50) == 50.0
        assert lb.percentile(values, 95) == 95.0
        assert lb.percentile(values, 99) == 99.0
        assert lb.percentile(values, 100) == 100.0
        assert lb.percentile([7.0], 0) == 7.0
        assert math.isnan(lb.percentile([], 50))
        with pytest.raises(ValueError, match="0..100"):
            lb.percentile(values, 101)

    def test_summary_counts_operations_errors_and_throttling(self) -> None:
        """A level reduces its samples; throttled answers count as failed."""
        samples = lb.Samples()
        for ms in (10.0, 20.0, 30.0, 40.0):
            samples.ok(ms)
        samples.error("HTTP 500 GET /x")
        samples.error_n("undelivered", 2)
        samples.error_n("undelivered", 0)
        samples.throttled = 2
        level = lb.summarise("route_mix", 8, 2.0, samples, 150.04, 321.06)
        assert (level.operations, level.errors, level.throttled) == (4, 3, 2)
        assert level.throughput_per_s == 2.0
        assert (level.p50_ms, level.p99_ms, level.max_ms) == (20.0, 40.0, 40.0)
        assert level.error_reasons == {"HTTP 500 GET /x": 1, "undelivered": 2}
        assert level.error_rate == pytest.approx(5 / 9)
        assert (level.cpu_percent, level.rss_mib_max) == (150.0, 321.1)

    def test_an_empty_level_has_no_rate_and_fails(self) -> None:
        """No operations: no throughput, NaN latencies, error rate 0, and a failed level."""
        level = lb.summarise("ws_fanout", 1, 0.0, lb.Samples(), 0.0, 0.0)
        assert level.throughput_per_s == 0.0 and math.isnan(level.max_ms)
        assert level.error_rate == 0.0
        assert lb.is_failure(level)

    def test_failure_is_errors_or_latency(self) -> None:
        """5 % errors or a 10 s p99 ends a ramp; a healthy level does not."""
        assert not lb.is_failure(_level(1, 100.0, 50.0))
        assert lb.is_failure(_level(1, 100.0, 50.0, errors=6, ops=100))
        assert lb.is_failure(_level(1, 100.0, 10_000.0))

    def test_merge_adds_samples(self) -> None:
        """Merging keeps every latency, error and throttled answer."""
        a, b = lb.Samples(), lb.Samples()
        a.ok(1.0)
        b.ok(2.0)
        b.error("x")
        b.throttled = 3
        a.merge(b)
        assert (a.latencies_ms, a.errors, a.throttled) == ([1.0, 2.0], {"x": 1}, 3)


class TestKnee:
    """Where a scenario stops scaling."""

    def test_a_scenario_that_keeps_scaling_has_no_knee(self) -> None:
        """Throughput doubling with flat latency never knees."""
        assert lb.find_knee([_level(c, 100.0 * c, 10.0) for c in (1, 2, 4, 8)]) is None

    def test_flat_throughput_with_rising_p99_is_the_knee(self) -> None:
        """Less than 10 % more throughput and more than 50 % more p99."""
        levels = [_level(1, 100.0, 10.0), _level(2, 190.0, 12.0), _level(4, 200.0, 30.0)]
        assert lb.find_knee(levels) == 4

    def test_flat_throughput_alone_is_not_the_knee(self) -> None:
        """A plateau without a latency rise is not yet the knee."""
        levels = [_level(1, 100.0, 10.0), _level(2, 105.0, 12.0)]
        assert lb.find_knee(levels) is None

    def test_errors_above_one_percent_are_the_knee(self) -> None:
        """Errors mark the knee even while throughput still rises."""
        levels = [_level(1, 100.0, 10.0), _level(2, 200.0, 11.0, errors=2, ops=100)]
        assert lb.find_knee(levels) == 2


class TestConfiguration:
    """The production-like environment, the route mix and the command line."""

    def test_the_environment_matches_the_production_template(self) -> None:
        """Every key deploy/setup.sh writes is set (the port is passed on the command line)."""
        template = (REPO / "deploy/setup.sh").read_text()
        block = template.split("<<ENVEOF", 1)[1].split("ENVEOF", 1)[0]
        lines = [line for line in block.splitlines() if "=" in line and not line.startswith("#")]
        keys = {line.split("=", 1)[0] for line in lines}
        env = lb.production_env(Path("/data"), "s" * 64, "k" * 64, "p" * 64)
        assert keys - {"FLUCTARA_PORT"} == set(env) - set(lb.REQUIRED_BEYOND_SETUP)
        assert not keys & set(lb.REQUIRED_BEYOND_SETUP)
        assert env["FLUCTARA_PRODUCTION"] == "true"
        assert env["FLUCTARA_MAIL_TRANSPORT"] == "sink"
        assert env["FLUCTARA_DB_URL"] == "sqlite:////data/app.db"
        assert env["FLUCTARA_PHI_ENCRYPTION_KEY"] == "p" * 64

    def test_the_route_mix_is_seeded_and_weighted(self) -> None:
        """The same seed gives the same routes; weights set the proportions."""
        first, second = lb.RouteMix(7), lb.RouteMix(7)
        picks = [first.next() for _ in range(5000)]
        assert picks[:50] == [second.next() for _ in range(50)]
        me = sum(1 for method, path, _ in picks if path == "/api/v1/auth/me")
        total_weight = sum(weight for *_, weight in lb.ROUTE_MIX)
        assert me / len(picks) == pytest.approx(4 / total_weight, abs=0.03)

    def test_command_line_defaults_and_refusals(self, tmp_path: Path) -> None:
        """Defaults parse; unknown scenarios and bad levels, durations or accounts are refused."""
        args = lb.parse_args(["--out", str(tmp_path)])
        assert args.scenario_list == list(lb.DEFAULT_SCENARIOS)
        assert args.level_list == list(lb.DEFAULT_LEVELS)
        for bad in (
            ["--scenarios", "nope"],
            ["--levels", "a,b"],
            ["--levels", "4,2"],
            ["--levels", "0"],
            ["--levels", ","],
            ["--duration", "0"],
            ["--warmup", "-1"],
            ["--accounts", "3"],
            ["--scenarios", "studio_export", "--levels", "1,12", "--accounts", "10"],
        ):
            with pytest.raises(SystemExit):
                lb.parse_args(["--out", str(tmp_path), *bad])

    def test_the_script_runs_as_a_command(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Run as a script, it parses its own command line (here ``--help``) and exits."""
        monkeypatch.setattr(sys, "argv", ["load_baseline.py", "--help"])
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_path(str(REPO / "tools/load_baseline.py"), run_name="__main__")
        assert exit_info.value.code == 0
        assert "--server-cpus" in capsys.readouterr().out

    def test_an_unknown_scenario_has_no_runner(self) -> None:
        """An unknown scenario cannot run."""
        with pytest.raises(ValueError, match="unknown scenario"):
            lb._runner("nope", 1)

    def test_the_server_command_runs_one_uvicorn_process(self) -> None:
        """One uvicorn process on the factory app, optionally pinned with taskset."""
        plain = lb.ServerProcess({}, 8123, None, Path("/dev/null")).command()
        assert plain[1:5] == ["-m", "uvicorn", "fluctara.server:create_app", "--factory"]
        assert "--workers" not in plain
        pinned = lb.ServerProcess({}, 8123, "0-3", Path("/dev/null")).command()
        assert pinned[:3] == ["taskset", "-c", "0-3"] and pinned[3:] == plain


class TestAccountsAndHost:
    """Accounts, tokens, /proc readings and the commit."""

    def test_accounts_are_verified_and_their_tokens_verify(self, tmp_path: Path) -> None:
        """Each provisioned account exists, is verified and has an access token for itself."""
        db = tmp_path / "auth.db"
        accounts = lb.provision_accounts(db, "x" * 64, 3)
        store = UserStore(db_path=str(db))
        for account in accounts:
            user = store.get_user(account.user_id)
            assert user is not None and user.email_verified_at
            claims = verify_token(account.token, "x" * 64, expected_type="access")
            assert claims is not None and claims["user_id"] == account.user_id

    def test_proc_usage_and_a_free_port(self) -> None:
        """This process has CPU time and resident memory; a free port is bindable."""
        cpu_s, rss_mib = lb.read_proc_usage(os.getpid())
        assert cpu_s > 0 and rss_mib > 1
        assert 1024 < lb.free_port() < 65536

    def test_process_tree_usage_includes_the_living_and_reaped_renderer(self) -> None:
        """Track real memory while a child lives and real CPU after it exits."""
        pid = os.getpid()
        cpu_before = lb.read_proc_tree_usage(pid)[0] - lb.read_proc_usage(pid)[0]
        program = """
import time

data = bytearray(b"x" * (8 * 1024 * 1024))
deadline = time.process_time() + 0.12
while time.process_time() < deadline:
    pass
print("ready", flush=True)
input()
"""
        with subprocess.Popen(
            [sys.executable, "-c", program],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as renderer:
            assert renderer.stdout is not None
            assert renderer.stdout.readline().strip() == "ready"
            try:
                assert lb.read_proc_tree_usage(pid)[1] > lb.read_proc_usage(pid)[1] + 4.0
            finally:
                renderer.communicate("\n", timeout=10)
        assert renderer.returncode == 0
        tree_cpu = lb.read_proc_tree_usage(pid)[0] - lb.read_proc_usage(pid)[0]
        assert tree_cpu >= cpu_before + 0.05

    def test_commit_marks_a_dirty_tree(self, tmp_path: Path) -> None:
        """A clean checkout gives its hash; a changed one adds +dirty."""

        def git(*args: str) -> None:
            """Run git in the temporary repository."""
            subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

        git("init", "-q")
        (tmp_path / "f").write_text("1")
        git("add", "f")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "c")
        assert re.fullmatch(r"[0-9a-f]{40}", lb.git_commit(tmp_path))
        (tmp_path / "f").write_text("2")
        assert lb.git_commit(tmp_path).endswith("+dirty")


class TestNetworkOutcomes:
    """Each outcome a virtual user can meet, against real local servers."""

    def test_route_outcomes_are_counted_by_kind(
        self, plain_server: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """2xx is timed, 429 is throttled, other 4xx/5xx are errors by route."""
        monkeypatch.setattr(
            lb,
            "ROUTE_MIX",
            (
                ("GET", "/ok", None, 1),
                ("GET", "/throttle", None, 1),
                ("PATCH", "/gone", {"a": 1}, 1),
            ),
        )
        accounts = [lb.Account("u", "t")]
        # A busy host may finish only one request in a window, so further windows with other
        # seeds follow until each of the three outcomes has come up.
        timed = throttled = 0
        errors: set[str] = set()
        for seed in range(1, 31):
            samples = asyncio.run(lb.route_mix_level(plain_server, accounts, 2, 0.3, seed))
            timed += len(samples.latencies_ms)
            throttled += samples.throttled
            errors |= set(samples.errors)
            if timed and throttled and errors:
                break
        assert timed > 0 and throttled > 0
        assert errors == {"HTTP 404 PATCH /gone"}

    def test_a_refused_connection_is_an_error(self) -> None:
        """Nothing listening: every request fails with the transport error's name."""
        url = f"http://127.0.0.1:{lb.free_port()}"
        samples = asyncio.run(lb.route_mix_level(url, [lb.Account("u", "t")], 1, 0.2, 1))
        assert not samples.latencies_ms and samples.errors.get("ConnectError", 0) > 0

    def test_a_server_without_the_group_socket_fails_rooms_and_cycles(
        self, plain_server: str
    ) -> None:
        """A handshake the server refuses counts as a room-setup or cycle error."""
        accounts = [lb.Account(f"u{i}", "t") for i in range(lb.ROOM_SIZE)]
        fanout = asyncio.run(lb.ws_fanout_level(plain_server, accounts, 1, 0.2))
        assert len(fanout.errors) == 1 and next(iter(fanout.errors)).startswith(
            "room setup: Invalid"
        )
        cycles = asyncio.run(lb.group_session_level(plain_server, accounts, 1, 0.2))
        assert cycles.errors and all(k.startswith("cycle: Invalid") for k in cycles.errors)

    def test_the_smoke_check_names_failing_routes(
        self, plain_server: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every route that does not answer 2xx is named; all-2xx gives nothing."""
        monkeypatch.setattr(lb, "ROUTE_MIX", (("GET", "/ok", None, 1), ("GET", "/x", None, 1)))
        assert lb.smoke_check(plain_server, "t") == ["GET /x -> 404"]
        monkeypatch.setattr(lb, "ROUTE_MIX", (("GET", "/ok", None, 1),))
        assert lb.smoke_check(plain_server, "t") == []

    def test_receiving_skips_other_frames_and_reports_errors_and_silence(self) -> None:
        """A wanted frame is returned past others; an error frame or no frame in time raises."""

        class FakeSocket:
            """Hands out queued frames, then waits forever."""

            def __init__(self, frames: list[dict[str, Any]]) -> None:
                """Keep what the stand-in needs."""
                self._frames = [json.dumps(f) for f in frames]

            async def recv(self) -> str:
                """The next queued frame."""
                if self._frames:
                    return self._frames.pop(0)
                await asyncio.sleep(3600)
                return ""

        ok = FakeSocket([{"type": "member_joined"}, {"type": "joined", "room_id": "r"}])
        assert asyncio.run(lb._recv_type(ok, "joined", 1.0))["room_id"] == "r"
        with pytest.raises(RuntimeError, match="server error: full"):
            asyncio.run(
                lb._recv_type(FakeSocket([{"type": "error", "msg": "full"}]), "joined", 1.0)
            )
        with pytest.raises(TimeoutError):
            asyncio.run(lb._recv_type(FakeSocket([]), "joined", 0.05))
        with pytest.raises(TimeoutError, match="no joined"):
            asyncio.run(lb._recv_type(FakeSocket([{"type": "x"}]), "joined", 0.0))


class _CodeServer(lb.ServerProcess):
    """A ServerProcess whose command runs ``code`` in Python instead of the API."""

    def __init__(self, log: Path, code: str) -> None:
        """Keep what the stand-in needs."""
        super().__init__({}, lb.free_port(), None, log)
        self._code = code

    def command(self) -> list[str]:
        """Run the given code."""
        return [sys.executable, "-c", self._code]


class TestDelivery:
    """Chat messages that never arrive."""

    def test_undelivered_chat_counts_as_errors(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Every message a member never receives is one undelivered error."""
        sent: list[str] = []

        class SilentSocket:
            """Accepts sends, never delivers, closes quietly."""

            async def send(self, data: str) -> None:
                """Keep what the host sent."""
                sent.append(data)

            async def recv(self) -> str:
                """Stay silent."""
                await asyncio.sleep(3600)
                return ""

            async def close(self) -> None:
                """Close."""

        sockets = [SilentSocket() for _ in range(3)]

        async def open_room(base_url: str, members: Any) -> tuple[list[Any], str]:
            """Hand out the silent room."""
            return list(sockets), "room"

        monkeypatch.setattr(lb, "_open_room", open_room)
        monkeypatch.setattr(lb, "DELIVERY_TIMEOUT_S", 0.1)
        samples = lb.Samples()
        asyncio.run(lb._fanout_room("http://x", [], 0.25, samples))
        assert sent and not samples.latencies_ms
        assert samples.errors == {"undelivered": len(sent) * 3}

    def test_a_slow_room_setup_still_broadcasts_for_the_whole_duration(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Opening a room that outlasts the broadcast does not leave the level empty."""
        sent: list[str] = []

        class EchoSocket:
            """Delivers each chat the host sends back to every member at once."""

            def __init__(self) -> None:
                self.inbox: asyncio.Queue[str] = asyncio.Queue()

            async def send(self, data: str) -> None:
                """Keep what the host sent and deliver it to every member."""
                sent.append(data)
                frame = json.dumps({"type": "chat", "text": json.loads(data)["text"]})
                for member in sockets:
                    member.inbox.put_nowait(frame)

            async def recv(self) -> str:
                """Hand out the next delivered frame."""
                return await self.inbox.get()

            async def close(self) -> None:
                """Close."""

        sockets = [EchoSocket() for _ in range(3)]

        async def slow_open_room(base_url: str, members: Any) -> tuple[list[Any], str]:
            """Take longer to open than the whole broadcast lasts."""
            await asyncio.sleep(0.3)
            return list(sockets), "room"

        monkeypatch.setattr(lb, "_open_room", slow_open_room)
        monkeypatch.setattr(lb, "DELIVERY_TIMEOUT_S", 0.1)
        samples = lb.Samples()
        asyncio.run(lb._fanout_room("http://x", [], 0.2, samples))
        assert sent
        assert len(samples.latencies_ms) == len(sent) * 3
        assert samples.errors == {}

    def test_open_room_closes_opened_sockets_on_mid_setup_failure(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Sockets opened before a mid-setup failure are all closed instead of leaked."""
        closed: list[int] = []

        class OpenedSocket:
            """Tracks whether close() was awaited."""

            def __init__(self, idx: int) -> None:
                """Remember which member opened this socket."""
                self._idx = idx

            async def close(self) -> None:
                """Record closure."""
                closed.append(self._idx)

        calls = 0

        async def fake_connect(_url: str, **_kwargs: Any) -> OpenedSocket:
            """Succeed twice, then fail with EMFILE on the third member."""
            nonlocal calls
            calls += 1
            if calls == 3:
                raise OSError(24, "Too many open files")
            return OpenedSocket(calls)

        monkeypatch.setattr(websockets, "connect", fake_connect)
        members = [lb.Account(f"u{i}", f"t{i}") for i in range(4)]
        with pytest.raises(OSError, match="Too many open files"):
            asyncio.run(lb._open_room("http://127.0.0.1:1", members))
        assert closed == [1, 2]


class TestServerLifecycle:
    """Starting, failing to start and stopping the server process."""

    def test_a_server_that_exits_is_reported(self, tmp_path: Path) -> None:
        """An early exit names the exit code and the log."""
        server = _CodeServer(tmp_path / "server.log", "raise SystemExit(3)")
        with pytest.raises(RuntimeError, match="exited with 3"):
            server.start(timeout_s=30)

    def test_a_server_that_never_gets_healthy_is_stopped(self, tmp_path: Path) -> None:
        """No healthy answer in time: the start fails and the process is stopped."""
        server = _CodeServer(tmp_path / "server.log", "import time; time.sleep(60)")
        with pytest.raises(RuntimeError, match="not healthy"):
            server.start(timeout_s=0.5)
        assert server._proc is not None and server._proc.poll() is not None

    def test_stop_kills_a_server_that_ignores_terminate(self, tmp_path: Path) -> None:
        """A process that ignores SIGTERM is killed after the stop timeout."""
        code = (
            "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "print('ready', flush=True); time.sleep(60)"
        )
        server = _CodeServer(tmp_path / "server.log", code)
        server._proc = subprocess.Popen(server.command(), stdout=subprocess.PIPE)
        assert (
            server._proc.stdout is not None and server._proc.stdout.readline().strip() == b"ready"
        )
        server.stop(timeout_s=0.3)
        assert server._proc.returncode == -9
        server._proc.stdout.close()
        server.stop()

    def test_an_unstarted_server_has_no_pid_and_stops_quietly(self, tmp_path: Path) -> None:
        """Before start there is no pid; stop does nothing."""
        server = lb.ServerProcess({}, 1, None, tmp_path / "server.log")
        with pytest.raises(RuntimeError, match="not started"):
            _ = server.pid
        server.stop()

    def test_sample_rss_ignores_transient_proc_oserror(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A transient /proc OSError in the RSS sampler does not crash the background thread."""
        server = lb.ServerProcess({}, 1, None, tmp_path / "server.log")
        server._proc = subprocess.Popen([sys.executable, "-c", "pass"])
        server._proc.wait()
        attempts = 0

        def flaky_proc(_pid: int) -> tuple[float, float]:
            """Fail once with OSError, then stop the sampler loop cleanly."""
            nonlocal attempts
            attempts += 1
            server._stop_sampler.set()
            raise OSError(24, "Too many open files")

        monkeypatch.setattr(lb, "read_proc_usage", flaky_proc)
        monkeypatch.setattr(server._stop_sampler, "wait", lambda _t: attempts > 0)
        server._sample_rss()
        assert attempts == 1


class _FakeServer:
    """Stands in for ServerProcess in run_ramp: this process's /proc, a fixed URL."""

    base_url = "http://127.0.0.1:1"
    pid = os.getpid()

    def take_rss_peak(self) -> float:
        """This process's resident memory."""
        return lb.read_proc_usage(os.getpid())[1]


class TestRampAndMain:
    """The ramp's warm-up and stop, and main's report and smoke-check refusal."""

    def test_the_ramp_warms_up_and_stops_at_the_first_failure(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Each level is warmed up first; the ramp stops at the failing level."""
        calls: list[tuple[int, float]] = []

        async def runner(url: str, accounts: Any, level: int, duration: float) -> lb.Samples:
            """Record the call and report healthy levels below four, failing ones from four."""
            calls.append((level, duration))
            samples = lb.Samples()
            for _ in range(10):
                samples.ok(5.0)
            if level >= 4:
                samples.error_n("boom", 5)
            return samples

        monkeypatch.setattr(lb, "_runner", lambda name, seed: runner)
        levels = lb.run_ramp(_FakeServer(), [], "route_mix", [1, 2, 4, 8], 0.05, 0.01, 1)
        assert [lv.concurrency for lv in levels] == [1, 2, 4]
        assert calls == [(1, 0.01), (1, 0.05), (2, 0.01), (2, 0.05), (4, 0.01), (4, 0.05)]
        assert lb.is_failure(levels[-1])
        calls.clear()
        lb.run_ramp(_FakeServer(), [], "route_mix", [1], 0.05, 0.0, 1)
        assert calls == [(1, 0.05)]

    def test_markdown_reports_knees_levels_and_error_reasons(self) -> None:
        """The summary names the commit, each knee, every level and the errors by reason."""
        bad = lb.summarise("ws_fanout", 2, 1.0, lb.Samples(errors={"undelivered": 4}), 1.0, 1.0)
        report = {
            "commit": "abc",
            "started_utc": "2026-11-26T00:00:00Z",
            "host": {"machine": "ml350", "cpu_count": 24},
            "config": {
                "server_cpus": None,
                "levels": [1, 2],
                "duration_s": 1.0,
                "warmup_s": 0.0,
                "accounts": 20,
            },
            "scenarios": {
                "route_mix": {"knee": None, "levels": [asdict(_level(1, 100.0, 9.0))]},
                "ws_fanout": {"knee": 2, "levels": [asdict(bad)]},
            },
        }
        text = lb.render_markdown(report)
        assert "- Commit: `abc`" in text and "server CPUs: all" in text
        assert "Knee: **not reached**" in text and "Knee: **2** (concurrency)" in text
        assert "| 1 | 100.0 | 1.0 | 2.0 | 9.0 | 0 | 0 | 10.0 | 100.0 |" in text
        assert "Errors by reason: undelivered: 4" in text
        report_with_nofile: dict[str, Any] = {
            **report,
            "host": {"machine": "ml350", "cpu_count": 24, "rlimit_nofile": [1024, 524288]},
        }
        assert "nofile: 1024/524288" in lb.render_markdown(report_with_nofile)

    def test_main_refuses_to_measure_a_failing_route_mix(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A route that fails its smoke check stops the run with 2 before any level."""
        events: list[str] = []

        class Server:
            """Records start, stop and log file path."""

            base_url = "http://127.0.0.1:1"

            def __init__(self, _env: Any, _port: int, _cpus: Any, log_path: Path) -> None:
                """Keep what the stand-in needs."""
                events.append(f"init:{log_path.name}")

            def command(self) -> list[str]:
                """Return a stand-in command."""
                return ["uvicorn"]

            def start(self) -> None:
                """Pretend to start."""
                events.append("start")

            def stop(self) -> None:
                """Pretend to stop."""
                events.append("stop")

        monkeypatch.setattr(lb, "ServerProcess", Server)
        monkeypatch.setattr(lb, "smoke_check", lambda url, token: ["GET /x -> 404"])
        rc = lb.main(["--out", str(tmp_path / "out"), "--accounts", "10"])
        assert rc == 2 and events == ["init:server_route_mix.log", "start", "stop"]
        assert "GET /x -> 404" in capsys.readouterr().err
        assert not (tmp_path / "out" / "load_baseline.json").exists()

    def test_main_starts_a_fresh_server_per_scenario_and_smokes_once(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Each scenario runs against its own ServerProcess and log; smoke check runs once."""
        events: list[str] = []
        smoke_calls: list[str] = []

        class Server:
            """Records lifecycle and per-scenario log file."""

            def __init__(self, _env: Any, port: int, _cpus: Any, log_path: Path) -> None:
                """Record the scenario log path and assign a distinct URL."""
                self.base_url = f"http://127.0.0.1:{port}"
                self._log = log_path.name
                events.append(f"init:{self._log}")

            def command(self) -> list[str]:
                """Return a stand-in command."""
                return ["uvicorn", self._log]

            def start(self) -> None:
                """Record startup."""
                events.append(f"start:{self._log}")

            def stop(self) -> None:
                """Record shutdown."""
                events.append(f"stop:{self._log}")

        def _fake_smoke(url: str, _token: str) -> list[str]:
            smoke_calls.append(url)
            return []

        def _fake_ramp(
            server: Any,
            _accounts: Any,
            name: str,
            _levels: Any,
            _duration: float,
            _warmup: float,
            _seed: int,
        ) -> list[lb.LevelResult]:
            events.append(f"ramp:{name}:{server._log}")
            return [
                lb.LevelResult(
                    scenario=name,
                    concurrency=1,
                    duration_s=1.0,
                    operations=10,
                    errors=0,
                    throttled=0,
                    throughput_per_s=10.0,
                    p50_ms=1.0,
                    p95_ms=2.0,
                    p99_ms=3.0,
                    max_ms=4.0,
                    cpu_percent=5.0,
                    rss_mib_max=50.0,
                    error_reasons={},
                )
            ]

        monkeypatch.setattr(lb, "ServerProcess", Server)
        monkeypatch.setattr(lb, "smoke_check", _fake_smoke)
        monkeypatch.setattr(lb, "run_ramp", _fake_ramp)
        rc = lb.main(
            [
                "--out",
                str(tmp_path / "out"),
                "--scenarios",
                "route_mix,ws_fanout",
                "--levels",
                "1",
                "--accounts",
                "10",
            ]
        )
        assert rc == 0
        assert len(smoke_calls) == 1
        assert events == [
            "init:server_route_mix.log",
            "start:server_route_mix.log",
            "ramp:route_mix:server_route_mix.log",
            "stop:server_route_mix.log",
            "init:server_ws_fanout.log",
            "start:server_ws_fanout.log",
            "ramp:ws_fanout:server_ws_fanout.log",
            "stop:server_ws_fanout.log",
        ]
        report = json.loads((tmp_path / "out" / "load_baseline.json").read_text())
        assert set(report["config"]["server_commands"]) == {"route_mix", "ws_fanout"}


def test_production_env_url_opens_the_database_path_despite_url_delimiters(tmp_path: Path) -> None:
    """``FLUCTARA_DB_URL`` and ``FLUCTARA_DB_PATH`` name one file despite ``?`` or ``#``.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Parent of a data directory whose name carries URL delimiters (no ``?`` on Windows).
    """
    from sqlalchemy import create_engine

    data_dir = tmp_path / ("data %3F#" + ("?" if os.name != "nt" else ""))
    data_dir.mkdir()
    env = lb.production_env(data_dir, "s" * 64, "k" * 64, "p" * 64)
    engine = create_engine(env["FLUCTARA_DB_URL"])
    try:
        with engine.connect() as connection:
            attached: object = connection.exec_driver_sql(
                "SELECT file FROM pragma_database_list WHERE name = 'main'"
            ).scalar_one()
    finally:
        engine.dispose()
    assert Path(str(attached)).samefile(env["FLUCTARA_DB_PATH"])


def test_the_socket_url_keeps_the_transport_security_of_the_base_url() -> None:
    """An https server is reached over wss, never over an unencrypted socket."""
    assert lb._ws_url("http://127.0.0.1:80", "t") == "ws://127.0.0.1:80/ws/group?token=t"
    assert lb._ws_url("https://host", "t") == "wss://host/ws/group?token=t"
