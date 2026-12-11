#!/usr/bin/env python3
"""Throughput with 1, 2 and 4 worker containers, cache speed-up, and a worker-crash test.

usage: GF180_MODELS_DIR=... python3 bench/bench.py      (needs the circuit-sim-service image)
"""
import json, os, subprocess, time, urllib.request

URL = "http://localhost:8000"
MODELS = os.environ["GF180_MODELS_DIR"]
RUN = ["docker", "run", "-d", "-v", "simbench:/data", "-v", f"{MODELS}:/models:ro", "-e", "SIM_LEASE_SECONDS=5"]


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True).stdout.strip()


def call(path, body=None):
    req = urllib.request.Request(URL + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))


def wait(job):
    while True:
        j = call(f"/jobs/{job}")
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.2)


def workers(n):
    sh("docker", "rm", "-f", *[f"bench-w{i}" for i in range(8)])
    for i in range(n):
        sh(*RUN, "--name", f"bench-w{i}", "circuit-sim-service", "python", "-m", "app.worker")
    time.sleep(2)


def main():
    sh("docker", "rm", "-f", "bench-api", *[f"bench-w{i}" for i in range(8)])
    sh("docker", "volume", "rm", "simbench")
    sh(*RUN, "--name", "bench-api", "-p", "8000:8000", "circuit-sim-service")
    time.sleep(4)
    out = {"cpus": int(sh("docker", "info", "--format", "{{.NCPU}}")), "runs_per_job": 400, "throughput": []}
    mc = {"kind": "montecarlo", "runs": 400, "use_cache": False}
    for n in (1, 2, 4):
        workers(n)
        secs = [wait(call("/jobs", mc)["id"])["seconds"] for _ in range(3)]
        s = sorted(secs)[1]
        out["throughput"].append({"workers": n, "seconds_median_of_3": s, "sims_per_second": round(400 / s, 1)})
        print(out["throughput"][-1])

    t = time.time()
    cached = call("/jobs", dict(mc, use_cache=True))
    out["cached_resubmit"] = {"seconds": round(time.time() - t, 3), "cached": cached["cached"], "status": cached["status"]}
    print("cached resubmit:", out["cached_resubmit"])

    workers(4)
    job = call("/jobs", dict(mc, first_seed=5000))["id"]
    time.sleep(1.5)
    before = call(f"/jobs/{job}")["done"]
    sh("docker", "kill", "bench-w0", "bench-w1")          # SIGKILL: no chance to clean up
    j = wait(job)
    out["crash_test"] = {"workers": 4, "killed": 2, "done_when_killed": before, "completed": j["done"],
                         "failed": j["failed"], "tasks_retried": j["retries"], "seconds": j["seconds"]}
    print("crash test:", out["crash_test"])
    json.dump(out, open(os.path.join(os.path.dirname(__file__), "results.json"), "w"), indent=1)
    sh("docker", "rm", "-f", "bench-api", *[f"bench-w{i}" for i in range(8)])
    sh("docker", "volume", "rm", "simbench")


if __name__ == "__main__":
    main()
