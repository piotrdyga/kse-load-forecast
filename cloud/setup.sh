#!/usr/bin/env bash
# One-off setup of the daily pipeline in Google Cloud (see cloud/README.md for the why).
# Run step by step from Git Bash in the repo root, after "gcloud auth login".
# Every command is safe to read before running; nothing here creates key files.
set -euo pipefail

PROJECT=kse-load-forecast
REGION=europe-west1            # Belgium: Tier 1 price list, close to BigQuery's EU location
BUCKET=kse-load-forecast-data  # Cloud Storage bucket that holds the data/ folder
REPO=kse                       # Artifact Registry repository for the image
IMAGE="$REGION-docker.pkg.dev/$PROJECT/$REPO/pipeline:latest"
JOB=kse-daily-forecast
PIPELINE_SA="kse-pipeline@$PROJECT.iam.gserviceaccount.com"
SCHEDULER_SA="kse-scheduler@$PROJECT.iam.gserviceaccount.com"

gcloud config set project "$PROJECT"

# 1) APIs used by the pipeline.
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  cloudscheduler.googleapis.com storage.googleapis.com bigquery.googleapis.com \
  billingbudgets.googleapis.com iam.googleapis.com

# 2) Bucket for data/ (private: uniform access, public access blocked), then the current files from
#    the PC: raw data and all forecasts made so far (the forecast history must not be lost).
gcloud storage buckets create "gs://$BUCKET" --location="$REGION" \
  --uniform-bucket-level-access --public-access-prevention
gcloud storage cp -r data/raw data/forecasts "gs://$BUCKET/"

# 3) Image repository; old untagged images are deleted automatically (storage over 0.5 GB costs).
gcloud artifacts repositories create "$REPO" --repository-format=docker --location="$REGION" \
  --description="KSE daily pipeline image"
gcloud artifacts repositories set-cleanup-policies "$REPO" --location="$REGION" \
  --policy=cloud/artifact-cleanup.json --no-dry-run

# 4) Service accounts: one runs the pipeline, one only starts it on schedule.
gcloud iam service-accounts create kse-pipeline --display-name="KSE daily pipeline (Cloud Run job)"
gcloud iam service-accounts create kse-scheduler --display-name="KSE scheduler (starts the job)"
# Pipeline: run BigQuery jobs and edit BigQuery data in this project, read/write only this bucket.
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$PIPELINE_SA" \
  --role=roles/bigquery.jobUser --condition=None
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$PIPELINE_SA" \
  --role=roles/bigquery.dataEditor --condition=None
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$PIPELINE_SA" \
  --role=roles/storage.objectUser

# 5) Build the image in Google Cloud (no 3 GB upload from the PC).
gcloud builds submit --config cloud/cloudbuild.yaml --region "$REGION" .

# 6) Cloud Run job: the bucket mounted at /app/data (uid 1000 = user in the image),
#    implicit-dirs: folders like raw/ exist in a bucket only as part of object names.
#    2 retries of the whole pipeline, 1 h limit. (From Git Bash on Windows "/app/data" gets
#    rewritten into a Windows path: run this command from PowerShell.)
gcloud run jobs create "$JOB" --image="$IMAGE" --region="$REGION" \
  --service-account="$PIPELINE_SA" --cpu=4 --memory=8Gi \
  --task-timeout=3600 --max-retries=2 \
  --set-env-vars=GOOGLE_CLOUD_PROJECT="$PROJECT" \
  --add-volume="name=data,type=cloud-storage,bucket=$BUCKET,mount-options=uid=1000;gid=1000;implicit-dirs" \
  --add-volume-mount="volume=data,mount-path=/app/data"

# 7) Schedule: every day at 10:00 Polish time (PSE publishes its forecast for tomorrow ~9:00).
#    The scheduler account may only start this one job.
gcloud run jobs add-iam-policy-binding "$JOB" --region="$REGION" \
  --member="serviceAccount:$SCHEDULER_SA" --role=roles/run.invoker
gcloud scheduler jobs create http "$JOB" --location="$REGION" \
  --schedule="0 10 * * *" --time-zone="Europe/Warsaw" \
  --uri="https://run.googleapis.com/v2/projects/$PROJECT/locations/$REGION/jobs/$JOB:run" \
  --http-method=POST --oauth-service-account-email="$SCHEDULER_SA"

# 8) BigQuery: the datasets were created in the sandbox with a 60-day default expiry. With billing
#    linked it can be switched off, so tables and views no longer disappear.
python cloud/clear_bq_expiry.py

