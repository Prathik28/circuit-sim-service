"""Worker process: claim a task, run ngspice, store the result. Run as many of these as you have cores."""
import json, logging, os, signal, socket, threading

from . import config, db, simulator

log = logging.getLogger("worker")
stop = threading.Event()


def run_one(c, name, simulate=simulator.simulate):
    """Process one task. Returns False if the queue was empty."""
    task = db.claim(c, name)
    if task is None:
        return False
    finished = threading.Event()

    def heartbeat():                       # keep the lease while a long simulation runs
        hc = db.connect()
        while not finished.wait(config.LEASE_SECONDS / 3):
            db.renew(hc, task["id"], name)
        hc.close()

    beat = threading.Thread(target=heartbeat, daemon=True)
    beat.start()
    try:
        result = simulate(json.loads(task["spec"]))
    except Exception as e:                 # any failure goes back to the queue; the worker stays alive
        log.warning("task %s attempt %s failed: %s", task["id"], task["attempts"], e)
        db.fail(c, task, name, str(e))
    else:
        db.complete(c, task, name, result)
    finally:
        finished.set()
        beat.join()
    return True


def loop(name):
    c = db.connect()
    while not stop.is_set():
        try:
            busy = run_one(c, name)
        except Exception:
            log.exception("queue error")
            busy = False
        if not busy:
            stop.wait(0.2)
    c.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    for s in (signal.SIGTERM, signal.SIGINT):      # finish the current simulation, then exit
        signal.signal(s, lambda *_: stop.set())
    base = f"{socket.gethostname()}-{os.getpid()}"
    threads = [threading.Thread(target=loop, args=(f"{base}-{i}",)) for i in range(config.WORKER_THREADS)]
    log.info("%s started with %d thread(s)", base, len(threads))
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        for t in threads:
            t.join(0.5)


if __name__ == "__main__":
    main()
