"""api-service: ingestion + CRUD over the weather readings stored in MongoDB.

Responsibilities (KDD: selection, cleaning, transformation happen on ingest):
  * accept raw readings arriving as a stream (POST /readings)
  * clean + transform them (ISO/UTC timestamp, validation, weather category)
  * store them in MongoDB (idempotent upsert on the timestamp)
  * expose CRUD / query endpoints with projection, sorting and paging
"""
import os
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field
from pymongo import ASCENDING, DESCENDING, MongoClient

MONGO_URI = os.environ["MONGO_URI"]  # never hard-coded: comes from env / secret
DB_NAME = os.getenv("MONGO_DB", "weather")
API_KEY = os.getenv("API_KEY", "")  # if set, writes need header X-API-Key

client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
db = client[DB_NAME]
readings = db["readings"]
readings.create_index([("ts", ASCENDING)], unique=True)
readings.create_index([("category", ASCENDING), ("ts", ASCENDING)])

# ROOT_PATH=/api when behind the Nginx gateway so /docs finds /api/openapi.json
app = FastAPI(title="Weather API service", version="1.0",
              root_path=os.getenv("ROOT_PATH", ""))

FIELDS = ["ts", "temp_c", "dew_point_c", "rel_hum", "wind_kmh",
          "visibility_km", "press_kpa", "weather", "category"]


# ---------------------------------------------------------------- cleaning --
def categorise(label: str) -> str:
    """Collapse the 50 raw Environment-Canada style labels into 7 categories.

    Priority order matters for compound labels such as "Rain,Snow" -> Snow.
    """
    s = label.lower()
    if "thunder" in s:
        return "Thunderstorm"
    if "freezing" in s:
        return "Freezing"
    if "snow" in s or "ice pellets" in s:
        return "Snow"
    if "rain" in s or "drizzle" in s:
        return "Rain"
    if "fog" in s or "haze" in s:
        return "Fog/Haze"
    if "cloudy" in s:
        return "Cloudy"
    if "clear" in s:
        return "Clear"
    return "Other"


def parse_ts(raw: str) -> datetime:
    """Accepts '1/1/2012 0:00' (source format) or ISO-8601. Returns naive UTC."""
    raw = raw.strip()
    for fmt in ("%m/%d/%Y %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ",
                "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    raise ValueError(f"unrecognised timestamp: {raw!r}")


class ReadingIn(BaseModel):
    date_time: str
    temp_c: float = Field(ge=-60, le=60)
    dew_point_c: float = Field(ge=-60, le=60)
    rel_hum: int = Field(ge=0, le=100)
    wind_kmh: float = Field(ge=0, le=300)
    visibility_km: float = Field(ge=0, le=200)
    press_kpa: float = Field(ge=80, le=110)
    weather: str


class ReadingUpdate(BaseModel):
    temp_c: Optional[float] = Field(default=None, ge=-60, le=60)
    dew_point_c: Optional[float] = Field(default=None, ge=-60, le=60)
    rel_hum: Optional[int] = Field(default=None, ge=0, le=100)
    wind_kmh: Optional[float] = Field(default=None, ge=0, le=300)
    visibility_km: Optional[float] = Field(default=None, ge=0, le=200)
    press_kpa: Optional[float] = Field(default=None, ge=80, le=110)
    weather: Optional[str] = None


def require_key(x_api_key: str = Header(default="")):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")


def to_out(doc: dict) -> dict:
    doc.pop("_id", None)
    for k, v in list(doc.items()):
        if isinstance(v, datetime):
            doc[k] = v.replace(tzinfo=timezone.utc).isoformat()
    return doc


def ts_from_path(ts: str) -> datetime:
    try:
        return parse_ts(ts)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# ------------------------------------------------------------------ routes --
@app.get("/health")
def health():
    client.admin.command("ping")
    return {"status": "ok", "service": "api", "db": DB_NAME}


@app.post("/readings", status_code=201, dependencies=[Depends(require_key)])
def ingest(r: ReadingIn):
    """Ingest one arriving record. Idempotent: a duplicate timestamp is ignored
    (reported as duplicate). A record older than the newest stored one is
    flagged late=True (out-of-order arrival)."""
    try:
        ts = parse_ts(r.date_time)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    newest = readings.find_one({}, {"ts": 1}, sort=[("ts", DESCENDING)])
    late = bool(newest and ts < newest["ts"])
    doc = {
        "ts": ts,
        "temp_c": r.temp_c,
        "dew_point_c": r.dew_point_c,
        "rel_hum": r.rel_hum,
        "wind_kmh": r.wind_kmh,
        "visibility_km": r.visibility_km,
        "press_kpa": r.press_kpa,
        "weather": r.weather,
        "category": categorise(r.weather),
        "late": late,
        "ingested_at": datetime.now(timezone.utc).replace(tzinfo=None),
    }
    res = readings.update_one({"ts": ts}, {"$setOnInsert": doc}, upsert=True)
    if res.upserted_id is None:
        return {"status": "duplicate", "ts": ts.isoformat()}
    return {"status": "inserted", "ts": ts.isoformat(), "late": late,
            "category": doc["category"]}


@app.get("/readings")
def list_readings(
    start: Optional[str] = Query(None, description="from ts (inclusive)"),
    end: Optional[str] = Query(None, description="to ts (exclusive)"),
    category: Optional[str] = None,
    fields: Optional[str] = Query(None, description="projection, e.g. ts,temp_c"),
    sort: str = Query("asc", pattern="^(asc|desc)$"),
    limit: int = Query(50, ge=1, le=1000),
    skip: int = Query(0, ge=0),
):
    q: dict = {}
    if start or end:
        q["ts"] = {}
        if start:
            q["ts"]["$gte"] = ts_from_path(start)
        if end:
            q["ts"]["$lt"] = ts_from_path(end)
    if category:
        q["category"] = category
    proj = {"_id": 0}
    if fields:
        wanted = [f for f in fields.split(",") if f in FIELDS]
        if not wanted:
            raise HTTPException(422, f"fields must be among {FIELDS}")
        proj.update({f: 1 for f in wanted})
    cur = (readings.find(q, proj)
           .sort("ts", ASCENDING if sort == "asc" else DESCENDING)
           .skip(skip).limit(limit))
    items = [to_out(d) for d in cur]
    return {"count": len(items), "items": items}


@app.get("/readings/latest")
def latest():
    d = readings.find_one({}, sort=[("ts", DESCENDING)])
    if not d:
        raise HTTPException(404, "no readings yet")
    return to_out(d)


@app.get("/readings/{ts}")
def get_one(ts: str):
    d = readings.find_one({"ts": ts_from_path(ts)})
    if not d:
        raise HTTPException(404, "not found")
    return to_out(d)


@app.put("/readings/{ts}", dependencies=[Depends(require_key)])
def update(ts: str, body: ReadingUpdate):
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "nothing to update")
    if "weather" in changes:
        changes["category"] = categorise(changes["weather"])
    res = readings.update_one({"ts": ts_from_path(ts)}, {"$set": changes})
    if res.matched_count == 0:
        raise HTTPException(404, "not found")
    return {"status": "updated", "changed": list(changes)}


@app.delete("/readings/{ts}", dependencies=[Depends(require_key)])
def delete(ts: str):
    res = readings.delete_one({"ts": ts_from_path(ts)})
    if res.deleted_count == 0:
        raise HTTPException(404, "not found")
    return {"status": "deleted"}
