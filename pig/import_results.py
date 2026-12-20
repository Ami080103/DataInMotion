"""Load the Pig output (part-* files) back into MongoDB."""
import csv
import glob
import os
import sys
from datetime import datetime, timezone

from pymongo import MongoClient

base = sys.argv[1] if len(sys.argv) > 1 else "/work/out"
db = MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=8000)[os.getenv("MONGO_DB", "weather")]
now = datetime.now(timezone.utc).replace(tzinfo=None)


def read_parts(folder):
    rows = []
    for p in sorted(glob.glob(os.path.join(base, folder, "part-*"))):
        with open(p, newline="", encoding="utf-8") as f:
            rows += [r for r in csv.reader(f) if r]
    return rows


monthly = [{"month": int(r[0]), "avg_temp": float(r[1]), "avg_hum": float(r[2]),
            "avg_wind": float(r[3]), "min_temp": float(r[4]), "max_temp": float(r[5]),
            "n": int(r[6]), "source": "pig", "computed_at": now}
           for r in read_parts("monthly")]
cats = [{"category": r[0], "n": int(r[1]), "avg_visibility": float(r[2]),
         "source": "pig", "computed_at": now} for r in read_parts("categories")]

if not monthly or not cats:
    sys.exit("no Pig output found - did the Pig job fail?")

for name, docs in (("pig_monthly", monthly), ("pig_categories", cats)):
    db[name].delete_many({})
    db[name].insert_many(docs)
    print(f"stored {len(docs)} docs in {name}")
