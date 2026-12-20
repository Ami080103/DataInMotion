"""Hit every endpoint through the gateway and print status codes (good for screenshots).
Usage: python scripts/smoke_test.py [BASE]   default BASE=http://localhost:8080
Env: API_KEY for write calls."""
import json, os, sys, requests

base = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080").rstrip("/")
h = {"X-API-Key": os.getenv("API_KEY", "")}
S = requests.Session()
fails = 0

def call(method, path, expect=200, **kw):
    global fails
    r = S.request(method, base + path, timeout=20, **kw)
    ok = r.status_code == expect
    fails += not ok
    print(f"[{'OK ' if ok else 'FAIL'}] {method:6} {path:55} -> {r.status_code}")
    try: return r.json()
    except Exception: return r.text

call("GET", "/healthz")
call("GET", "/api/health")
call("GET", "/analytics/health")
print(json.dumps(call("GET", "/analytics/status"), indent=1))
call("GET", "/api/readings?limit=3&fields=ts,temp_c&sort=desc")
call("GET", "/api/readings/latest")
call("GET", "/api/readings?category=Snow&limit=2")
test = {"date_time": "12/31/2013 23:00", "temp_c": 1.5, "dew_point_c": 0.5, "rel_hum": 80,
        "wind_kmh": 5, "visibility_km": 10, "press_kpa": 101.3, "weather": "Cloudy"}
call("POST", "/api/readings", 201, json=test, headers=h)
call("PUT", "/api/readings/2013-12-31T23:00:00", 200, json={"temp_c": 2.0}, headers=h)
call("GET", "/api/readings/2013-12-31T23:00:00")
call("DELETE", "/api/readings/2013-12-31T23:00:00", 200, headers=h)
call("POST", "/api/readings", 401, json=test, headers={"X-API-Key": "wrong"})
call("GET", "/analytics/stats/monthly")
call("GET", "/analytics/stats/hourly")
call("GET", "/analytics/stats/categories")
call("GET", "/analytics/anomalies/pressure-drop")
r = S.get(base + "/analytics/pig/compare", timeout=20)
print(f"[{'OK ' if r.status_code in (200,404) else 'FAIL'}] GET    /analytics/pig/compare (404 = Pig not run yet) -> {r.status_code}")
print("failures:", fails)
sys.exit(1 if fails else 0)
