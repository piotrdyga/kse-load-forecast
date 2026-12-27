# Image with dbt for the BigQuery transformations (staging -> intermediate -> marts).
# Run from the repo root:  docker compose run --rm dbt build   (see docker-compose.yml)
#
# Why a container and not the .venv: on the Windows PC Avast sandboxes the freshly installed
# dbt.exe and the system crashes; in Linux inside Docker there is no dbt.exe at all, and Airflow
# will be able to reuse this image later.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DBT_PROFILES_DIR=/dbt \
    DBT_SEND_ANONYMOUS_USAGE_STATS=false

WORKDIR /dbt

COPY requirements.txt .
RUN pip install -r requirements.txt

# The project itself is copied too, so the image works on its own (e.g. in Airflow);
# docker-compose additionally mounts ./dbt over it, so edits need no rebuild.
COPY . .

RUN useradd --create-home --uid 1000 app && chown -R app:app /dbt
USER app

# No credentials in the image: the gcloud Application Default Credentials file is mounted
# read-only at run time (docker-compose.yml) and found via GOOGLE_APPLICATION_CREDENTIALS.
ENTRYPOINT ["dbt"]
CMD ["build"]
