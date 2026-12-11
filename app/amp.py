"""Two-stage Miller op-amp in GF180MCU 3.3 V devices: netlist generation, ngspice run, measurements.

M1/M2 NMOS input pair, M3/M4 PMOS mirror load, M5 NMOS tail, M6 PMOS second stage,
M7 NMOS output current sink, M8 NMOS bias diode, Cc + Rz Miller compensation.
M6 width is not a free variable: W6 = 2 * W3 * W7 / W5 keeps the current density of M6 equal to
that of M3/M4, which removes the systematic input offset.
"""
import cmath, math, os, pathlib, subprocess, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODELS = os.environ.get("GF180_MODELS", str(pathlib.Path.home() /
         "Desktop/ADC/tools/globalfoundries-pdk-libs-gf180mcu_fd_pr/models/ngspice"))
CL = 5e-12
VDD_NOM = 3.3

# name: (low, high, unit). Searched on a log scale.
BOUNDS = {
    "w1": (2, 100, "u"), "l1": (0.28, 2.0, "u"),
    "w3": (1, 60, "u"),  "l3": (0.35, 2.0, "u"),
    "w5": (2, 60, "u"),  "l5": (0.5, 2.0, "u"),
    "w7": (4, 100, "u"),
    "cc": (0.5, 6.0, "p"), "rz": (0.2, 12.0, "k"),
    "ib": (5, 80, "u"),
}

SPECS = {  # name: (">=" or "<=", limit, unit)
    "gain_db": (">=", 70.0, "dB"),
    "gbw_mhz": (">=", 20.0, "MHz"),
    "pm_deg": (">=", 60.0, "deg"),
    "sr_vus": (">=", 15.0, "V/us"),
    "power_mw": ("<=", 1.5, "mW"),
}


def w6_of(p):
    return 2 * p["w3"] * p["w7"] / p["w5"]


def netlist(p, corner="typical", temp=27.0, vdd=VDD_NOM, seed=None, out="out"):
    vcm = vdd / 2
    mc = ".param sw_stat_global=1 sw_stat_mismatch=1" if seed is not None else \
         ".param sw_stat_global=0 sw_stat_mismatch=0"
    opt = f".option seed={seed}" if seed is not None else ""
    w6 = w6_of(p)
    n6 = max(1, math.ceil(w6 / 100))          # split wide M6 into parallel fingers of <= 100 um
    m6 = "\n".join(f"X6_{i} out n1 vdd vdd pmos_3p3 w={w6 / n6:.4f}u l={p['l3']:.4f}u" for i in range(n6))
    return f"""* two-stage Miller op-amp
.include {MODELS}/design.ngspice
.lib {MODELS}/sm141064.ngspice {corner}
{mc}
{opt}
.temp {temp}
.subckt opamp inp inn out vdd
IB vdd nb {p['ib']:.4f}u
X8 nb nb 0 0 nmos_3p3 w={p['w5']:.4f}u l={p['l5']:.4f}u
X5 tail nb 0 0 nmos_3p3 w={p['w5']:.4f}u l={p['l5']:.4f}u
X1 nm inn tail 0 nmos_3p3 w={p['w1']:.4f}u l={p['l1']:.4f}u
X2 n1 inp tail 0 nmos_3p3 w={p['w1']:.4f}u l={p['l1']:.4f}u
X3 nm nm vdd vdd pmos_3p3 w={p['w3']:.4f}u l={p['l3']:.4f}u
X4 n1 nm vdd vdd pmos_3p3 w={p['w3']:.4f}u l={p['l3']:.4f}u
{m6}
X7 out nb 0 0 nmos_3p3 w={p['w7']:.4f}u l={p['l5']:.4f}u
RZ n1 nz {p['rz']:.4f}k
CC nz out {p['cc']:.4f}p
.ends
* open-loop AC bench: the inductor closes the loop at DC only
VDDA vdda 0 {vdd}
VP inp 0 dc {vcm} ac 1
XA inp inn out vdda opamp
LFB out inn 1e9
CFB inn 0 1
CLA out 0 {CL}
* unity-gain buffer bench: offset and slew rate
VDDB vddb 0 {vdd}
VS in 0 pulse({vcm - 0.5} {vcm + 0.5} 100n 1n 1n 600n 2u)
XB in buf buf vddb opamp
CLB buf 0 {CL}
.control
op
wrdata {out}.op i(vdda) v(buf) v(in)
ac dec 25 1 1g
wrdata {out}.ac v(out)
tran 1n 1.4u
wrdata {out}.tr v(buf)
.endc
.end
"""


