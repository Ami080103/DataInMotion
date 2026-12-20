"""analyzer-service: analysis over the readings stored in MongoDB.

Responsibilities (KDD: analysis + interpretation):
  * MongoDB aggregation pipelines (monthly / hourly / per-category stats)
  * stream status (how much data has arrived, how late/out-of-order)
  * simple anomaly detection (fast pressure drops)
  * serve the results of the Pig Latin batch job and compare them with the
    MongoDB aggregation
"""
import os
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from pymongo import ASCENDING, DESCENDING, MongoClient

MONGO_URI = os.environ["MONGO_URI"]
DB_NAME = os.getenv("MONGO_DB", "weather")

client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
db = client[DB_NAME]
readings = db["readings"]
pig_monthly = db["pig_monthly"]        # written by the Pig batch step
pig_categories = db["pig_categories"]  # written by the Pig batch step

app = FastAPI(title="Weather analyzer service", version="1.0",
              root_path=os.getenv("ROOT_PATH", ""))


def clean(docs):
    out = []
    for d in docs:
        d.pop("_id", None)
        out.append(d)
    return out


def monthly_pipeline():
    return [
        {"$group": {
            "_id": {"$month": "$ts"},
            "avg_temp": {"$avg": "$temp_c"},
            "avg_hum": {"$avg": "$rel_hum"},
            "avg_wind": {"$avg": "$wind_kmh"},
            "min_temp": {"$min": "$temp_c"},
            "max_temp": {"$max": "$temp_c"},
            "n": {"$sum": 1},
        }},
        {"$project": {
            "_id": 0, "month": "$_id",
            "avg_temp": {"$round": ["$avg_temp", 2]},
            "avg_hum": {"$round": ["$avg_hum", 2]},
            "avg_wind": {"$round": ["$avg_wind", 2]},
            "min_temp": 1, "max_temp": 1, "n": 1,
        }},
        {"$sort": {"month": 1}},
    ]


@app.get("/health")
def health():
    client.admin.command("ping")
    return {"status": "ok", "service": "analyzer", "db": DB_NAME}


@app.get("/status")
def status():
    """How much of the stream has arrived so far."""
    agg = list(readings.aggregate([{"$group": {
        "_id": None,
        "count": {"$sum": 1},
        "first_ts": {"$min": "$ts"},
        "latest_ts": {"$max": "$ts"},
        "late_count": {"$sum": {"$cond": ["$late", 1, 0]}},
        "last_ingested_at": {"$max": "$ingested_at"},
    }}]))
    if not agg:
        return {"count": 0}
    a = agg[0]
    a.pop("_id")
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in a.items()}


@app.get("/stats/monthly")
def stats_monthly():
    return clean(readings.aggregate(monthly_pipeline()))


@app.get("/stats/hourly")
def stats_hourly(category: Optional[str] = None):
    """Average temperature / humidity by hour of day (diurnal cycle)."""
    pipe = []
    if category:
        pipe.append({"$match": {"category": category}})
    pipe += [
        {"$group": {"_id": {"$hour": "$ts"},
                    "avg_temp": {"$avg": "$temp_c"},
                    "avg_hum": {"$avg": "$rel_hum"},
                    "n": {"$sum": 1}}},
        {"$project": {"_id": 0, "hour": "$_id",
                      "avg_temp": {"$round": ["$avg_temp", 2]},
                      "avg_hum": {"$round": ["$avg_hum", 2]}, "n": 1}},
        {"$sort": {"hour": 1}},
    ]
    return clean(readings.aggregate(pipe))


@app.get("/stats/categories")
def stats_categories():
    """Event counts + mean visibility per weather category."""
    pipe = [
        {"$group": {"_id": "$category",
                    "n": {"$sum": 1},
                    "avg_visibility": {"$avg": "$visibility_km"},
                    "avg_temp": {"$avg": "$temp_c"}}},
        {"$project": {"_id": 0, "category": "$_id", "n": 1,
                      "avg_visibility": {"$round": ["$avg_visibility", 2]},
                      "avg_temp": {"$round": ["$avg_temp", 2]}}},
        {"$sort": {"n": -1}},
    ]
    return clean(readings.aggregate(pipe))


@app.get("/anomalies/pressure-drop")
def pressure_drop(
    hours: int = Query(3, ge=1, le=12),
    threshold: float = Query(0.6, gt=0, description="kPa drop within `hours`"),
    limit: int = Query(20, ge=1, le=200),
):
    """Find windows where pressure fell by >= threshold kPa within `hours`,
    and report the weather category that followed (interpretation step)."""
    rows = list(readings.find({}, {"_id": 0, "ts": 1, "press_kpa": 1, "category": 1})
                .sort("ts", ASCENDING))
    events, last_idx = [], -10**9
    for i in range(hours, len(rows)):
        drop = rows[i - hours]["press_kpa"] - rows[i]["press_kpa"]
        # skip windows that are not contiguous hourly data
        span = (rows[i]["ts"] - rows[i - hours]["ts"]).total_seconds() / 3600
        if drop >= threshold and span == hours and i - last_idx > hours:
            events.append({"from": rows[i - hours]["ts"].isoformat(),
                           "to": rows[i]["ts"].isoformat(),
                           "drop_kpa": round(drop, 2),
                           "category_at_end": rows[i]["category"]})
            last_idx = i
    return {"hours": hours, "threshold": threshold, "found": len(events),
            "events": events[:limit]}


# ------------------------------------------------------------ Pig results --
@app.get("/pig/monthly")
def pig_monthly_results():
    docs = clean(pig_monthly.find({}).sort("month", ASCENDING))
    if not docs:
        raise HTTPException(404, "no Pig results yet - run the pig batch job")
    return docs


@app.get("/pig/categories")
def pig_category_results():
    docs = clean(pig_categories.find({}).sort("n", DESCENDING))
    if not docs:
        raise HTTPException(404, "no Pig results yet - run the pig batch job")
    return docs


@app.get("/pig/compare")
def pig_compare():
    """Compare Pig Latin monthly averages with the MongoDB aggregation."""
    pig = {d["month"]: d for d in clean(pig_monthly.find({}))}
    if not pig:
        raise HTTPException(404, "no Pig results yet - run the pig batch job")
    rows, max_diff = [], 0.0
    for m in clean(readings.aggregate(monthly_pipeline())):
        p = pig.get(m["month"])
        if not p:
            continue
        d = round(abs(m["avg_temp"] - p["avg_temp"]), 2)
        max_diff = max(max_diff, d)
        rows.append({"month": m["month"],
                     "mongo_avg_temp": m["avg_temp"], "pig_avg_temp": p["avg_temp"],
                     "mongo_n": m["n"], "pig_n": p["n"], "abs_diff_temp": d})
    return {"months_compared": len(rows), "max_abs_diff_temp": max_diff,
            "match": all(r["mongo_n"] == r["pig_n"] for r in rows) and max_diff <= 0.01,
            "rows": rows}
