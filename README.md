# Circuit simulation service

[![ci](https://github.com/Prathik28/circuit-sim-service/actions/workflows/ci.yml/badge.svg)](https://github.com/Prathik28/circuit-sim-service/actions/workflows/ci.yml)

A backend that runs SPICE simulations as jobs: submit one request over HTTP, it is split into many ngspice
runs, a pool of worker containers executes them in parallel, and the results come back as JSON, CSV or on a web
page. The circuit is the two-stage op-amp from [gf180-opamp-autosizer](https://github.com/Prathik28/gf180-opamp-autosizer).

**Python, FastAPI, SQLite, Docker, ngspice**

![dashboard](docs/dashboard.png)

## Status: every check passes

| Check | Result | |
|---|---|---|
| Queue tests: concurrency, dead worker, retries, cache, cancel | 7 / 7 | ✅ |
| API tests: end to end, rejected input, 404, health | 10 / 10 | ✅ |
| Real ngspice tests: specs, worst corner, errors, timeout | 4 / 4 | ✅ |
| 45-corner job through the running stack | 45 / 45 corners pass | ✅ |
| Worker crash: 2 of 4 killed mid-job | 400 / 400 simulations completed | ✅ |

The badge above is a GitHub Actions run that repeats the tests and the end-to-end job on every push
(the crash test is run with `make bench`).

## Architecture

```
 browser / curl ──HTTP──> API (FastAPI) ──> SQLite (jobs, tasks, result cache)
                                                  ▲   claim / renew / complete
                                     worker 1 ────┤
                                     worker 2 ────┼──> ngspice (one process per task, with a time limit)
                                     worker N ────┘
```

## Features

| | |
|---|---|
| Job types | single run, PVT corner matrix, Monte Carlo (up to 2000 seeds), parameter sweep |
| Safe queue | a task is claimed inside a write transaction, so two workers never run the same one |
| Crash recovery | a claim is a lease renewed by a heartbeat; if a worker dies, another takes the task over |
| Retries | failed or timed-out simulations are retried 3 times, then reported with the ngspice error |
| Result cache | results are keyed by a hash of the full simulation input; repeated runs cost nothing |
| Validation | out-of-range sizes, temperatures or supplies are rejected before anything runs |
| API | OpenAPI docs at `/docs`, CSV export, cancel, `/health`, `/stats` |

## Measured

On a 4-CPU Docker VM (Apple Silicon laptop), 400-run Monte Carlo jobs; `make bench`, `bench/results.json`:

| Workers | Time | Simulations per second |
|---|---|---|
| 1 | 106 s | 3.8 |
| 2 | 51 s | 7.9 |
| 4 | 19 s | 20.6 |

(The speed-up from 1 to 4 workers is a little more than 4x on this machine; it repeated on a second run. I have
not tracked down why, so treat it as specific to this VM.)

- **Cache:** resubmitting a finished 400-run job returned all results in 19 ms.
- **Crash test:** 2 of 4 workers were killed with SIGKILL during a job. All 400 simulations completed,
  0 failed; the 2 that were in flight were picked up again after their lease expired.

## Run it

```bash
git clone https://github.com/google/globalfoundries-pdk-libs-gf180mcu_fd_pr.git
export GF180_MODELS_DIR=$PWD/globalfoundries-pdk-libs-gf180mcu_fd_pr/models/ngspice
make up          # API on http://localhost:8000 and 4 workers
```

```bash
curl -X POST localhost:8000/jobs -H 'Content-Type: application/json' -d '{"kind": "pvt"}'
curl localhost:8000/jobs/<id>/results
```

## Tests

`make test` runs 21 tests in Docker: queue behaviour (including 8 threads competing for 200 tasks, a dead
worker, retries, cache, cancel), the API (including rejected input) and real ngspice runs. CI also starts the
stack with Compose and runs a 45-corner job end to end.

## Design choices and limits

- SQLite keeps the setup to one file and is enough on one host. To spread workers over several machines the
  queue would need Postgres or a message broker; only `app/db.py` would change.
- No authentication or per-user limits: it is meant to run on a trusted network.
- One circuit topology. Adding another means a new netlist builder in `app/amp.py` and a job type.