def _read(path):
    return [[float(x) for x in line.split()] for line in open(path) if line.strip()]


def _crossing(t, v, level, start, rising):
    for i in range(1, len(t)):
        if t[i] < start:
            continue
        if (v[i - 1] < level <= v[i]) if rising else (v[i - 1] > level >= v[i]):
            return t[i - 1] + (level - v[i - 1]) * (t[i] - t[i - 1]) / (v[i] - v[i - 1])
    return None


def measure_ac(rows):
    f = [r[0] for r in rows]
    h = [complex(r[1], r[2]) for r in rows]
    mag = [20 * math.log10(abs(x) + 1e-30) for x in h]
    ph, prev = [], None
    for x in h:                                   # unwrapped phase in degrees
        a = math.degrees(cmath.phase(x))
        if prev is not None:
            while a - prev > 180: a -= 360
            while a - prev < -180: a += 360
        ph.append(a); prev = a
    gain = mag[0]
    for i in range(1, len(f)):
        if mag[i - 1] >= 0 > mag[i]:
            k = mag[i - 1] / (mag[i - 1] - mag[i])
            fu = f[i - 1] * (f[i] / f[i - 1]) ** k
            phu = ph[i - 1] + k * (ph[i] - ph[i - 1])
            return gain, fu / 1e6, 180 + (phu - ph[0])
    return gain, 0.0, 0.0


def measure_slew(rows, vcm):
    t = [r[0] for r in rows]; v = [r[1] for r in rows]
    lo, hi = vcm - 0.3, vcm + 0.3                 # middle 60 % of the 1 V step
    a, b = _crossing(t, v, lo, 100e-9, True), _crossing(t, v, hi, 100e-9, True)
    c, d = _crossing(t, v, hi, 700e-9, False), _crossing(t, v, lo, 700e-9, False)
    if None in (a, b, c, d) or b <= a or d <= c:
        return 0.0
    return min(0.6 / (b - a), 0.6 / (d - c)) / 1e6


def simulate(p, corner="typical", temp=27.0, vdd=VDD_NOM, seed=None):
    """Run one operating condition. Returns a dict of metrics; a failed run returns all-zero metrics."""
    with tempfile.TemporaryDirectory() as d:
        base = os.path.join(d, "r")
        sp = base + ".sp"
        open(sp, "w").write(netlist(p, corner, temp, vdd, seed, out=base))
        try:
            subprocess.run(["ngspice", "-b", sp], capture_output=True, timeout=60, cwd=d)
            op = _read(base + ".op")[0]
            gain, gbw, pm = measure_ac(_read(base + ".ac"))
            sr = measure_slew(_read(base + ".tr"), vdd / 2)
        except (OSError, IndexError, ValueError, subprocess.TimeoutExpired):
            return {"gain_db": 0.0, "gbw_mhz": 0.0, "pm_deg": 0.0, "sr_vus": 0.0,
                    "power_mw": 99.0, "offset_mv": 999.0}
    i_vdd, v_buf, v_in = op[1], op[3], op[5]
    return {"gain_db": gain, "gbw_mhz": gbw, "pm_deg": pm, "sr_vus": sr,
            "power_mw": abs(i_vdd) * vdd * 1e3, "offset_mv": (v_buf - v_in) * 1e3}


def violations(m, specs=SPECS):
    """Normalised shortfall per spec (0 when the spec is met)."""
    out = {}
    for k, (op, lim, _) in specs.items():
        short = (lim - m[k]) if op == ">=" else (m[k] - lim)
        out[k] = max(0.0, short / abs(lim))
    return out


def passes(m, specs=SPECS):
    return all(v == 0 for v in violations(m, specs).values())
