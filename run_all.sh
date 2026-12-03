#!/usr/bin/env bash
# ============================================================================
# run_all.sh -- reproduce the entire analysis from scratch.
#
# Prerequisites
#   - PostgreSQL running locally
#   - a database to load into (default: shiprocket_rto)
#   - python3 with: numpy pandas scikit-learn scipy sqlalchemy psycopg2-binary
#
# Usage, from the repository root:
#   ./run_all.sh
#
# Override connection details with environment variables if needed:
#   PGDATABASE=mydb PGUSER=me PGHOST=localhost ./run_all.sh
#
# Every figure in docs/ comes from the files this script writes into outputs/.
# The dataset generator uses a fixed random seed, so the whole pipeline is
# deterministic: two runs produce byte-identical numbers.
# ============================================================================

set -euo pipefail

export PGDATABASE="${PGDATABASE:-shiprocket_rto}"
export PGUSER="${PGUSER:-rto_user}"
export PGHOST="${PGHOST:-localhost}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
mkdir -p outputs data

echo "==> 1/5  Generating the simulated dataset"
( cd python && python3 generate_dataset.py ) | tee outputs/00_calibration.txt

echo "==> 2/5  Creating schema and loading into PostgreSQL"
psql -q -f sql/01_schema.sql
psql -f sql/02_load.sql | tee outputs/01_load_checks.txt

echo "==> 3/5  Fitting the pre-dispatch risk model"
( cd python && python3 risk_model.py ) | tee outputs/05_model.txt

echo "==> 4/5  Running the SQL analysis"
for f in 03_funnel 04_segmentation 05_risk_deciles 06_economics; do
    echo "    - sql/${f}.sql"
    psql -f "sql/${f}.sql" > "outputs/${f}.txt" 2>&1
done

echo "==> 5/5  Sizing the experiment and scaling the business case"
( cd python && python3 experiment_design.py ) | tee outputs/07_experiment.txt

echo
echo "Done. Results written to outputs/:"
ls -1 outputs/
