"""SQLite storage and a crash-safe task queue.

A job is split into tasks (one simulator run each). Workers claim a task inside a write transaction, so two
workers can never take the same one. A claim is a lease: the worker renews it while the simulator runs, and
if the worker dies the lease expires and another worker picks the task up again.
"""
import json, os, sqlite3, time, uuid
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, request TEXT NOT NULL,
  created REAL NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), idx INTEGER NOT NULL,
  spec TEXT NOT NULL, cache_key TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
  attempts INTEGER NOT NULL DEFAULT 0, worker TEXT, lease_until REAL, cached INTEGER NOT NULL DEFAULT 0,
  result TEXT, error TEXT, started REAL, finished REAL
);
CREATE INDEX IF NOT EXISTS tasks_by_status ON tasks(status, id);
CREATE INDEX IF NOT EXISTS tasks_by_job ON tasks(job_id, idx);
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, result TEXT NOT NULL, created REAL NOT NULL);
"""


def connect(path=None):
    path = path or config.DB_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    c = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=30000")
    c.execute("PRAGMA journal_mode=WAL")      # readers do not block the writer
    c.execute("PRAGMA synchronous=NORMAL")
    c.executescript(SCHEMA)
    return c


@contextmanager
def write(c):
    c.execute("BEGIN IMMEDIATE")              # take the write lock before reading
    try:
        yield c
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK")
        raise


def create_job(c, kind, request, tasks, use_cache=True):
    """tasks: list of (spec dict, cache_key). Tasks with a cached result are finished immediately."""
    job_id, now = uuid.uuid4().hex[:12], time.time()
    with write(c):
        c.execute("INSERT INTO jobs(id, kind, request, created) VALUES (?,?,?,?)",
                  (job_id, kind, json.dumps(request), now))
        for i, (spec, key) in enumerate(tasks):
            hit = c.execute("SELECT result FROM cache WHERE key=?", (key,)).fetchone() if use_cache else None
            c.execute("INSERT INTO tasks(job_id, idx, spec, cache_key, status, cached, result, finished) "
                      "VALUES (?,?,?,?,?,?,?,?)",
                      (job_id, i, json.dumps(spec), key, "done" if hit else "queued", 1 if hit else 0,
                       hit["result"] if hit else None, now if hit else None))
    return job_id


def claim(c, worker):
    """Take the oldest runnable task, or None."""
    now = time.time()
    with write(c):
        # a task whose lease expired too many times is probably killing its workers: give up on it
        c.execute("UPDATE tasks SET status='failed', error='worker lost too many times', finished=? "
                  "WHERE status='running' AND lease_until<? AND attempts>=?", (now, now, config.MAX_ATTEMPTS))
        row = c.execute("SELECT * FROM tasks WHERE status='queued' ORDER BY id LIMIT 1").fetchone() or \
              c.execute("SELECT * FROM tasks WHERE status='running' AND lease_until<? ORDER BY id LIMIT 1",
                        (now,)).fetchone()
        if row is None:
            return None
        c.execute("UPDATE tasks SET status='running', worker=?, attempts=attempts+1, lease_until=?, started=? "
                  "WHERE id=?", (worker, now + config.LEASE_SECONDS, now, row["id"]))
    return dict(row, attempts=row["attempts"] + 1)


def renew(c, task_id, worker):
    with write(c):
        c.execute("UPDATE tasks SET lease_until=? WHERE id=? AND worker=? AND status='running'",
                  (time.time() + config.LEASE_SECONDS, task_id, worker))


def complete(c, task, worker, result):
    """Store a result. Returns False if this worker no longer owns the task (its lease was taken over)."""
    now, text = time.time(), json.dumps(result)
    with write(c):
        n = c.execute("UPDATE tasks SET status='done', result=?, error=NULL, finished=? "
                      "WHERE id=? AND worker=? AND status='running'", (text, now, task["id"], worker)).rowcount
        if n:
            c.execute("INSERT OR REPLACE INTO cache(key, result, created) VALUES (?,?,?)",
                      (task["cache_key"], text, now))
    return bool(n)


def fail(c, task, worker, error):
    """Put the task back in the queue, or mark it failed after MAX_ATTEMPTS."""
    final = task["attempts"] >= config.MAX_ATTEMPTS
    with write(c):
        c.execute("UPDATE tasks SET status=?, error=?, finished=? WHERE id=? AND worker=? AND status='running'",
                  ("failed" if final else "queued", error[:500], time.time() if final else None, task["id"], worker))


def cancel(c, job_id):
    with write(c):
        c.execute("UPDATE jobs SET cancelled=1 WHERE id=?", (job_id,))
        return c.execute("UPDATE tasks SET status='cancelled', finished=? WHERE job_id=? AND status IN "
                         "('queued','running')", (time.time(), job_id)).rowcount


def job_view(c, row):
    counts = {r["status"]: r["n"] for r in
              c.execute("SELECT status, COUNT(*) n FROM tasks WHERE job_id=? GROUP BY status", (row["id"],))}
    total = sum(counts.values())
    extra = c.execute("SELECT SUM(cached) cached, SUM(MAX(attempts-1,0)) retries, MAX(finished) last "
                      "FROM tasks WHERE job_id=?", (row["id"],)).fetchone()
    if row["cancelled"]:
        status = "cancelled"
    elif counts.get("queued", 0) + counts.get("running", 0) == 0:
        status = "failed" if counts.get("failed") else "done"
    else:
        status = "running" if counts.get("running", 0) + counts.get("done", 0) else "queued"
    return {"id": row["id"], "kind": row["kind"], "status": status, "total": total,
            "done": counts.get("done", 0), "failed": counts.get("failed", 0),
            "cached": extra["cached"] or 0, "retries": extra["retries"] or 0, "created": row["created"],
            "seconds": round(extra["last"] - row["created"], 3) if status == "done" and extra["last"] else None}


def get_job(c, job_id):
    row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return job_view(c, row) if row else None


def list_jobs(c, limit=20, offset=0):
    rows = c.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
    return [job_view(c, r) for r in rows]


def task_rows(c, job_id):
    return [{"index": r["idx"], "spec": json.loads(r["spec"]), "status": r["status"], "attempts": r["attempts"],
             "cached": bool(r["cached"]), "error": r["error"],
             "result": json.loads(r["result"]) if r["result"] else None}
            for r in c.execute("SELECT * FROM tasks WHERE job_id=? ORDER BY idx", (job_id,))]


def stats(c):
    counts = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM tasks GROUP BY status")}
    t = c.execute("SELECT AVG(finished-started) s FROM tasks WHERE status='done' AND cached=0").fetchone()["s"]
    return {"jobs": c.execute("SELECT COUNT(*) n FROM jobs").fetchone()["n"], "tasks": counts,
            "cache_entries": c.execute("SELECT COUNT(*) n FROM cache").fetchone()["n"],
            "mean_sim_seconds": round(t, 3) if t else None}
