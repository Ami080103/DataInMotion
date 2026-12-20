// Report section 2 (MongoDB). Run:
//   docker compose exec mongo mongosh -u admin -p <MONGO_ROOT_PASSWORD> --authenticationDatabase admin /dev/stdin < scripts/mongo_queries.js
// or paste block by block into mongosh / Compass shell. Screenshot each block.
db = db.getSiblingDB("weather");

print("--- CREATE: insert one document");
db.readings.insertOne({ts: new Date("2013-01-01T00:00:00Z"), temp_c: -1.0, dew_point_c: -2.0,
  rel_hum: 90, wind_kmh: 10, visibility_km: 9.0, press_kpa: 101.1, weather: "Snow",
  category: "Snow", late: false, ingested_at: new Date()});

print("--- READ: find with filter, projection, sort, limit");
printjson(db.readings.find({category: "Snow", temp_c: {$lt: -10}},
  {_id: 0, ts: 1, temp_c: 1, category: 1}).sort({temp_c: 1}).limit(5).toArray());

print("--- UPDATE: change one field");
printjson(db.readings.updateOne({ts: new Date("2013-01-01T00:00:00Z")}, {$set: {wind_kmh: 15}}));

print("--- DELETE: remove the test document");
printjson(db.readings.deleteOne({ts: new Date("2013-01-01T00:00:00Z")}));

print("--- INDEXES");
printjson(db.readings.getIndexes());

print("--- EXPLAIN: range query uses the ts index (IXSCAN)");
printjson(db.readings.find({ts: {$gte: new Date("2012-07-01"), $lt: new Date("2012-07-08")}})
  .explain("executionStats").executionStats);

print("--- AGGREGATION: monthly stats");
printjson(db.readings.aggregate([
  {$group: {_id: {$month: "$ts"}, avg_temp: {$avg: "$temp_c"}, n: {$sum: 1}}},
  {$sort: {_id: 1}}
]).toArray());

print("--- AGGREGATION: lowest-visibility category");
printjson(db.readings.aggregate([
  {$group: {_id: "$category", avg_vis: {$avg: "$visibility_km"}, n: {$sum: 1}}},
  {$sort: {avg_vis: 1}}
]).toArray());

print("--- Pig results stored back in MongoDB");
printjson(db.pig_monthly.find({}, {_id: 0}).sort({month: 1}).toArray());
