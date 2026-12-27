"""Daily pipeline: fresh data -> forecast for tomorrow -> BigQuery -> dbt.

Runs every day at 10:00 Polish time. By then PSE has published the complete previous day
(right after midnight its last quarter-hour is sometimes still empty) and its own forecast for
tomorrow (around 9:00), so both land in the same forecast file.

Tasks, one after another (each waits for the previous one to succeed):
1. update_data  - new PSE load data, archived weather forecasts and observed weather (to yesterday),
2. forecast     - retrains the frozen ensemble on all data and forecasts tomorrow's 24 hours
                  (data/forecasts/forecast_YYYY-MM-DD.csv); --no-update, because step 1 did it,
3. load_bq      - full refresh of the raw tables in BigQuery (kse_raw), including the new forecast,
4. dbt_build    - dbt models and tests (staging -> intermediate -> marts).
The forecast goes before load_bq, so the new forecast is already in the marts after the run.

The PC is not always on. Missed days are not made up (catchup=False): when Airflow starts after a
missed 10:00, it runs once straight away, and the forecast is for tomorrow counted from the
moment it runs. A forecast for a day that has already started would use information unknown
the day before, so it is not made. The data itself is never lost: update_data fetches all
missing days.
"""

from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

KSE = "/opt/venvs/kse/bin/python -m kse_forecast"
DBT = "/opt/venvs/dbt/bin/dbt"

# Only for the task processes. The Google login file is mounted read-only from Windows
# (docker-compose.yml); it is never copied into the image, the repository or the logs.
TASK_ENV = {
    "GOOGLE_APPLICATION_CREDENTIALS": "/gcloud/adc.json",
    "GOOGLE_CLOUD_PROJECT": "kse-load-forecast",
    "DBT_PROFILES_DIR": "/opt/dbt",
    "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
    "PYTHONUNBUFFERED": "1",
}

default_args = {
    # Typical failures are temporary (PSE or Open-Meteo not answering, PSE data a bit late),
    # so a task tries again twice, 15 minutes apart, before the run is marked as failed.
    "retries": 2,
    "retry_delay": timedelta(minutes=15),
    "env": TASK_ENV,
    "append_env": True,  # keep PATH etc. from the container
}

with DAG(
    dag_id="kse_daily_forecast",
    description="Fresh data, forecast for tomorrow, BigQuery raw layer and dbt build",
    schedule="0 10 * * *",
    start_date=pendulum.datetime(2026, 12, 27, tz="Europe/Warsaw"),  # cron in Polish time (DST-aware)
    catchup=False,
    max_active_runs=1,  # never two runs writing the same files at once
    # Paused on creation: since 2026-12-27 the same pipeline runs daily in Google Cloud Run
    # (cloud/README.md), and two producers would overwrite each other's forecasts in BigQuery.
    # Unpause it in the UI only if the cloud job is switched off.
    is_paused_upon_creation=True,
    default_args=default_args,
    tags=["kse"],
) as dag:
    update_data = BashOperator(
        task_id="update_data",
        bash_command=f"{KSE} update-data",
        execution_timeout=timedelta(minutes=45),  # first full download takes several minutes
    )
    forecast = BashOperator(
        task_id="forecast",
        bash_command=f"{KSE} forecast --no-update",
        execution_timeout=timedelta(minutes=30),  # training 15 models takes about 2 minutes
    )
    load_bq = BashOperator(
        task_id="load_bq",
        bash_command=f"{KSE} load-bq",
        execution_timeout=timedelta(minutes=20),
    )
    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=f"cd /opt/dbt && {DBT} build",
        execution_timeout=timedelta(minutes=20),
    )

    update_data >> forecast >> load_bq >> dbt_build
