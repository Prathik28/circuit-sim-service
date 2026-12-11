import pytest

from app import config, db


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    c = db.connect()
    yield c
    c.close()


def fake_result(spec):
    return {"gain_db": 80.0, "gbw_mhz": 30.0, "pm_deg": 75.0, "sr_vus": 18.0, "power_mw": 0.4,
            "offset_mv": 0.0, "pass": True}
