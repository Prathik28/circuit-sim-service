import threading, time

from app import config, db, jobs, worker
from conftest import fake_result


def new_job(conn, n=3, **kw):
    tasks = jobs.expand({"kind": "montecarlo", "runs": n, "first_seed": 1})
    return db.create_job(conn, "montecarlo", {}, tasks, **kw)


def drain(conn, simulate=fake_result, name="w"):
    while worker.run_one(conn, name, simulate):
        pass


def test_job_runs_to_completion(conn):
    job = new_job(conn)
    assert db.get_job(conn, job)["status"] == "queued"
    drain(conn)
    view = db.get_job(conn, job)
    assert (view["status"], view["done"], view["total"]) == ("done", 3, 3)


def test_two_workers_never_take_the_same_task(conn):
    new_job(conn, 200)
    taken = []

    def grab(name):
        c = db.connect()
        while (t := db.claim(c, name)) is not None:
            taken.append(t["id"])
        c.close()

    threads = [threading.Thread(target=grab, args=(f"w{i}",)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(taken) == 200 and len(set(taken)) == 200


def test_task_of_a_dead_worker_is_picked_up_again(conn, monkeypatch):
    monkeypatch.setattr(config, "LEASE_SECONDS", 0.05)
    job = new_job(conn, 1)
    dead = db.claim(conn, "dead-worker")          # claims and then never reports back
    assert db.claim(conn, "other") is None        # lease still valid
    time.sleep(0.1)
    drain(conn, name="rescuer")
    view = db.get_job(conn, job)
    assert view["status"] == "done" and view["retries"] == 1
    assert db.complete(conn, dead, "dead-worker", fake_result({})) is False   # late answer is ignored


def test_failing_task_is_retried_then_succeeds(conn):
    job = new_job(conn, 1)
    calls = []

    def flaky(spec):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("simulator crashed")
        return fake_result(spec)

    drain(conn, flaky)
    assert len(calls) == 3 and db.get_job(conn, job)["status"] == "done"


def test_task_that_always_fails_gives_up(conn):
    job = new_job(conn, 1)

    def broken(spec):
        raise RuntimeError("bad netlist")

    drain(conn, broken)
    view = db.get_job(conn, job)
    assert view["status"] == "failed" and view["failed"] == 1
    assert db.task_rows(conn, job)[0]["attempts"] == config.MAX_ATTEMPTS
    assert "bad netlist" in db.task_rows(conn, job)[0]["error"]


def test_repeated_job_is_served_from_cache(conn):
    drain_job = new_job(conn)
    drain(conn)
    again = db.get_job(conn, new_job(conn))
    assert again["status"] == "done" and again["cached"] == 3
    assert db.get_job(conn, new_job(conn, use_cache=False))["status"] == "queued"
    assert drain_job


def test_cancel_stops_queued_tasks(conn):
    job = new_job(conn, 5)
    worker.run_one(conn, "w", fake_result)
    assert db.cancel(conn, job) == 4
    assert db.claim(conn, "w") is None
    assert db.get_job(conn, job)["status"] == "cancelled"
