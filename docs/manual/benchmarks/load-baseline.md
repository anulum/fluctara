# Load Baseline

`tools/load_baseline.py` measures how the API behaves under increasing load, so that every scaling change can name the
scenario it moves and show the before and after.

## What it runs

The harness starts the API the way production runs it:

- one `uvicorn fluctara.server:create_app --factory` process, optionally pinned to CPUs with `--server-cpus`;
- `FLUCTARA_PRODUCTION=true`;
- the production SQLite stores in a fresh data directory;
- generated secrets, including an independent PHI encryption key for the fresh stores;
- mail as a sink.

The environment mirrors the template in `deploy/setup.sh`, and a test keeps the two in step.

`FLUCTARA_WEBAUTHN_RP_ID` and `FLUCTARA_WEBAUTHN_ORIGIN` are required in production but not written by the template, so
the harness sets neutral values for them.

It then creates a pool of verified accounts in that directory, mints their access tokens, starts a fresh server process per scenario (writing `server_<scenario>.log` so one scenario's failure level never carries over into the next), checks that every route in the
mix answers 2xx once on the first server, and drives each scenario at increasing concurrency until it fails or the levels run out.

## Scenarios

| Scenario | What a level is | What is timed |
|---|---|---|
| `route_mix` | concurrent virtual users, each sending its next request when the previous one answers | each request of a fixed, seeded, weighted mix of authenticated routes (`ROUTE_MIX`), including a preferences write |
| `ws_fanout` | group rooms of 10 sockets on `/ws/group` | each chat message from the host to every member (5 messages per second per room) |
| `group_session` | concurrent rooms of 4 sockets | whole room lifecycles: create, join by code, start, a ping from every member, end |
| `studio_export` | concurrent accounts with one export in flight each | submit a saved two-second binaural revision, wait for its persisted job, and retrieve the authenticated 44.1 kHz 16-bit WAV and verify the receipt digest |

The Studio workload saves one revision per account before measurement. It opens new jobs during the configured window
and includes the time needed for those jobs to finish and download. Project writes and export admission are enabled
only on that disposable benchmark server. Its encrypted stores and exports are removed when the run ends.

## What is recorded

For every level the harness records:

- operations, errors by reason, throttled answers (HTTP 429), throughput;
- p50, p95, p99 and maximum latency;
- the server process's CPU use and peak resident memory, read from `/proc`.

For Studio, CPU includes renderer descendants, including CPU time of reaped children. RSS is the sampled sum of
resident memory across the live process tree, so shared pages may be counted more than once. An unsettled job ends its
ramp before a later level can inherit its work.

SQLite has no wait statistics, so database contention shows as lock errors and as the latency of the write operations in
each scenario.

A ramp stops at the first level whose error rate reaches 5 % or whose p99 reaches 10 s. The **knee** is the first level
whose error rate exceeds 1 %, or whose throughput rises by less than 10 % over the previous level while its p99 rises by
more than 50 %.

The run writes `load_baseline.json` (schema `fluctara.load-baseline.v1`) and `load_baseline.md`, with the commit, the
configuration without secrets, and the host.

## Running it

Run it on a host with spare cores, not on a workstation in use:

```bash
python tools/load_baseline.py --out <directory> --server-cpus 0-3
```

| Option | Default | Meaning |
|---|---|---|
| `--scenarios` | `route_mix,ws_fanout,group_session` | comma-separated scenario names |
| `--levels` | `1,2,4,…,512` | increasing concurrency levels |
| `--duration` | `20` | seconds measured per level |
| `--warmup` | `3` | unmeasured seconds before each level |
| `--accounts` | `1024` | accounts in the pool; Studio requires at least as many accounts as its largest level |
| `--server-cpus` | all | `taskset` CPU list for the server, so the load generator does not compete with it |

`tests/unit/test_load_baseline.py` covers the statistics, the knee, the configuration and the failure paths.
`tests/integration/test_load_baseline_smoke.py` runs two short levels of every scenario against the real API.

Use a directory on a durable non-system filesystem for `--out` when including `studio_export`. The application
requires that filesystem for the private Studio execution directory.

```bash
python tools/load_baseline.py --out <directory> --scenarios route_mix,ws_fanout,group_session,studio_export
```
