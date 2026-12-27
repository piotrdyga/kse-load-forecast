#!/usr/bin/env bash
# One-off setup of the public website (web/, FastAPI) as a Cloud Run service.
# Run step by step after cloud/setup.sh (the project, the image repository and BigQuery exist).
# Nothing here creates key files.
set -euo pipefail

PROJECT=kse-load-forecast
REGION=europe-west1
SERVICE=kse-web
IMAGE="$REGION-docker.pkg.dev/$PROJECT/kse/web:latest"
WEB_SA="kse-web@$PROJECT.iam.gserviceaccount.com"

# 1) Service account of the page: may run BigQuery queries (billed to this project) and READ the
#    marts dataset only. It cannot see kse_raw, change data, read the bucket or start the job.
gcloud iam service-accounts create kse-web --display-name="KSE website (read-only marts)"
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$WEB_SA" \
  --role=roles/bigquery.jobUser --condition=None
# Dataset-level read access (bq CLI ships with gcloud).
bq add-iam-policy-binding --member="serviceAccount:$WEB_SA" --role=roles/bigquery.dataViewer \
  "$PROJECT:kse_marts"

# 2) Build the small web image (no torch) in Cloud Build.
gcloud builds submit web --tag "$IMAGE" --region "$REGION"

# 3) Public service with a hard cost ceiling:
#    - min-instances 0: nothing runs (and nothing is billed) when nobody visits,
#    - max-instances 1: even a flood of requests gets one small instance at most,
#    - cpu 1 / 512 MiB, CPU billed only while a request is handled (default request-based billing),
#    - the page caches BigQuery answers for 10 minutes and caps bytes billed per query.
#    allow-unauthenticated = anyone with the link can open it (that is the point of the page).
gcloud run deploy "$SERVICE" --image="$IMAGE" --region="$REGION" \
  --service-account="$WEB_SA" --allow-unauthenticated \
  --min-instances=0 --max-instances=1 --concurrency=80 --cpu=1 --memory=512Mi \
  --timeout=30 --set-env-vars=GOOGLE_CLOUD_PROJECT="$PROJECT"

# 4) AI assistant (/asystent): logs in to the Claude API with Workload Identity Federation, no key.
#    a) Read access to the monitoring tables (model health):
bq add-iam-policy-binding --member="serviceAccount:$WEB_SA" --role=roles/bigquery.dataViewer \
  "$PROJECT:kse_monitoring"
#    b) In the Claude Console: Workload identity > Connect workload > Google Cloud, with the
#       service account e-mail ($WEB_SA), its unique ID
#       (gcloud iam service-accounts describe "$WEB_SA" --format="value(uniqueId)")
#       and audience https://api.anthropic.com. The wizard shows four IDs (not secrets, but kept
#       out of this public repo): put them in the environment before running c).
#    c) Give them to the service:
gcloud run services update "$SERVICE" --region="$REGION" --update-env-vars=\
"ANTHROPIC_FEDERATION_RULE_ID=$ANTHROPIC_FEDERATION_RULE_ID,ANTHROPIC_ORGANIZATION_ID=$ANTHROPIC_ORGANIZATION_ID,\
ANTHROPIC_SERVICE_ACCOUNT_ID=$ANTHROPIC_SERVICE_ACCOUNT_ID,ANTHROPIC_WORKSPACE_ID=$ANTHROPIC_WORKSPACE_ID"
#    Cost ceiling = the prepaid credit in the Claude Console (no auto-reload); the page adds its own
#    limits (40 questions per visitor and 300 in total per day, about $0.50 a day at most).

# Later updates of the page: steps 2 and 3 again (the deploy keeps the settings above).
gcloud run services describe "$SERVICE" --region="$REGION" --format="value(status.url)"
