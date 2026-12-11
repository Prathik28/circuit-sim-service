"""End-to-end check against a running stack: submit a PVT job and require all 45 corners to pass."""
import json, sys, time, urllib.request

URL = "http://localhost:8000"


def call(path, body=None):
    req = urllib.request.Request(URL + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))


job = call("/jobs", {"kind": "pvt"})["id"]
for _ in range(120):
    r = call(f"/jobs/{job}/results")
    if r["job"]["status"] in ("done", "failed"):
        break
    time.sleep(1)
print(r["job"], r["summary"].get("passed"))
sys.exit(0 if r["job"]["status"] == "done" and r["summary"]["passed"] == 45 else 1)
