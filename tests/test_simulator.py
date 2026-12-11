"""Runs real ngspice. Skipped when the GF180MCU models are not available."""
import os, shutil

import pytest

from app import amp, config, jobs, simulator

have_sim = shutil.which("ngspice") and os.path.exists(os.path.join(amp.MODELS, "sm141064.ngspice"))
pytestmark = pytest.mark.skipif(not have_sim, reason="ngspice or models missing")


def spec(**kw):
    return {**jobs.expand({"kind": "single"})[0][0], **kw}


def test_default_design_meets_every_spec():
    r = simulator.simulate(spec())
    assert r["pass"] and r["gain_db"] > 75 and 25 < r["gbw_mhz"] < 40 and r["pm_deg"] > 70


def test_slow_hot_low_supply_corner_still_passes():
    assert simulator.simulate(spec(corner="ss", temp=125.0, vdd=2.97))["pass"]


def test_missing_corner_is_reported_as_an_error():
    with pytest.raises(simulator.SimulationError):
        simulator.simulate(spec(corner="no_such_corner"))


def test_timeout_is_reported_as_an_error(monkeypatch):
    monkeypatch.setattr(config, "TASK_TIMEOUT", 0.001)
    with pytest.raises(simulator.SimulationError, match="exceeded"):
        simulator.simulate(spec())
