# Image for the daily pipeline in Google Cloud Run Jobs (see cloud/README.md).
# Built by Cloud Build from the repo root: gcloud builds submit --config cloud/cloudbuild.yaml
#
# One container runs the same four steps as the Airflow DAG on the PC (cloud/run_pipeline.sh):
# update-data -> forecast --no-update -> load-bq -> dbt build.
#
# Two virtual environments, as in airflow/Dockerfile: the forecast package (pandas, torch, xgboost)
# and dbt pin many libraries each, so they are kept apart and called by their command lines.
#
# No credentials in the image: in Cloud Run the code logs in as the job's service account through
# the metadata server (Application Default Credentials), so there is no key file anywhere.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DBT_PROFILES_DIR=/opt/dbt \
    DBT_SEND_ANONYMOUS_USAGE_STATS=false

# 1) Forecast package: the same packages and pinned versions as the other images, plus
#    google-cloud-bigquery for "load-bq". CPU-only torch (Cloud Run has no GPU here).
COPY requirements.txt /app/requirements.txt
RUN python -m venv /opt/venvs/kse \
 && /opt/venvs/kse/bin/pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu \
 && /opt/venvs/kse/bin/pip install -c /app/requirements.txt \
        requests pandas pyarrow holidays scikit-learn xgboost google-cloud-bigquery

# 2) dbt with the versions from dbt/requirements.txt.
COPY dbt/requirements.txt /opt/dbt/requirements.txt
RUN python -m venv /opt/venvs/dbt && /opt/venvs/dbt/bin/pip install -r /opt/dbt/requirements.txt

# 3) Our code and the dbt project. Editable install on purpose: config.py looks for data/ next to
#    the code (/app/data), and Cloud Run mounts the Cloud Storage bucket exactly there.
COPY pyproject.toml README.md LICENSE /app/
COPY src /app/src
RUN /opt/venvs/kse/bin/pip install --no-deps -e /app
COPY dbt /opt/dbt
COPY cloud/run_pipeline.sh /app/run_pipeline.sh

# Normal user, not root. uid 1000 matches the mount options of the bucket (cloud/setup.sh),
# so the code can write data/ files; dbt writes target/ and logs/ in its own folder.
RUN useradd --create-home --uid 1000 app \
 && mkdir -p /app/data && chown app:app /app/data \
 && chown -R app:app /opt/dbt && chmod +x /app/run_pipeline.sh
USER app
WORKDIR /app

ENTRYPOINT ["/app/run_pipeline.sh"]
