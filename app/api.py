"""REST API. Interactive documentation is served at /docs."""
import csv, io, pathlib
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from . import amp, config, db, jobs

app = FastAPI(title="Circuit simulation service", version="1.0",
              description="Queue SPICE simulations of a two-stage op-amp and collect the results.")
STATIC = pathlib.Path(__file__).parent / "static"


class JobRequest(BaseModel):
    kind: Literal["single", "pvt", "montecarlo", "sweep"]
    design: dict[str, float] = Field(default_factory=dict, description="override transistor sizes, Cc, Rz, Ib")
    corners: list[Literal["typical", "ff", "ss", "fs", "sf"]] = list(jobs.CORNERS)
    temps: list[float] = [-40, 27, 125]
    vdds: list[float] = [2.97, 3.3, 3.63]
    runs: int = Field(200, ge=1, le=2000)
    first_seed: int = Field(1, ge=1)
    parameter: str = "cc"
    values: list[float] = Field(default_factory=list, max_length=200)
    use_cache: bool = True

    @field_validator("design")
    @classmethod
    def sizes_in_range(cls, d):
        for k, v in d.items():
            if k not in amp.BOUNDS:
                raise ValueError(f"unknown design value '{k}'; allowed: {', '.join(amp.BOUNDS)}")
            lo, hi, _ = amp.BOUNDS[k]
            if not lo <= v <= hi:
                raise ValueError(f"{k}={v} is outside {lo}..{hi}")
        return d

    @field_validator("temps")
    @classmethod
    def temps_in_range(cls, t):
        if not t or any(not -55 <= x <= 150 for x in t):
            raise ValueError("temperatures must be between -55 and 150 C")
        return t

    @field_validator("vdds")
    @classmethod
    def vdds_in_range(cls, v):
        if not v or any(not 1.8 <= x <= 3.96 for x in v):
            raise ValueError("supply must be between 1.8 and 3.96 V")
        return v

    @model_validator(mode="after")
    def sweep_is_complete(self):
        if self.kind == "sweep":
            if self.parameter not in amp.BOUNDS or not self.values:
                raise ValueError("a sweep needs a known 'parameter' and a non-empty list of 'values'")
            lo, hi, _ = amp.BOUNDS[self.parameter]
            if any(not lo <= v <= hi for v in self.values):
                raise ValueError(f"{self.parameter} values must be within {lo}..{hi}")
        return self


def database():
    c = db.connect()
    try:
        yield c
    finally:
        c.close()


def must_exist(c, job_id):
    job = db.get_job(c, job_id)
    if not job:
        raise HTTPException(404, "no such job")
    return job


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health(c=Depends(database)):
    c.execute("SELECT 1")
    return {"status": "ok"}


@app.post("/jobs", status_code=202)
def submit(req: JobRequest, c=Depends(database)):
    data = req.model_dump()
    tasks = jobs.expand(data)
    if len(tasks) > config.MAX_TASKS_PER_JOB:
        raise HTTPException(422, f"job needs {len(tasks)} simulations; the limit is {config.MAX_TASKS_PER_JOB}")
    return db.get_job(c, db.create_job(c, req.kind, data, tasks, req.use_cache))


@app.get("/jobs")
def index(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), c=Depends(database)):
    return db.list_jobs(c, limit, offset)


@app.get("/jobs/{job_id}")
def show(job_id: str, c=Depends(database)):
    return must_exist(c, job_id)


@app.get("/jobs/{job_id}/results")
def results(job_id: str, c=Depends(database)):
    job = must_exist(c, job_id)
    tasks = db.task_rows(c, job_id)
    return {"job": job, "summary": jobs.summarise(tasks), "tasks": tasks}


@app.get("/jobs/{job_id}/results.csv", response_class=PlainTextResponse)
def results_csv(job_id: str, c=Depends(database)):
    must_exist(c, job_id)
    cols = ["gain_db", "gbw_mhz", "pm_deg", "sr_vus", "power_mw", "offset_mv", "pass"]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["index", "corner", "temp", "vdd", "seed", "status"] + cols)
    for t in db.task_rows(c, job_id):
        s, r = t["spec"], t["result"] or {}
        w.writerow([t["index"], s["corner"], s["temp"], s["vdd"], s["seed"], t["status"]] + [r.get(k) for k in cols])
    return PlainTextResponse(out.getvalue(), media_type="text/csv")


@app.delete("/jobs/{job_id}")
def cancel(job_id: str, c=Depends(database)):
    must_exist(c, job_id)
    return {"cancelled_tasks": db.cancel(c, job_id)}


@app.get("/stats")
def stats(c=Depends(database)):
    return db.stats(c)
