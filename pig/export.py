"""Export readings from MongoDB to a headerless CSV for Pig."""
import csv
import os
import sys

from pymongo import ASCENDING, MongoClient

out = sys.argv[1] if len(sys.argv) > 1 else "/work/readings.csv"
db = MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=8000)[os.getenv("MONGO_DB", "weather")]

n = 0
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    for d in db["readings"].find({}).sort("ts", ASCENDING):
        w.writerow([d["ts"].month, d["ts"].hour, d["temp_c"], d["rel_hum"],
                    d["wind_kmh"], d["visibility_km"], d["press_kpa"], d["category"]])
        n += 1
print(f"exported {n} readings -> {out}")
if n == 0:
    sys.exit("nothing to export - run the stream replay first")
