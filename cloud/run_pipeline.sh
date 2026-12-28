#!/bin/sh
# Daily pipeline in Cloud Run: the same steps, in the same order, as the Airflow DAG on the PC
# (airflow/dags/kse_daily_forecast.py). "set -e" stops at the first failed step, the job execution
# is then marked as failed and Cloud Run tries the whole pipeline again (--max-retries in setup.sh).
# Every step is safe to repeat: data downloads are incremental, the forecast file for tomorrow is
# overwritten, and load-bq and dbt rebuild their tables from scratch.
set -eu

KSE="/opt/venvs/kse/bin/python -m kse_forecast"

# Optional "dbt": only rebuild the dbt tables (marts and monitoring) from the raw data already in
# BigQuery, without a new forecast, e.g. after a dbt change:
#   gcloud run jobs execute kse-daily-forecast --region europe-west1 --args=dbt --wait
if [ "${1:-all}" = "dbt" ]; then
  echo "== dbt build only"
  (cd /opt/dbt && /opt/venvs/dbt/bin/dbt build)
  $KSE health-check
  exit 0
fi

# Optional "weekly": only the short model status for the Wednesday SMS (separate Cloud Run job
# kse-weekly-summary started by its own Cloud Scheduler job, cloud/setup_alerts.sh). A separate job,
# so its runs never count as a successful forecast in the "no successful run in 25 h" alert.
if [ "${1:-all}" = "weekly" ]; then
  exec $KSE health-check --weekly
fi

# Alert "the forecast failed" (cloud/alerts/): Cloud Run retries the whole job up to --max-retries
# times, so the failure is reported only on the LAST attempt (CLOUD_RUN_TASK_ATTEMPT counts from 0).
# A one-line JSON on stdout becomes a structured jsonPayload entry in Cloud Logging. A run that
# never starts or gets killed writes nothing: the "no successful run in 25 h" alert covers that.
MAX_RETRIES="${KSE_MAX_RETRIES:-2}"
on_exit() {
  code=$?
  if [ "$code" -ne 0 ] && [ "${CLOUD_RUN_TASK_ATTEMPT:-0}" -ge "$MAX_RETRIES" ]; then
    echo "{\"severity\":\"ERROR\",\"kse_event\":\"pipeline_failed\",\"attempt\":${CLOUD_RUN_TASK_ATTEMPT:-0},\"exit_code\":$code,\"message\":\"KSE daily pipeline failed on the last attempt (exit $code)\"}"
  fi
}
trap on_exit EXIT

echo "== 1/5 update-data"
$KSE update-data
echo "== 2/5 forecast"
$KSE forecast --no-update
echo "== 3/5 load-bq"
$KSE load-bq
echo "== 4/5 dbt build"
(cd /opt/dbt && /opt/venvs/dbt/bin/dbt build)
echo "== 5/5 health-check"
$KSE health-check
echo "== done"
