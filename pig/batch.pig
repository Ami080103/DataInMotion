-- Batch step: reads data exported from MongoDB, writes results that
-- import_results.py loads back into MongoDB (pig_monthly, pig_categories).
-- Run in local mode:  pig -x local -param INPUT=... -param OUT=... batch.pig

readings = LOAD '$INPUT' USING PigStorage(',') AS (
    month:int, hour:int, temp:double, hum:double, wind:double,
    vis:double, press:double, category:chararray);

-- 1) monthly statistics (compared with the MongoDB $group aggregation)
by_month = GROUP readings BY month;
monthly = FOREACH by_month GENERATE
    group                              AS month,
    ROUND_TO(AVG(readings.temp), 2)    AS avg_temp,
    ROUND_TO(AVG(readings.hum), 2)     AS avg_hum,
    ROUND_TO(AVG(readings.wind), 2)    AS avg_wind,
    MIN(readings.temp)                 AS min_temp,
    MAX(readings.temp)                 AS max_temp,
    COUNT(readings)                    AS n;
monthly_sorted = ORDER monthly BY month;
STORE monthly_sorted INTO '$OUT/monthly' USING PigStorage(',');

-- 2) counts and mean visibility per weather category
by_cat = GROUP readings BY category;
cats = FOREACH by_cat GENERATE
    group                              AS category,
    COUNT(readings)                    AS n,
    ROUND_TO(AVG(readings.vis), 2)     AS avg_visibility;
cats_sorted = ORDER cats BY n DESC;
STORE cats_sorted INTO '$OUT/categories' USING PigStorage(',');
