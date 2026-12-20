"""Replay the historic weather CSV as a live stream into the api-service.

Rows are sent in time order. Optional --late-prob / --dup-prob simulate the
real-world problems the assignment mentions (delayed and duplicated records).

Examples (from a2/):
  python stream/replay.py --limit 500 --rate 50
  python stream/replay.py --rate 200 --late-prob 0.02 --dup-prob 0.01
  python stream/replay.py --url https://YOUR-API.onrender.com --rate 20

Env: API_KEY (sent as X-API-Key if set), API_URL (default base URL).
"""
import argparse
import csv
import os
import random
import sys
import time

import requests

COLS = {  # CSV header -> API field
    "Date/Time": "date_time",
    "Temp_C": "temp_c",
    "Dew Point Temp_C": "dew_point_c",
    "Rel Hum_%": "rel_hum",
    "Wind Speed_km/h": "wind_kmh",
    "Visibility_km": "visibility_km",
    "Press_kPa": "press_kpa",
    "Weather": "weather",
}


def to_payload(row: dict) -> dict:
    p = {api: row[src] for src, api in COLS.items()}
    for k in ("temp_c", "dew_point_c", "wind_kmh", "visibility_km", "press_kpa"):
        p[k] = float(p[k])
    p["rel_hum"] = int(float(p["rel_hum"]))
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=os.path.join(os.path.dirname(__file__), "..", "data", "weather.csv"))
    ap.add_argument("--url", default=os.getenv("API_URL", "http://localhost:8080/api"),
                    help="base URL of the api-service (through Nginx: .../api)")
    ap.add_argument("--rate", type=float, default=100, help="rows/second, 0 = as fast as possible")
    ap.add_argument("--limit", type=int, default=0, help="stop after N rows (0 = all)")
    ap.add_argument("--skip", type=int, default=0, help="skip the first N rows")
    ap.add_argument("--late-prob", type=float, default=0.0, help="chance a row is delayed 5-20 rows")
    ap.add_argument("--dup-prob", type=float, default=0.0, help="chance a row is sent twice")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    random.seed(a.seed)
    headers = {"X-API-Key": os.environ["API_KEY"]} if os.getenv("API_KEY") else {}
    endpoint = a.url.rstrip("/") + "/readings"
    sess = requests.Session()
    stats = {"sent": 0, "inserted": 0, "duplicate": 0, "late_sent": 0, "errors": 0}
    delayed = []  # (release_at_index, payload)

    def send(p: dict) -> None:
        try:
            r = sess.post(endpoint, json=p, headers=headers, timeout=15)
            stats["sent"] += 1
            if r.status_code == 201:
                stats[r.json()["status"]] += 1
            else:
                stats["errors"] += 1
                print(f"  ! {r.status_code} {r.text[:120]}", file=sys.stderr)
        except requests.RequestException as e:
            stats["errors"] += 1
            print(f"  ! request failed: {e}", file=sys.stderr)

    with open(a.csv, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            if i < a.skip:
                continue
            if a.limit and (i - a.skip) >= a.limit:
                break
            p = to_payload(row)

            # release delayed rows whose time has come (they arrive out of order)
            for item in [d for d in delayed if d[0] <= i]:
                delayed.remove(item)
                stats["late_sent"] += 1
                send(item[1])

            if random.random() < a.late_prob:
                delayed.append((i + random.randint(5, 20), p))
            else:
                send(p)
                if random.random() < a.dup_prob:
                    send(p)  # duplicate delivery

            if a.rate > 0:
                time.sleep(1.0 / a.rate)
            if stats["sent"] and stats["sent"] % 500 == 0:
                print(f"  ... {stats}")

    for _, p in delayed:  # flush anything still held back
        stats["late_sent"] += 1
        send(p)

    print("DONE", stats)
    return 0 if stats["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
