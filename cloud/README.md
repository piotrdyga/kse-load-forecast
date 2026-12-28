# Daily pipeline in Google Cloud

The same four steps as the Airflow DAG on the PC (`update-data` → `forecast` → `load-bq` → `dbt build`),
but in Google Cloud, so the forecast is made every day even when the PC is off.

| Piece | What it does |
|---|---|
| **Cloud Scheduler** (`kse-daily-forecast`) | starts the job every day at 10:00 Europe/Warsaw |
| **Cloud Run job** (`kse-daily-forecast`, europe-west1, 4 vCPU, 8 GiB) | runs `cloud/run_pipeline.sh` in the image from `cloud/Dockerfile`; on failure retries the whole pipeline up to 2 times |
| **Cloud Storage** (`gs://kse-load-forecast-data`) | the `data/` folder (raw data and the history of forecasts), mounted in the job at `/app/data`, so the code is unchanged and each run only downloads the missing days |
| **Artifact Registry** (`kse`) | the image; untagged old images are deleted after a day |
| **BigQuery** (`kse_raw` → dbt layers) | as before |
| **Service accounts** | `kse-pipeline` (BigQuery jobs and data, this one bucket) runs the job; `kse-scheduler` may only start it. No key files: in Cloud Run the code gets credentials from the metadata server |

Why a Cloud Run **job** and not a service: the pipeline is a batch task that runs a few minutes a
day and ends, and a job is billed only while it runs.

Setup: `cloud/setup.sh` (one-off, step by step). Update the image after a code change:

```
gcloud builds submit --config cloud/cloudbuild.yaml --region europe-west1 .
```

Alerts (SMS and e-mail when the job fails, does not run for 25 h, or the model status changes to
`alert`): `cloud/alerts/`, `python cloud/setup_alerts.py`, details in `docs/monitoring.md` section 5.

Run the job by hand: `gcloud run jobs execute kse-daily-forecast --region europe-west1 --wait`.

Expected cost: about 1 PLN a month, almost all of it image storage (~3 GB, 0.5 GB free); the
compute fits in the Cloud Run free tier. A budget alert e-mails at 10 PLN a month.