# 9) Cost safety switch for the WHOLE billing account (all its projects, also ones created later by
#    someone else), counted BEFORE free credits, so it works in the free trial too. E-mails to the
#    billing admins at 10 PLN and 50 PLN; at 50 PLN the function in cloud/billing_cutoff unlinks
#    every project from the billing account.
BILLING_ACCOUNT=$(gcloud billing projects describe "$PROJECT" --format="value(billingAccountName)" | sed 's|billingAccounts/||')
CUTOFF_SA="kse-billing-cutoff@$PROJECT.iam.gserviceaccount.com"
gcloud services enable cloudbilling.googleapis.com pubsub.googleapis.com cloudfunctions.googleapis.com \
  eventarc.googleapis.com
gcloud pubsub topics create billing-budget
gcloud billing budgets create --billing-account="$BILLING_ACCOUNT" --display-name="all projects 50 PLN/month" \
  --budget-amount=50PLN --credit-types-treatment=exclude-all-credits \
  --threshold-rule=percent=0.2 --threshold-rule=percent=1.0 \
  --notifications-rule-pubsub-topic="projects/$PROJECT/topics/billing-budget"
gcloud iam service-accounts create kse-billing-cutoff --display-name="KSE billing cut-off function"
# Billing Account Administrator on the billing account: the only predefined role that can list
# AND unlink every project of the account (custom roles on a billing account need an organization,
# which a personal account does not have). Wide, so: no key file exists for this account and only
# this function runs as it.
gcloud billing accounts add-iam-policy-binding "$BILLING_ACCOUNT" \
  --member="serviceAccount:$CUTOFF_SA" --role=roles/billing.admin
gcloud functions deploy kse-billing-cutoff --gen2 --region="$REGION" --runtime=python312 \
  --source=cloud/billing_cutoff --entry-point=stop_billing --trigger-topic=billing-budget \
  --run-service-account="$CUTOFF_SA" \
  --trigger-service-account="$CUTOFF_SA" \
  --set-env-vars=BILLING_ACCOUNT="$BILLING_ACCOUNT" --max-instances=1 --memory=256Mi
# The Pub/Sub trigger calls the function as the same account, so it may invoke only this function.
gcloud run services add-iam-policy-binding kse-billing-cutoff --region="$REGION" \
  --member="serviceAccount:$CUTOFF_SA" --role=roles/run.invoker

# 10) Cloud Build keeps every uploaded source archive in gs://<project>_cloudbuild (US); delete
#     them after 7 days, they are only needed during the build.
gcloud storage buckets update "gs://${PROJECT}_cloudbuild" --lifecycle-file=cloud/cloudbuild-bucket-lifecycle.json

# 11) Notifications (docs/monitoring.md, section 5). First create and verify the SMS and e-mail
#     channels by hand in the console (Monitoring > Alerting > Edit notification channels); the
#     phone number never goes into this repository. Then, from the repo root:
#       python cloud/setup_alerts.py
#     Weekly review SMS (Wednesday 12:00): a separate small job, so its runs never count as a
#     forecast in the "no successful run in 25 h" alert. (Run from PowerShell, like step 6.)
WEEKLY_JOB=kse-weekly-summary
gcloud run jobs create "$WEEKLY_JOB" --image="$IMAGE" --region="$REGION" \
  --service-account="$PIPELINE_SA" --cpu=1 --memory=2Gi --task-timeout=600 --max-retries=1 \
  --args=weekly --set-env-vars=GOOGLE_CLOUD_PROJECT="$PROJECT"
gcloud run jobs add-iam-policy-binding "$WEEKLY_JOB" --region="$REGION" \
  --member="serviceAccount:$SCHEDULER_SA" --role=roles/run.invoker
gcloud scheduler jobs create http "$WEEKLY_JOB" --location="$REGION" \
  --schedule="0 12 * * 3" --time-zone="Europe/Warsaw" \
  --uri="https://run.googleapis.com/v2/projects/$PROJECT/locations/$REGION/jobs/$WEEKLY_JOB:run" \
  --http-method=POST --oauth-service-account-email="$SCHEDULER_SA"
# After every image rebuild point both jobs at the new image:
#   gcloud run jobs update kse-daily-forecast --region europe-west1 --image="$IMAGE"
#   gcloud run jobs update kse-weekly-summary --region europe-west1 --image="$IMAGE"
