#!/bin/sh
# Daily pipeline in Cloud Run: the same steps, in the same order, as the Airflow DAG on the PC
# (airflow/dags/kse_daily_forecast.py). "set -e" stops at the first failed step, the job execution
# is then marked as failed and Cloud Run tries the whole pipeline again (--max-retries in setup.sh).
# Every step is safe to repeat: data downloads are incremental, the forecast file for tomorrow is
# overwritten, and load-bq and dbt rebuild their tables from scratch.
set -eu

KSE="/opt/venvs/kse/bin/python -m kse_forecast"

echo "== 1/4 update-data"
$KSE update-data
echo "== 2/4 forecast"
$KSE forecast --no-update
echo "== 3/4 load-bq"
$KSE load-bq
echo "== 4/4 dbt build"
cd /opt/dbt && /opt/venvs/dbt/bin/dbt build
echo "== done"
