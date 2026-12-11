"""Run one operating point in ngspice. Raises SimulationError so that the queue can retry."""
import os, subprocess, tempfile

from . import amp, config

VERSION = "opamp-1"          # bump when the netlist or measurements change: it is part of the cache key


class SimulationError(RuntimeError):
    pass


def simulate(spec):
    """spec: {design: {...}, corner, temp, vdd, seed}"""
    with tempfile.TemporaryDirectory() as d:
        base = os.path.join(d, "r")
        open(base + ".sp", "w").write(amp.netlist(spec["design"], spec["corner"], spec["temp"], spec["vdd"],
                                                  spec.get("seed"), out=base))
        try:
            p = subprocess.run(["ngspice", "-b", base + ".sp"], capture_output=True, text=True,
                               timeout=config.TASK_TIMEOUT, cwd=d)
        except subprocess.TimeoutExpired:
            raise SimulationError(f"ngspice exceeded {config.TASK_TIMEOUT:.0f} s")
        except FileNotFoundError:
            raise SimulationError("ngspice is not installed")
        try:
            op = amp._read(base + ".op")[0]
            gain, gbw, pm = amp.measure_ac(amp._read(base + ".ac"))
            sr = amp.measure_slew(amp._read(base + ".tr"), spec["vdd"] / 2)
        except (OSError, IndexError, ValueError):
            lines = [l for l in (p.stdout + p.stderr).splitlines() if "rror" in l]
            raise SimulationError("ngspice produced no results: " + (lines[0] if lines else f"exit {p.returncode}"))
    m = {"gain_db": gain, "gbw_mhz": gbw, "pm_deg": pm, "sr_vus": sr,
         "power_mw": abs(op[1]) * spec["vdd"] * 1e3, "offset_mv": (op[3] - op[5]) * 1e3}
    return {**{k: round(v, 4) for k, v in m.items()}, "pass": amp.passes(m)}
