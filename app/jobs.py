"""Turn an API request into simulator tasks, and task results back into a summary."""
import hashlib, json, statistics

from . import amp, simulator

CORNERS = ("typical", "ff", "ss", "fs", "sf")

# the optimised design from github.com/Prathik28/gf180-opamp-autosizer
DEFAULT_DESIGN = {"w1": 8.054, "l1": 0.4722, "w3": 3.3699, "l3": 0.3778, "w5": 2.6011, "l5": 1.4443,
                  "w7": 21.3761, "cc": 0.5008, "rz": 11.5183, "ib": 11.9033}


def cache_key(spec):
    blob = json.dumps(spec, sort_keys=True) + simulator.VERSION
    return hashlib.sha256(blob.encode()).hexdigest()


def expand(req):
    """req: validated request dict. Returns [(spec, cache_key)]."""
    design = {**DEFAULT_DESIGN, **req.get("design", {})}
    base = {"design": design, "corner": "typical", "temp": 27.0, "vdd": 3.3, "seed": None}
    kind = req["kind"]
    if kind == "single":
        specs = [base]
    elif kind == "pvt":
        specs = [dict(base, corner=c, temp=float(t), vdd=float(v))
                 for c in req["corners"] for t in req["temps"] for v in req["vdds"]]
    elif kind == "montecarlo":
        specs = [dict(base, corner="statistical", seed=s)
                 for s in range(req["first_seed"], req["first_seed"] + req["runs"])]
    elif kind == "sweep":
        specs = [dict(base, design=dict(design, **{req["parameter"]: v})) for v in req["values"]]
    else:
        raise ValueError(f"unknown job kind {kind}")
    return [(s, cache_key(s)) for s in specs]


def summarise(tasks):
    results = [t["result"] for t in tasks if t["result"]]
    if not results:
        return {"completed": 0}
    out = {"completed": len(results), "passed": sum(r["pass"] for r in results)}
    out["yield_pct"] = round(100 * out["passed"] / len(results), 2)
    for k in ("gain_db", "gbw_mhz", "pm_deg", "sr_vus", "power_mw", "offset_mv"):
        v = [r[k] for r in results]
        out[k] = {"min": min(v), "mean": round(statistics.mean(v), 4), "max": max(v)}
    out["specs"] = {k: f"{op} {lim} {unit}" for k, (op, lim, unit) in amp.SPECS.items()}
    return out
