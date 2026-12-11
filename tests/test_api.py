import pytest
from fastapi.testclient import TestClient

from app import api, worker
from conftest import fake_result


@pytest.fixture
def client(conn):
    return TestClient(api.app)


def test_pvt_job_end_to_end(client, conn):
    r = client.post("/jobs", json={"kind": "pvt"})
    assert r.status_code == 202 and r.json()["total"] == 45
    job = r.json()["id"]
    while worker.run_one(conn, "w", fake_result):
        pass
    body = client.get(f"/jobs/{job}/results").json()
    assert body["job"]["status"] == "done"
    assert body["summary"]["passed"] == 45 and body["summary"]["yield_pct"] == 100
    lines = client.get(f"/jobs/{job}/results.csv").text.strip().splitlines()
    assert len(lines) == 46 and lines[0].startswith("index,corner")


@pytest.mark.parametrize("body", [
    {"kind": "nonsense"},
    {"kind": "single", "design": {"w1": 1e9}},
    {"kind": "single", "design": {"unknown": 1}},
    {"kind": "pvt", "temps": [900]},
    {"kind": "pvt", "corners": ["xx"]},
    {"kind": "montecarlo", "runs": 100000},
    {"kind": "sweep", "parameter": "cc", "values": []},
])
def test_bad_requests_are_rejected(client, body):
    assert client.post("/jobs", json=body).status_code == 422


def test_unknown_job_is_404(client):
    assert client.get("/jobs/nope").status_code == 404
    assert client.delete("/jobs/nope").status_code == 404


def test_health_stats_and_dashboard(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/stats").json()["jobs"] == 0
    assert "Circuit simulation service" in client.get("/").text
