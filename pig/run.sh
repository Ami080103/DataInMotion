#!/bin/sh
# MongoDB -> CSV -> Pig Latin (local mode) -> MongoDB
set -e
python3 /opt/batch/export.py /work/readings.csv
rm -rf /work/out
pig -x local -param INPUT=/work/readings.csv -param OUT=/work/out /opt/batch/batch.pig
python3 /opt/batch/import_results.py /work/out
echo "Pig batch finished OK"
