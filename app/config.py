"""Settings, all overridable with environment variables."""
import os

DB_PATH = os.environ.get("SIM_DB", "data/sim.db")
LEASE_SECONDS = float(os.environ.get("SIM_LEASE_SECONDS", "30"))
MAX_ATTEMPTS = int(os.environ.get("SIM_MAX_ATTEMPTS", "3"))
TASK_TIMEOUT = float(os.environ.get("SIM_TASK_TIMEOUT", "20"))
WORKER_THREADS = int(os.environ.get("SIM_WORKER_THREADS", "1"))
MAX_TASKS_PER_JOB = int(os.environ.get("SIM_MAX_TASKS_PER_JOB", "2000"))
